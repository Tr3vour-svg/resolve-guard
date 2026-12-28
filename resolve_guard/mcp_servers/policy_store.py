"""Policy knowledge base: splits policy documents into sections and searches them.

The markdown files are the source of truth (section ids and text, under version control).
Search runs in one of two modes, chosen by POLICY_BACKEND (auto | pinecone | local):
- pinecone: the sections live in a Pinecone index (see scripts/index_policies.py), each with its
  text (full-text searchable) and an embedding from OpenAI text-embedding-3-small via OpenRouter.
  A search embeds the query the same way, then one Pinecone request runs a BM25 keyword clause and
  a dense-vector clause and fuses the two rankings with reciprocal rank fusion on the server.
  Optionally the top results are reranked with a hosted cross-encoder (POLICY_RERANK=on).
- local: BM25 keyword search in memory. No account or network needed (tests, offline runs).
"auto" uses Pinecone when PINECONE_API_KEY is set. If Pinecone fails, search falls back to local.

Section ids:
- a heading may carry an explicit id:  "## Standard return window {#ret-window}"
- otherwise the id is made from the heading path (used for the τ²-bench policy)
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from rank_bm25 import BM25Okapi

DATA = Path(__file__).resolve().parents[2] / "data"
TAU2_POLICY = DATA / "retail" / "policy.md"
SLEEP_POLICIES = DATA / "sleep" / "policies"

_STOPWORDS = set(
    "a an the and or of to in on for is are be can if it its this that with as by at from "
    "you your their they them i me my we our not no do does".split()
)
_ID = re.compile(r"\s*\{#([a-z0-9-]+)\}\s*$")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _stem(word: str) -> str:
    """Very light stemming so 'slat' matches 'slats' and 'delivered' matches 'delivery'."""
    for suffix in ("ies", "ing", "ed", "es", "s", "y"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _tokens(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9']+", text.lower()) if t not in _STOPWORDS]


META_KEYS = ("audience", "region", "status", "effective_from", "effective_to", "kind")
DEFAULT_META = {"audience": "retail", "region": "US", "status": "current", "kind": "policy"}


def in_scope(meta: dict) -> bool:
    """The default search scope: current policy for US retail customers, plus internal guidance."""
    return (meta.get("status", "current") == "current" and meta.get("audience", "retail") in ("retail", "internal")
            and (meta.get("region", "US") == "US" or meta.get("region", "").startswith("US-")))


SCOPE_FILTER = {"$and": [{"status": {"$eq": "current"}}, {"audience": {"$in": ["retail", "internal"]}},
                         {"region_group": {"$eq": "US"}}]}


@dataclass
class PolicySection:
    id: str
    title: str
    text: str
    source: str = ""
    meta: dict = field(default_factory=dict)

    @property
    def context(self) -> str:
        """One line saying who and when a section applies to, shown to the agents next to its text."""
        m = self.meta
        bits = [m.get("audience", "retail"), m.get("region", "US"), m.get("status", "current"), m.get("kind", "policy")]
        if m.get("effective_from") or m.get("effective_to"):
            bits.append(f"effective {m.get('effective_from', '...')} to {m.get('effective_to', 'now')}")
        return " | ".join(bits)

    def as_dict(self) -> dict[str, str]:
        return {"id": self.id, "title": self.title, "context": self.context, "text": self.text, "source": self.source}


def parse_frontmatter(markdown: str) -> tuple[dict, str]:
    """'---\nkey: value\n---' at the top of a file -> (metadata, rest)."""
    if not markdown.startswith("---"):
        return {}, markdown
    end = markdown.find("\n---", 3)
    if end == -1:
        return {}, markdown
    meta = {}
    for line in markdown[3:end].strip().splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, markdown[end + 4:].lstrip("\n")


def split_sections(markdown: str, source: str = "", meta: dict | None = None) -> list[PolicySection]:
    """One section per heading. Sub-sections keep their parent's title as a prefix."""
    sections: list[PolicySection] = []
    parents: dict[int, str] = {}
    state = {"title": "Introduction", "level": 1, "id": None, "lines": []}

    def flush():
        body = "\n".join(state["lines"]).strip()
        if not body:
            return
        path = [parents[l] for l in sorted(parents) if l < state["level"]] + [state["title"]]
        full = " > ".join(p for p in path if p != "Retail agent policy") or "General rules"
        sections.append(PolicySection(id=state["id"] or _slug(full), title=full, text=body, source=source,
                                      meta={**DEFAULT_META, **(meta or {})}))

    for line in markdown.splitlines():
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            flush()
            raw = m.group(2).strip()
            explicit = _ID.search(raw)
            title = _ID.sub("", raw).strip()
            level = len(m.group(1))
            state.update(title=title, level=level, id=explicit.group(1) if explicit else None, lines=[])
            parents = {l: t for l, t in parents.items() if l < level}
            parents[level] = title
        else:
            state["lines"].append(line)
    flush()
    return sections


def load_sections(path: Path) -> list[PolicySection]:
    """All sections of a policy file, or of every .md file under a folder (subfolders included)."""
    files = sorted(path.rglob("*.md")) if path.is_dir() else [path]
    out: list[PolicySection] = []
    for f in files:
        meta, body = parse_frontmatter(f.read_text(encoding="utf-8"))
        rel = f.relative_to(path).as_posix() if path.is_dir() else f.name
        out.extend(split_sections(body, source=rel, meta=meta))
    ids = [s.id for s in out]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Duplicate policy section ids: {sorted(dupes)[:10]}")
    return out


PINECONE_INDEX = "resolve-guard-policies"


VECTOR_FIELD = "embedding"


# --------------------------------------------------------------------------- arranging results
# A real library repeats itself: four tones of the same macro, a dozen pages per product, hundreds of
# case notes, and FAQ summaries that point at the rule they summarise. Results are tidied before the
# agent sees them, the same way for every search backend:
#   1. follow pointers: a summary that names its policy section brings that section in right after it
#   2. collapse near-duplicates: one result per macro scenario, two per product, two case notes in total
#   3. rules first: sections that state a rule (policy, procedures, program, legal and promo terms) among
#      the top candidates move ahead of macros, product pages, FAQs, notices and case notes
POINTER = re.compile(r"(?:policy section|for policy section)\s+([a-z0-9][a-z0-9-]+[a-z0-9])")
TONE_SUFFIX = re.compile(r"-(friendly|formal|apology|brief)$")
GROUP_LIMIT = {"case": 2, "product": 2}
POLICY_FIRST_WINDOW = 10
AUTHORITATIVE_KINDS = frozenset({"policy", "sop", "program", "legal", "promo"})


def group_key(section: "PolicySection") -> tuple[str, int]:
    kind = section.meta.get("kind")
    if kind == "macro":
        return "macro:" + TONE_SUFFIX.sub("", section.id), 1
    if kind == "product":
        return "product:" + section.source, GROUP_LIMIT["product"]
    if kind == "case":
        return "case", GROUP_LIMIT["case"]
    return section.id, 1


def arrange(ids: list[str], by_id: dict, k: int, allowed=None) -> list[str]:
    """Tidy a ranked candidate list (best first) into the k results the agent sees."""
    expanded: list[str] = []
    for i in ids:
        if i in expanded:
            continue
        expanded.append(i)
        m = POINTER.search(by_id[i].text) if by_id[i].meta.get("kind") in ("faq", "training") else None
        target = m.group(1) if m else None
        if target and target in by_id and target not in expanded and (allowed is None or allowed(by_id[target])):
            expanded.append(target)
    seen: dict[str, int] = {}
    collapsed = []
    for i in expanded:
        key, limit = group_key(by_id[i])
        if seen.get(key, 0) < limit:
            collapsed.append(i)
            seen[key] = seen.get(key, 0) + 1
    window = collapsed[:POLICY_FIRST_WINDOW]
    policy = [i for i in window if by_id[i].meta.get("kind") in AUTHORITATIVE_KINDS]
    return (policy + [i for i in collapsed if i not in policy])[:k]


class PineconeRetriever:
    """Hybrid search over the policy sections stored in Pinecone. Returns section ids, best first."""

    MODES = ("hybrid", "text", "vector")

    def __init__(self, namespace: str, index_name: str | None = None, rerank: bool = False, embed=None, mode: str = "hybrid"):
        from pinecone import Pinecone

        from resolve_guard.embeddings import embed_query, embedding_model

        self.namespace = namespace
        self.index_name = index_name or os.getenv("PINECONE_INDEX", PINECONE_INDEX)
        self.pc = Pinecone(api_key=os.environ["PINECONE_API_KEY"])
        if not self.pc.indexes.exists(name=self.index_name):
            raise RuntimeError(f"Pinecone index '{self.index_name}' doesn't exist yet. Run: python scripts/index_policies.py")
        self.index = self.pc.index(name=self.index_name)
        self.embed = embed or embed_query
        self.embedding_model = embedding_model()
        self.rerank = rerank
        self.rerank_model = os.getenv("POLICY_RERANK_MODEL", "bge-reranker-v2-m3")
        self.search_mode = mode

    @property
    def mode(self) -> str:
        what = {"hybrid": f"hybrid (BM25 + {self.embedding_model} vectors, RRF)", "text": "BM25 full-text only",
                "vector": f"{self.embedding_model} vectors only"}[self.search_mode]
        return f"pinecone {what}" + (f" + rerank ({self.rerank_model})" if self.rerank else "")

    def search(self, query: str, k: int, texts: dict[str, str], scoped: bool = False) -> list[str]:
        from pinecone import DenseVectorQuery, RrfFusion, TextQuery

        clauses = []
        if self.search_mode in ("hybrid", "text"):
            clauses.append(TextQuery(query=query, fields=["chunk_text"]))
        if self.search_mode in ("hybrid", "vector"):
            clauses.append(DenseVectorQuery(field=VECTOR_FIELD, values=list(self.embed(query))))
        result = self.index.documents.search(
            namespace=self.namespace,
            top_k=max(k * 3, 20) if self.rerank else k,
            score_by=clauses,
            fusion=RrfFusion() if len(clauses) > 1 else None,
            filter=SCOPE_FILTER if scoped else None,
            include_fields=[],
        )
        ids = [m.id for m in result.matches if m.id in texts]
        if self.rerank and ids:
            try:
                ranked = self.pc.inference.rerank(model=self.rerank_model, query=query, top_n=k, return_documents=False,
                                                  documents=[{"text": texts[i]} for i in ids])
                ids = [ids[r.index] for r in ranked.data]
            except Exception as exc:  # e.g. the free plan's monthly rerank limit (429): keep the hybrid order
                if "429" in str(exc) or "limit" in str(exc).lower():
                    self.rerank = False  # don't keep paying the round trip for a refusal this session
                print(f"[policy] rerank failed, using hybrid order: {type(exc).__name__}: {str(exc)[:120]}", file=sys.stderr)
        return ids[:k]


def default_retriever(namespace: str) -> Optional[PineconeRetriever]:
    """Pinecone if configured, else None (local keyword search)."""
    backend = os.getenv("POLICY_BACKEND", "auto").lower()
    if backend == "local" or (backend == "auto" and not os.getenv("PINECONE_API_KEY")):
        return None
    try:
        return PineconeRetriever(namespace, rerank=os.getenv("POLICY_RERANK", "off").lower() in ("on", "1", "true"))
    except Exception as exc:
        print(f"[policy] Pinecone unavailable, using local keyword search: {type(exc).__name__}: {exc}", file=sys.stderr)
        return None


class PolicyStore:
    def __init__(self, path: Path = TAU2_POLICY, retriever: Optional[PineconeRetriever] = None):
        self.sections = load_sections(path)
        self.by_id = {s.id: s for s in self.sections}
        self._bm25 = BM25Okapi([_tokens(f"{s.title} {s.title} {s.text}") for s in self.sections])  # titles count double
        self.retriever = retriever
        self._texts = {s.id: f"{s.title}\n{s.text}" for s in self.sections}

    @property
    def mode(self) -> str:
        return self.retriever.mode if self.retriever else "local BM25"

    def keyword_search(self, query: str, k: int, scoped: bool = False) -> list[str]:
        """Plain BM25 ranking, before arranging."""
        scores = self._bm25.get_scores(_tokens(query))
        ranked = sorted(range(len(self.sections)), key=lambda i: scores[i], reverse=True)
        ranked = [i for i in ranked if scores[i] > 0 and (not scoped or in_scope(self.sections[i].meta))]
        return [self.sections[i].id for i in ranked[:k]]

    def candidates(self, query: str, n: int, scoped: bool = False) -> list[str]:
        """The backend's raw ranking (Pinecone if configured, else BM25), before arranging."""
        ids: list[str] = []
        if self.retriever:
            try:
                ids = self.retriever.search(query, n, self._texts, scoped=scoped)
            except Exception as exc:  # network trouble shouldn't take the agent down
                print(f"[policy] Pinecone search failed, using keyword search: {type(exc).__name__}: {exc}", file=sys.stderr)
        return ids or self.keyword_search(query, n, scoped=scoped)

    def arrange(self, ids: list[str], k: int, scoped: bool = False) -> list[str]:
        return arrange(ids, self.by_id, k, allowed=(lambda s: in_scope(s.meta)) if scoped else None)

    def search_ids(self, query: str, k: int = 3, scoped: bool = False) -> list[str]:
        pool = max(4 * k, 20)  # enough candidates that k remain after near-duplicates are collapsed
        while True:
            found = self.candidates(query, pool, scoped)
            arranged = self.arrange(found, k, scoped)
            if len(arranged) >= k or len(found) < pool or pool >= 100:  # enough, or nothing more to fetch
                return arranged
            pool = min(pool * 3, 100)

    def search(self, query: str, k: int = 3, scoped: bool = False) -> list[dict[str, str]]:
        return [self.by_id[i].as_dict() | {"rank": n + 1} for n, i in enumerate(self.search_ids(query, k, scoped))]

    def get(self, section_id: str) -> dict[str, str]:
        if section_id not in self.by_id:
            raise ValueError(f"Unknown policy section '{section_id}'")
        return self.by_id[section_id].as_dict()

    def list(self) -> list[dict[str, str]]:
        return [{"id": s.id, "title": s.title} for s in self.sections]
