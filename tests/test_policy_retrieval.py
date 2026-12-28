"""Policy search: the Pinecone hybrid request is built correctly, reranking maps back, failures fall back."""

from types import SimpleNamespace

from resolve_guard.mcp_servers.policy_store import SLEEP_POLICIES, PineconeRetriever, PolicyStore


class FakeDocuments:
    def __init__(self, ids, fail=False):
        self.ids, self.fail, self.calls = ids, fail, []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise ConnectionError("network down")
        return SimpleNamespace(matches=[SimpleNamespace(id=i, score=1.0) for i in self.ids])


def fake_retriever(ids, fail=False, rerank_order=None) -> PineconeRetriever:
    r = PineconeRetriever.__new__(PineconeRetriever)
    r.namespace, r.index_name, r.rerank, r.rerank_model = "sleep", "test", rerank_order is not None, "bge-reranker-v2-m3"
    r.embedding_model, r.embed = "openai/text-embedding-3-small", lambda q: (0.1,) * 1536
    r.search_mode = "hybrid"
    r.index = SimpleNamespace(documents=FakeDocuments(ids, fail))
    r.pc = SimpleNamespace(inference=SimpleNamespace(
        rerank=lambda **kw: SimpleNamespace(data=[SimpleNamespace(index=i, score=1.0) for i in rerank_order or []])))
    return r


def test_hybrid_request_uses_keyword_and_vector_clauses_with_fusion():
    r = fake_retriever(["warr-covered", "warr-periods", "not-a-real-section"])
    store = PolicyStore(SLEEP_POLICIES, retriever=r)
    hits = store.search("frame slat broke", k=3)
    call = r.index.documents.calls[0]
    assert call["namespace"] == "sleep"
    kinds = {type(c).__name__ for c in call["score_by"]}
    assert kinds == {"TextQuery", "DenseVectorQuery"}
    dense = next(c for c in call["score_by"] if type(c).__name__ == "DenseVectorQuery")
    assert len(dense.values) == 1536
    assert call["fusion"] is not None
    assert [h["id"] for h in hits] == ["warr-covered", "warr-periods"]  # unknown ids (stale index) are dropped
    assert hits[0]["text"].startswith("- Mattresses and toppers")  # text comes from the markdown source of truth


def test_rerank_reorders_results():
    r = fake_retriever(["warr-periods", "warr-covered", "warr-evidence"], rerank_order=[1, 2])
    hits = PolicyStore(SLEEP_POLICIES, retriever=r).search("frame slat broke", k=2)
    assert [h["id"] for h in hits] == ["warr-covered", "warr-evidence"]


def test_pinecone_failure_falls_back_to_keyword_search():
    store = PolicyStore(SLEEP_POLICIES, retriever=fake_retriever([], fail=True))
    # the large library holds FAQ copies of this rule, so the core section only has to be near the top
    assert "promo-forgot" in [h["id"] for h in store.search("forgot promo code", k=5)]
    empty = PolicyStore(SLEEP_POLICIES, retriever=fake_retriever([]))
    assert "promo-forgot" in [h["id"] for h in empty.search("forgot promo code", k=5)]


def test_embeddings_go_to_openrouter_with_the_configured_model(monkeypatch):
    import resolve_guard.embeddings as emb

    sent = {}

    class FakeResp:
        status_code = 200

        def json(self):
            return {"data": [{"index": i, "embedding": [0.0] * 1536} for i in range(len(sent["json"]["input"]))]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, url, headers, json):
            sent.update(url=url, json=json, auth=headers["Authorization"])
            return FakeResp()

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(emb.httpx, "Client", FakeClient)
    vectors = emb.embed_texts(["a", "b", "c"])
    assert len(vectors) == 3 and len(vectors[0]) == 1536
    assert sent["url"] == "https://openrouter.ai/api/v1/embeddings"
    assert sent["json"]["model"] == "openai/text-embedding-3-small" and sent["json"]["dimensions"] == 1536


def _section(sid, kind, text="", source="x.md", status="current"):
    return SimpleNamespace(id=sid, text=text, source=source, meta={"kind": kind, "status": status, "audience": "retail",
                                                                    "region": "US"})


def test_arranging_follows_pointers_collapses_duplicates_and_puts_rules_first():
    from resolve_guard.mcp_servers.policy_store import arrange

    by_id = {s.id: s for s in [
        _section("macro-cancelled-friendly", "macro"), _section("macro-cancelled-formal", "macro"),
        _section("macro-cancelled-brief", "macro"),
        _section("faq-107", "faq", "You can cancel before it ships. (Summary of policy section chg-cancel; the policy section governs.)"),
        _section("case-1", "case"), _section("case-2", "case"), _section("case-3", "case"),
        _section("pp-bed-overview", "product", source="bed.md"), _section("pp-bed-care", "product", source="bed.md"),
        _section("pp-bed-trial", "product", source="bed.md"),
        _section("chg-cancel", "policy"), _section("sop-chargebacks", "sop"),
    ]}
    ranked = ["macro-cancelled-friendly", "macro-cancelled-formal", "faq-107", "case-1", "case-2", "case-3",
              "macro-cancelled-brief", "pp-bed-overview", "pp-bed-care", "pp-bed-trial", "sop-chargebacks"]
    out = arrange(ranked, by_id, 10)
    assert out[:2] == ["chg-cancel", "sop-chargebacks"]  # the rule the FAQ points to, then the other rule, first
    assert sum(i.startswith("macro-cancelled") for i in out) == 1  # four tones of one macro count once
    assert sum(i.startswith("case-") for i in out) == 2 and sum(i.startswith("pp-bed") for i in out) == 2
    assert out.index("faq-107") > 1


def test_scoped_arranging_never_adds_an_out_of_scope_section_through_a_pointer():
    from resolve_guard.mcp_servers.policy_store import arrange, in_scope

    by_id = {"faq-9": _section("faq-9", "faq", "Old rule. (Summary of policy section arch24-ret-window.)"),
             "arch24-ret-window": _section("arch24-ret-window", "policy", status="superseded")}
    assert arrange(["faq-9"], by_id, 5, allowed=lambda s: in_scope(s.meta)) == ["faq-9"]
    assert arrange(["faq-9"], by_id, 5) == ["arch24-ret-window", "faq-9"]


def test_rerank_limit_keeps_the_hybrid_order_instead_of_falling_back_to_keywords():
    r = fake_retriever(["warr-periods", "warr-covered", "warr-evidence"], rerank_order=[1, 2])

    def over_limit(**kw):
        raise RuntimeError("(429) Too Many Requests: monthly rerank request limit reached")

    r.pc.inference.rerank = over_limit
    hits = PolicyStore(SLEEP_POLICIES, retriever=r).search_ids("frame slat broke", k=3)
    assert hits == ["warr-periods", "warr-covered", "warr-evidence"]  # Pinecone's hybrid order, not BM25
    assert r.rerank is False  # stops asking for the rest of the session
