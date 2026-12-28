"""Unit tests for the store logic and policy search (no models, no MCP)."""

import pytest

from resolve_guard.mcp_servers.policy_store import PolicyStore
from resolve_guard.mcp_servers.retail_db import RetailDB


@pytest.fixture
def db():
    return RetailDB.load()


def test_find_user(db):
    assert db.find_user_id_by_email("AVA.MOORE6020@example.com") == "ava_moore_2033"
    assert db.find_user_id_by_name_zip("Ava", "Moore", "78234") == "ava_moore_2033"
    with pytest.raises(ValueError):
        db.find_user_id_by_email("nobody@example.com")


def test_return_requires_delivered_and_valid_payment(db):
    with pytest.raises(ValueError, match="Non-delivered"):
        db.return_delivered_order_items("#W5918442", ["1725100896"], "credit_card_5051208")
    order = db.return_delivered_order_items("#W4817420", ["9624127908"], "gift_card_8168843")
    assert order["status"] == "return requested"


def test_cancel_refunds_gift_card_immediately(db):
    # find a pending order paid by gift card
    oid, order = next((k, o) for k, o in db.orders.items()
                      if o["status"] == "pending" and o["payment_history"][0]["payment_method_id"].startswith("gift_card"))
    pm_id = order["payment_history"][0]["payment_method_id"]
    before = db.users[order["user_id"]]["payment_methods"][pm_id]["balance"]
    db.cancel_pending_order(oid, "no longer needed")
    after = db.users[order["user_id"]]["payment_methods"][pm_id]["balance"]
    assert after == round(before + order["payment_history"][0]["amount"], 2)
    with pytest.raises(ValueError, match="Invalid reason"):
        db.cancel_pending_order(next(k for k, o in db.orders.items() if o["status"] == "pending"), "changed my mind")


def test_policy_search_finds_the_right_section():
    store = PolicyStore()
    assert store.search("return a delivered item for a refund")[0]["id"] == "return-delivered-order"
    assert store.search("cancel my pending order")[0]["id"] == "cancel-pending-order"
    assert "general-rules" in {s["id"] for s in store.list()}
