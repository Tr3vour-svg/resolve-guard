"""SQL storage for Driftmoor Sleep Co.: one schema, two deployments.

- local:  SQLite. A fresh in-memory copy of the store file on every server start, so tests and
          evaluation runs are repeatable. STORE_SIZE picks the file: full (default, data/sleep/store.db,
          ~20,000 customers and ~1.2M rows) or core (data/sleep/store-core.db, the 1,500 original
          customers, used by the tests). Both are built on first use by scripts/expand_store.py.
- turso:  a Turso (libSQL) database in the cloud. Changes persist across runs, like a real store.
          By default an embedded replica is used: a local file kept in sync with Turso, so reads
          are fast and writes go to Turso.

Pick one with STORE_BACKEND=local|turso. For Turso set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN, then
load the data once with:  python scripts/seed_turso.py

Both connections speak the Python DB-API (sqlite3 and libsql), so the repository below is shared.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
SEED_JSON = ROOT / "data" / "sleep" / "db.json"
LOCAL_DB = ROOT / "data" / "sleep" / "store.db"
LOCAL_CORE_DB = ROOT / "data" / "sleep" / "store-core.db"
EXPAND_SCRIPT = ROOT / "scripts" / "expand_store.py"
REPLICA_DB = ROOT / ".cache" / "turso-replica.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY, first_name TEXT NOT NULL, last_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    phone TEXT, address1 TEXT, address2 TEXT, city TEXT, state TEXT, zip TEXT, country TEXT,
    loyalty_tier TEXT NOT NULL, trial_returns_used INTEGER NOT NULL DEFAULT 0, created_at TEXT);
CREATE TABLE IF NOT EXISTS goodwill_credits (
    customer_id TEXT NOT NULL REFERENCES customers(customer_id), year INTEGER NOT NULL, PRIMARY KEY (customer_id, year));
CREATE TABLE IF NOT EXISTS payment_methods (
    id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(customer_id), type TEXT NOT NULL,
    brand TEXT, last4 TEXT, balance REAL);
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL, bulky INTEGER NOT NULL,
    warranty_years INTEGER NOT NULL, trial_eligible INTEGER NOT NULL, description TEXT);
CREATE TABLE IF NOT EXISTS variants (
    item_id TEXT PRIMARY KEY, product_id TEXT NOT NULL REFERENCES products(product_id), options_json TEXT NOT NULL,
    price REAL NOT NULL, available INTEGER NOT NULL, final_sale INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS variant_prices (
    item_id TEXT NOT NULL REFERENCES variants(item_id), effective_from TEXT NOT NULL, price REAL NOT NULL,
    PRIMARY KEY (item_id, effective_from));
CREATE TABLE IF NOT EXISTS promo_codes (
    code TEXT PRIMARY KEY, type TEXT NOT NULL, value REAL NOT NULL, min_subtotal REAL NOT NULL,
    valid_from TEXT, valid_to TEXT, first_order_only INTEGER NOT NULL, requires_mattress_over REAL);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(customer_id), placed_at TEXT NOT NULL,
    status TEXT NOT NULL, subtotal REAL NOT NULL, promo_code TEXT, discount REAL NOT NULL, shipping_fee REAL NOT NULL,
    total REAL NOT NULL, ship_address1 TEXT, ship_address2 TEXT, ship_city TEXT, ship_state TEXT, ship_zip TEXT,
    ship_country TEXT, price_adjusted INTEGER NOT NULL, shipping_refunded INTEGER NOT NULL,
    trial_exchange_used INTEGER NOT NULL, cancel_reason TEXT);
CREATE TABLE IF NOT EXISTS order_items (
    line_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders(order_id), position INTEGER NOT NULL,
    item_id TEXT NOT NULL, product_id TEXT NOT NULL, name TEXT NOT NULL, category TEXT NOT NULL,
    options_json TEXT NOT NULL, price REAL NOT NULL, final_sale INTEGER NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS shipments (
    order_id TEXT PRIMARY KEY REFERENCES orders(order_id), carrier TEXT, tracking_number TEXT, method TEXT NOT NULL,
    est_earliest TEXT, est_latest TEXT, shipped_at TEXT, delivered_at TEXT, appt_date TEXT, appt_window TEXT,
    reschedule_count INTEGER NOT NULL DEFAULT 0, trace_opened TEXT);
CREATE TABLE IF NOT EXISTS shipment_events (
    order_id TEXT NOT NULL REFERENCES orders(order_id), seq INTEGER NOT NULL, time TEXT NOT NULL,
    status TEXT NOT NULL, location TEXT, PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS payments (
    order_id TEXT NOT NULL REFERENCES orders(order_id), seq INTEGER NOT NULL, type TEXT NOT NULL,
    amount REAL NOT NULL, payment_method_id TEXT NOT NULL, date TEXT, PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS refunds (
    order_id TEXT NOT NULL REFERENCES orders(order_id), seq INTEGER NOT NULL, amount REAL NOT NULL,
    kind TEXT NOT NULL, payment_method_id TEXT, date TEXT NOT NULL, PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS returns (
    order_id TEXT NOT NULL REFERENCES orders(order_id), seq INTEGER NOT NULL, return_id TEXT NOT NULL,
    kind TEXT NOT NULL, line_ids_json TEXT NOT NULL, refund_amount REAL NOT NULL, fees REAL,
    refund_to TEXT, created TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS claims (
    order_id TEXT NOT NULL REFERENCES orders(order_id), seq INTEGER NOT NULL, type TEXT NOT NULL,
    line_id TEXT NOT NULL, issue TEXT, resolution TEXT, created TEXT NOT NULL, status TEXT,
    pickup_required INTEGER, PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS exchanges (
    order_id TEXT NOT NULL REFERENCES orders(order_id), seq INTEGER NOT NULL, line_id TEXT NOT NULL,
    new_item_id TEXT NOT NULL, price_difference REAL NOT NULL, created TEXT NOT NULL, PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS refund_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    order_id TEXT NOT NULL, amount REAL NOT NULL, kind TEXT NOT NULL, date TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_customers_email ON customers(lower(email));
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id, placed_at);
CREATE INDEX IF NOT EXISTS idx_refund_log_customer ON refund_log(customer_id, date);
CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id);
"""
ORDER_CHILD_TABLES = ["order_items", "shipment_events", "payments", "refunds", "returns", "claims", "exchanges", "shipments"]
ALL_TABLES = ["refund_log", *ORDER_CHILD_TABLES, "orders", "variant_prices", "variants", "products", "promo_codes",
              "goodwill_credits", "payment_methods", "customers"]


def _b(v: Any) -> int:
    return 1 if v else 0


# --------------------------------------------------------------------------- dict -> rows

def customer_rows(c: dict) -> dict[str, list[tuple]]:
    a = c["address"]
    return {
        "customers": [(c["customer_id"], c["name"]["first_name"], c["name"]["last_name"], c["email"], c.get("phone"),
                       a["address1"], a["address2"], a["city"], a["state"], a["zip"], a["country"], c["loyalty_tier"],
                       c["trial_returns_used"], c.get("created_at"))],
        "goodwill_credits": [(c["customer_id"], y) for y in c.get("goodwill_years", [])],
        "payment_methods": [(pm["id"], c["customer_id"], pm["type"], pm.get("brand"), pm.get("last4"), pm.get("balance"))
                            for pm in c["payment_methods"].values()],
    }


def order_rows(o: dict) -> dict[str, list[tuple]]:
    a, s = o["address"], o["shipment"]
    appt = s.get("appointment") or {}
    oid = o["order_id"]
    return {
        "orders": [(oid, o["customer_id"], o["placed_at"], o["status"], o["subtotal"], o["promo_code"], o["discount"],
                    o["shipping_fee"], o["total"], a["address1"], a["address2"], a["city"], a["state"], a["zip"],
                    a["country"], _b(o["price_adjusted"]), _b(o["shipping_refunded"]), _b(o["trial_exchange_used"]),
                    o.get("cancel_reason"))],
        "order_items": [(l["line_id"], oid, i, l["item_id"], l["product_id"], l["name"], l["category"],
                         json.dumps(l["options"]), l["price"], _b(l["final_sale"]), l["status"])
                        for i, l in enumerate(o["items"])],
        "shipments": [(oid, s["carrier"], s["tracking_number"], s["method"], s["estimated_delivery"]["earliest"],
                       s["estimated_delivery"]["latest"], s["shipped_at"], s["delivered_at"], appt.get("date"),
                       appt.get("window"), s["reschedule_count"], s["trace_opened"])],
        "shipment_events": [(oid, i, e["time"], e["status"], e.get("location")) for i, e in enumerate(s["events"])],
        "payments": [(oid, i, p["type"], p["amount"], p["payment_method_id"], p.get("date")) for i, p in enumerate(o["payments"])],
        "refunds": [(oid, i, r["amount"], r["kind"], r.get("payment_method_id"), r["date"]) for i, r in enumerate(o["refunds"])],
        "returns": [(oid, i, r["return_id"], r["kind"], json.dumps(r["line_ids"]), r["refund_amount"], r.get("fees"),
                     r.get("refund_to"), r["created"], r["status"]) for i, r in enumerate(o["returns"])],
        "claims": [(oid, i, c["type"], c["line_id"], c.get("issue"), c.get("resolution"), c["created"], c.get("status"),
                    None if c.get("pickup_required") is None else _b(c["pickup_required"])) for i, c in enumerate(o["claims"])],
        "exchanges": [(oid, i, x["line_id"], x["new_item_id"], x["price_difference"], x["created"])
                      for i, x in enumerate(o.get("exchanges", []))],
    }


def placeholders(n: int) -> str:
    return ",".join("?" * n)


# --------------------------------------------------------------------------- repository

CONNECTION_ERROR_HINTS = ("stream not found", "stream expired", "hrana", "connection", "forcibly closed", "timed out",
                          "timeout", "502", "503", "504", "reset by peer", "broken pipe", "eof", "network")


def is_connection_error(exc: Exception) -> bool:
    """True for a dropped or expired link to the database server (Turso), not for an SQL or rule error."""
    if isinstance(exc, sqlite3.Error) and not isinstance(exc, sqlite3.OperationalError):
        return False  # integrity and programming errors are never network trouble
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(h in text for h in CONNECTION_ERROR_HINTS)


class WriteOutcomeUnknown(RuntimeError):
    """The connection dropped during a write and the database doesn't show it fully saved or fully missing."""


class SqlRepo:
    """Loads and saves store records in the normalized tables, returning the same dict shapes as db.json."""

    def __init__(self, conn, after_write=None, reconnect=None, retries: int = 3, wait=time.sleep):
        self.conn = conn
        self.after_write = after_write  # e.g. sync an embedded replica after each commit
        self.reconnect_fn = reconnect  # returns (conn, after_write); None for local SQLite, which can't drop
        self.retries, self._wait = retries, wait
        self.lock = threading.RLock()  # re-entrant: a write checks its own result with the normal readers
        self._catalog: dict | None = None
        self._promos: dict | None = None

    # ------------------------------------------------------------ connection health
    def _reconnect(self, exc: Exception, attempt: int) -> None:
        if not self.reconnect_fn:
            raise exc
        delay = min(0.5 * 2 ** attempt, 8)
        print(f"[store] database connection dropped ({str(exc)[:120]}); reconnecting...", file=sys.stderr)
        self._wait(delay)
        try:
            self.conn.close()
        except Exception:
            pass
        self.conn, self.after_write = self.reconnect_fn()

    def ensure_alive(self) -> None:
        """A cheap query first, so an idle connection that the server closed is replaced before a write starts."""
        with self.lock:
            for attempt in range(self.retries + 1):
                try:
                    self.conn.execute("SELECT 1").fetchone()
                    return
                except Exception as exc:
                    if not is_connection_error(exc) or attempt == self.retries:
                        raise
                    self._reconnect(exc, attempt)

    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        """Run a read. A dropped connection is replaced and the read tried again (reads change nothing)."""
        for attempt in range(self.retries + 1):
            try:
                cur = self.conn.execute(sql, params)
                cols = [d[0] for d in cur.description]
                return [dict(zip(cols, r)) for r in cur.fetchall()]
            except Exception as exc:
                if not is_connection_error(exc) or attempt == self.retries:
                    raise
                self._reconnect(exc, attempt)
        raise AssertionError("unreachable")

    # ------------------------------------------------------------------ reads
    def load_customer(self, cid: str) -> dict | None:
        with self.lock:
            rows = self._rows("SELECT * FROM customers WHERE customer_id = ?", (cid,))
            if not rows:
                return None
            c = rows[0]
            pms = self._rows("SELECT * FROM payment_methods WHERE customer_id = ? ORDER BY rowid", (cid,))
            orders = self._rows("SELECT order_id FROM orders WHERE customer_id = ? ORDER BY placed_at", (cid,))
            years = self._rows("SELECT year FROM goodwill_credits WHERE customer_id = ? ORDER BY year", (cid,))
        methods = {}
        for pm in pms:
            m = {"id": pm["id"], "type": pm["type"]}
            if pm["brand"] is not None:
                m["brand"], m["last4"] = pm["brand"], pm["last4"]
            if pm["balance"] is not None:
                m["balance"] = pm["balance"]
            methods[pm["id"]] = m
        return {
            "customer_id": c["customer_id"], "name": {"first_name": c["first_name"], "last_name": c["last_name"]},
            "email": c["email"], "phone": c["phone"],
            "address": {k: c[k] for k in ("address1", "address2", "city", "state", "zip", "country")},
            "loyalty_tier": c["loyalty_tier"], "payment_methods": methods, "orders": [o["order_id"] for o in orders],
            "trial_returns_used": c["trial_returns_used"], "goodwill_years": [y["year"] for y in years],
            "created_at": c["created_at"],
        }

    def load_order(self, oid: str) -> dict | None:
        with self.lock:
            rows = self._rows("SELECT * FROM orders WHERE order_id = ?", (oid,))
            if not rows:
                return None
            o = rows[0]
            items = self._rows("SELECT * FROM order_items WHERE order_id = ? ORDER BY position", (oid,))
            ship = self._rows("SELECT * FROM shipments WHERE order_id = ?", (oid,))[0]
            events = self._rows("SELECT * FROM shipment_events WHERE order_id = ? ORDER BY seq", (oid,))
            pays = self._rows("SELECT * FROM payments WHERE order_id = ? ORDER BY seq", (oid,))
            refunds = self._rows("SELECT * FROM refunds WHERE order_id = ? ORDER BY seq", (oid,))
            returns = self._rows("SELECT * FROM returns WHERE order_id = ? ORDER BY seq", (oid,))
            claims = self._rows("SELECT * FROM claims WHERE order_id = ? ORDER BY seq", (oid,))
            exchanges = self._rows("SELECT * FROM exchanges WHERE order_id = ? ORDER BY seq", (oid,))
        order = {
            "order_id": o["order_id"], "customer_id": o["customer_id"], "placed_at": o["placed_at"], "status": o["status"],
            "items": [{"line_id": l["line_id"], "item_id": l["item_id"], "product_id": l["product_id"], "name": l["name"],
                       "category": l["category"], "options": json.loads(l["options_json"]), "price": l["price"],
                       "final_sale": bool(l["final_sale"]), "status": l["status"]} for l in items],
            "subtotal": o["subtotal"], "promo_code": o["promo_code"], "discount": o["discount"],
            "shipping_fee": o["shipping_fee"], "total": o["total"],
            "address": {"address1": o["ship_address1"], "address2": o["ship_address2"], "city": o["ship_city"],
                        "state": o["ship_state"], "zip": o["ship_zip"], "country": o["ship_country"]},
            "shipment": {
                "carrier": ship["carrier"], "tracking_number": ship["tracking_number"], "method": ship["method"],
                "estimated_delivery": {"earliest": ship["est_earliest"], "latest": ship["est_latest"]},
                "shipped_at": ship["shipped_at"], "delivered_at": ship["delivered_at"],
                "events": [{"time": e["time"], "status": e["status"], "location": e["location"]} for e in events],
                "appointment": {"date": ship["appt_date"], "window": ship["appt_window"]} if ship["appt_date"] else None,
                "reschedule_count": ship["reschedule_count"], "trace_opened": ship["trace_opened"],
            },
            "payments": [{"type": p["type"], "amount": p["amount"], "payment_method_id": p["payment_method_id"], "date": p["date"]}
                         for p in pays],
            "refunds": [{"amount": r["amount"], "kind": r["kind"], "payment_method_id": r["payment_method_id"], "date": r["date"]}
                        for r in refunds],
            "returns": [{"return_id": r["return_id"], "line_ids": json.loads(r["line_ids_json"]), "kind": r["kind"],
                         "refund_amount": r["refund_amount"], **({"fees": r["fees"]} if r["fees"] is not None else {}),
                         "refund_to": r["refund_to"], "created": r["created"], "status": r["status"]} for r in returns],
            "claims": [{k: v for k, v in {"type": c["type"], "line_id": c["line_id"], "issue": c["issue"],
                                          "resolution": c["resolution"], "created": c["created"], "status": c["status"],
                                          "pickup_required": None if c["pickup_required"] is None else bool(c["pickup_required"])
                                          }.items() if v is not None} for c in claims],
            "price_adjusted": bool(o["price_adjusted"]), "shipping_refunded": bool(o["shipping_refunded"]),
            "trial_exchange_used": bool(o["trial_exchange_used"]),
        }
        if o["cancel_reason"]:
            order["cancel_reason"] = o["cancel_reason"]
        if exchanges:
            order["exchanges"] = [{"line_id": x["line_id"], "new_item_id": x["new_item_id"],
                                   "price_difference": x["price_difference"], "created": x["created"]} for x in exchanges]
        return order

    def catalog(self) -> dict:
        if self._catalog is None:  # the catalog changes rarely; load it once
            with self.lock:
                products = self._rows("SELECT * FROM products ORDER BY rowid")
                variants = self._rows("SELECT * FROM variants ORDER BY rowid")
                prices = self._rows("SELECT * FROM variant_prices ORDER BY item_id, effective_from")
            history: dict[str, list] = {}
            for p in prices:
                history.setdefault(p["item_id"], []).append({"from": p["effective_from"], "price": p["price"]})
            cat = {p["product_id"]: {"product_id": p["product_id"], "name": p["name"], "category": p["category"],
                                     "bulky": bool(p["bulky"]), "warranty_years": p["warranty_years"],
                                     "trial_eligible": bool(p["trial_eligible"]), "description": p["description"],
                                     "variants": {}} for p in products}
            for v in variants:
                cat[v["product_id"]]["variants"][v["item_id"]] = {
                    "item_id": v["item_id"], "options": json.loads(v["options_json"]), "price": v["price"],
                    "available": bool(v["available"]), "final_sale": bool(v["final_sale"]),
                    "price_history": history.get(v["item_id"], [])}
            self._catalog = cat
        return self._catalog

    def promo_codes(self) -> dict:
        if self._promos is None:
            with self.lock:
                rows = self._rows("SELECT * FROM promo_codes")
            self._promos = {r["code"]: {**r, "first_order_only": bool(r["first_order_only"])} for r in rows}
        return self._promos

    def refund_log_since(self, cid: str, since: str) -> list[dict]:
        with self.lock:
            return self._rows("SELECT customer_id, order_id, amount, kind, date FROM refund_log "
                              "WHERE customer_id = ? AND date >= ?", (cid, since))

    def find_customers_by_email(self, email: str) -> list[str]:
        with self.lock:
            return [r["customer_id"] for r in self._rows("SELECT customer_id FROM customers WHERE lower(email) = lower(?)",
                                                         (email.strip(),))]

    def find_customers_by_name_zip(self, first: str, last: str, zip_: str) -> list[str]:
        with self.lock:
            return [r["customer_id"] for r in self._rows(
                "SELECT customer_id FROM customers WHERE lower(first_name) = lower(?) AND lower(last_name) = lower(?) AND zip = ?",
                (first.strip(), last.strip(), zip_.strip()))]

    # ------------------------------------------- inventory, support history, reviews, risk (expanded store)
    def has_table(self, name: str) -> bool:
        with self.lock:
            return bool(self._rows("SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (name,)))

    def stock(self, item_id: str) -> dict | None:
        with self.lock:
            v = self._rows("SELECT v.item_id, v.options_json, v.available, p.name, p.product_id FROM variants v "
                           "JOIN products p USING (product_id) WHERE v.item_id = ?", (item_id,))
            if not v:
                return None
            inv = self._rows("SELECT i.warehouse_id, w.name, i.on_hand, i.reserved FROM inventory i "
                             "JOIN warehouses w USING (warehouse_id) WHERE i.item_id = ? ORDER BY i.warehouse_id", (item_id,))
            pos = self._rows("SELECT po_id, warehouse_id, quantity, expected_at, status FROM purchase_orders "
                             "WHERE item_id = ? AND status != 'received' ORDER BY expected_at", (item_id,))
        v = v[0]
        to_sell = sum(max(0, w["on_hand"] - w["reserved"]) for w in inv)
        backordered = sum(max(0, w["reserved"] - w["on_hand"]) for w in inv)
        return {"item_id": v["item_id"], "product_id": v["product_id"], "product": v["name"],
                "options": json.loads(v["options_json"]), "available": bool(v["available"]),
                "available_to_sell": to_sell, "low_stock": 0 < to_sell <= 5, "backordered_units": backordered,
                "warehouses": [{"warehouse": w["name"], "on_hand": w["on_hand"], "reserved_for_open_orders": w["reserved"]}
                               for w in inv],
                "next_restock": [{"expected": p["expected_at"], "status": p["status"], "quantity": p["quantity"]} for p in pos]}

    def support_history(self, cid: str, limit: int = 10) -> dict:
        with self.lock:
            tickets = self._rows("SELECT ticket_id, order_id, channel, category, subject, created_at, closed_at, status, "
                                 "outcome, csat FROM support_tickets WHERE customer_id = ? ORDER BY created_at DESC", (cid,))
            shown = tickets[:limit]
            msgs = self._rows("SELECT ticket_id, time, author, body FROM support_messages WHERE ticket_id IN "
                              f"({placeholders(len(shown))}) ORDER BY ticket_id, seq", tuple(t["ticket_id"] for t in shown)) if shown else []
        by_ticket: dict[str, list] = {}
        for m in msgs:
            by_ticket.setdefault(m.pop("ticket_id"), []).append(m)
        outcomes: dict[str, int] = {}
        for t in tickets:
            outcomes[t["outcome"]] = outcomes.get(t["outcome"], 0) + 1
        return {"customer_id": cid, "total_tickets": len(tickets), "outcomes": outcomes,
                "note": "Past tickets, for context only. They don't approve anything new.",
                "recent": [{**t, "messages": by_ticket.get(t["ticket_id"], [])} for t in shown]}

    def product_reviews(self, product_id: str, limit: int = 6) -> dict | None:
        with self.lock:
            if not self._rows("SELECT 1 FROM products WHERE product_id = ?", (product_id,)):
                return None
            dist = self._rows("SELECT rating, COUNT(*) AS n FROM reviews WHERE product_id = ? AND status = 'published' "
                              "GROUP BY rating", (product_id,))
            recent = self._rows("SELECT r.rating, r.title, r.body, r.created_at, v.options_json FROM reviews r "
                                "JOIN variants v USING (item_id) WHERE r.product_id = ? AND r.status = 'published' "
                                "ORDER BY r.created_at DESC LIMIT ?", (product_id, limit))
        n = sum(d["n"] for d in dist)
        return {"product_id": product_id, "review_count": n,
                "average_rating": round(sum(d["rating"] * d["n"] for d in dist) / n, 2) if n else None,
                "ratings": {str(d["rating"]): d["n"] for d in sorted(dist, key=lambda d: -d["rating"])},
                "recent": [{"rating": r["rating"], "title": r["title"], "body": r["body"], "date": r["created_at"][:10],
                            "options": json.loads(r["options_json"])} for r in recent]}

    def product_questions(self, product_id: str, limit: int = 8) -> list[dict] | None:
        with self.lock:
            if not self._rows("SELECT 1 FROM products WHERE product_id = ?", (product_id,)):
                return None
            rows = self._rows("SELECT question, answer, MAX(answered_at) AS answered_at, COUNT(*) AS times_asked "
                              "FROM product_questions WHERE product_id = ? AND answer IS NOT NULL GROUP BY question, answer "
                              "ORDER BY times_asked DESC LIMIT ?", (product_id, limit))
        return rows

    def risk_signals(self, cid: str, order_id: str | None, today: str, days: int = 30) -> dict:
        """For the code-level risk check only (never shown to agents or customers)."""
        from datetime import date, timedelta

        since = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
        with self.lock:
            prof = self._rows("SELECT score, band, reasons_json, updated_at FROM risk_profiles WHERE customer_id = ?", (cid,))
            cbs = self._rows("SELECT chargeback_id, order_id, opened_at, reason, amount, status FROM chargebacks "
                             "WHERE customer_id = ? ORDER BY opened_at DESC", (cid,))
            changes = self._rows("SELECT time, field, channel FROM account_changes WHERE customer_id = ? AND time >= ? "
                                 "ORDER BY time DESC", (cid, since))
            failed = self._rows("SELECT COUNT(*) AS n FROM login_events WHERE customer_id = ? AND result = 'failed' AND time >= ?",
                                (cid, since))[0]["n"]
            new_devices = self._rows("SELECT COUNT(*) AS n FROM devices WHERE customer_id = ? AND trusted = 0 AND first_seen >= ?",
                                     (cid, since))[0]["n"]
        p = prof[0] if prof else {"score": 0, "band": "low", "reasons_json": "[]", "updated_at": None}
        return {"customer_id": cid, "score": p["score"], "band": p["band"], "reasons": json.loads(p["reasons_json"]),
                "open_chargebacks": [c for c in cbs if c["status"] == "open"],
                "order_has_open_chargeback": any(c["status"] == "open" and c["order_id"] == order_id for c in cbs),
                "recent_account_changes": changes, f"failed_logins_{days}d": failed, f"new_untrusted_devices_{days}d": new_devices}

    # ----------------------------------------------------------------- writes
    def save(self, orders: list[dict], customers: list[dict], new_refund_log: list[dict]) -> None:
        """Write changed records in one transaction. Child rows of a changed order are replaced.

        If the connection drops mid-write, the reply may be lost even though the write landed. So instead of
        sending it again blindly, reconnect and compare the database with what was meant to be saved: landed
        means done, missing means send once more, anything in between stops with WriteOutcomeUnknown. That
        way a refund or claim is never applied twice."""
        if not (orders or customers or new_refund_log):
            return
        with self.lock:
            self.ensure_alive()
            log_before = self._log_counts(new_refund_log)
            for attempt in range(self.retries + 1):
                try:
                    self._write_transaction(orders, customers, new_refund_log)
                    break
                except Exception as exc:
                    try:
                        self.conn.rollback()
                    except Exception:
                        pass
                    if not is_connection_error(exc) or not self.reconnect_fn or attempt == self.retries:
                        raise
                    self._reconnect(exc, attempt)
                    landed = self._write_landed(orders, customers, new_refund_log, log_before)
                    if landed is True:
                        print("[store] the write had been saved before the connection dropped; not sending it again",
                              file=sys.stderr)
                        break
                    if landed is None:
                        raise WriteOutcomeUnknown(
                            "The database connection dropped during this write and the records are only partly as "
                            "expected. Check the order before trying again.") from exc
                    # landed is False: nothing was saved, so sending it again is safe
        if self.after_write:
            try:
                self.after_write()
            except Exception as exc:  # the write is saved; a late replica sync must not report it as failed
                print(f"[store] saved, but syncing the local replica failed ({str(exc)[:120]}); "
                      "it catches up on the next sync", file=sys.stderr)

    def _write_transaction(self, orders: list[dict], customers: list[dict], new_refund_log: list[dict]) -> None:
        for c in customers:
            rows = customer_rows(c)
            self.conn.execute(
                "UPDATE customers SET first_name=?, last_name=?, email=?, phone=?, address1=?, address2=?, city=?, "
                "state=?, zip=?, country=?, loyalty_tier=?, trial_returns_used=?, created_at=? WHERE customer_id=?",
                rows["customers"][0][1:] + (c["customer_id"],))
            for table in ("goodwill_credits", "payment_methods"):
                self.conn.execute(f"DELETE FROM {table} WHERE customer_id = ?", (c["customer_id"],))
                if rows[table]:
                    self.conn.executemany(f"INSERT INTO {table} VALUES ({placeholders(len(rows[table][0]))})", rows[table])
        for o in orders:
            rows = order_rows(o)
            for table in ORDER_CHILD_TABLES:
                self.conn.execute(f"DELETE FROM {table} WHERE order_id = ?", (o["order_id"],))
            self.conn.execute("DELETE FROM orders WHERE order_id = ?", (o["order_id"],))
            for table in ["orders", *ORDER_CHILD_TABLES]:
                if rows[table]:
                    self.conn.executemany(f"INSERT INTO {table} VALUES ({placeholders(len(rows[table][0]))})", rows[table])
        if new_refund_log:
            self.conn.executemany(
                "INSERT INTO refund_log (customer_id, order_id, amount, kind, date) VALUES (?,?,?,?,?)",
                [(r["customer_id"], r["order_id"], r["amount"], r["kind"], r["date"]) for r in new_refund_log])
        self.conn.commit()

    @staticmethod
    def _log_key(r: dict) -> tuple:
        return (r["customer_id"], r["order_id"], r["amount"], r["kind"], r["date"])

    def _log_counts(self, entries: list[dict]) -> dict[tuple, int]:
        counts = {}
        for key in {self._log_key(r) for r in entries}:
            counts[key] = self._rows("SELECT COUNT(*) AS n FROM refund_log WHERE customer_id=? AND order_id=? AND amount=? "
                                     "AND kind=? AND date=?", key)[0]["n"]
        return counts

    def _write_landed(self, orders, customers, new_refund_log, log_before) -> bool | None:
        """True: everything is saved. False: nothing is. None: a mix, which needs a person to look."""
        checks = []
        for o in orders:
            saved = self.load_order(o["order_id"])
            checks.append(saved is not None and order_rows(saved) == order_rows(o))
        for c in customers:
            saved = self.load_customer(c["customer_id"])
            checks.append(saved is not None and customer_rows(saved) == customer_rows(c))
        if new_refund_log:
            expected = {}
            for r in new_refund_log:
                expected[self._log_key(r)] = expected.get(self._log_key(r), 0) + 1
            now = self._log_counts(new_refund_log)
            for key, n in expected.items():
                added = now[key] - log_before.get(key, 0)
                checks.append(True if added == n else False if added == 0 else None)
        if all(c is True for c in checks):
            return True
        if all(c is False for c in checks):
            return False
        return None


# --------------------------------------------------------------------------- building and seeding

def create_schema(conn) -> None:
    for stmt in [s.strip() for s in SCHEMA.split(";") if s.strip()]:
        conn.execute(stmt)
    conn.commit()


def seed(conn, data: dict, batch: int = 500, progress=None) -> dict[str, int]:
    """Load the whole store from db.json into an empty schema. Returns row counts per table."""
    rows: dict[str, list[tuple]] = {t: [] for t in ALL_TABLES}
    for p in data["products"].values():
        rows["products"].append((p["product_id"], p["name"], p["category"], _b(p["bulky"]), p["warranty_years"],
                                 _b(p["trial_eligible"]), p["description"]))
        for v in p["variants"].values():
            rows["variants"].append((v["item_id"], p["product_id"], json.dumps(v["options"]), v["price"],
                                     _b(v["available"]), _b(v["final_sale"])))
            rows["variant_prices"].extend((v["item_id"], h["from"], h["price"]) for h in v["price_history"])
    for pc in data["promo_codes"].values():
        rows["promo_codes"].append((pc["code"], pc["type"], pc["value"], pc["min_subtotal"], pc["valid_from"], pc["valid_to"],
                                    _b(pc["first_order_only"]), pc["requires_mattress_over"]))
    for c in data["customers"].values():
        for t, r in customer_rows(c).items():
            rows[t].extend(r)
    for o in data["orders"].values():
        for t, r in order_rows(o).items():
            rows[t].extend(r)
    order = ["customers", "goodwill_credits", "payment_methods", "products", "variants", "variant_prices", "promo_codes",
             "orders", *ORDER_CHILD_TABLES]
    for t in order:
        for i in range(0, len(rows[t]), batch):
            chunk = rows[t][i:i + batch]
            conn.executemany(f"INSERT INTO {t} VALUES ({placeholders(len(chunk[0]))})", chunk)
            if progress:
                progress(t, min(i + batch, len(rows[t])), len(rows[t]))
        conn.commit()
    log = [(r["customer_id"], r["order_id"], r["amount"], r["kind"], r["date"]) for r in data["refund_log"]]
    for i in range(0, len(log), batch):
        conn.executemany("INSERT INTO refund_log (customer_id, order_id, amount, kind, date) VALUES (?,?,?,?,?)", log[i:i + batch])
    conn.commit()
    return {t: len(rows[t]) for t in order} | {"refund_log": len(log)}


def build_local_db(path: Path = LOCAL_DB, source: Path = SEED_JSON) -> Path:
    """Build a SQLite file from db.json alone (the original tables, no expansion)."""
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    create_schema(conn)
    seed(conn, json.loads(source.read_text(encoding="utf-8")))
    conn.close()
    tmp.replace(path)
    return path


def store_size() -> str:
    size = os.getenv("STORE_SIZE", "full").lower()
    if size not in ("full", "core"):
        raise RuntimeError(f"Unknown STORE_SIZE '{size}' (use full or core)")
    return size


def local_store_path(size: str | None = None) -> Path:
    """The local store file for this size, built (or rebuilt after the generators change) when needed."""
    size = size or store_size()
    path = LOCAL_DB if size == "full" else LOCAL_CORE_DB
    sources = [SEED_JSON, EXPAND_SCRIPT, ROOT / "scripts" / "generate_sleep_world.py"]
    newest = max(p.stat().st_mtime for p in sources if p.exists())
    if not path.exists() or path.stat().st_mtime < newest:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from scripts.expand_store import build

        note = " (about a minute)" if size == "full" else ""
        print(f"[store] building {path.name} from db.json and the expansion generator{note}...", file=sys.stderr)
        build(size, path, log=lambda m: print("[store] " + m.strip(), file=sys.stderr))
    return path


def _open_turso(url: str, token: str, mode: str, announce: bool = True):
    """Returns (connection, after_write, label) for Turso: an embedded replica, or a direct connection."""
    import libsql

    if mode == "remote":
        conn = libsql.connect(database=url, auth_token=token, _check_same_thread=False)
        return conn, None, f"turso remote ({url})"
    REPLICA_DB.parent.mkdir(parents=True, exist_ok=True)
    if announce:
        first = not REPLICA_DB.exists()
        print(f"[store] syncing the local Turso replica{' (first time: downloads ~140 MB, can take a few minutes)' if first else ''}...",
              file=sys.stderr)
    try:
        conn = libsql.connect(str(REPLICA_DB), sync_url=url, auth_token=token, _check_same_thread=False)
        conn.sync()
        return conn, conn.sync, f"turso embedded replica ({url})"
    except Exception as exc:  # a replica problem shouldn't stop the store: talk to Turso directly instead
        print(f"[store] the embedded replica failed ({type(exc).__name__}: {str(exc)[:200]}). "
              "Using a direct connection to Turso instead (slower reads). Set TURSO_MODE=remote to skip the replica, "
              f"or delete {REPLICA_DB} to rebuild it.", file=sys.stderr)
        conn = libsql.connect(database=url, auth_token=token, _check_same_thread=False)
        return conn, None, f"turso remote ({url}), after the replica failed"


def connect_from_env():
    """Open the store database chosen by STORE_BACKEND.
    Returns (connection, after_write callback, label, reconnect); reconnect is None for local SQLite."""
    backend = os.getenv("STORE_BACKEND", "local").lower()
    if backend == "turso":
        url, token = os.getenv("TURSO_DATABASE_URL"), os.getenv("TURSO_AUTH_TOKEN")
        if not url or not token:
            raise RuntimeError("STORE_BACKEND=turso needs TURSO_DATABASE_URL and TURSO_AUTH_TOKEN in .env")
        mode = os.getenv("TURSO_MODE", "replica").lower()
        conn, after_write, label = _open_turso(url, token, mode)

        def reconnect():
            c, aw, _ = _open_turso(url, token, mode, announce=False)
            return c, aw

        return conn, after_write, label, reconnect
    if backend != "local":
        raise RuntimeError(f"Unknown STORE_BACKEND '{backend}' (use local or turso)")
    path = local_store_path()
    mem = sqlite3.connect(":memory:", check_same_thread=False)
    src = sqlite3.connect(path)
    src.backup(mem)  # a fresh copy for every run: changes vanish when the server stops
    src.close()
    return mem, None, f"local SQLite (fresh in-memory copy of data/sleep/{path.name}, {store_size()} size)", None


def table_counts(conn, tables: Iterable[str] = ALL_TABLES) -> dict[str, int]:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
