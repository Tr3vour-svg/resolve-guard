"""Grow the Driftmoor store database: more customers and orders, plus four new kinds of data.

    python scripts/expand_store.py              # builds data/sleep/store.db (full: ~20,000 customers, ~1.2M rows)
    python scripts/expand_store.py --size core  # builds data/sleep/store-core.db (the 1,500 original customers)

What it adds
- More customers and orders (full size only): 18,500 new customers with orders since January 2025.
- Inventory: 6 warehouses, stock per variant, purchase orders (restocks) and every stock movement.
- Support history: past tickets and messages, agents, satisfaction scores.
- Reviews and product Q&A.
- Payments and fraud signals: payment events, chargebacks, devices, logins, account changes, risk profiles.

Rules that keep the 465 labelled tickets and their answer keys valid
- The original 1,500 customers and 3,854 orders (db.json) are loaded unchanged.
- New customers never reuse an id, email, order number or zip code that appears in the original data
  or in any ticket, so a sender can't match a second account by accident.
- New records about the original customers only describe facts already in their orders (a real
  return, a real delay). They get no chargebacks, no high-risk flags and no recent account changes.
Same seed -> same database.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
import time as _time
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from resolve_guard.mcp_servers.sleep_db import TODAY  # noqa: E402
from resolve_guard.mcp_servers import sleep_sql  # noqa: E402
from scripts.generate_sleep_world import (FIRST, LAST, STREETS, STREET_TYPES, Generator, iso, money)  # noqa: E402

SEED = 20261221
FULL_NEW_CUSTOMERS = 18_500
EXP_START = date(2025, 1, 1)
HISTORY_CUTOFF = date(2026, 12, 14)  # past support tickets end before the labelled tickets begin
DATA = ROOT / "data" / "sleep"

# New customers live in these places. Zip codes used by the original customers are removed below.
NEW_CITIES = [
    ("Austin", "TX", ["78702", "78704", "78745", "78758"]), ("San Antonio", "TX", ["78205", "78209", "78249"]),
    ("El Paso", "TX", ["79901", "79912"]), ("Houston", "TX", ["77004", "77019", "77096"]), ("Plano", "TX", ["75024", "75093"]),
    ("Denver", "CO", ["80205", "80210", "80220"]), ("Boulder", "CO", ["80301", "80304"]), ("Colorado Springs", "CO", ["80903", "80920"]),
    ("Seattle", "WA", ["98103", "98115", "98122"]), ("Tacoma", "WA", ["98402", "98406"]), ("Spokane", "WA", ["99201", "99223"]),
    ("Portland", "OR", ["97202", "97211", "97232"]), ("Eugene", "OR", ["97401", "97405"]),
    ("San Francisco", "CA", ["94110", "94117", "94122"]), ("San Jose", "CA", ["95112", "95125"]), ("Sacramento", "CA", ["95814", "95819"]),
    ("Los Angeles", "CA", ["90026", "90034", "90046"]), ("Long Beach", "CA", ["90802", "90814"]), ("Irvine", "CA", ["92602", "92618"]),
    ("Fresno", "CA", ["93701", "93720"]), ("Phoenix", "AZ", ["85006", "85016", "85032"]), ("Tucson", "AZ", ["85705", "85719"]),
    ("Las Vegas", "NV", ["89101", "89123"]), ("Reno", "NV", ["89501", "89509"]), ("Chicago", "IL", ["60614", "60622", "60647"]),
    ("Evanston", "IL", ["60201"]), ("Naperville", "IL", ["60540", "60565"]), ("Cleveland", "OH", ["44102", "44113"]),
    ("Cincinnati", "OH", ["45202", "45208"]), ("Columbus", "OH", ["43201", "43206"]), ("Indianapolis", "IN", ["46202", "46220"]),
    ("Louisville", "KY", ["40202", "40205"]), ("Atlanta", "GA", ["30307", "30309", "30318"]), ("Savannah", "GA", ["31401"]),
    ("Orlando", "FL", ["32801", "32803"]), ("Jacksonville", "FL", ["32202", "32207"]), ("Miami", "FL", ["33131", "33137"]),
    ("Tampa", "FL", ["33606", "33611"]), ("Charlotte", "NC", ["28203", "28205"]), ("Durham", "NC", ["27701", "27705"]),
    ("Charleston", "SC", ["29401", "29403"]), ("Nashville", "TN", ["37206", "37212"]), ("Memphis", "TN", ["38103", "38104"]),
    ("Birmingham", "AL", ["35203", "35205"]), ("New Orleans", "LA", ["70112", "70115"]), ("Richmond", "VA", ["23219", "23220"]),
    ("Arlington", "VA", ["22201", "22204"]), ("Washington", "DC", ["20001", "20009"]), ("Boston", "MA", ["02115", "02118", "02130"]),
    ("Cambridge", "MA", ["02139", "02140"]), ("Providence", "RI", ["02903", "02906"]), ("Hartford", "CT", ["06103", "06105"]),
    ("New York", "NY", ["10003", "10011", "10025", "10128"]), ("Brooklyn", "NY", ["11215", "11222", "11238"]),
    ("Queens", "NY", ["11101", "11375"]), ("Buffalo", "NY", ["14201", "14222"]), ("Jersey City", "NJ", ["07302", "07306"]),
    ("Newark", "NJ", ["07102", "07104"]), ("Philadelphia", "PA", ["19106", "19123", "19146"]), ("Pittsburgh", "PA", ["15213", "15217"]),
    ("Baltimore", "MD", ["21201", "21218"]), ("Minneapolis", "MN", ["55405", "55408"]), ("St. Paul", "MN", ["55102", "55105"]),
    ("Milwaukee", "WI", ["53202", "53211"]), ("Madison", "WI", ["53704", "53711"]), ("Detroit", "MI", ["48201", "48207"]),
    ("Ann Arbor", "MI", ["48103", "48104"]), ("Grand Rapids", "MI", ["49503", "49506"]), ("Des Moines", "IA", ["50309", "50312"]),
    ("Omaha", "NE", ["68102", "68131"]), ("Kansas City", "MO", ["64108", "64111"]), ("St. Louis", "MO", ["63104", "63110"]),
    ("Oklahoma City", "OK", ["73102", "73118"]), ("Tulsa", "OK", ["74103", "74120"]), ("Little Rock", "AR", ["72201", "72205"]),
    ("Salt Lake City", "UT", ["84102", "84105"]), ("Provo", "UT", ["84601", "84604"]), ("Boise", "ID", ["83704", "83706"]),
    ("Albuquerque", "NM", ["87106", "87110"]), ("Santa Fe", "NM", ["87501", "87505"]), ("Billings", "MT", ["59101", "59102"]),
    ("Anchorage", "AK", ["99501", "99508"]), ("Honolulu", "HI", ["96813", "96815"]), ("Burlington", "VT", ["05401"]),
    ("Portland", "ME", ["04101", "04103"]), ("Manchester", "NH", ["03101", "03104"]),
]
NEW_DOMAINS = ["example.net", "example.org"]

WAREHOUSES = [
    ("WH-RNO", "Reno Fulfillment Center", "Reno", "NV", "fulfillment"),
    ("WH-ONT", "Ontario Fulfillment Center", "Ontario", "CA", "fulfillment"),
    ("WH-FTW", "Fort Worth Fulfillment Center", "Fort Worth", "TX", "fulfillment"),
    ("WH-MEM", "Memphis Fulfillment Center", "Memphis", "TN", "fulfillment"),
    ("WH-ABE", "Allentown Fulfillment Center", "Allentown", "PA", "fulfillment"),
    ("WH-SDF", "Louisville Returns Center", "Louisville", "KY", "returns"),
]
WEST = {"WA", "OR", "CA", "NV", "AZ", "UT", "ID", "MT", "AK", "HI", "NM", "CO", "WY"}
SOUTH = {"TX", "OK", "AR", "LA"}
SOUTHEAST = {"TN", "GA", "FL", "AL", "MS", "NC", "SC", "KY", "VA", "WV", "MO", "KS", "NE", "IA", "MN", "WI", "IL", "IN", "MI", "OH", "SD", "ND"}

AGENTS = [("AG-101", "Priya Raman", "Tier 1", "agent"), ("AG-102", "Marcus Bell", "Tier 1", "agent"),
          ("AG-103", "Sofia Alvarez", "Tier 1", "agent"), ("AG-104", "Jonah Pierce", "Tier 1", "agent"),
          ("AG-105", "Keiko Mori", "Tier 1", "agent"), ("AG-106", "Darnell Brooks", "Tier 1", "agent"),
          ("AG-107", "Ana Lucia Ferreira", "Tier 1", "agent"), ("AG-108", "Tom Okafor", "Tier 1", "agent"),
          ("AG-109", "Hannah Weiss", "Tier 1", "agent"), ("AG-110", "Ravi Menon", "Tier 1", "agent"),
          ("AG-111", "Grace Lindqvist", "Tier 1", "agent"), ("AG-112", "Omar Saleh", "Tier 1", "agent"),
          ("AG-201", "Elena Petrova", "Tier 2", "senior"), ("AG-202", "Caleb Nguyen", "Tier 2", "senior"),
          ("AG-203", "Maya Thompson", "Tier 2", "senior"), ("AG-204", "Felix Duarte", "Delivery", "senior"),
          ("AG-205", "Ines Navarro", "Trust & Safety", "senior"), ("AG-301", "Robert Hale", "Support", "manager"),
          ("AG-302", "Linh Tran", "Trust & Safety", "manager")]

EXTRA_SCHEMA = """
CREATE TABLE IF NOT EXISTS warehouses (
    warehouse_id TEXT PRIMARY KEY, name TEXT NOT NULL, city TEXT, state TEXT, kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inventory (
    item_id TEXT NOT NULL REFERENCES variants(item_id), warehouse_id TEXT NOT NULL REFERENCES warehouses(warehouse_id),
    on_hand INTEGER NOT NULL, reserved INTEGER NOT NULL, reorder_point INTEGER NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY (item_id, warehouse_id));
CREATE TABLE IF NOT EXISTS purchase_orders (
    po_id TEXT PRIMARY KEY, item_id TEXT NOT NULL, warehouse_id TEXT NOT NULL, quantity INTEGER NOT NULL,
    ordered_at TEXT NOT NULL, expected_at TEXT NOT NULL, received_at TEXT, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS inventory_movements (
    movement_id INTEGER PRIMARY KEY, item_id TEXT NOT NULL, warehouse_id TEXT NOT NULL, time TEXT NOT NULL,
    change INTEGER NOT NULL, reason TEXT NOT NULL, ref TEXT);
CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY, name TEXT NOT NULL, team TEXT NOT NULL, role TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, order_id TEXT, channel TEXT NOT NULL, category TEXT NOT NULL,
    subject TEXT NOT NULL, created_at TEXT NOT NULL, closed_at TEXT, status TEXT NOT NULL, outcome TEXT NOT NULL,
    csat INTEGER, agent_id TEXT);
CREATE TABLE IF NOT EXISTS support_messages (
    ticket_id TEXT NOT NULL REFERENCES support_tickets(ticket_id), seq INTEGER NOT NULL, time TEXT NOT NULL,
    author TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (ticket_id, seq));
CREATE TABLE IF NOT EXISTS reviews (
    review_id TEXT PRIMARY KEY, product_id TEXT NOT NULL, item_id TEXT NOT NULL, customer_id TEXT NOT NULL,
    order_id TEXT NOT NULL, rating INTEGER NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
    verified_purchase INTEGER NOT NULL, helpful_votes INTEGER NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_questions (
    question_id TEXT PRIMARY KEY, product_id TEXT NOT NULL, customer_id TEXT, asked_at TEXT NOT NULL,
    question TEXT NOT NULL, answer TEXT, answered_by TEXT, answered_at TEXT);
CREATE TABLE IF NOT EXISTS payment_events (
    order_id TEXT NOT NULL, seq INTEGER NOT NULL, time TEXT NOT NULL, type TEXT NOT NULL, amount REAL NOT NULL,
    payment_method_id TEXT NOT NULL, processor_ref TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY (order_id, seq));
CREATE TABLE IF NOT EXISTS chargebacks (
    chargeback_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, customer_id TEXT NOT NULL, opened_at TEXT NOT NULL,
    reason TEXT NOT NULL, amount REAL NOT NULL, status TEXT NOT NULL, closed_at TEXT);
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, platform TEXT NOT NULL, first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL, trusted INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_events (
    login_id INTEGER PRIMARY KEY, customer_id TEXT NOT NULL, time TEXT NOT NULL, device_id TEXT NOT NULL,
    ip_prefix TEXT NOT NULL, city TEXT, state TEXT, country TEXT NOT NULL, method TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS account_changes (
    change_id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, time TEXT NOT NULL, field TEXT NOT NULL,
    old_value TEXT, new_value TEXT, channel TEXT NOT NULL, device_id TEXT);
CREATE TABLE IF NOT EXISTS risk_profiles (
    customer_id TEXT PRIMARY KEY, score INTEGER NOT NULL, band TEXT NOT NULL, reasons_json TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_customers_name_zip ON customers(lower(first_name), lower(last_name), zip);
CREATE INDEX IF NOT EXISTS idx_refunds_order ON refunds(order_id);
CREATE INDEX IF NOT EXISTS idx_inventory_item ON inventory(item_id);
CREATE INDEX IF NOT EXISTS idx_po_item ON purchase_orders(item_id, status);
CREATE INDEX IF NOT EXISTS idx_movements_item ON inventory_movements(item_id, time);
CREATE INDEX IF NOT EXISTS idx_support_customer ON support_tickets(customer_id, created_at);
CREATE INDEX IF NOT EXISTS idx_reviews_product ON reviews(product_id, created_at);
CREATE INDEX IF NOT EXISTS idx_questions_product ON product_questions(product_id);
CREATE INDEX IF NOT EXISTS idx_chargebacks_order ON chargebacks(order_id);
CREATE INDEX IF NOT EXISTS idx_chargebacks_customer ON chargebacks(customer_id);
CREATE INDEX IF NOT EXISTS idx_devices_customer ON devices(customer_id);
CREATE INDEX IF NOT EXISTS idx_logins_customer ON login_events(customer_id, time);
CREATE INDEX IF NOT EXISTS idx_changes_customer ON account_changes(customer_id, time);
"""
EXTRA_TABLES = ["warehouses", "inventory", "purchase_orders", "inventory_movements", "agents", "support_tickets",
                "support_messages", "reviews", "product_questions", "payment_events", "chargebacks", "devices",
                "login_events", "account_changes", "risk_profiles"]


def dt(d: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(d, time(hour, minute))


# --------------------------------------------------------------------------- reserved values

def reserved_values(core: dict) -> tuple[set[str], set[str], set[str]]:
    """Ids, emails and zip codes the new data must never reuse."""
    ids: set[str] = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str) and re.fullmatch(r"[A-Za-z_]*\d{5,}|DM-\d{6}", x):
            ids.add(x)
            if x.startswith("DM-"):
                ids.add(x[3:])

    walk(core)
    for c in core["customers"].values():  # ids made with prefixes (cus_, card_, ...) keep their bare digits too
        ids.add(c["customer_id"])
    text = ""
    for name in ("tickets.jsonl", "gold.jsonl"):
        p = DATA / name
        if p.exists():
            text += p.read_text(encoding="utf-8")
    for m in re.finditer(r"\bdm-?(\d{6})\b", text, flags=re.IGNORECASE):
        ids.add(m.group(1))
        ids.add(f"DM-{m.group(1)}")
    for m in re.finditer(r"\b[A-Za-z_]*\d{5,}\b", text):
        ids.add(m.group(0))
    emails = {c["email"].lower() for c in core["customers"].values()}
    emails |= {m.group(0).lower() for m in re.finditer(r"[\w.+-]+@[\w-]+\.[\w.]+", text)}
    zips = {c["address"]["zip"] for c in core["customers"].values()}
    zips |= {o["address"]["zip"] for o in core["orders"].values()}
    return ids, emails, zips


# --------------------------------------------------------------------------- new customers and orders

class Expander(Generator):
    """Reuses the original generator's order logic for new customers, with a different seed."""

    def __init__(self, core: dict, reserved_ids: set[str], reserved_emails: set[str], reserved_zips: set[str]):
        super().__init__(SEED)
        self.used_ids = set(reserved_ids)
        self.emails = set(reserved_emails)
        self.places = [(c, s, z) for c, s, zs in NEW_CITIES for z in zs if z not in reserved_zips]
        self.db = {"products": core["products"], "promo_codes": core["promo_codes"], "customers": {}, "orders": {},
                   "refund_log": []}

    def new_customers(self, n: int):
        r = self.r
        for _ in range(n):
            first, last = r.choice(FIRST), r.choice(LAST)
            while True:
                email = f"{first.lower()}{r.choice(['.', '_', ''])}{last.lower()}{r.randrange(1, 99999)}@{r.choice(NEW_DOMAINS)}"
                if email not in self.emails:
                    self.emails.add(email)
                    break
            city, state, zip_ = r.choice(self.places)
            cid = self.uid("cus_", 6)
            pms = {}
            card = self.uid("card_", 7)
            pms[card] = {"id": card, "type": "credit_card", "brand": r.choice(["Visa", "Mastercard", "Amex", "Discover"]),
                         "last4": f"{r.randrange(0, 10000):04d}"}
            if r.random() < 0.18:
                card2 = self.uid("card_", 7)
                pms[card2] = {"id": card2, "type": "credit_card", "brand": r.choice(["Visa", "Mastercard"]),
                              "last4": f"{r.randrange(0, 10000):04d}"}
            if r.random() < 0.3:
                pp = self.uid("paypal_", 7)
                pms[pp] = {"id": pp, "type": "paypal"}
            if r.random() < 0.1:
                gc = self.uid("gift_card_", 7)
                pms[gc] = {"id": gc, "type": "gift_card", "balance": money(r.choice([50, 100, 150, 250, 500]))}
            sc = f"store_credit_{cid[4:]}"
            pms[sc] = {"id": sc, "type": "store_credit", "balance": money(r.choice([0, 0, 0, 0, 0, 10, 25, 40, 75]))}
            self.db["customers"][cid] = {
                "customer_id": cid, "name": {"first_name": first, "last_name": last}, "email": email,
                "phone": f"+1-555-{r.randrange(100, 999)}-{r.randrange(1000, 9999)}",
                "address": {"address1": f"{r.randrange(10, 9999)} {r.choice(STREETS)} {r.choice(STREET_TYPES)}",
                            "address2": r.choice(["", "", "", f"Apt {r.randrange(1, 40)}{r.choice('ABCD')}", f"Unit {r.randrange(100, 999)}"]),
                            "city": city, "state": state, "zip": zip_, "country": "USA"},
                "loyalty_tier": r.choices(["Standard", "Plus", "Elite"], [68, 23, 9])[0],
                "payment_methods": pms, "orders": [], "trial_returns_used": 0, "goodwill_years": [],
                "created_at": iso(EXP_START - timedelta(days=r.randrange(0, 900))),
            }

    def new_orders(self):
        r = self.r
        total_days = (TODAY - EXP_START).days
        custs = list(self.db["customers"].values())
        for cust in custs:
            n = r.choices([1, 2, 3, 4, 5, 6], [34, 28, 17, 10, 7, 4])[0]
            for dd in sorted(r.randrange(0, total_days + 1) for _ in range(n)):
                if r.random() < 0.2:
                    dd = total_days - r.randrange(0, 75)
                placed = dt(EXP_START + timedelta(days=dd), r.randrange(6, 23), r.randrange(0, 59))
                self.make_order(cust, placed)
            cust["orders"].sort(key=lambda o: self.db["orders"][o]["placed_at"])
        for cust in r.sample(custs, max(1, len(custs) // 80)):  # some customers near the refund limit
            for _ in range(r.choice([1, 2, 2, 3])):
                oid = r.choice(cust["orders"])
                when = TODAY - timedelta(days=r.randrange(3, 58))
                if when < date.fromisoformat(self.db["orders"][oid]["placed_at"][:10]):
                    continue
                amount = money(r.choice([19.0, 35.5, 59.0, 89.0, 120.0]))
                self.db["refund_log"].append({"customer_id": cust["customer_id"], "order_id": oid, "amount": amount,
                                              "kind": "partial_refund", "date": iso(when)})
                self.db["orders"][oid]["refunds"].append({"amount": amount, "kind": "partial_refund", "date": iso(when),
                                                         "payment_method_id": self.db["orders"][oid]["payments"][0]["payment_method_id"]})


# --------------------------------------------------------------------------- enrichment: the four new kinds of data

class Enricher:
    def __init__(self, products: dict, customers: dict, orders: dict, refund_log: list[dict], core_ids: set[str],
                 reserved_ids: set[str]):
        self.r = random.Random(SEED + 1)
        self.products, self.customers, self.orders, self.refund_log = products, customers, orders, refund_log
        self.core = core_ids  # customer ids from db.json: only factual, low-risk records for them
        self.used = set(reserved_ids)
        self.rows: dict[str, list[tuple]] = defaultdict(list)
        self.variant_product = {v: p for p in products.values() for v in p["variants"]}

    def uid(self, prefix: str, digits: int) -> str:
        while True:
            v = f"{prefix}{self.r.randrange(10 ** (digits - 1), 10 ** digits)}"
            if v not in self.used:
                self.used.add(v)
                return v

    def run(self) -> dict[str, list[tuple]]:
        self.rows["warehouses"] = [tuple(w) for w in WAREHOUSES]
        self.rows["agents"] = [tuple(a) for a in AGENTS]
        self.inventory()
        self.support_history()
        self.reviews()
        self.questions()
        self.payments_and_risk()
        return self.rows

    # ------------------------------------------------------------------ inventory
    @staticmethod
    def warehouse_for(state: str) -> str:
        if state in WEST:
            return "WH-RNO" if state in {"WA", "OR", "NV", "ID", "MT", "UT", "AK", "WY"} else "WH-ONT"
        if state in SOUTH:
            return "WH-FTW"
        if state in SOUTHEAST:
            return "WH-MEM"
        return "WH-ABE"

    def inventory(self):
        r = self.r
        sales: dict[tuple, int] = Counter()
        monthly: dict[tuple, Counter] = defaultdict(Counter)
        reserved: dict[tuple, int] = Counter()
        returned: dict[tuple, int] = Counter()
        moves = self.rows["inventory_movements"]
        for o in self.orders.values():
            wh = self.warehouse_for(o["address"]["state"])
            shipped = o["shipment"]["shipped_at"]
            for line in o["items"]:
                key = (line["item_id"], wh)
                if o["status"] in ("pending", "processing", "scheduled"):
                    reserved[key] += 1
                if shipped and o["status"] != "cancelled":
                    sales[key] += 1
                    monthly[key][shipped[:7]] += 1
                    moves.append((line["item_id"], wh, shipped, -1, "sale", o["order_id"]))
            for ret in o["returns"]:
                if ret["kind"] == "trial":
                    continue  # policy: returned trial mattresses are donated or recycled, never restocked
                for lid in ret["line_ids"]:
                    line = next(l for l in o["items"] if l["line_id"] == lid)
                    when = ret["created"] + "T15:00" if len(ret["created"]) == 10 else ret["created"]
                    returned[(line["item_id"], wh)] += 1
                    moves.append((line["item_id"], wh, when, 1, "return_restocked", ret["return_id"]))

        restocked: Counter = Counter()
        pos = self.rows["purchase_orders"]
        for key, months in monthly.items():
            item, wh = key
            for month, n in sorted(months.items()):
                qty = (n // 5) * 5  # never more than was sold, so the opening balance below stays >= 0
                if qty <= 0:
                    continue
                y, m = map(int, month.split("-"))
                ordered = date(y, m, 1) - timedelta(days=r.randrange(10, 25))
                received = date(y, m, 1) + timedelta(days=r.randrange(0, 6))
                if received > TODAY:
                    continue
                po = self.uid("PO-", 6)
                pos.append((po, item, wh, qty, iso(ordered), iso(received), iso(received), "received"))
                moves.append((item, wh, iso(dt(received, 7)), qty, "restock", po))
                restocked[key] += qty

        inv = self.rows["inventory"]
        for p in self.products.values():
            for item_id, v in p["variants"].items():
                for wh, *_ in WAREHOUSES[:5]:
                    key = (item_id, wh)
                    if v["available"]:
                        on_hand = r.choice([0, 2, 4, 6] if r.random() < 0.15 else [12, 18, 25, 40, 60, 90])
                    else:
                        on_hand = 0
                    if p["bulky"] and wh == "WH-ABE" and r.random() < 0.2 and v["available"]:
                        on_hand = max(on_hand, 8)
                    reorder = 6 if p["bulky"] else 15
                    opening = on_hand + sales[key] - restocked[key] - returned[key]
                    if opening < 0:  # more came in than went out: write off the difference as damaged stock
                        moves.append((item_id, wh, iso(dt(TODAY - timedelta(days=r.randrange(1, 20)), 16)), opening,
                                      "adjustment_damaged", None))
                        opening = 0
                    if opening:
                        moves.append((item_id, wh, "2025-01-01T00:00", opening, "opening_balance", None))
                    inv.append((item_id, wh, on_hand, reserved[key], reorder, iso(dt(TODAY, 6))))
                if not v["available"] or not any(row[2] for row in inv[-5:]):
                    if v["available"]:  # an available variant must have stock somewhere
                        item, wh, _, res, reorder, upd = inv[-1]
                        inv[-1] = (item, wh, 10, res, reorder, upd)
                        moves.append((item, wh, "2025-01-01T00:00", 10, "opening_balance", None))
                    else:  # out of stock: an open purchase order says when it comes back
                        wh = r.choice([w[0] for w in WAREHOUSES[:5]])
                        expected = TODAY + timedelta(days=r.randrange(8, 56))
                        status = "delayed" if r.random() < 0.25 else "in_transit"
                        pos.append((self.uid("PO-", 6), item_id, wh, r.choice([40, 60, 120]),
                                    iso(TODAY - timedelta(days=r.randrange(10, 40))), iso(expected), None, status))
        moves.sort(key=lambda m: m[2])
        self.rows["inventory_movements"] = [(i + 1, *m) for i, m in enumerate(moves)]

    # ------------------------------------------------------------------ support history
    def _ticket(self, cid: str, oid: str | None, created: datetime, category: str, subject: str, outcome: str,
                msgs: list[tuple[str, str]], senior: bool = False):
        r = self.r
        if created.date() > HISTORY_CUTOFF:
            return
        tid = self.uid("HT-", 7)
        agent = r.choice([a for a in AGENTS if (a[3] != "agent") == senior and a[2] != "Trust & Safety"] or AGENTS)[0]
        channel = r.choices(["email", "chat", "phone"], [55, 35, 10])[0]
        t = created
        for seq, (author, body) in enumerate(msgs):
            self.rows["support_messages"].append((tid, seq, iso(t), author, body))
            t += timedelta(minutes=r.randrange(8, 600) if channel == "email" else r.randrange(1, 12))
        csat = r.choices([None, 5, 4, 3, 2, 1], [45, 30, 12, 6, 4, 3])[0]
        self.rows["support_tickets"].append((tid, cid, oid, channel, category, subject, iso(created), iso(t), "closed",
                                             outcome, csat, agent))

    def support_history(self):
        r = self.r
        for o in self.orders.values():
            cid, oid, s = o["customer_id"], o["order_id"], o["shipment"]
            first = self.customers[cid]["name"]["first_name"]
            placed = datetime.fromisoformat(o["placed_at"])
            # a real delay: the customer asked while it was late
            if s["delivered_at"] and s["delivered_at"][:10] > s["estimated_delivery"]["latest"] and r.random() < 0.55:
                asked = dt(date.fromisoformat(s["estimated_delivery"]["latest"]) + timedelta(days=r.randrange(1, 4)), r.randrange(8, 21))
                if asked.isoformat() < s["delivered_at"]:
                    self._ticket(cid, oid, asked, "delivery", "Where is my order?", "informed_of_delay", [
                        ("customer", f"Hi, my order {oid} was supposed to arrive by {s['estimated_delivery']['latest']} and it still isn't here."),
                        ("agent", f"Hi {first}, I'm sorry for the wait. {s['carrier']} shows the package still moving; "
                                  "I'll keep an eye on it and you'll get an email when it's out for delivery."),
                    ])
            elif s["delivered_at"] and r.random() < 0.06:
                asked = placed + timedelta(days=r.randrange(2, 5), hours=r.randrange(0, 8))
                if asked.isoformat() < s["delivered_at"]:
                    self._ticket(cid, oid, asked, "delivery", "Tracking question", "answered", [
                        ("customer", f"Can you tell me when order {oid} will arrive?"),
                        ("agent", f"Hi {first}, it's expected between {s['estimated_delivery']['earliest']} and "
                                  f"{s['estimated_delivery']['latest']}. Tracking number {s['tracking_number']} ({s['carrier']})."),
                    ])
            for ret in o["returns"]:
                names = ", ".join(l["name"] for l in o["items"] if l["line_id"] in ret["line_ids"])
                when = dt(date.fromisoformat(ret["created"][:10]), r.randrange(8, 20), r.randrange(0, 59)) - timedelta(hours=r.randrange(1, 30))
                if ret["kind"] == "trial":
                    self._ticket(cid, oid, when, "sleep_trial", "Returning my mattress", "trial_return_created", [
                        ("customer", f"We've given the {names} a fair try but it isn't working for us. Can I return it?"),
                        ("agent", f"Hi {first}, you're within the 100-night trial, so I've started a trial return ({ret['return_id']}). "
                                  f"We'll arrange a free pickup and refund ${ret['refund_amount']:.2f} once it's collected."),
                        ("system", f"Return {ret['return_id']} refunded ${ret['refund_amount']:.2f}."),
                    ])
                else:
                    self._ticket(cid, oid, when, "return", f"Return for order {oid}", "return_created", [
                        ("customer", f"I'd like to return the {names} from order {oid}."),
                        ("agent", f"Hi {first}, done: return {ret['return_id']} is open and the prepaid label is in your email. "
                                  f"The refund of ${ret['refund_amount']:.2f} goes to your original payment method."),
                        ("system", f"Return {ret['return_id']} refunded ${ret['refund_amount']:.2f}."),
                    ])
            if o["status"] == "cancelled":
                self._ticket(cid, oid, placed + timedelta(hours=r.randrange(2, 20)), "order_change", "Please cancel my order",
                             "cancelled", [
                                 ("customer", f"Please cancel order {oid}, I ordered by mistake."),
                                 ("agent", f"Hi {first}, order {oid} is cancelled and ${o['total']:.2f} is on its way back to you."),
                             ])
        for entry in self.refund_log:
            if entry["kind"] != "partial_refund":
                continue
            when = dt(date.fromisoformat(entry["date"]), r.randrange(9, 18), r.randrange(0, 59))
            first = self.customers[entry["customer_id"]]["name"]["first_name"]
            self._ticket(entry["customer_id"], entry["order_id"], when, "billing", "Price question", "partial_refund_issued", [
                ("customer", f"The price on something in order {entry['order_id']} looks wrong to me."),
                ("agent", f"Hi {first}, I've issued a partial refund of ${entry['amount']:.2f} for that."),
            ], senior=entry["amount"] > 150)
        products = list(self.products.values())
        for cid, c in self.customers.items():  # general questions with no account effect
            if r.random() < 0.3:
                p = r.choice(products)
                created = dt(date.fromisoformat(c["created_at"]) + timedelta(days=r.randrange(0, 700)), r.randrange(8, 22))
                if created.date() < date(2025, 1, 1):
                    created = dt(date(2025, 1, 1) + timedelta(days=r.randrange(0, 700)), r.randrange(8, 22))
                q, a = r.choice(self._faq(p))
                self._ticket(cid, None, created, "product_question", f"Question about the {p['name']}", "answered",
                             [("customer", q), ("agent", f"Hi {c['name']['first_name']}, {a}")])
            if r.random() < 0.05:
                created = dt(date(2025, 3, 1) + timedelta(days=r.randrange(0, 600)), r.randrange(8, 22))
                self._ticket(cid, None, created, "account", "Password reset", "answered", [
                    ("customer", "I can't log in to my account."),
                    ("agent", f"Hi {c['name']['first_name']}, I've sent a password reset link to the email on your account."),
                ])

    @staticmethod
    def _faq(p: dict) -> list[tuple[str, str]]:
        sizes = sorted({v["options"].get("size") for v in p["variants"].values() if v["options"].get("size")})
        out = [(f"How long is the warranty on the {p['name']}?",
                f"the {p['name']} has a {p['warranty_years']}-year limited warranty." if p["warranty_years"]
                else f"the {p['name']} isn't covered by a warranty, but you can return it within the normal return window.")]
        if sizes:
            out.append((f"What sizes does the {p['name']} come in?", f"it comes in {', '.join(sizes)}."))
        if p["trial_eligible"]:
            out.append((f"Does the {p['name']} have a sleep trial?",
                        "yes, every mattress has a 100-night trial from delivery. Please give it at least 30 nights first."))
        else:
            out.append((f"Is the {p['name']} part of the sleep trial?",
                        "the 100-night trial is for mattresses only; this item follows the standard return policy."))
        return out

    # ------------------------------------------------------------------ reviews and questions
    REVIEW_TEXT = {
        "mattress": {5: ["Best sleep in years", "My back pain is gone and it sleeps cool."],
                     4: ["Really comfortable", "Took about three weeks to get used to, now I love it."],
                     3: ["Okay, a bit firm", "Good support but firmer than I expected."],
                     2: ["Too hot for me", "Comfortable at first but I wake up warm."],
                     1: ["Started sagging", "There's a dip on my side after a few months."]},
        "topper": {5: ["Instant upgrade", "Made an old mattress feel new."], 4: ["Nice and soft", "Softer, a little warm."],
                   3: ["Fine", "Shifts around a bit at night."], 2: ["Flattened fast", "Lost its loft quickly."],
                   1: ["Smelled for weeks", "Strong smell that took ages to go away."]},
        "pillow": {5: ["Perfect loft", "No more neck pain."], 4: ["Comfy", "Good after removing some filling."],
                   3: ["Average", "Fine, nothing special."], 2: ["Too flat", "Went flat in a month."],
                   1: ["Seam split", "The seam opened along the edge."]},
        "bedding": {5: ["So soft", "Gets softer with every wash."], 4: ["Nice sheets", "Lovely, a bit wrinkly."],
                    3: ["Okay", "Color was lighter than the photos."], 2: ["Pilling", "Pilled after a few washes."],
                    1: ["Shrank", "Shrank a full size in the first wash."]},
        "frame": {5: ["Solid and quiet", "Sturdy, no squeaks, easy assembly."], 4: ["Looks great", "Assembly took two hours."],
                  3: ["Decent", "One slat was slightly warped."], 2: ["Creaks", "Started creaking after a month."],
                  1: ["Slat broke", "A slat cracked in the first few weeks."]},
        "accessory": {5: ["Love it", "Exactly as described."], 4: ["Good", "Nice quality."], 3: ["Fine", "Does the job."],
                      2: ["Meh", "Smaller than expected."], 1: ["Poor quality", "Fell apart quickly."]},
    }

    def reviews(self):
        r = self.r
        rows = self.rows["reviews"]
        for o in self.orders.values():
            if not o["shipment"]["delivered_at"]:
                continue
            delivered = date.fromisoformat(o["shipment"]["delivered_at"][:10])
            for line in o["items"]:
                returned = line["status"] != "ordered"
                if r.random() > (0.3 if returned else 0.11):
                    continue
                when = delivered + timedelta(days=r.randrange(5, 120))
                if when > TODAY:
                    continue
                rating = r.choices([1, 2, 3], [45, 35, 20])[0] if returned else r.choices([5, 4, 3, 2, 1], [52, 26, 11, 6, 5])[0]
                title, body = self.REVIEW_TEXT[line["category"]][rating]
                c = self.customers[o["customer_id"]]
                rows.append((self.uid("RV-", 7), line["product_id"], line["item_id"], o["customer_id"], o["order_id"],
                             rating, title, f"{body} ({c['name']['first_name']} {c['name']['last_name'][0]}.)",
                             iso(dt(when, r.randrange(7, 23))), 1, int(r.expovariate(0.3)),
                             r.choices(["published", "flagged", "removed"], [96, 3, 1])[0]))

    def questions(self):
        r = self.r
        cids = list(self.customers)
        for p in self.products.values():
            faq = self._faq(p) + [(f"Is the {p['name']} final sale?",
                                   "only items marked final sale on the product page can't be returned; most variants aren't final sale.")]
            for _ in range(r.randrange(40, 140)):
                q, a = r.choice(faq)
                asked = dt(date(2025, 1, 5) + timedelta(days=r.randrange(0, 700)), r.randrange(7, 23))
                if asked.date() > TODAY:
                    continue
                answered = r.random() < 0.93
                agent = r.choice(AGENTS[:12])[0]
                self.rows["product_questions"].append((
                    self.uid("Q-", 6), p["product_id"], r.choice(cids) if r.random() < 0.7 else None, iso(asked), q,
                    a[0].upper() + a[1:] if answered else None, agent if answered else None,
                    iso(asked + timedelta(hours=r.randrange(2, 60))) if answered else None))

    # ------------------------------------------------------------------ payments and fraud signals
    def payments_and_risk(self):
        r = self.r
        ev = self.rows["payment_events"]
        for o in self.orders.values():
            seq, oid = 0, o["order_id"]
            pay = o["payments"][0]
            placed = datetime.fromisoformat(o["placed_at"])
            if r.random() < 0.03:  # a declined first attempt, then success
                ev.append((oid, seq, iso(placed - timedelta(minutes=2)), "authorization", pay["amount"], pay["payment_method_id"],
                           self.uid("ch_", 9), "declined"))
                seq += 1
            ev.append((oid, seq, iso(placed), "authorization", pay["amount"], pay["payment_method_id"], self.uid("ch_", 9), "approved"))
            seq += 1
            if o["shipment"]["shipped_at"] and o["status"] != "cancelled":
                ev.append((oid, seq, o["shipment"]["shipped_at"], "capture", pay["amount"], pay["payment_method_id"],
                           self.uid("ch_", 9), "approved"))
                seq += 1
            for ref in o["refunds"]:
                kind = "void" if ref["kind"] == "cancellation" and not o["shipment"]["shipped_at"] else "refund"
                ev.append((oid, seq, ref["date"] + "T12:00" if len(ref["date"]) == 10 else ref["date"], kind, ref["amount"],
                           ref.get("payment_method_id") or pay["payment_method_id"], self.uid("re_", 9), "approved"))
                seq += 1

        recent_refunds = Counter(e["customer_id"] for e in self.refund_log
                                 if date.fromisoformat(e["date"]) >= TODAY - timedelta(days=60))
        by_customer = defaultdict(list)
        for o in self.orders.values():
            by_customer[o["customer_id"]].append(o)

        for cid, c in self.customers.items():
            core = cid in self.core
            home = (c["address"]["city"], c["address"]["state"])
            ip_home = f"{r.randrange(24, 99)}.{r.randrange(0, 255)}.{r.randrange(0, 255)}"
            devices = []
            for _ in range(r.choices([1, 2, 3], [45, 40, 15])[0]):
                d = self.uid("dev_", 8)
                first_seen = date.fromisoformat(c["created_at"]) + timedelta(days=r.randrange(0, 200))
                devices.append(d)
                self.rows["devices"].append((d, cid, r.choice(["ios", "android", "mac", "windows"]), iso(first_seen),
                                             iso(TODAY - timedelta(days=r.randrange(0, 90))), 1))
            for _ in range(r.randrange(1, 6)):
                when = dt(TODAY - timedelta(days=r.randrange(1, 120)), r.randrange(6, 23), r.randrange(0, 59))
                self.rows["login_events"].append((None, cid, iso(when), r.choice(devices), ip_home, home[0], home[1], "US",
                                                  r.choice(["password", "password", "magic_link"]), "success"))
            reasons, score = [], r.randrange(2, 18)
            if recent_refunds[cid] >= 2:
                reasons.append(f"{recent_refunds[cid]} refunds in the last 60 days")
                score += 30
            if not core:
                for reason, weight in self._risky_patterns(cid, c, devices, by_customer[cid]):
                    reasons.append(reason)
                    score += weight
            if core:
                score = min(score, 59)  # the original customers are never high risk: their tickets' labels stay valid
            band = "high" if score >= 60 else "medium" if score >= 30 else "low"
            self.rows["risk_profiles"].append((cid, min(score, 99), band, json.dumps(reasons), iso(dt(TODAY, 5))))
        self.rows["login_events"] = [(i + 1, *row[1:]) for i, row in enumerate(sorted(self.rows["login_events"], key=lambda x: x[2]))]

    def _risky_patterns(self, cid: str, c: dict, devices: list[str], orders: list[dict]) -> list[tuple[str, int]]:
        """Only for new customers: chargebacks, takeover-like account changes, repeated failed logins.
        Returns (reason, score weight) pairs."""
        r = self.r
        reasons: list[tuple[str, int]] = []
        delivered = [o for o in orders if o["shipment"]["delivered_at"]]
        if delivered and r.random() < 0.008:
            o = r.choice(delivered)
            opened = date.fromisoformat(o["shipment"]["delivered_at"][:10]) + timedelta(days=r.randrange(10, 80))
            if opened <= TODAY:
                status = "open" if (TODAY - opened).days < 45 else r.choice(["won", "lost"])
                self.rows["chargebacks"].append((self.uid("CB-", 6), o["order_id"], cid, iso(opened),
                                                 r.choice(["item_not_received", "not_as_described", "fraudulent", "duplicate"]),
                                                 o["total"], status, None if status == "open" else iso(opened + timedelta(days=r.randrange(20, 60)))))
                reasons.append((f"chargeback {status} on {o['order_id']}", {"open": 45, "lost": 35, "won": 10}[status]))
        if r.random() < 0.012:  # takeover pattern: new device abroad, then email and payment changes
            d = self.uid("dev_", 8)
            when = dt(TODAY - timedelta(days=r.randrange(1, 12)), r.randrange(0, 6), r.randrange(0, 59))
            self.rows["devices"].append((d, cid, r.choice(["windows", "android"]), iso(when.date()), iso(when.date()), 0))
            for i in range(r.randrange(3, 8)):
                self.rows["login_events"].append((None, cid, iso(when - timedelta(minutes=20 - i)), d, f"185.{r.randrange(0, 255)}.{r.randrange(0, 255)}",
                                                  None, None, r.choice(["RO", "NG", "VN", "BR"]), "password", "failed"))
            self.rows["login_events"].append((None, cid, iso(when), d, f"185.{r.randrange(0, 255)}.{r.randrange(0, 255)}", None, None,
                                              r.choice(["RO", "NG", "VN", "BR"]), "password_reset", "success"))
            local, domain = c["email"].split("@")
            self.rows["account_changes"].append((self.uid("AC-", 7), cid, iso(when + timedelta(minutes=6)), "email",
                                                 f"{local[0]}***@{domain}", f"{r.choice('abcdefgh')}***@mailbox.example", "web", d))
            self.rows["account_changes"].append((self.uid("AC-", 7), cid, iso(when + timedelta(minutes=11)), "payment_method",
                                                 None, f"card ending {r.randrange(1000, 9999)}", "web", d))
            reasons.append(("new device abroad, then email and payment changes", 60))
        elif r.random() < 0.08:  # ordinary account changes
            when = dt(TODAY - timedelta(days=r.randrange(15, 500)), r.randrange(8, 22))
            field = r.choice(["address", "phone", "payment_method"])
            self.rows["account_changes"].append((self.uid("AC-", 7), cid, iso(when), field, "(previous)", "(updated)", "web",
                                                 r.choice(devices)))
        if r.random() < 0.01:
            when = dt(TODAY - timedelta(days=r.randrange(1, 20)), r.randrange(0, 23))
            for i in range(r.randrange(6, 15)):
                self.rows["login_events"].append((None, cid, iso(when + timedelta(seconds=i * 30)), r.choice(devices),
                                                  f"103.{r.randrange(0, 255)}.{r.randrange(0, 255)}", None, None, "US", "password", "failed"))
            reasons.append(("many failed logins", 20))
        return reasons


# --------------------------------------------------------------------------- build

def create_extra_schema(conn) -> None:
    for stmt in [s.strip() for s in EXTRA_SCHEMA.split(";") if s.strip()]:
        conn.execute(stmt)
    conn.commit()


def generate(size: str = "full", n_new: int | None = None, log=print) -> tuple[dict, dict[str, list[tuple]]]:
    """Returns (expansion world with new customers/orders, rows for the new tables covering everyone)."""
    core = json.loads(sleep_sql.SEED_JSON.read_text(encoding="utf-8"))
    ids, emails, zips = reserved_values(core)
    n_new = (FULL_NEW_CUSTOMERS if size == "full" else 0) if n_new is None else n_new
    exp = Expander(core, ids, emails, zips)
    if n_new:
        start = _time.time()
        exp.new_customers(n_new)
        exp.new_orders()
        log(f"  {len(exp.db['customers']):,} new customers, {len(exp.db['orders']):,} new orders ({_time.time() - start:.0f}s)")
    customers = {**core["customers"], **exp.db["customers"]}
    orders = {**core["orders"], **exp.db["orders"]}
    enricher = Enricher(core["products"], customers, orders, core["refund_log"] + exp.db["refund_log"],
                        set(core["customers"]), exp.used_ids)
    start = _time.time()
    rows = enricher.run()
    log(f"  inventory, support history, reviews, payments and risk: {sum(len(v) for v in rows.values()):,} rows "
        f"({_time.time() - start:.0f}s)")
    return exp.db, rows


def insert_rows(conn, table: str, rows: list[tuple], batch: int = 500, progress=None) -> None:
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        conn.executemany(f"INSERT INTO {table} VALUES ({sleep_sql.placeholders(len(chunk[0]))})", chunk)
        if progress:
            progress(table, min(i + batch, len(rows)), len(rows))
    conn.commit()


def expansion_rows(world: dict, extra: dict[str, list[tuple]]) -> dict[str, list[tuple]]:
    """All rows to add on top of the core seed, by table, in insert order."""
    out: dict[str, list[tuple]] = defaultdict(list)
    for c in world["customers"].values():
        for t, r in sleep_sql.customer_rows(c).items():
            out[t].extend(r)
    for o in world["orders"].values():
        for t, r in sleep_sql.order_rows(o).items():
            out[t].extend(r)
    order = ["customers", "goodwill_credits", "payment_methods", "orders", *sleep_sql.ORDER_CHILD_TABLES]
    result = {t: out[t] for t in order if out[t]}
    if world["refund_log"]:
        result["refund_log"] = [(None, e["customer_id"], e["order_id"], e["amount"], e["kind"], e["date"]) for e in world["refund_log"]]
    for t in EXTRA_TABLES:
        result[t] = extra.get(t, [])
    return result


def build(size: str = "full", path: Path | None = None, n_new: int | None = None, log=print) -> Path:
    """Build the local SQLite store: the core seed from db.json plus the expansion."""
    path = path or (sleep_sql.LOCAL_DB if size == "full" else sleep_sql.LOCAL_CORE_DB)
    log(f"Building {path.name} ({size})...")
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    sleep_sql.create_schema(conn)
    create_extra_schema(conn)
    sleep_sql.seed(conn, json.loads(sleep_sql.SEED_JSON.read_text(encoding="utf-8")))
    world, extra = generate(size, n_new, log)
    for table, rows in expansion_rows(world, extra).items():
        if rows:
            insert_rows(conn, table, rows, batch=5000)
    conn.execute("ANALYZE")
    conn.commit()
    conn.execute("VACUUM")
    conn.close()
    tmp.replace(path)
    log(f"  wrote {path} ({path.stat().st_size / 1e6:.0f} MB)")
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", choices=["full", "core"], default="full")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    path = build(args.size, args.out)
    conn = sqlite3.connect(path)
    counts = sleep_sql.table_counts(conn, sleep_sql.ALL_TABLES + EXTRA_TABLES)
    conn.close()
    for t, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {t:22s} {n:>9,}")
    print(f"  {'total':22s} {sum(counts.values()):>9,}")


if __name__ == "__main__":
    main()
