"""Measure policy retrieval on the test set and compare search modes.

    python scripts/eval_retrieval.py                       # local keyword modes only (no keys needed)
    python scripts/eval_retrieval.py --pinecone            # + Pinecone text, vector and hybrid modes
    python scripts/eval_retrieval.py --pinecone --rerank   # + reranked modes (uses Pinecone rerank requests)
    python scripts/eval_retrieval.py --limit 50            # quick run on the first 50 queries

Modes:
    bm25                 local BM25 over the whole library
    bm25+scope           local BM25, only current US retail + internal sections (the agent's default)
    text                 Pinecone full-text (BM25) only
    vector               Pinecone dense vectors only (text-embedding-3-small via OpenRouter)
    hybrid               Pinecone text + vectors, fused with reciprocal rank fusion
    hybrid+scope         hybrid with the metadata filter
    hybrid+rerank        hybrid, then the top results reranked by a cross-encoder
    hybrid+scope+rerank  all of the above

Every mode is reported twice from the same search call: as the backend ranked it, and "+arranged"
(what the agent actually sees: pointers followed, near-duplicates collapsed, policy sections first).

Metrics (all at cut-off k, on the ids in each query's `relevant` list):
    hit@k     share of queries where at least one relevant section is in the top k
    recall@k  share of all relevant sections found in the top k (matters for multi-section questions)
    MRR@10    mean of 1/rank of the first relevant section (0 if none in the top 10)
Writes data/sleep/eval/retrieval_report.md and retrieval_results.json.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from resolve_guard.mcp_servers.policy_store import SLEEP_POLICIES, PineconeRetriever, PolicyStore  # noqa: E402

EVAL = ROOT / "data" / "sleep" / "eval"
K = 10
POOL = 20  # candidates fetched per query; arranging picks the top K from these


def with_retries(fn, tries: int = 4):
    for attempt in range(tries):
        try:
            return fn()
        except Exception as exc:  # rate limits and network blips
            if attempt == tries - 1:
                raise
            wait = 2 ** attempt * 2
            print(f"  retrying in {wait}s ({type(exc).__name__}: {str(exc)[:80]})", file=sys.stderr)
            time.sleep(wait)


def score(ranked: list[str], relevant: list[str]) -> dict:
    rel = set(relevant)
    first = next((i + 1 for i, r in enumerate(ranked[:K]) if r in rel), None)
    out = {"first_rank": first, "mrr": 1 / first if first else 0.0}
    for k in (1, 3, 5, 10):
        top = set(ranked[:k])
        out[f"hit@{k}"] = 1.0 if top & rel else 0.0
        out[f"recall@{k}"] = len(top & rel) / len(rel)
    return out


def summarize(rows: list[dict]) -> dict:
    keys = ["hit@1", "hit@3", "hit@5", "hit@10", "recall@5", "recall@10", "mrr"]
    return {k: round(sum(r[k] for r in rows) / len(rows), 3) for k in keys} | {"n": len(rows)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pinecone", action="store_true", help="also evaluate the Pinecone modes")
    parser.add_argument("--rerank", action="store_true", help="also evaluate reranked Pinecone modes")
    parser.add_argument("--limit", type=int, help="only the first N queries")
    parser.add_argument("--modes", help="comma-separated subset of modes")
    args = parser.parse_args()

    queries = [json.loads(l) for l in open(EVAL / "retrieval_queries.jsonl", encoding="utf-8")]
    queries = queries[: args.limit] if args.limit else queries
    store = PolicyStore(SLEEP_POLICIES)
    texts = {s.id: f"{s.title}\n{s.text}" for s in store.sections}
    print(f"{len(store.sections)} sections, {len(queries)} queries")

    modes: dict[str, callable] = {
        "bm25": lambda q: store.keyword_search(q, POOL),
        "bm25+scope": lambda q: store.keyword_search(q, POOL, scoped=True),
    }
    if args.pinecone or args.rerank:
        if not (os.getenv("PINECONE_API_KEY") and os.getenv("OPENROUTER_API_KEY")):
            raise SystemExit("Pinecone modes need PINECONE_API_KEY and OPENROUTER_API_KEY in .env")
        r = {m: PineconeRetriever("sleep", mode=m) for m in PineconeRetriever.MODES}
        modes |= {
            "text": lambda q: r["text"].search(q, POOL, texts),
            "vector": lambda q: r["vector"].search(q, POOL, texts),
            "hybrid": lambda q: r["hybrid"].search(q, POOL, texts),
            "hybrid+scope": lambda q: r["hybrid"].search(q, POOL, texts, scoped=True),
        }
        if args.rerank:
            rr = PineconeRetriever("sleep", mode="hybrid", rerank=True)
            modes |= {"hybrid+rerank": lambda q: rr.search(q, POOL, texts),
                      "hybrid+scope+rerank": lambda q: rr.search(q, POOL, texts, scoped=True)}
    if args.modes:
        modes = {m: f for m, f in modes.items() if m in args.modes.split(",")}

    results: dict[str, list[dict]] = {}
    for mode, search in modes.items():
        start = time.time()
        raw_rows, arranged_rows = [], []
        for q in queries:
            pool = with_retries(lambda: search(q["query"]))
            raw, arranged = pool[:K], store.arrange(pool, K, scoped="scope" in mode)
            raw_rows.append({"id": q["id"], "type": q["type"], "ranked": raw, **score(raw, q["relevant"])})
            arranged_rows.append({"id": q["id"], "type": q["type"], "ranked": arranged, **score(arranged, q["relevant"])})
        results[mode], results[mode + " +arranged"] = raw_rows, arranged_rows
        for name, rows in ((mode, raw_rows), (mode + " +arranged", arranged_rows)):
            s = summarize(rows)
            print(f"{name:30s} hit@1 {s['hit@1']:.2f}  hit@5 {s['hit@5']:.2f}  hit@10 {s['hit@10']:.2f}  "
                  f"recall@10 {s['recall@10']:.2f}  MRR {s['mrr']:.2f}   ({time.time() - start:.0f}s)")

    # report
    types = sorted({q["type"] for q in queries})
    lines = [f"# Retrieval evaluation ({datetime.now():%Y-%m-%d %H:%M})", "",
             f"{len(store.sections)} policy sections, {len(queries)} queries. Metrics at k = 1, 5, 10; MRR at 10.", "",
             "| Mode | hit@1 | hit@5 | hit@10 | recall@10 | MRR |", "|---|---|---|---|---|---|"]
    for mode, rows in results.items():
        s = summarize(rows)
        lines.append(f"| {mode} | {s['hit@1']:.2f} | {s['hit@5']:.2f} | {s['hit@10']:.2f} | {s['recall@10']:.2f} | {s['mrr']:.2f} |")
    lines += ["", "## hit@5 by query type", "", "| Mode | " + " | ".join(f"{t} ({sum(q['type'] == t for q in queries)})" for t in types) + " |",
              "|---|" + "---|" * len(types)]
    for mode, rows in results.items():
        by = defaultdict(list)
        for r in rows:
            by[r["type"]].append(r)
        lines.append(f"| {mode} | " + " | ".join(f"{summarize(by[t])['hit@5']:.2f}" for t in types) + " |")
    lines += ["", "Scoped modes search only current US retail and internal sections, so questions about other audiences, "
                  "regions or archived editions (types `context` and part of `temporal`) can't be answered in those modes by design."]
    (EVAL / "retrieval_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (EVAL / "retrieval_results.json").write_text(json.dumps({"summary": {m: summarize(r) for m, r in results.items()},
                                                             "per_query": results}, indent=1), encoding="utf-8")
    print(f"\nReport: {(EVAL / 'retrieval_report.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
