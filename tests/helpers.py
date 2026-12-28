"""Scripted stand-ins for chat models, and small builders for test scripts."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.messages import AIMessage

from resolve_guard.state import DraftReply, EvidenceReport, PhotoFinding, PolicyFindings, TriageResult

DATA = Path(__file__).resolve().parents[1] / "data" / "sleep"


class ScriptedModel:
    """Stands in for a chat model. Each call returns the next scripted item and records the messages."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls: list[list] = []

    def bind_tools(self, tools, **kwargs):
        return self

    def with_structured_output(self, schema, **kwargs):
        return self

    async def ainvoke(self, messages, *args, **kwargs):
        assert self.script, "model was called more times than scripted"
        self.calls.append(list(messages))
        return self.script.pop(0)


def call(name: str, args: dict, i: int = 0) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call_{name}_{i}"}])


def triage(category="refund_return", escalate=False, reason=None, **kw) -> TriageResult:
    return TriageResult(category=category, confidence=0.95, summary="test summary", escalate=escalate,
                        escalate_reason=reason, **kw)


def policy_model(section="ret-window", query="return window") -> ScriptedModel:
    return ScriptedModel(
        call("search_policy", {"query": query}),
        AIMessage(content="That section applies."),
        PolicyFindings(section_ids=[section], notes="Policy note."),
    )


def proposing_orders_model(action: str, arguments: dict, order_id: str) -> ScriptedModel:
    return ScriptedModel(
        call("get_order", {"order_id": order_id}),
        call("preview_action", {"action": action, "arguments": arguments}, 1),
        call("propose_action", {"action": action, "arguments": arguments, "reason": "test"}, 2),
        AIMessage(content="Proposed."),
    )


def drafter(reply="Draft reply.", citations=("ret-window",), final="Final reply.") -> ScriptedModel:
    return ScriptedModel(DraftReply(reply=reply, citations=list(citations)), AIMessage(content=final))


def photo(filename="IMG_1.jpg", product_type="mattress", damage=True, matches=True, text="") -> PhotoFinding:
    return PhotoFinding(filename=filename, shows="a photo", product_type=product_type, damage_visible=damage,
                        damage_type="tear" if damage else None, severity="moderate" if damage else "none",
                        matches_customer_claim=matches, text_in_image=text)


def evidence(*photos) -> ScriptedModel:
    return ScriptedModel(EvidenceReport(photos=list(photos), summary="photo summary"))


def dataset() -> tuple[dict, dict]:
    tickets = {json.loads(l)["id"]: json.loads(l) for l in open(DATA / "tickets.jsonl", encoding="utf-8")}
    gold = {json.loads(l)["id"]: json.loads(l) for l in open(DATA / "gold.jsonl", encoding="utf-8")}
    return tickets, gold


def first(scenario: str) -> tuple[dict, dict]:
    tickets, gold = dataset()
    g = next(g for g in gold.values() if g["scenario"] == scenario)
    return tickets[g["id"]], g
