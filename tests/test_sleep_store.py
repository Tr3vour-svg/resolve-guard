"""The Driftmoor store enforces its policy in code (no models involved)."""

from datetime import timedelta

import pytest

from resolve_guard.mcp_servers.sleep_db import TODAY, SleepDB


@pytest.fixture(scope="module")
def db():
    return SleepDB.load()


def find(db, pred):
    return next(o for o in db.orders.values() if pred(o))


def test_return_deadline_rules(db):
    for o in db.orders.values():
        dd = db.delivered_on(o)
        if not dd:
            continue
        deadline = db.return_deadline(o)
        window = 45 if o["placed_at"][:10] >= "2026-10-01" else 30
        assert deadline >= dd + timedelta(days=window)
        if "2026-11-15" <= dd.isoformat() <= "2026-12-31":
            assert deadline.isoformat() >= "2027-01-31"


def test_preview_changes_nothing(db):
    o = find(db, lambda o: o["status"] in ("pending", "processing"))
    before = db.snapshot() if hasattr(db, "snapshot") else None
    p = db.preview("cancel_order", {"order_id": o["order_id"], "reason": "other"})
    assert p["valid"] and p["money"]["refund_to_payment"] + p["money"]["store_credit"] == pytest.approx(o["total"])
    assert db.orders[o["order_id"]]["status"] in ("pending", "processing")


def test_mattress_needs_trial_not_standard_return(db):
    o = find(db, lambda o: db.delivered_on(o) and any(l["category"] == "mattress" and l["status"] == "ordered" for l in o["items"]))
    line = next(l for l in o["items"] if l["category"] == "mattress")
    p = db.preview("return_items", {"order_id": o["order_id"], "line_ids": [line["line_id"]], "refund_to": "original_payment"})
    assert not p["valid"]


def test_trial_break_in_and_end(db):
    early = find(db, lambda o: db.delivered_on(o) and (TODAY - db.delivered_on(o)).days < 30
                 and any(l["category"] == "mattress" and l["status"] == "ordered" for l in o["items"]))
    line = next(l for l in early["items"] if l["category"] == "mattress")
    p = db.preview("start_trial_return", {"order_id": early["order_id"], "line_id": line["line_id"]})
    assert not p["valid"] and "night 30" in p["error"]


def test_store_credit_bonus_and_fees(db):
    o = find(db, lambda o: db.delivered_on(o) and TODAY <= db.return_deadline(o)
             and db.customers[o["customer_id"]]["loyalty_tier"] == "Standard"
             and any(l["status"] == "ordered" and l["category"] == "bedding" and not l["final_sale"] for l in o["items"])
             and not db._gift_card_paid(o))
    line = next(l for l in o["items"] if l["status"] == "ordered" and l["category"] == "bedding" and not l["final_sale"])
    orig = db.preview("return_items", {"order_id": o["order_id"], "line_ids": [line["line_id"]], "refund_to": "original_payment"})
    credit = db.preview("return_items", {"order_id": o["order_id"], "line_ids": [line["line_id"]], "refund_to": "store_credit"})
    net = db.line_net(o, line)
    assert orig["money"]["refund_to_payment"] == pytest.approx(round(net - 9.95, 2))
    assert credit["money"]["store_credit"] == pytest.approx(round((net - 9.95) * 1.1, 2), abs=0.01)


def test_refund_limit_flag(db):
    limited = [c for c in db.customers if db.refunds_last_60_days(c) >= 2]
    o = next((db.orders[x] for cid in limited for x in db.customers[cid]["orders"]
              if db.delivered_on(db.orders[x]) and TODAY <= db.return_deadline(db.orders[x])
              and any(l["status"] == "ordered" and l["category"] not in ("mattress",) and not l["final_sale"] for l in db.orders[x]["items"])), None)
    if o is None:
        pytest.skip("no returnable order for a limited customer")
    line = next(l for l in o["items"] if l["status"] == "ordered" and l["category"] != "mattress" and not l["final_sale"])
    p = db.preview("return_items", {"order_id": o["order_id"], "line_ids": [line["line_id"]], "refund_to": "store_credit"})
    assert p["valid"] and p["exceeds_refund_limit"]


def test_reschedule_rules(db):
    o = find(db, lambda o: o["status"] == "scheduled")
    saturday = TODAY + timedelta(days=(5 - TODAY.weekday()) % 7 + 7)
    assert not db.preview("reschedule_delivery", {"order_id": o["order_id"], "new_date": saturday.isoformat(), "window": "8am-12pm"})["valid"]
    monday = saturday + timedelta(days=2)
    assert db.preview("reschedule_delivery", {"order_id": o["order_id"], "new_date": monday.isoformat(), "window": "8am-12pm"})["valid"]
