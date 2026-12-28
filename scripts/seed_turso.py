"""Copy the Driftmoor store into your Turso database.

    python scripts/seed_turso.py               # the full store: ~20,000 customers, ~1.27M rows
    python scripts/seed_turso.py --size core   # only the 1,500 original customers (~95k rows)
    python scripts/seed_turso.py --reset       # drop all tables first, then load
    python scripts/seed_turso.py --status      # row counts in Turso
If the upload stops (network, laptop sleep), run the same command again: finished tables are
skipped and a half-loaded table continues where it stopped.

It builds the local SQLite file first if needed (scripts/expand_store.py), then sends its rows in
large multi-row INSERTs. Every row counts as one "row written" on your Turso plan: the free plan
allows 10 million a month, and a full load uses about 1.3 million.

Needs TURSO_DATABASE_URL and TURSO_AUTH_TOKEN in .env. To create them with the Turso CLI:
    turso db create resolve-guard
    turso db show resolve-guard --url
    turso db tokens create resolve-guard
Then set STORE_BACKEND=turso in .env to make the app use it. The first app start downloads an
embedded replica (a local copy, ~140 MB for the full store); after that reads are local and fast.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from resolve_guard.mcp_servers.sleep_sql import ALL_TABLES, SCHEMA, is_connection_error, local_store_path  # noqa: E402
from scripts.expand_store import EXTRA_SCHEMA, EXTRA_TABLES  # noqa: E402

LOAD_ORDER = ["customers", "goodwill_credits", "payment_methods", "products", "variants", "variant_prices", "promo_codes",
              "orders", "order_items", "shipments", "shipment_events", "payments", "refunds", "returns", "claims",
              "exchanges", "refund_log", *EXTRA_TABLES]
MAX_STATEMENT_BYTES = 400_000


def statements(sql: str) -> tuple[list[str], list[str]]:
    parts = [s.strip() for s in sql.split(";") if s.strip()]
    return [s for s in parts if s.upper().startswith("CREATE TABLE")], [s for s in parts if s.upper().startswith("CREATE INDEX")]


def literal(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


class Remote:
    """A Turso connection that reconnects when the server drops the stream (e.g. "stream not found")."""

    def __init__(self, connect, retries: int = 8):
        self.connect, self.retries = connect, retries
        self.conn = connect()

    def reconnect(self, attempt: int, exc: Exception) -> None:
        wait = min(2 ** attempt, 30)
        print(f"\n  connection dropped ({str(exc)[:90]}); reconnecting in {wait}s...", flush=True)
        time.sleep(wait)
        try:
            self.conn.close()
        except Exception:
            pass
        self.conn = self.connect()

    def run(self, fn):
        """Run fn(conn), reconnecting and retrying on connection errors."""
        for attempt in range(self.retries + 1):
            try:
                return fn(self.conn)
            except Exception as exc:  # libsql raises ValueError for Hrana errors
                if attempt == self.retries or not _is_connection_error(exc):
                    raise
                self.reconnect(attempt, exc)

    def execute(self, sql: str):
        def go(conn):
            cur = conn.execute(sql)
            conn.commit()
            return cur
        return self.run(go)

    def fetchone(self, sql: str):
        return self.run(lambda conn: conn.execute(sql).fetchone())

    def count(self, table: str) -> int:
        return self.fetchone(f"SELECT COUNT(*) FROM {table}")[0]


def _is_connection_error(exc: Exception) -> bool:
    return is_connection_error(exc)


def upload_table(remote, local: sqlite3.Connection, table: str, done: int, total: int) -> int:
    """Send rows done..total of a table. After a dropped connection it recounts what Turso holds and
    continues from there, so a batch is never sent twice."""
    prefix = f"INSERT INTO {table} VALUES "
    start, first = time.time(), done
    failures = 0
    while done < total:
        batch, size = [], len(prefix)
        for row in local.execute(f"SELECT * FROM {table} ORDER BY rowid LIMIT 20000 OFFSET ?", (done,)):
            values = "(" + ",".join(literal(v) for v in row) + ")"
            if batch and size + len(values) > MAX_STATEMENT_BYTES:
                break
            batch.append(values)
            size += len(values) + 1
        try:
            remote.conn.execute(prefix + ",".join(batch))
            remote.conn.commit()
            done += len(batch)
            failures = 0
        except Exception as exc:
            if not _is_connection_error(exc) or failures >= remote.retries:
                raise
            remote.reconnect(failures, exc)
            failures += 1
            done = remote.count(table)  # the batch may or may not have landed: trust Turso's count
            continue
        rate = (done - first) / max(time.time() - start, 0.001)
        left = (total - done) / rate if rate else 0
        print(f"\r  {table}: {done:,}/{total:,}  ({rate:,.0f} rows/s, ~{left / 60:.0f} min left)   ", end="", flush=True)
    print(f"\r  {table}: {done:,}/{total:,} done{' ' * 30}")
    return done


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", choices=["full", "core"], default=os.getenv("STORE_SIZE", "full").lower())
    parser.add_argument("--reset", action="store_true", help="drop all tables and reload")
    parser.add_argument("--status", action="store_true", help="only show row counts")
    parser.add_argument("--yes", action="store_true", help="don't ask before uploading")
    args = parser.parse_args()

    url, token = os.getenv("TURSO_DATABASE_URL"), os.getenv("TURSO_AUTH_TOKEN")
    if not url or not token:
        raise SystemExit("Add TURSO_DATABASE_URL and TURSO_AUTH_TOKEN to .env first (see the top of this file), "
                         "and save the file.")
    import libsql

    remote = Remote(lambda: libsql.connect(database=url, auth_token=token))  # direct remote connection for bulk loading

    def existing() -> set[str]:
        return {r[0] for r in remote.run(lambda c: c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())}

    def remote_count(t: str) -> int:
        return remote.count(t) if t in existing() else 0

    if args.status:
        tables = existing()
        if not tables:
            print("No tables yet.")
            return
        counts = {t: remote_count(t) for t in LOAD_ORDER if t in tables}
        for t, n in counts.items():
            print(f"  {t:22s} {n:>10,}")
        print(f"  {'total':22s} {sum(counts.values()):>10,}")
        return

    local = sqlite3.connect(local_store_path(args.size))
    local_counts = {t: local.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in LOAD_ORDER}

    if args.reset:
        print("Dropping tables...")
        for t in [*ALL_TABLES, *EXTRA_TABLES]:
            remote.execute(f"DROP TABLE IF EXISTS {t}")

    already = {t: remote_count(t) for t in LOAD_ORDER}
    for t in LOAD_ORDER:
        if already[t] > local_counts[t]:
            raise SystemExit(f"Turso's {t} has {already[t]:,} rows but the {args.size} store has {local_counts[t]:,}. "
                             "It holds different data: rerun with --reset to start over.")
    to_send = sum(local_counts[t] - already[t] for t in LOAD_ORDER)
    if to_send == 0:
        print(f"Turso already holds the whole {args.size} store ({sum(local_counts.values()):,} rows). Nothing to do.")
        return
    print(f"Uploading the {args.size} store to {url}: {to_send:,} rows to send "
          f"(each counts as a row written; the free plan allows 10,000,000 a month).")
    if not args.yes and input("Continue? [y/N] ").strip().lower() not in ("y", "yes"):
        return

    tables_sql, index_sql = statements(SCHEMA + ";" + EXTRA_SCHEMA)
    for stmt in tables_sql:
        remote.execute(stmt)
    start = time.time()
    for t in LOAD_ORDER:
        if already[t] == local_counts[t]:
            if local_counts[t]:
                print(f"  {t}: {local_counts[t]:,} already loaded")
            continue
        upload_table(remote, local, t, already[t], local_counts[t])
    print("Creating indexes...")
    for stmt in index_sql:
        remote.execute(stmt)
    print(f"Done in {(time.time() - start) / 60:.1f} min. Set STORE_BACKEND=turso in .env to use it. "
          "Changes the agents make will persist in Turso; rerun with --reset to start fresh.")


if __name__ == "__main__":
    main()
