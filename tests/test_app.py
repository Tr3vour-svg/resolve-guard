"""The approval page: what it shows for each kind of case, and that it builds."""

from __future__ import annotations

import gradio as gr

from resolve_guard.app import (actions_md, build_app, demo_limits, findings_md, outcome_md, queue_rows, result_note,
                               role_warning, status_text, visitor_key)
from resolve_guard.desk import Case, DailyBudget, Limits

PAYLOAD = {"ticket_id": "DMT-9", "draft_reply": "Draft", "actions": [
    {"index": 0, "action": "return_items", "arguments": {"order_id": "DM-1"}, "reason": "in window",
     "summary": "Return of 1 item", "money": {"refund_to_payment": 159.04}, "required_role": "senior"},
    {"index": 1, "action": "report_damaged_item", "arguments": {}, "reason": "photo | tear",
     "summary": "Damage report", "money": None, "required_role": "agent"}]}


def waiting_case() -> Case:
    state = {"triage": {"category": "refund_return", "confidence": 0.9, "summary": "Wants a return"},
             "customer_id": "cus_1", "identity": {"method": "sender_email"},
             "policy_sections": [{"id": "ret-window", "title": "Returns > Window"}], "citations": ["ret-window"],
             "reviewed_actions": [{"check": "ok"}, {"check": "ok"}],
             "declined_actions": ["refund_order: opened pillows can't be returned"]}
    return Case(number=3, ticket={"id": "DMT-9", "from": "a@example.com", "body": "hi"}, status="waiting",
                state=state, payload=PAYLOAD, cost=0.0412)


def test_queue_shows_the_approval_level_needed():
    assert queue_rows([waiting_case()]) == [[3, "DMT-9", "Waiting for senior approval", "$0.041"]]


def test_findings_and_actions_explain_the_case():
    case = waiting_case()
    found = findings_md(case)
    assert "`cus_1`, verified by sender email" in found and "`ret-window` Returns > Window (cited)" in found
    assert "Ruled out by the drafter" in found
    actions = actions_md(case)
    assert "**1. `return_items`** · needs **senior** approval" in actions
    assert "refund to payment $159.04" in actions and "photo \\| tear" in actions  # table pipes escaped
    assert "these are previews" in actions


def test_role_warning_names_actions_the_code_will_block():
    case = waiting_case()
    assert "Action 1 needs **senior** approval. Approved by an agent" in role_warning(case, "agent", [0, 1])
    assert role_warning(case, "agent", [1]) == ""          # the agent-level action alone is fine
    assert role_warning(case, "manager", [0, 1]) == ""


def test_outcome_reads_the_store_summary():
    case = waiting_case()
    case.status, case.decision = "done", {"approver": "Dana", "approver_role": "manager"}
    case.state["action_results"] = [
        {"action": "return_items", "status": "done", "note": '{"summary": "Return of 1 item(s)", "order_id": "DM-1"}'},
        {"action": "report_damaged_item", "status": "rejected", "note": "customer called"}]
    text = outcome_md(case)
    assert "Decided by **Dana** as **manager**." in text
    assert "**1. `return_items`**: Done. Return of 1 item(s)" in text
    assert "**2. `report_damaged_item`**: Rejected. customer called" in text
    assert result_note({"note": '{"summary": "Refund of 70.99", "items": [{"x": "cut off'}) == "Refund of 70.99"


class FakeDesk:
    max_cost, spent = 5.0, 0.0
    limits = Limits(daily_budget=2.0, tickets_per_visitor=5)
    daily = DailyBudget(None)

    def visitor_usage(self, visitor):
        return 0, 5

    def cases(self, owner=None):
        return [waiting_case()]

    def get(self, number):
        return waiting_case()

    def audit_check(self):
        return True, 0, "no audit log yet"

    def audit_trail(self, case):
        return []


def test_page_builds_locally_and_as_the_demo():
    assert isinstance(build_app(FakeDesk(), store_label="test"), gr.Blocks)
    assert isinstance(build_app(FakeDesk(), store_label="test", shared=False, demo=True), gr.Blocks)


def test_quick_answers_are_labelled_and_explained():
    case = Case(number=1, ticket={"id": "T", "from": "a@example.com", "body": "hi"}, status="answered",
                state={"quick": {"kind": "greeting"}})
    assert status_text(case) == "Answered instantly" and "No model calls" in findings_md(case)
    case.state = {"quick": {"kind": "cached", "source_ticket": "DMT-0101", "created": "2026-12-30T10:00:00+00:00",
                            "similarity": 0.92}}
    assert status_text(case) == "Answered from the cache"
    assert "the same question as DMT-0101" in findings_md(case) and "92% of the words" in findings_md(case)


def test_visitors_are_told_apart_by_a_hash_never_the_address(monkeypatch):
    class Req:
        headers = {"x-forwarded-for": "203.0.113.9, 10.0.0.1"}
        client = type("C", (), {"host": "10.0.0.1"})()
    key = visitor_key(Req(), b"salt")
    assert key and "203.0.113.9" not in key and key == visitor_key(Req(), b"salt")
    assert key != visitor_key(Req(), b"other salt")
    assert visitor_key(None, b"salt") is None
    monkeypatch.setenv("DEMO_DAILY_BUDGET", "1.5")
    monkeypatch.setenv("DEMO_TICKETS_PER_VISITOR", "oops")
    lim = demo_limits()
    assert lim.daily_budget == 1.5 and lim.tickets_per_visitor == 5  # a bad value falls back to the default
