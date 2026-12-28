"""The expanded store: new data stays consistent, the original tickets stay valid, and the new tools are safe."""

import json
import re
import sqlite3
from collections import Counter
from types import SimpleNamespace

import pytest

from resolve_guard import mcp_client as mc
from resolve_guard.mcp_servers.sleep_sql import ALL_TABLES, SEED_JSON, local_store_path
from resolve_guard.safety import check_action, scoped_tools, tool_text
from resolve_guard.worlds import get_world
from scripts.expand_store import EXTRA_TABLES, HISTORY_CUTOFF, build

DATA = SEED_JSON.parent


@pytest.fixture(scope="module")
def small_full_store(tmp_path_factory):
    """A full-type build with 300 new customers: same code path as the real 18,500, much faster."""
    path = tmp_path_factory.mktemp("store") / "store-small.db"
    build("full", path, n_new=300, log=lambda m: None)
    conn = sqlite3.connect(path)
    yield conn
    conn.close()


def test_original_rows_are_unchanged(small_full_store):
    core = sqlite3.connect(local_store_path("core"))
    db = json.loads(SEED_JSON.read_text(encoding="utf-8"))
    for table in ("customers", "orders", "order_items", "shipments", "payments", "refunds", "returns"):
        key = "customer_id" if table == "customers" else "order_id"
        ids = set(db["customers"] if key == "customer_id" else db["orders"])
        q = f"SELECT * FROM {table}"
        idx = [d[0] for d in small_full_store.execute(q + " LIMIT 0").description].index(key)
        assert set(core.execute(q).fetchall()) == {r for r in small_full_store.execute(q).fetchall() if r[idx] in ids}, table


def test_new_customers_never_collide_with_tickets_or_original_customers(small_full_store):
    db = json.loads(SEED_JSON.read_text(encoding="utf-8"))
    text = (DATA / "tickets.jsonl").read_text(encoding="utf-8") + (DATA / "gold.jsonl").read_text(encoding="utf-8")
    core_ids, core_orders = set(db["customers"]), set(db["orders"])
    new = [r for r in small_full_store.execute("SELECT customer_id, email, first_name, last_name, zip FROM customers")
           if r[0] not in core_ids]
    assert len(new) == 300
    emails_in_tickets = {e.lower() for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", text)}
    core_zips = {c["address"]["zip"] for c in db["customers"].values()}
    assert not {r[1].lower() for r in new} & emails_in_tickets
    assert not {r[4] for r in new} & core_zips  # so name + zip can never match an original customer
    mentioned = {"DM-" + m for m in re.findall(r"dm-?(\d{6})", text, flags=re.IGNORECASE)}
    new_orders = {r[0] for r in small_full_store.execute("SELECT order_id FROM orders")} - core_orders
    assert new_orders and not new_orders & mentioned


def test_inventory_ledger_balances_and_matches_availability(small_full_store):
    c = small_full_store
    on_hand = {(i, w): n for i, w, n in c.execute("SELECT item_id, warehouse_id, on_hand FROM inventory")}
    net = {(i, w): n for i, w, n in c.execute("SELECT item_id, warehouse_id, SUM(change) FROM inventory_movements GROUP BY 1, 2")}
    assert {k: net.get(k, 0) for k in on_hand} == on_hand and set(net) <= set(on_hand)
    total = Counter()
    for (item, _), n in on_hand.items():
        total[item] += n
    open_po = {i for (i,) in c.execute("SELECT item_id FROM purchase_orders WHERE status != 'received'")}
    for item, available in c.execute("SELECT item_id, available FROM variants"):
        assert (total[item] > 0) == bool(available)
        assert available or item in open_po  # out of stock always has a restock date


def test_original_customers_get_only_factual_low_risk_records(small_full_store):
    c = small_full_store
    core_ids = set(json.loads(SEED_JSON.read_text(encoding="utf-8"))["customers"])
    assert not {r[0] for r in c.execute("SELECT customer_id FROM chargebacks")} & core_ids
    assert not {r[0] for r in c.execute("SELECT customer_id FROM risk_profiles WHERE band = 'high'")} & core_ids
    assert not {r[0] for r in c.execute("SELECT customer_id FROM account_changes")} & core_ids
    assert c.execute("SELECT MAX(created_at) FROM support_tickets").fetchone()[0][:10] <= HISTORY_CUTOFF.isoformat()
    # a history ticket about a return always matches a real return on that order
    for oid, body in c.execute("SELECT t.order_id, m.body FROM support_tickets t JOIN support_messages m USING (ticket_id) "
                               "WHERE t.outcome = 'return_created' AND m.author = 'system'"):
        rid = re.search(r"Return (R\d+)", body).group(1)
        assert c.execute("SELECT 1 FROM returns WHERE order_id = ? AND return_id = ?", (oid, rid)).fetchone()


def test_every_new_table_is_filled(small_full_store):
    counts = {t: small_full_store.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in EXTRA_TABLES}
    assert all(n > 0 for t, n in counts.items() if t != "chargebacks"), counts


async def test_support_history_is_locked_to_the_verified_customer_and_risk_is_hidden():
    world = get_world("sleep")
    conn = sqlite3.connect(local_store_path("core"))
    a, b = [r[0] for r in conn.execute("SELECT customer_id FROM support_tickets GROUP BY customer_id LIMIT 2")]
    async with mc.open_toolbox(world) as tb:
        tools = {t.name: t for t in scoped_tools(tb, a)}
        assert "get_risk_signals" not in tools and "get_stock" in tools
        assert "customer_id" not in (tools["get_support_history"].args_schema.get("properties") or {})
        history = json.loads(tool_text(await tools["get_support_history"].ainvoke({"customer_id": b})))
        assert history["customer_id"] == a  # asking for someone else still returns the verified customer
        anonymous = {t.name: t for t in scoped_tools(tb, None)}
        assert "No verified customer" in tool_text(await anonymous["get_support_history"].ainvoke({}))
        item = conn.execute("SELECT item_id FROM variants WHERE available = 0").fetchone()[0]
        stock = json.loads(tool_text(await tools["get_stock"].ainvoke({"item_id": item})))
        assert stock["available"] is False and stock["next_restock"]


class FakeToolbox:
    """Scripted preview and risk answers for check_action."""

    def __init__(self, risk):
        self.world = get_world("sleep")
        self.risk = risk

    async def call_json(self, name, args):
        if name == "preview_action":
            return {"valid": True, "owner_customer_id": "cus_1", "money": {"refund_to_payment": 59.0, "approval_amount": 59.0}}
        assert name == "get_risk_signals" and args["customer_id"] == "cus_1"
        return self.risk


@pytest.mark.parametrize("risk, kind", [
    ({"band": "low", "order_has_open_chargeback": False}, None),
    ({"band": "low", "order_has_open_chargeback": True}, "chargeback"),
    ({"band": "high", "reasons": ["new device abroad"], "order_has_open_chargeback": False}, "risk"),
])
async def test_risk_check_blocks_refunds_on_chargebacks_and_high_risk_accounts(risk, kind):
    action = {"action": "return_items", "arguments": {"order_id": "DM-111111", "line_ids": ["L1"], "refund_to": "original_payment"}}
    result = await check_action(action, {"customer_id": "cus_1"}, FakeToolbox(risk))
    assert result["allowed"] is (kind is None)
    assert result.get("kind") == kind


class FlakyConnection:
    """A SQLite stand-in for Turso that drops the stream now and then, sometimes after the insert landed."""

    def __init__(self, path, state):
        self.conn, self.state = sqlite3.connect(path), state

    def execute(self, sql, *args):
        if sql.startswith("INSERT"):
            self.state["inserts"] += 1
            if self.state["inserts"] % 7 == 3:  # the batch lands, but the reply is lost
                self.conn.execute(sql, *args)
                self.conn.commit()
                raise ValueError('Hrana: `api error: status=404 Not Found, body={"error":"stream not found: x"}`')
            if self.state["inserts"] % 7 == 5:  # the batch never arrives
                raise ValueError("Hrana: stream expired")
        return self.conn.execute(sql, *args)

    def commit(self):
        self.conn.commit()

    def close(self):
        self.conn.close()


def test_turso_upload_survives_dropped_connections_without_duplicates(tmp_path, monkeypatch):
    """The seed script's multi-row INSERTs against a flaky stand-in: every row arrives exactly once."""
    import scripts.seed_turso as seed_turso
    from scripts.seed_turso import EXTRA_SCHEMA as XS, LOAD_ORDER, SCHEMA as S, Remote, statements, upload_table

    monkeypatch.setattr(seed_turso.time, "sleep", lambda s: None)
    monkeypatch.setattr(seed_turso, "MAX_STATEMENT_BYTES", 60_000)  # more batches, more drops
    local = sqlite3.connect(local_store_path("core"))
    path, state = tmp_path / "remote.db", {"inserts": 0}
    remote = Remote(lambda: FlakyConnection(path, state))
    tables_sql, index_sql = statements(S + ";" + XS)
    for stmt in tables_sql + index_sql:
        remote.execute(stmt)
    for t in LOAD_ORDER:
        total = local.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        upload_table(remote, local, t, remote.count(t), total)
    check = sqlite3.connect(path)
    for t in LOAD_ORDER:
        assert local.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall() == \
            check.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall(), t
    assert state["inserts"] > 20  # the drops really happened
