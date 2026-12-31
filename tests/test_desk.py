"""The approval desk behind the web page: background runs, decisions, limits and photo uploads."""

from __future__ import annotations

import time

import pytest
from PIL import Image

from resolve_guard import desk as desk_module
from resolve_guard.desk import DailyBudget, Desk, DeskError, Limits, save_photos
from tests.helpers import ScriptedModel, drafter, first, policy_model, proposing_orders_model, triage


def wait_for(desk: Desk, number: int, statuses: set[str], timeout: float = 90):
    end = time.time() + timeout
    while time.time() < end:
        case = desk.get(number)
        if case.status in statuses:
            return case
        time.sleep(0.1)
    raise AssertionError(f"case {number} stuck at {desk.get(number).status}")


def return_desk(scenario="return_ok", **kw):
    ticket, gold = first(scenario)
    exp = gold["expected_actions"][0]
    models = {"triage": ScriptedModel(triage()), "policy": policy_model(), "drafter": drafter(),
              "orders": proposing_orders_model(exp["action"], exp["arguments"], exp["arguments"]["order_id"]),
              "evidence": ScriptedModel(), "screen": None}
    return Desk(models, price=lambda usage: 0.01, **kw).start(), ticket, gold


def test_ticket_waits_for_approval_then_is_carried_out(temp_audit_log):
    desk, ticket, gold = return_desk()
    try:
        case = desk.submit(ticket)
        assert case.status in ("queued", "running")  # submit returns at once
        case = wait_for(desk, case.number, {"waiting", "error", "escalated", "answered"})
        assert case.status == "waiting", case.error
        assert case.state["customer_id"] == gold["customer_id"]
        assert case.required_role == gold["expected_actions"][0]["required_role"]
        with pytest.raises(DeskError, match="name"):
            desk.decide(case.number, approver=" ", role="manager", approved=[0])

        desk.decide(case.number, approver="Dana", role="manager", approved=[0])
        case = wait_for(desk, case.number, {"done", "error"})
        assert case.state["action_results"][0]["status"] == "done"
        assert case.state["final_reply"] == "Final reply."
        assert case.cost == pytest.approx(0.02)  # priced once per step
        events = [r["event"] for r in desk.audit_trail(case)]
        assert "action_decision" in events and events[-1] == "replied"
        assert desk.audit_check()[0]
        with pytest.raises(DeskError, match="isn't waiting"):
            desk.decide(case.number, approver="Dana", role="manager", approved=[0])
    finally:
        desk.stop()


def test_rejected_actions_are_not_carried_out():
    desk, ticket, _ = return_desk()
    try:
        case = wait_for(desk, desk.submit(ticket).number, {"waiting", "error"})
        desk.decide(case.number, approver="Dana", role="manager", approved=[], note="Customer called to cancel this")
        case = wait_for(desk, case.number, {"done", "error"})
        result = case.state["action_results"][0]
        assert result["status"] == "rejected" and result["note"] == "Customer called to cancel this"
    finally:
        desk.stop()


def test_spending_limit_stops_new_tickets():
    desk, ticket, _ = return_desk(max_cost=0.005)
    try:
        wait_for(desk, desk.submit(ticket).number, {"waiting", "error"})
        with pytest.raises(DeskError, match="spending limit"):
            desk.submit(ticket)
    finally:
        desk.stop()


def test_cases_are_listed_newest_first_and_by_owner():
    desk, ticket, _ = return_desk()
    try:
        a = desk.submit(ticket, owner="alice")
        with pytest.raises(DeskError, match="'body'"):
            desk.submit({"from": "x@example.com", "body": " "})
        assert [c.number for c in desk.cases("alice")] == [a.number]
        assert desk.cases("bob") == []
        wait_for(desk, a.number, {"waiting", "error"})
    finally:
        desk.stop()


def test_save_photos_accepts_images_only(tmp_path, monkeypatch):
    monkeypatch.setattr(desk_module, "UPLOADS", desk_module.ROOT / "data" / "uploads" / "_test")
    good = tmp_path / "my photo.jpg"
    Image.new("RGB", (20, 20), "red").save(good)
    fake = tmp_path / "fake.jpg"
    fake.write_text("not an image")
    notes = tmp_path / "notes.txt"
    notes.write_text("hello")
    try:
        [att] = save_photos([str(good)], "case1")
        assert att["filename"] == "my photo.jpg"
        assert att["path"].startswith("data/uploads/_test/case1/") and (desk_module.ROOT / att["path"]).exists()
        with pytest.raises(DeskError, match="couldn't be read"):
            save_photos([str(fake)])
        with pytest.raises(DeskError, match="isn't a photo"):
            save_photos([str(notes)])
    finally:
        import shutil

        shutil.rmtree(desk_module.UPLOADS, ignore_errors=True)


def test_demo_limits_per_visitor_and_per_day(tmp_path):
    budget = tmp_path / "budget.json"
    limits = Limits(session_budget=10, daily_budget=0.015, tickets_per_visitor=2, open_per_visitor=1,
                    max_body_chars=500, max_photos=1)
    desk, ticket, _ = return_desk(limits=limits, budget_path=budget)
    try:
        with pytest.raises(DeskError, match="too long"):
            desk.submit({**ticket, "body": "x" * 501}, visitor="v1")
        with pytest.raises(DeskError, match="at most 1 photos"):
            desk.submit({**ticket, "attachments": [{"filename": "a"}, {"filename": "b"}]}, visitor="v1")
        case = desk.submit(ticket, visitor="v1")
        with pytest.raises(DeskError, match="still working"):  # one at a time per visitor
            desk.submit(ticket, visitor="v1")
        wait_for(desk, case.number, {"waiting", "error"})
        assert desk.visitor_usage("v1") == (1, 2)
        assert desk.daily.spent() == pytest.approx(0.01)
        # the daily budget isn't used up yet, so another visitor can still send one
        wait_for(desk, desk.submit(ticket, visitor="v2").number, {"waiting", "error"})
        with pytest.raises(DeskError, match="today's demo budget"):
            desk.submit(ticket, visitor="v3")
    finally:
        desk.stop()
    assert DailyBudget(budget).spent() == pytest.approx(0.02)  # remembered after a restart


def test_greetings_do_not_count_toward_a_visitors_limit():
    untouched = {k: ScriptedModel() for k in ("triage", "orders", "policy", "drafter", "evidence")}
    desk = Desk({**untouched, "screen": None}, price=lambda usage: 0.0,
                limits=Limits(tickets_per_visitor=1)).start()
    try:
        hello = {"from": "someone@example.com", "subject": "hi", "body": "Hello!\n\nSam"}
        for _ in range(3):
            case = wait_for(desk, desk.submit(hello, visitor="v1").number, {"answered", "error"})
            assert case.state["quick"] == {"kind": "greeting"}, case.error
        assert desk.visitor_usage("v1") == (0, 1)
    finally:
        desk.stop()
