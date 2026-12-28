"""A dropped database connection never loses a write and never applies one twice."""

import json
import shutil
import sqlite3

import pytest

from resolve_guard.mcp_servers.sleep_db import SleepDB
from resolve_guard.mcp_servers.sleep_sql import SEED_JSON, SqlRepo, WriteOutcomeUnknown, is_connection_error, local_store_path

DROPPED = 'Hrana: `http error: `connection error: An existing connection was forcibly closed by the remote host`'


class FlakyConnection:
    """SQLite standing in for Turso. `plan` says what goes wrong, once each:
    idle (the first query finds the connection dead), read (a read fails), lost_reply (the commit lands but
    the reply never arrives), never_arrived (the commit never reaches the server)."""

    def __init__(self, path, plan: set, log: list):
        self.conn, self.plan, self.log = sqlite3.connect(path, check_same_thread=False), plan, log

    def _fail(self, what):
        if what in self.plan:
            self.plan.discard(what)
            self.log.append(what)
            raise ValueError(DROPPED)

    def execute(self, sql, params=()):
        if sql == "SELECT 1":
            self._fail("idle")
        elif sql.startswith("SELECT"):
            self._fail("read")
        return self.conn.execute(sql, params)

    def executemany(self, sql, rows):
        return self.conn.executemany(sql, rows)

    def commit(self):
        self._fail("never_arrived")
        self.conn.commit()
        self._fail("lost_reply")

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "store.db"
    shutil.copy(local_store_path("core"), path)

    def make(plan: set):
        log, opened = [], []

        def reconnect():
            opened.append(1)
            return FlakyConnection(path, plan, log), None

        repo = SqlRepo(FlakyConnection(path, plan, log), reconnect=reconnect, wait=lambda s: None)
        return SleepDB(repo), log, opened, path

    return make


def a_refund_action():
    """A real answer-key action that refunds money (so it writes a refund-log entry)."""
    for line in open(SEED_JSON.parent / "gold.jsonl", encoding="utf-8"):
        g = json.loads(line)
        for a in g["expected_actions"]:
            if a["action"] == "report_damaged_item" and a["arguments"].get("resolution") == "refund":
                return a
    raise AssertionError("no refund action in the answer key")


def refund_entries(path, order_id):
    """(refund-log entries, refunds on the order) for this order."""
    c = sqlite3.connect(path)
    return (c.execute("SELECT COUNT(*) FROM refund_log WHERE order_id = ?", (order_id,)).fetchone()[0],
            c.execute("SELECT COUNT(*) FROM refunds WHERE order_id = ?", (order_id,)).fetchone()[0])


@pytest.mark.parametrize("plan", [set(), {"idle"}, {"lost_reply"}, {"never_arrived"}, {"idle", "lost_reply"}])
def test_every_drop_ends_with_the_write_saved_exactly_once(store, plan):
    action = a_refund_action()
    db, log, opened, path = store(set(plan))
    before = refund_entries(path, action["arguments"]["order_id"])
    db.run(action["action"], action["arguments"])
    assert log == sorted(plan, key=["idle", "never_arrived", "lost_reply"].index)  # every planned drop happened
    after = refund_entries(path, action["arguments"]["order_id"])
    assert after == (before[0] + 1, before[1] + 1)  # saved, and only once
    assert len(opened) == len(plan)  # one reconnect per drop


def test_a_read_that_drops_is_retried(store):
    db, log, opened, _ = store({"read"})
    cid = json.loads(open(SEED_JSON, encoding="utf-8").read())["customers"].popitem()[0]
    assert db.customer_view(cid)["customer_id"] == cid
    assert log == ["read"] and len(opened) == 1


def test_a_half_saved_write_stops_instead_of_guessing(store, monkeypatch):
    action = a_refund_action()
    db, _, _, path = store({"never_arrived"})
    monkeypatch.setattr(SqlRepo, "_write_landed", lambda *a: None)  # the database shows a mix
    with pytest.raises(WriteOutcomeUnknown):
        db.run(action["action"], action["arguments"])


def test_rule_errors_are_not_mistaken_for_dropped_connections(store):
    db, log, opened, _ = store(set())
    with pytest.raises(ValueError):
        db.run("report_damaged_item", {"order_id": "DM-000000", "line_id": "L0", "resolution": "refund"})
    assert not opened
    assert is_connection_error(ValueError(DROPPED)) and is_connection_error(ValueError("Hrana: stream not found"))
    assert not is_connection_error(ValueError("Order not found")) and not is_connection_error(sqlite3.IntegrityError("x"))


def test_a_failed_replica_sync_after_a_saved_write_is_only_a_warning(store, capsys):
    action = a_refund_action()
    db, _, _, path = store(set())

    def sync_fails():
        raise ValueError(DROPPED)

    db.repo.after_write = sync_fails
    db.run(action["action"], action["arguments"])  # no exception: the write itself is saved
    assert "syncing the local replica failed" in capsys.readouterr().err
