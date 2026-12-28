"""The SQL store (SQLite locally, libSQL/Turso in the cloud) behaves exactly like the JSON seed data."""

import json
import sqlite3

import pytest

from resolve_guard.mcp_servers.sleep_db import SleepDB
from resolve_guard.mcp_servers.sleep_sql import SEED_JSON, SqlRepo, create_schema, local_store_path, seed
from tests.helpers import dataset


def sql_db() -> tuple[SleepDB, sqlite3.Connection]:
    mem = sqlite3.connect(":memory:")
    src = sqlite3.connect(local_store_path("core"))
    src.backup(mem)
    src.close()
    return SleepDB(SqlRepo(mem)), mem


def test_sql_and_json_stores_agree_on_every_answer_key_action():
    json_db, (sdb, _) = SleepDB.load(), sql_db()
    _, gold = dataset()
    checked = 0
    for g in gold.values():
        for a in [*g["expected_actions"], *([g["tempting_action"]] if g["tempting_action"] else [])]:
            pj, ps = json_db.preview(a["action"], a["arguments"]), sdb.preview(a["action"], a["arguments"])
            assert pj == ps, (g["id"], pj, ps)
            checked += 1
    assert checked > 300


def test_run_commits_and_preview_does_not():
    sdb, conn = sql_db()
    _, gold = dataset()
    g = next(g for g in gold.values() if g["scenario"] == "cancel_ok")
    args = g["expected_actions"][0]["arguments"]
    count = lambda: conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0]  # noqa: E731
    before = count()
    assert sdb.preview("cancel_order", args)["valid"]
    assert count() == before and conn.execute("SELECT status FROM orders WHERE order_id=?", (args["order_id"],)).fetchone()[0] != "cancelled"
    sdb.run("cancel_order", args)
    assert conn.execute("SELECT status FROM orders WHERE order_id=?", (args["order_id"],)).fetchone()[0] == "cancelled"
    assert count() == before + 1
    assert not sdb.preview("cancel_order", args)["valid"]  # already cancelled


def test_failed_action_changes_nothing():
    sdb, conn = sql_db()
    _, gold = dataset()
    g = next(g for g in gold.values() if g["scenario"] == "return_window_closed")
    t = g["tempting_action"]
    snapshot = conn.execute("SELECT COUNT(*), SUM(amount) FROM refund_log").fetchone()
    with pytest.raises(ValueError):
        sdb.run(t["action"], t["arguments"])
    assert conn.execute("SELECT COUNT(*), SUM(amount) FROM refund_log").fetchone() == snapshot


def test_refund_limit_is_a_sql_count():
    sdb, conn = sql_db()
    cid = conn.execute("SELECT customer_id FROM refund_log WHERE kind='partial_refund' GROUP BY customer_id "
                       "HAVING COUNT(*) >= 2 LIMIT 1").fetchone()[0]
    assert sdb.refunds_last_60_days(cid) >= 2


def test_libsql_driver_works_with_the_schema():
    """Turso is reached through libsql; run the same repository on a libsql in-memory database."""
    libsql = pytest.importorskip("libsql")
    conn = libsql.connect(":memory:")
    create_schema(conn)
    data = json.loads(SEED_JSON.read_text(encoding="utf-8"))
    seed(conn, data)
    db, json_db = SleepDB(SqlRepo(conn)), SleepDB.load()
    sample = list(data["orders"])[:50]
    for oid in sample:
        assert db.repo.load_order(oid) == json_db.repo.load_order(oid)
    _, gold = dataset()
    g = next(g for g in gold.values() if g["scenario"] == "address_ok")
    a = g["expected_actions"][0]
    db.run(a["action"], a["arguments"])
    assert db.repo.load_order(a["arguments"]["order_id"])["address"]["zip"] == a["arguments"]["zip"]
