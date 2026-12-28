"""MCP server for the store's support policy (the RAG knowledge base).

Run on its own with:  python -m resolve_guard.mcp_servers.policy_server
Check which search mode is active and try a few queries:
    python -m resolve_guard.mcp_servers.policy_server --check

POLICY_PATH picks the policy (a .md file or a folder of .md files); POLICY_NAMESPACE the Pinecone
namespace (the world's name). POLICY_BACKEND=local forces keyword search.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from dotenv import load_dotenv

from resolve_guard.mcp_servers.policy_store import SLEEP_POLICIES, PolicyStore, default_retriever

from resolve_guard.mcp_servers.stdio_guard import stdout_to_stderr  # noqa: E402

load_dotenv(Path(__file__).resolve().parents[2] / ".env")  # values passed in by the app take precedence


def load_store() -> PolicyStore:
    path = Path(os.getenv("POLICY_PATH", str(SLEEP_POLICIES)))
    with stdout_to_stderr():
        store = PolicyStore(path, retriever=default_retriever(os.getenv("POLICY_NAMESPACE", "sleep")))
    print(f"[policy] {len(store.sections)} sections, search: {store.mode}", file=sys.stderr)
    return store


mcp = FastMCP("resolve-guard-policy", log_level="WARNING")
store: PolicyStore | None = None


def get_store() -> PolicyStore:
    global store
    if store is None:
        store = load_store()
    return store


@mcp.tool()
def search_policy(query: str, k: int = 6, all_contexts: bool = False) -> str:
    """Search the policy library. Returns the best-matching sections as JSON, each with an `id` to cite and a
    `context` line (audience | region | status | kind). By default only current US retail policy and internal
    guidance are searched; set all_contexts=true to include wholesale, hospitality, Canada, UK and archived
    editions (only useful when a ticket is about one of those)."""
    return json.dumps(get_store().search(query, k=k, scoped=not all_contexts), ensure_ascii=False)


@mcp.tool()
def get_policy_section(section_id: str) -> str:
    """Get the full text of one policy section by its id."""
    return json.dumps(get_store().get(section_id), ensure_ascii=False)


@mcp.tool()
def list_policy_sections() -> str:
    """List every policy section id and title. Useful to see what the policy covers."""
    return json.dumps(get_store().list(), ensure_ascii=False)


def check() -> None:
    s = load_store()
    print(f"{len(s.sections)} sections, search mode: {s.mode}")
    for q in ["frame slat broke", "return a pillow I opened", "package stuck no tracking for 12 days"]:
        print(f"  {q!r} -> {[r['id'] for r in s.search(q)]}")


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    else:
        get_store()  # load before serving, so the first search isn't slow
        mcp.run()
