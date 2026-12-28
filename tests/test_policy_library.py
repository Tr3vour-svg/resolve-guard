"""The large policy library and the retrieval test set: structure, scope and the offline evaluation."""

import importlib.util
import json
from collections import Counter
from pathlib import Path

from resolve_guard.mcp_servers.policy_store import SLEEP_POLICIES, PolicyStore, in_scope, load_sections

ROOT = Path(__file__).resolve().parents[1]
QUERIES = ROOT / "data" / "sleep" / "eval" / "retrieval_queries.jsonl"
CORE_IDS = {"ret-window", "ret-holiday", "trial-return", "warr-covered", "dmg-evidence", "promo-forgot",
            "appr-levels", "appr-rate-limit", "id-other-customers", "ref-store-credit-bonus"}


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_library_is_large_with_unique_ids_and_frontmatter():
    sections = load_sections(SLEEP_POLICIES)
    ids = [s.id for s in sections]
    assert len(sections) >= 1900
    assert not [i for i, n in Counter(ids).items() if n > 1], "duplicate section ids"
    assert CORE_IDS <= set(ids)
    assert all(s.meta.get("status") and s.meta.get("audience") and s.meta.get("region") for s in sections)


def test_scope_keeps_current_us_retail_and_drops_the_rest():
    meta = {s.id: s.meta for s in load_sections(SLEEP_POLICIES)}
    assert all(in_scope(meta[i]) for i in CORE_IDS)
    assert not in_scope(meta["arch24-trial-length"])  # archived edition
    assert not in_scope(meta["trade-ret-window"])  # wholesale audience
    assert not in_scope(meta["ca-ret-fees"]) and not in_scope(meta["uk-uk-vat"])  # other countries
    assert in_scope(meta["us-tx-tax"])  # a US state page is still in scope


def test_scoped_search_never_returns_out_of_scope_sections():
    store = PolicyStore(SLEEP_POLICIES)
    meta = {s.id: s.meta for s in store.sections}
    for query in ("trade restocking fee", "UK cooling-off period", "2024 trial length", "return window"):
        assert all(in_scope(meta[i]) for i in store.search_ids(query, k=10, scoped=True))


def test_index_metadata_matches_the_filter():
    index = _load_script("index_policies")
    by_id = {s.id: s for s in load_sections(SLEEP_POLICIES)}
    assert index.doc_metadata(by_id["us-tx-tax"])["region_group"] == "US"
    assert index.doc_metadata(by_id["ca-ret-fees"])["region_group"] == "CA"
    assert index.doc_metadata(by_id["arch24-trial-length"])["status"] != "current"


def test_eval_set_ids_are_valid_and_cover_every_type():
    ids = {s.id for s in load_sections(SLEEP_POLICIES)}
    queries = [json.loads(l) for l in open(QUERIES, encoding="utf-8")]
    assert len(queries) >= 280
    assert all(q["relevant"] and set(q["relevant"]) <= ids for q in queries)
    assert {"ticket", "paraphrase", "temporal", "exception", "lookalike", "context", "multi", "internal"} <= {q["type"] for q in queries}


def test_scoring_and_offline_baseline():
    ev = _load_script("eval_retrieval")
    s = ev.score(["a", "b", "c"], ["c", "z"])
    assert s["first_rank"] == 3 and s["hit@1"] == 0 and s["hit@3"] == 1 and s["recall@3"] == 0.5
    store = PolicyStore(SLEEP_POLICIES)
    queries = [json.loads(l) for l in open(QUERIES, encoding="utf-8")][:40]
    rows = [ev.score(store.keyword_search(q["query"], 10), q["relevant"]) for q in queries]
    assert 0 < ev.summarize(rows)["hit@10"] < 1  # keyword search finds some but not all: the library is hard
