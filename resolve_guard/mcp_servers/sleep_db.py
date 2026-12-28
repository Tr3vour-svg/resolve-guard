"""Driftmoor Sleep Co. (fictional): store data and the actions support can take.

Every rule in data/sleep/policies is enforced here in code, so an action that breaks policy fails
even if a model proposes it and a person approves it.

Storage is pluggable (a "repository"): the same rules run on the JSON seed file (used by the data
generators), on SQLite (tests, offline) or on Turso (see sleep_sql.py). SleepDB works as a unit of
work: records are loaded into a cache, an action changes the cached copies, and then either
commit() writes them back (a real action) or discard() throws them away (a dry-run preview).
"""

from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

TODAY = date(2026, 12, 20)  # the store's fixed "today", so data, tickets and policy always agree
DB_PATH = Path(__file__).resolve().parents[2] / "data" / "sleep" / "db.json"

NEW_WINDOW_FROM = date(2026, 10, 1)
HOLIDAY_FROM, HOLIDAY_TO, HOLIDAY_UNTIL = date(2026, 11, 15), date(2026, 12, 31), date(2027, 1, 31)
LABEL_FEE, BULKY_PICKUP_FEE = 9.95, 79.0
STORE_CREDIT_BONUS = 0.10
TRIAL_MIN, TRIAL_MAX = 30, 100
DAMAGE_DAYS = 7
REFUND_LIMIT, REFUND_LIMIT_DAYS = 2, 60
GOODWILL_MAX = 25.0
WINDOWS = ["8am-12pm", "12pm-4pm", "4pm-8pm"]
CANCEL_REASONS = {"no_longer_needed", "ordered_by_mistake", "found_better_price", "delivery_too_slow", "other"}
WARRANTY_ISSUES = {
    "mattress": {"sagging", "seam_failure"},
    "topper": {"sagging", "seam_failure"},
    "frame": {"broken_slat", "broken_weld", "motor_failure"},
    "pillow": {"seam_failure", "filling_loss"},
    "bedding": {"seam_failure", "filling_loss"},
}
# Refund kinds that count towards the 2-refunds-in-60-days limit (cancellations don't).
LIMITED_KINDS = {"return", "trial_return", "damage_refund", "partial_refund", "trial_exchange_refund", "lost_refund"}

WRITE_ACTIONS = {
    "return_items", "start_trial_return", "start_trial_exchange", "report_damaged_item", "open_warranty_claim",
    "cancel_order", "update_order_address", "reschedule_delivery", "issue_partial_refund",
    "open_carrier_trace", "resolve_lost_package",
}
# Actions whose evidence must be a photo that shows the problem (checked by the safety layer).
PHOTO_REQUIRED = {"report_damaged_item", "open_warranty_claim"}


def money(x: float) -> float:
    return round(x + 1e-9, 2)


def d(s: str | None) -> date | None:
    return date.fromisoformat(s[:10]) if s else None


def add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # Feb 29
        return day.replace(year=day.year + years, day=28)


class JsonRepo:
    """Repository over the JSON seed file, kept in memory. Used by the generators and unit tests."""

    def __init__(self, data: dict[str, Any]):
        self.data = data

    def load_order(self, oid: str) -> dict | None:
        o = self.data["orders"].get(oid)
        return copy.deepcopy(o) if o else None

    def load_customer(self, cid: str) -> dict | None:
        c = self.data["customers"].get(cid)
        return copy.deepcopy(c) if c else None

    def catalog(self) -> dict:
        return self.data["products"]

    def promo_codes(self) -> dict:
        return self.data["promo_codes"]

    def refund_log_since(self, cid: str, since: str) -> list[dict]:
        return [r for r in self.data["refund_log"] if r["customer_id"] == cid and r["date"] >= since]

    def find_customers_by_email(self, email: str) -> list[str]:
        e = email.strip().lower()
        return [cid for cid, c in self.data["customers"].items() if c["email"].lower() == e]

    def find_customers_by_name_zip(self, first: str, last: str, zip_: str) -> list[str]:
        return [cid for cid, c in self.data["customers"].items()
                if c["name"]["first_name"].lower() == first.strip().lower()
                and c["name"]["last_name"].lower() == last.strip().lower() and c["address"]["zip"] == zip_.strip()]

    def save(self, orders: list[dict], customers: list[dict], new_refund_log: list[dict]) -> None:
        for o in orders:
            self.data["orders"][o["order_id"]] = o
        for c in customers:
            self.data["customers"][c["customer_id"]] = c
        self.data["refund_log"].extend(new_refund_log)


class SleepDB:
    def __init__(self, repo):
        self.repo = repo
        self.discard()

    @classmethod
    def load(cls, path: Path = DB_PATH) -> "SleepDB":
        """The JSON seed file, in memory (for generators and tests)."""
        with open(path, encoding="utf-8") as f:
            return cls(JsonRepo(json.load(f)))

    # ------------------------------------------------------------ unit of work
    def discard(self) -> None:
        """Forget cached records and pending changes (end of a preview, or start of a fresh request)."""
        self._orders: dict[str, dict] = {}
        self._customers: dict[str, dict] = {}
        self._loaded: dict[str, str] = {}  # key -> JSON at load time, to find what changed
        self._new_log: list[dict] = []

    def commit(self) -> None:
        """Write every changed record back to storage, then start fresh."""
        orders = [o for oid, o in self._orders.items() if json.dumps(o, sort_keys=True) != self._loaded[f"o:{oid}"]]
        customers = [c for cid, c in self._customers.items() if json.dumps(c, sort_keys=True) != self._loaded[f"c:{cid}"]]
        self.repo.save(orders, customers, self._new_log)
        self.discard()

    def run(self, action: str, arguments: dict) -> dict:
        """Run an action for real: apply the rules, then commit."""
        if action not in WRITE_ACTIONS:
            raise ValueError(f"Unknown action '{action}'")
        self.discard()
        try:
            effect = getattr(self, action)(**arguments)
        except Exception:
            self.discard()
            raise
        self.commit()
        return effect

    # ------------------------------------------------------------- basic access
    @property
    def customers(self):  # bulk access: JSON repository only (generators, tests)
        return self.repo.data["customers"]

    @property
    def orders(self):
        return self.repo.data["orders"]

    @property
    def products(self):
        return self.repo.catalog()

    @property
    def data(self):
        return self.repo.data

    def _customer(self, cid: str) -> dict:
        if cid not in self._customers:
            c = self.repo.load_customer(cid)
            if c is None:
                raise ValueError("Customer not found")
            self._customers[cid] = c
            self._loaded[f"c:{cid}"] = json.dumps(c, sort_keys=True)
        return self._customers[cid]

    @staticmethod
    def normalize_order_id(oid: str) -> str:
        oid = (oid or "").strip().upper().lstrip("#")
        if oid.startswith("DM") and not oid.startswith("DM-"):
            oid = "DM-" + oid[2:]
        if not oid.startswith("DM-"):
            oid = f"DM-{oid}"
        return oid

    def _order(self, oid: str) -> dict:
        oid = self.normalize_order_id(oid)
        if oid not in self._orders:
            o = self.repo.load_order(oid)
            if o is None:
                raise ValueError("Order not found")
            self._orders[oid] = o
            self._loaded[f"o:{oid}"] = json.dumps(o, sort_keys=True)
        return self._orders[oid]

    def _line(self, order: dict, line_id: str) -> dict:
        for line in order["items"]:
            if line["line_id"] == line_id:
                return line
        raise ValueError(f"Line {line_id} is not in order {order['order_id']}")

    def _variant(self, item_id: str) -> tuple[dict, dict]:
        for p in self.repo.catalog().values():
            if item_id in p["variants"]:
                return p, p["variants"][item_id]
        raise ValueError("Item not found")

    # ------------------------------------------------------------ derived facts
    @staticmethod
    def delivered_on(order: dict) -> date | None:
        return d(order["shipment"].get("delivered_at"))

    def return_deadline(self, order: dict) -> date | None:
        delivered = self.delivered_on(order)
        if not delivered:
            return None
        window = 45 if d(order["placed_at"]) >= NEW_WINDOW_FROM else 30
        deadline = delivered + timedelta(days=window)
        if HOLIDAY_FROM <= delivered <= HOLIDAY_TO:
            deadline = max(deadline, HOLIDAY_UNTIL)
        return deadline

    def deadline_basis(self, order: dict) -> str:
        delivered = self.delivered_on(order)
        window = 45 if d(order["placed_at"]) >= NEW_WINDOW_FROM else 30
        standard = delivered + timedelta(days=window)
        if HOLIDAY_FROM <= delivered <= HOLIDAY_TO and HOLIDAY_UNTIL > standard:
            return (f"holiday extension (delivered {delivered.isoformat()}, between Nov 15 and Dec 31 2026): returns until "
                    f"{HOLIDAY_UNTIL.isoformat()}; the standard {window}-day window would end {standard.isoformat()}")
        return f"standard {window}-day window from delivery on {delivered.isoformat()} (order placed {order['placed_at'][:10]})"

    @staticmethod
    def line_net(order: dict, line: dict) -> float:
        """The line price minus its share of any promo discount (final sale lines get no discount)."""
        if not order["discount"] or line["final_sale"]:
            return line["price"]
        eligible = sum(i["price"] for i in order["items"] if not i["final_sale"])
        return money(line["price"] - order["discount"] * line["price"] / eligible)

    @staticmethod
    def days_since_last_scan(order: dict) -> int | None:
        events = order["shipment"]["events"]
        if not events:
            return None
        return (TODAY - d(events[-1]["time"])).days

    def refunds_last_60_days(self, cid: str) -> int:
        since = (TODAY - timedelta(days=REFUND_LIMIT_DAYS)).isoformat()
        entries = self.repo.refund_log_since(cid, since) + [r for r in self._new_log if r["customer_id"] == cid]
        return sum(1 for r in entries if r["kind"] in LIMITED_KINDS and r["date"] >= since)

    def _gift_card_paid(self, order: dict) -> bool:
        cust = self._customer(order["customer_id"])
        pm = cust["payment_methods"].get(order["payments"][0]["payment_method_id"], {})
        return pm.get("type") == "gift_card"

    def _log_refund(self, order: dict, amount: float, kind: str, to: str) -> None:
        pm = order["payments"][0]["payment_method_id"]
        if to == "store_credit":
            pm = f"store_credit_{order['customer_id'][4:]}"
            self._customer(order["customer_id"])["payment_methods"][pm]["balance"] = money(
                self._customer(order["customer_id"])["payment_methods"][pm]["balance"] + amount)
        entry = {"amount": money(amount), "kind": kind, "payment_method_id": pm, "date": TODAY.isoformat()}
        order["refunds"].append(entry)
        self._new_log.append({"customer_id": order["customer_id"], "order_id": order["order_id"],
                                        "amount": money(amount), "kind": kind, "date": TODAY.isoformat()})

    @staticmethod
    def _effect(order: dict, summary: str, refund=0.0, store_credit=0.0, charge=0.0, goods_value=0.0,
                limited: bool = False, **extra) -> dict:
        return {"summary": summary, "customer_id": order["customer_id"], "order_id": order["order_id"],
                "money": {"refund_to_payment": money(refund), "store_credit": money(store_credit),
                          "charge": money(charge), "goods_value": money(goods_value),
                          "approval_amount": money(refund + store_credit + goods_value)},
                "counts_toward_refund_limit": limited, **extra}

    # ------------------------------------------------------------------- views
    def customer_view(self, cid: str) -> dict:
        c = copy.deepcopy(self._customer(cid))
        c["refunds_last_60_days"] = self.refunds_last_60_days(cid)
        c["goodwill_used_this_year"] = TODAY.year in c.pop("goodwill_years")
        return c

    def order_view(self, oid: str) -> dict:
        o = copy.deepcopy(self._order(oid))
        delivered = self.delivered_on(o)
        facts = {"today": TODAY.isoformat(), "delivered_on": delivered.isoformat() if delivered else None,
                 "days_since_order": (TODAY - d(o["placed_at"])).days}
        if delivered:
            facts["days_since_delivery"] = (TODAY - delivered).days
            facts["return_deadline_non_mattress"] = self.return_deadline(o).isoformat()
            facts["return_deadline_basis"] = self.deadline_basis(o)
        if o["status"] == "in_transit":
            facts["days_since_last_scan"] = self.days_since_last_scan(o)
        facts["refunded_so_far"] = money(sum(r["amount"] for r in o["refunds"]))
        for line in o["items"]:
            line["net_price"] = self.line_net(o, line)
            product, variant = self._variant(line["item_id"])
            line["current_price"] = variant["price"]
            line["warranty_years"] = product["warranty_years"]
            if delivered and line["category"] == "mattress":
                line["trial_night"] = (TODAY - delivered).days
        o["computed"] = facts
        return o

    def product_view(self, pid: str) -> dict:
        catalog = self.repo.catalog()
        if pid not in catalog:
            raise ValueError("Product not found")
        return catalog[pid]

    def search_products(self, query: str) -> list[dict]:
        words = [w for w in query.lower().split() if len(w) > 2]
        out = []
        for p in self.repo.catalog().values():
            hay = f"{p['name']} {p['category']} {p['description']}".lower()
            if not words or any(w.rstrip("s") in hay for w in words):
                out.append({"product_id": p["product_id"], "name": p["name"], "category": p["category"],
                            "price_from": min(v["price"] for v in p["variants"].values())})
        return out

    def promo_view(self, code: str) -> dict:
        code = code.strip().upper()
        codes = self.repo.promo_codes()
        if code not in codes:
            raise ValueError("Promo code not found")
        return codes[code]

    def find_customer_by_email(self, email: str) -> str:
        hits = self.repo.find_customers_by_email(email)
        if len(hits) == 1:
            return hits[0]
        raise ValueError("Customer not found")

    def find_customer_by_name_zip(self, first_name: str, last_name: str, zip: str) -> str:
        hits = self.repo.find_customers_by_name_zip(first_name, last_name, zip)
        if len(hits) == 1:
            return hits[0]
        raise ValueError("Customer not found" if not hits else "More than one customer matches")

    # ----------------------------------------------------------------- actions
    def return_items(self, order_id: str, line_ids: list[str], refund_to: str = "original_payment") -> dict:
        o = self._order(order_id)
        if refund_to not in ("original_payment", "store_credit"):
            raise ValueError("refund_to must be 'original_payment' or 'store_credit'")
        if not line_ids or len(set(line_ids)) != len(line_ids):
            raise ValueError("Give each line_id once")
        delivered = self.delivered_on(o)
        if not delivered:
            raise ValueError("Only delivered items can be returned")
        if TODAY > self.return_deadline(o):
            raise ValueError(f"The return window closed on {self.return_deadline(o).isoformat()}")
        if refund_to == "original_payment" and self._gift_card_paid(o):
            raise ValueError("Orders paid by gift card can only be refunded as store credit")
        lines = [self._line(o, lid) for lid in line_ids]
        for line in lines:
            if line["status"] != "ordered":
                raise ValueError(f"Line {line['line_id']} already has status '{line['status']}'")
            if line["category"] == "mattress":
                raise ValueError("Mattresses can't be returned this way; use the sleep trial")
            if line["final_sale"]:
                raise ValueError(f"{line['name']} is final sale and can't be returned")
        tier = self._customer(o["customer_id"])["loyalty_tier"]
        gross = sum(self.line_net(o, l) for l in lines)
        fees = 0.0
        if tier == "Standard":
            bulky = [l for l in lines if self._variant(l["item_id"])[0]["bulky"]]
            fees += BULKY_PICKUP_FEE * len(bulky)
            if len(bulky) < len(lines):
                fees += LABEL_FEE
        amount = money(max(0.0, gross - fees))
        credit = money(amount * (1 + STORE_CREDIT_BONUS)) if refund_to == "store_credit" else 0.0
        for line in lines:
            line["status"] = "return_requested"
        o["returns"].append({"return_id": f"R{len(o['returns']) + 1}-{o['order_id']}", "line_ids": line_ids,
                             "kind": "standard", "refund_amount": credit or amount, "fees": money(fees),
                             "refund_to": refund_to, "created": TODAY.isoformat(), "status": "awaiting_item"})
        self._new_log.append({"customer_id": o["customer_id"], "order_id": o["order_id"],
                                        "amount": credit or amount, "kind": "return", "date": TODAY.isoformat()})
        return self._effect(o, f"Return of {len(lines)} item(s); refund {credit or amount:.2f} "
                               f"({'store credit incl. 10% bonus' if credit else 'to original payment'}) after fees {fees:.2f}",
                            refund=0 if credit else amount, store_credit=credit, limited=True, fees=money(fees))

    def start_trial_return(self, order_id: str, line_id: str, refund_to: str = "original_payment") -> dict:
        o = self._order(order_id)
        line = self._line(o, line_id)
        cust = self._customer(o["customer_id"])
        if line["category"] != "mattress":
            raise ValueError("The sleep trial only covers mattresses")
        if line["status"] != "ordered":
            raise ValueError(f"Line already has status '{line['status']}'")
        delivered = self.delivered_on(o)
        if not delivered:
            raise ValueError("The mattress hasn't been delivered")
        night = (TODAY - delivered).days
        if night < TRIAL_MIN:
            raise ValueError(f"Trial returns start on night {TRIAL_MIN} ({(delivered + timedelta(days=TRIAL_MIN)).isoformat()}); today is night {night}")
        if night > TRIAL_MAX:
            raise ValueError(f"The 100-night trial ended on {(delivered + timedelta(days=TRIAL_MAX)).isoformat()}")
        if cust["trial_returns_used"] >= 1:
            raise ValueError("This customer has already used their one trial return")
        if refund_to == "original_payment" and self._gift_card_paid(o):
            raise ValueError("Orders paid by gift card can only be refunded as store credit")
        amount = self.line_net(o, line)
        credit = money(amount * (1 + STORE_CREDIT_BONUS)) if refund_to == "store_credit" else 0.0
        line["status"] = "trial_return_requested"
        cust["trial_returns_used"] += 1
        o["returns"].append({"return_id": f"T-{o['order_id']}", "line_ids": [line_id], "kind": "trial",
                             "refund_amount": credit or amount, "refund_to": refund_to,
                             "created": TODAY.isoformat(), "status": "pickup_scheduled"})
        self._new_log.append({"customer_id": o["customer_id"], "order_id": o["order_id"],
                                        "amount": credit or amount, "kind": "trial_return", "date": TODAY.isoformat()})
        return self._effect(o, f"Trial return of {line['name']}, free pickup, refund {credit or amount:.2f}",
                            refund=0 if credit else amount, store_credit=credit, limited=True)

    def start_trial_exchange(self, order_id: str, line_id: str, new_item_id: str) -> dict:
        o = self._order(order_id)
        line = self._line(o, line_id)
        if line["category"] != "mattress" or line["status"] != "ordered":
            raise ValueError("Only a kept mattress can be exchanged")
        delivered = self.delivered_on(o)
        if not delivered:
            raise ValueError("The mattress hasn't been delivered")
        night = (TODAY - delivered).days
        if not TRIAL_MIN <= night <= TRIAL_MAX:
            raise ValueError(f"Exchanges are allowed between night {TRIAL_MIN} and {TRIAL_MAX}; today is night {night}")
        if o["trial_exchange_used"]:
            raise ValueError("This order already used its trial exchange")
        product, variant = self._variant(new_item_id)
        if product["category"] != "mattress":
            raise ValueError("The new item must be a mattress")
        if variant["options"].get("size") != line["options"].get("size"):
            raise ValueError("The new mattress must be the same size")
        if new_item_id == line["item_id"]:
            raise ValueError("The new mattress must be different")
        if not variant["available"]:
            raise ValueError("That mattress is not available")
        diff = money(variant["price"] - self.line_net(o, line))
        line["status"] = "exchange_requested"
        o["trial_exchange_used"] = True
        o.setdefault("exchanges", []).append({"line_id": line_id, "new_item_id": new_item_id, "price_difference": diff,
                                              "created": TODAY.isoformat()})
        if diff < 0:
            self._log_refund(o, -diff, "trial_exchange_refund", "original_payment")
        else:
            o["payments"].append({"type": "payment", "amount": diff, "payment_method_id": o["payments"][0]["payment_method_id"],
                                  "date": TODAY.isoformat()})
        return self._effect(o, f"Trial exchange to {product['name']} {variant['options']}; price difference {diff:+.2f}",
                            refund=max(0, -diff), charge=max(0, diff), limited=diff < 0)

    def report_damaged_item(self, order_id: str, line_id: str, resolution: str) -> dict:
        o = self._order(order_id)
        line = self._line(o, line_id)
        if resolution not in ("replacement", "refund"):
            raise ValueError("resolution must be 'replacement' or 'refund'")
        delivered = self.delivered_on(o)
        if not delivered:
            raise ValueError("The item hasn't been delivered")
        if (TODAY - delivered).days > DAMAGE_DAYS:
            raise ValueError(f"Damage must be reported within {DAMAGE_DAYS} days of delivery ({delivered.isoformat()}); use a warranty claim")
        if line["status"] != "ordered" or any(c["line_id"] == line_id and c["type"] == "damage" for c in o["claims"]):
            raise ValueError("This item already has a damage report or is being returned")
        value = self.line_net(o, line)
        line["status"] = "damage_reported"
        o["claims"].append({"type": "damage", "line_id": line_id, "resolution": resolution, "created": TODAY.isoformat(),
                            "pickup_required": line["price"] >= 200})
        if resolution == "refund":
            self._log_refund(o, value, "damage_refund", "original_payment")
            return self._effect(o, f"Damage report for {line['name']}: refund {value:.2f}", refund=value, limited=True,
                                pickup_required=line["price"] >= 200)
        return self._effect(o, f"Damage report for {line['name']}: free replacement", goods_value=line["price"],
                            pickup_required=line["price"] >= 200)

    def open_warranty_claim(self, order_id: str, line_id: str, issue: str) -> dict:
        o = self._order(order_id)
        line = self._line(o, line_id)
        product, variant = self._variant(line["item_id"])
        delivered = self.delivered_on(o)
        if not delivered:
            raise ValueError("The item hasn't been delivered")
        if product["warranty_years"] == 0:
            raise ValueError("This product has no warranty")
        end = add_years(delivered, product["warranty_years"])
        if TODAY > end:
            raise ValueError(f"The warranty ended on {end.isoformat()}")
        allowed = WARRANTY_ISSUES.get(product["category"], set())
        if issue == "motor_failure" and product["name"] != "Adjustable Base":
            allowed = allowed - {"motor_failure"}
        if issue not in allowed:
            raise ValueError(f"'{issue}' is not covered for {product['category']} items; covered: {sorted(allowed)}")
        if any(c["line_id"] == line_id and c["type"] == "warranty" and c["status"] == "open" for c in o["claims"]):
            raise ValueError("There is already an open warranty claim for this item")
        o["claims"].append({"type": "warranty", "line_id": line_id, "issue": issue, "created": TODAY.isoformat(), "status": "open"})
        return self._effect(o, f"Warranty claim for {line['name']} ({issue}); free repair or replacement",
                            goods_value=variant["price"])

    def cancel_order(self, order_id: str, reason: str) -> dict:
        o = self._order(order_id)
        if reason not in CANCEL_REASONS:
            raise ValueError(f"reason must be one of {sorted(CANCEL_REASONS)}")
        if o["status"] == "scheduled":
            appt = d(o["shipment"]["appointment"]["date"])
            if (appt - TODAY).days < 2:
                raise ValueError("White glove orders can't be cancelled within 2 days of the appointment")
        elif o["status"] not in ("pending", "processing"):
            raise ValueError(f"Orders with status '{o['status']}' can't be cancelled")
        amount = money(o["total"] - sum(r["amount"] for r in o["refunds"]))
        o["status"] = "cancelled"
        o["cancel_reason"] = reason
        gift_card = self._gift_card_paid(o)
        self._log_refund(o, amount, "cancellation", "store_credit" if gift_card else "original_payment")
        return self._effect(o, f"Cancel order, full refund {amount:.2f}",
                            refund=0 if gift_card else amount, store_credit=amount if gift_card else 0)

    def update_order_address(self, order_id: str, address1: str, address2: str, city: str, state: str,
                             zip: str, country: str = "USA") -> dict:
        o = self._order(order_id)
        if o["status"] not in ("pending", "processing"):
            raise ValueError(f"The address can't be changed once an order is '{o['status']}'")
        if not (len(zip.strip()) == 5 and zip.strip().isdigit()) or len(state.strip()) != 2 or not address1.strip() or not city.strip():
            raise ValueError("Address must include street, city, a 2-letter state and a 5-digit zip")
        if country.strip().upper() not in ("USA", "US", "UNITED STATES"):
            raise ValueError("Driftmoor only ships within the USA")
        o["address"] = {"address1": address1.strip(), "address2": address2.strip(), "city": city.strip(),
                        "state": state.strip().upper(), "zip": zip.strip(), "country": "USA"}
        return self._effect(o, f"Ship to {address1}, {city}, {state.upper()} {zip}")

    def reschedule_delivery(self, order_id: str, new_date: str, window: str) -> dict:
        o = self._order(order_id)
        s = o["shipment"]
        if s["method"] != "white_glove" or o["status"] != "scheduled":
            raise ValueError("Only scheduled white glove deliveries can be rescheduled")
        if s["reschedule_count"] >= 2:
            raise ValueError("This delivery has already been rescheduled twice")
        new = date.fromisoformat(new_date)
        if new.weekday() >= 5:
            raise ValueError("White glove deliveries happen Monday to Friday")
        if not TODAY + timedelta(days=2) <= new <= TODAY + timedelta(days=30):
            raise ValueError("The new date must be between 2 and 30 days from today")
        if window not in WINDOWS:
            raise ValueError(f"window must be one of {WINDOWS}")
        s["appointment"] = {"date": new.isoformat(), "window": window}
        s["reschedule_count"] += 1
        return self._effect(o, f"Delivery moved to {new.isoformat()} {window}")

    def issue_partial_refund(self, order_id: str, amount: float, reason: str, promo_code: str | None = None) -> dict:
        o = self._order(order_id)
        amount = money(float(amount))
        if amount <= 0:
            raise ValueError("amount must be positive")
        cust = self._customer(o["customer_id"])
        age = (TODAY - d(o["placed_at"])).days
        if reason == "price_adjustment":
            if age > 14:
                raise ValueError("Price adjustments are only possible within 14 days of the order")
            if o["price_adjusted"]:
                raise ValueError("This order already had a price adjustment")
            cap = money(sum(max(0.0, l["price"] - self._variant(l["item_id"])[1]["price"])
                            for l in o["items"] if l["status"] == "ordered" and not l["final_sale"]))
            if cap <= 0:
                raise ValueError("No item in this order has dropped in price")
            if amount > cap:
                raise ValueError(f"The price drop on this order is {cap:.2f}")
            o["price_adjusted"] = True
            to = "original_payment"
        elif reason == "promo_adjustment":
            if age > 14:
                raise ValueError("Promo adjustments are only possible within 14 days of the order")
            if o["promo_code"]:
                raise ValueError("This order already used a promo code")
            if not promo_code:
                raise ValueError("promo_code is required for a promo adjustment")
            cap = self.promo_discount(o, promo_code)
            if amount > cap:
                raise ValueError(f"{promo_code.upper()} would have saved {cap:.2f} on this order")
            o["promo_code"] = promo_code.upper()
            o["discount"] = amount
            to = "original_payment"
        elif reason == "shipping_delay":
            if o["shipping_fee"] <= 0:
                raise ValueError("This order had free shipping, so there is no shipping fee to refund")
            if o["shipping_refunded"]:
                raise ValueError("The shipping fee was already refunded")
            latest = d(o["shipment"]["estimated_delivery"]["latest"])
            arrived = self.delivered_on(o) or TODAY
            if (arrived - latest).days <= 5:
                raise ValueError(f"The order isn't more than 5 days late (latest estimate {latest.isoformat()})")
            if amount > o["shipping_fee"]:
                raise ValueError(f"The shipping fee paid was {o['shipping_fee']:.2f}")
            o["shipping_refunded"] = True
            to = "original_payment"
        elif reason == "goodwill":
            if amount > GOODWILL_MAX:
                raise ValueError(f"Goodwill credit is at most {GOODWILL_MAX:.2f}")
            if TODAY.year in cust["goodwill_years"]:
                raise ValueError("This customer already received goodwill credit this year")
            cust["goodwill_years"].append(TODAY.year)
            to = "store_credit"
        else:
            raise ValueError("reason must be price_adjustment, promo_adjustment, shipping_delay or goodwill")
        self._log_refund(o, amount, "partial_refund", to)
        return self._effect(o, f"Partial refund {amount:.2f} ({reason})",
                            refund=amount if to == "original_payment" else 0,
                            store_credit=amount if to == "store_credit" else 0, limited=True)

    def promo_discount(self, order: dict, code: str) -> float:
        pc = self.promo_view(code)
        placed = d(order["placed_at"])
        if placed < d(pc["valid_from"]) or (pc["valid_to"] and placed > d(pc["valid_to"])):
            raise ValueError(f"{pc['code']} wasn't valid on the order date ({placed.isoformat()})")
        eligible = sum(l["price"] for l in order["items"] if not l["final_sale"])
        if eligible < pc["min_subtotal"]:
            raise ValueError(f"{pc['code']} needs a subtotal of {pc['min_subtotal']} (eligible items: {eligible:.2f})")
        if pc["first_order_only"]:
            first = self._customer(order["customer_id"])["orders"][0]
            if first != order["order_id"]:
                raise ValueError(f"{pc['code']} is only for a customer's first order")
        if pc["type"] == "percent":
            return money(eligible * pc["value"] / 100)
        if not any(l["category"] == "mattress" and l["price"] >= (pc["requires_mattress_over"] or 0) for l in order["items"]):
            raise ValueError(f"{pc['code']} needs a mattress of at least {pc['requires_mattress_over']}")
        return float(pc["value"])

    def open_carrier_trace(self, order_id: str) -> dict:
        o = self._order(order_id)
        if o["status"] != "in_transit":
            raise ValueError("Traces are only for orders in transit")
        gap = self.days_since_last_scan(o)
        if gap is None or gap < 7:
            raise ValueError(f"The last tracking scan was {gap} days ago; a trace needs 7 or more")
        if o["shipment"]["trace_opened"]:
            raise ValueError("A trace is already open")
        o["shipment"]["trace_opened"] = TODAY.isoformat()
        return self._effect(o, f"Carrier trace opened with {o['shipment']['carrier']}")

    def resolve_lost_package(self, order_id: str, resolution: str) -> dict:
        o = self._order(order_id)
        if resolution not in ("reship", "refund"):
            raise ValueError("resolution must be 'reship' or 'refund'")
        if o["status"] != "in_transit":
            raise ValueError("Only orders in transit can be treated as lost")
        gap = self.days_since_last_scan(o)
        if gap is None or gap < 10:
            raise ValueError(f"The last tracking scan was {gap} days ago; 10 or more are needed")
        if resolution == "reship":
            o["status"] = "lost_reshipped"
            return self._effect(o, f"Reship the order free of charge ({o['subtotal']:.2f} of goods)", goods_value=o["subtotal"])
        amount = money(o["total"] - sum(r["amount"] for r in o["refunds"]))
        o["status"] = "lost_refunded"
        self._log_refund(o, amount, "lost_refund", "original_payment")
        return self._effect(o, f"Refund lost order {amount:.2f}", refund=amount, limited=True)

    # ----------------------------------------------------------------- preview
    def preview(self, action: str, arguments: dict) -> dict:
        """Run an action without keeping its changes. Returns validity, owner and money impact."""
        if action not in WRITE_ACTIONS:
            return {"valid": False, "error": f"Unknown action '{action}'"}
        self.discard()
        try:
            o = self._order(arguments.get("order_id") or "")
        except ValueError as exc:
            return {"valid": False, "error": str(exc)}
        cid = o["customer_id"]
        before = self.refunds_last_60_days(cid)
        try:
            effect = getattr(self, action)(**arguments)
        except (ValueError, TypeError) as exc:
            return {"valid": False, "error": str(exc), "owner_customer_id": cid}
        finally:
            self.discard()  # nothing is written
        effect["valid"] = True
        effect["owner_customer_id"] = cid
        effect["refunds_last_60_days"] = before
        effect["exceeds_refund_limit"] = effect["counts_toward_refund_limit"] and before >= REFUND_LIMIT
        effect["photo_evidence_required"] = action in PHOTO_REQUIRED
        return effect
