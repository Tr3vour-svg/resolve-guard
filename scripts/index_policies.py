"""Create the Pinecone index and upload the policy sections (run once, and again after editing a policy).

    python scripts/index_policies.py               # both worlds (namespaces "sleep" and "tau2")
    python scripts/index_policies.py --world sleep
    python scripts/index_policies.py --recreate    # delete and rebuild the whole index

Needs PINECONE_API_KEY and OPENROUTER_API_KEY in .env.

Each policy section becomes one Pinecone document: its _id is the section id the agents cite,
`chunk_text` holds the text (with full-text search, for the keyword half of hybrid search), and
`embedding` holds its vector from OpenAI text-embedding-3-small via OpenRouter (the semantic half).
The index only holds data built from the policy markdown, so it is always safe to rebuild. If an
existing index was built for another embedding model or size, it is rebuilt automatically.
Embedding all ~70 sections costs well under one cent.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from resolve_guard.embeddings import embed_texts, embedding_dimensions, embedding_model  # noqa: E402
from resolve_guard.mcp_servers.policy_store import (PINECONE_INDEX, VECTOR_FIELD, PineconeRetriever,  # noqa: E402
                                                    load_sections)
from resolve_guard.worlds import WORLDS  # noqa: E402

CHECKS = {"sleep": ("frame slat broke", "warr-covered"), "tau2": ("return a delivered item for a refund", "return-delivered-order")}


def field_info(desc, name: str):
    """The schema entry for one field of an existing index, whatever shape the SDK returns."""
    schema = getattr(desc, "schema", None)
    fields = getattr(schema, "fields", None) if schema is not None and not isinstance(schema, dict) else (schema or {}).get("fields")
    if not fields:
        return None
    f = fields.get(name) if isinstance(fields, dict) else None
    if f is None:
        return None
    return {k: (f.get(k) if isinstance(f, dict) else getattr(f, k, None)) for k in ("type", "dimension")}


def doc_metadata(section) -> dict:
    """Fields the search filter uses (see SCOPE_FILTER): who a section is for, where, and whether it's current."""
    meta = section.meta
    region = meta.get("region", "US")
    return {"audience": meta.get("audience", "retail"), "region": region,
            "region_group": "US" if region == "US" or region.startswith("US-") else region,
            "status": meta.get("status", "current"), "kind": meta.get("kind", "policy")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--world", choices=["sleep", "tau2", "all"], default="all")
    parser.add_argument("--recreate", action="store_true", help="delete the index first")
    parser.add_argument("--cloud", default="aws")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args()

    for key in ("PINECONE_API_KEY", "OPENROUTER_API_KEY"):
        if not os.getenv(key):
            raise SystemExit(f"Add {key} to .env first.")
    from pinecone import Pinecone, SchemaBuilder

    pc = Pinecone(api_key=os.environ["PINECONE_API_KEY"])
    name = os.getenv("PINECONE_INDEX", PINECONE_INDEX)
    dim = embedding_dimensions()
    print(f"Embedding model: {embedding_model()} ({dim} dimensions) via OpenRouter")

    recreate = args.recreate
    if not recreate and pc.indexes.exists(name=name):
        info = field_info(pc.indexes.describe(name=name), VECTOR_FIELD)
        if info is None or (info.get("dimension") not in (None, dim)):
            print(f"Index {name} was built for different embeddings ({info or 'no ' + VECTOR_FIELD + ' field'}); rebuilding it.")
            recreate = True
    if recreate and pc.indexes.exists(name=name):
        print(f"Deleting index {name}...")
        pc.indexes.delete(name=name)
        while pc.indexes.exists(name=name):
            time.sleep(2)
    if not pc.indexes.exists(name=name):
        print(f"Creating index {name} ({args.cloud} {args.region}), this takes a minute...")
        schema = (SchemaBuilder()
                  .add_string_field("chunk_text", full_text_search={"language": "en"})
                  .add_dense_vector_field(VECTOR_FIELD, dimension=dim, metric="cosine")
                  .build())
        pc.indexes.create(name=name, schema=schema,
                          deployment={"deployment_type": "managed", "cloud": args.cloud, "region": args.region})
    index = pc.index(name=name)

    worlds = list(WORLDS) if args.world == "all" else [args.world]
    for w in worlds:
        sections = load_sections(WORLDS[w].policy_path)
        texts = [f"{s.title}\n{s.text}" for s in sections]
        vectors = embed_texts(texts)
        docs = [{"_id": s.id, "chunk_text": t, VECTOR_FIELD: v, "title": s.title, "source": s.source, **doc_metadata(s)}
                for s, t, v in zip(sections, texts, vectors)]
        try:
            index.delete_namespace(namespace=w)  # remove sections that no longer exist
            print(f"[{w}] cleared the old namespace")
        except Exception:
            pass  # first run: nothing to delete
        index.documents.batch_upsert(namespace=w, documents=docs, batch_size=50, show_progress=False)
        print(f"[{w}] uploaded {len(docs)} sections with embeddings")

    # Documents are indexed asynchronously; wait until search finds them, then show a result per world.
    for w in worlds:
        query, expected = CHECKS[w]
        texts = {s.id: f"{s.title}\n{s.text}" for s in load_sections(WORLDS[w].policy_path)}
        retriever = PineconeRetriever(w, index_name=name)
        ids: list[str] = []
        for _ in range(30):
            ids = retriever.search(query, 3, texts)
            if ids:
                break
            time.sleep(3)
        print(f"[{w}] search {query!r} -> {ids}  ({'ok' if expected in ids else 'expected ' + expected})")
    print("Done. The app uses Pinecone automatically when PINECONE_API_KEY is set (POLICY_BACKEND=auto).")


if __name__ == "__main__":
    main()
