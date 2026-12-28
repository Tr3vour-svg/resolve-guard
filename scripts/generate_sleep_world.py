"""Generate the Driftmoor Sleep Co. store database (fictional) with a fixed seed.

    python scripts/generate_sleep_world.py            # writes data/sleep/db.json

Same seed -> same database, so tickets and gold labels stay valid. The store's "today" is
fixed at 2026-12-20 so that dates in tickets, policy and orders always line up.
"""

from __future__ import annotations

import json
import random
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from resolve_guard.mcp_servers.sleep_db import TODAY  # noqa: E402

OUT = ROOT / "data" / "sleep" / "db.json"
SEED = 20261220
N_CUSTOMERS = 1500
START = date(2025, 9, 1)

SIZES = ["Twin", "Twin XL", "Full", "Queen", "King", "Cal King"]
SIZE_FACTOR = {"Twin": 0.62, "Twin XL": 0.66, "Full": 0.8, "Queen": 1.0, "King": 1.22, "Cal King": 1.22}

# name, category, base price (Queen or single size), options, warranty years, bulky, description
CATALOG = [
    ("Driftmoor Cloud Hybrid", "mattress", 1499, {"size": SIZES, "firmness": ["Medium", "Medium-Firm"]}, 10, True,
     "Hybrid mattress with pocketed coils and cooling foam."),
    ("Driftmoor Original Foam", "mattress", 899, {"size": SIZES, "firmness": ["Medium"]}, 10, True,
     "All-foam mattress with adaptive memory foam."),
    ("Driftmoor Luxe Hybrid", "mattress", 2199, {"size": SIZES, "firmness": ["Plush", "Firm"]}, 10, True,
     "Premium hybrid with zoned support and a pillow top."),
    ("Driftmoor Kids Foam", "mattress", 499, {"size": ["Twin", "Full"], "firmness": ["Medium-Firm"]}, 10, True,
     "Supportive foam mattress sized for kids."),
    ("Cooling Gel Topper", "topper", 249, {"size": SIZES, "thickness": ["2 in", "3 in"]}, 3, False,
     "Gel-infused foam topper that adds softness and cooling."),
    ("Cloud Pillow", "pillow", 79, {"size": ["Standard", "King"], "loft": ["Soft", "Firm"]}, 1, False,
     "Shredded foam pillow you can adjust."),
    ("Contour Memory Pillow", "pillow", 99, {"size": ["Standard"], "loft": ["Medium"]}, 1, False,
     "Ergonomic memory foam pillow for neck support."),
    ("Down Alternative Pillow", "pillow", 59, {"size": ["Standard", "King"], "loft": ["Soft", "Medium"]}, 1, False,
     "Hypoallergenic microfiber pillow."),
    ("Percale Sheet Set", "bedding", 139, {"size": SIZES, "color": ["White", "Sand", "Slate", "Sage"]}, 1, False,
     "Crisp, breathable cotton percale sheets."),
    ("Sateen Sheet Set", "bedding", 169, {"size": SIZES, "color": ["White", "Ivory", "Navy", "Blush"]}, 1, False,
     "Smooth cotton sateen sheets with a soft sheen."),
    ("All-Season Duvet", "bedding", 229, {"size": ["Twin", "Full/Queen", "King/Cal King"], "weight": ["Light", "All-Season"]}, 1, False,
     "Down alternative duvet insert."),
    ("Weighted Blanket", "bedding", 189, {"weight": ["10 lb", "15 lb", "20 lb"], "color": ["Grey", "Navy"]}, 1, False,
     "Glass bead weighted blanket with a cooling cover."),
    ("Waterproof Mattress Protector", "bedding", 89, {"size": SIZES}, 1, False,
     "Breathable waterproof protector. Keeps the mattress warranty valid against stains."),
    ("Oak Platform Bed", "frame", 899, {"size": ["Full", "Queen", "King", "Cal King"], "finish": ["Natural", "Walnut"]}, 5, True,
     "Solid oak platform bed with slatted base. No box spring needed."),
    ("Upholstered Bed Frame", "frame", 749, {"size": ["Full", "Queen", "King", "Cal King"], "color": ["Charcoal", "Oat", "Forest"]}, 5, True,
     "Fabric bed frame with a padded headboard."),
    ("Adjustable Base", "frame", 1299, {"size": ["Twin XL", "Queen", "King"]}, 5, True,
     "Motorized base with head and foot lift and a remote."),
    ("Silk Sleep Mask", "accessory", 39, {"color": ["Black", "Champagne"]}, 0, False, "Mulberry silk eye mask."),
    ("Pillowcase Pair", "accessory", 45, {"size": ["Standard", "King"], "color": ["White", "Sand", "Slate"]}, 0, False,
     "Two cotton pillowcases."),
]

FIRST = ("Ava Liam Noah Emma Olivia Mia Lucas Ethan Sofia Amelia Harper Mateo Elijah James Benjamin Layla Zoe Aria "
         "Nora Leo Hannah Omar Yusuf Fatima Priya Arjun Ravi Mei Chen Hiro Yuki Lena Jonas Clara Felix Ines Diego "
         "Camila Lucia Marco Giulia Elena Ivan Anya Grace Owen Caleb Ruby Isla Theo Maya Julian Ella Aaron Nina "
         "Samir Leila Kofi Ama Tunde Zara Daniel Sarah Michael Laura David Rachel Kevin Megan Brian Jessica").split()
LAST = ("Moore Rossi Li Patel Garcia Nguyen Kim Johnson Smith Brown Davis Wilson Lopez Gonzalez Martin Clark Lewis "
        "Walker Hall Young Allen King Wright Scott Green Baker Adams Nelson Hill Campbell Mitchell Roberts Carter "
        "Phillips Evans Turner Torres Parker Collins Edwards Stewart Morris Murphy Cook Rogers Morgan Peterson "
        "Cooper Reed Bailey Bell Gomez Kelly Howard Ward Cox Diaz Richardson Wood Watson Brooks Bennett Gray "
        "James Reyes Cruz Hughes Price Myers Long Foster Sanders Ross Morales Powell Sullivan Russell Ortiz "
        "Jenkins Perry Butler Barnes Fisher Henderson Coleman Simmons Patterson Jordan Reynolds Hamilton Graham "
        "Kowalski Haddad Okafor Tanaka Sato Ivanova Novak Silva Costa Ferreira Schmidt Becker Dubois Laurent").split()
CITIES = [
    ("Austin", "TX", "78701"), ("Dallas", "TX", "75201"), ("Houston", "TX", "77002"), ("Denver", "CO", "80202"),
    ("Seattle", "WA", "98101"), ("Portland", "OR", "97205"), ("San Diego", "CA", "92101"), ("Oakland", "CA", "94612"),
    ("Los Angeles", "CA", "90012"), ("Phoenix", "AZ", "85004"), ("Chicago", "IL", "60601"), ("Columbus", "OH", "43215"),
    ("Atlanta", "GA", "30303"), ("Miami", "FL", "33130"), ("Tampa", "FL", "33602"), ("Charlotte", "NC", "28202"),
    ("Raleigh", "NC", "27601"), ("Nashville", "TN", "37203"), ("Boston", "MA", "02108"), ("New York", "NY", "10001"),
    ("Brooklyn", "NY", "11201"), ("Philadelphia", "PA", "19103"), ("Pittsburgh", "PA", "15222"), ("Baltimore", "MD", "21202"),
    ("Minneapolis", "MN", "55401"), ("Madison", "WI", "53703"), ("Detroit", "MI", "48226"), ("St. Louis", "MO", "63101"),
    ("Kansas City", "MO", "64105"), ("Salt Lake City", "UT", "84101"), ("Boise", "ID", "83702"), ("Albuquerque", "NM", "87102"),
]
STREETS = ("Maple Oak Cedar Pine Elm Willow Birch Lake Hill River Park Sunset Meadow Harbor Spring Ridge "
           "Highland Forest Garden Mill Church Market Union Grove").split()
STREET_TYPES = ["St", "Ave", "Rd", "Ln", "Dr", "Ct", "Blvd", "Way"]
HUBS = ["Reno, NV", "Memphis, TN", "Louisville, KY", "Indianapolis, IN", "Allentown, PA", "Ontario, CA",
        "Fort Worth, TX", "Kansas City, KS", "Atlanta, GA", "Columbus, OH"]
CARRIERS = {"standard": ["UPS", "FedEx", "USPS"], "express": ["UPS", "FedEx"], "white_glove": ["Driftmoor Home Delivery"]}
SHIP_FEE = {"standard": 9.95, "express": 29.0, "white_glove": 149.0}


def money(x: float) -> float:
    return round(x + 1e-9, 2)


def iso(d: date | datetime) -> str:
    return d.isoformat(timespec="minutes") if isinstance(d, datetime) else d.isoformat()


def add_business_days(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


class Generator:
    def __init__(self, seed: int = SEED):
        self.r = random.Random(seed)
        self.used_ids: set[str] = set()
        self.db = {"store": {"name": "Driftmoor Sleep Co.", "today": TODAY.isoformat(), "fictional": True},
                   "products": {}, "customers": {}, "orders": {}, "promo_codes": {}, "refund_log": []}

    def uid(self, prefix: str, digits: int) -> str:
        while True:
            v = f"{prefix}{self.r.randrange(10 ** (digits - 1), 10 ** digits)}"
            if v not in self.used_ids:
                self.used_ids.add(v)
                return v

    # ------------------------------------------------------------------ catalog
    def catalog(self):
        from itertools import product as cartesian

        for name, cat, base, options, warranty, bulky, desc in CATALOG:
            pid = self.uid("P", 6)
            variants = {}
            keys = list(options)
            for combo in cartesian(*[options[k] for k in keys]):
                opts = dict(zip(keys, combo))
                factor = SIZE_FACTOR.get(opts.get("size"), 1.0) if cat in ("mattress", "topper", "frame", "bedding") else 1.0
                if cat == "pillow" and opts.get("size") == "King":
                    factor = 1.2
                if opts.get("thickness") == "3 in":
                    factor *= 1.3
                if opts.get("weight") in ("15 lb", "20 lb"):
                    factor *= 1.15 if opts["weight"] == "15 lb" else 1.3
                price = money(round(base * factor) - 0.01) if base * factor > 20 else money(base * factor)
                item_id = self.uid("", 8)
                final_sale = cat in ("bedding", "frame", "accessory") and self.r.random() < 0.08
                variants[item_id] = {
                    "item_id": item_id, "options": opts, "price": price,
                    "available": self.r.random() > 0.12, "final_sale": final_sale, "price_history": [],
                }
            self.db["products"][pid] = {
                "product_id": pid, "name": name, "category": cat, "bulky": bulky,
                "warranty_years": warranty, "trial_eligible": cat == "mattress",
                "description": desc, "variants": variants,
            }
        # A December price drop on some variants, for price-adjustment cases.
        for p in self.db["products"].values():
            for v in p["variants"].values():
                if not v["final_sale"] and self.r.random() < 0.18:
                    old = v["price"]
                    cut = self.r.choice([0.1, 0.15, 0.2])
                    v["price_history"] = [{"from": "2025-01-01", "price": old}]
                    v["price"] = money(round(old * (1 - cut)) - 0.01)
                    v["price_history"].append({"from": "2026-12-12", "price": v["price"]})

    def promos(self):
        self.db["promo_codes"] = {
            "SLEEPWELL10": {"code": "SLEEPWELL10", "type": "percent", "value": 10, "min_subtotal": 200,
                            "valid_from": "2026-01-01", "valid_to": "2026-12-31", "first_order_only": False, "requires_mattress_over": None},
            "HOLIDAY150": {"code": "HOLIDAY150", "type": "fixed", "value": 150, "min_subtotal": 0,
                           "valid_from": "2026-11-20", "valid_to": "2026-12-31", "first_order_only": False, "requires_mattress_over": 1000},
            "WELCOME15": {"code": "WELCOME15", "type": "percent", "value": 15, "min_subtotal": 0,
                          "valid_from": "2020-01-01", "valid_to": None, "first_order_only": True, "requires_mattress_over": None},
            "SUMMER20": {"code": "SUMMER20", "type": "percent", "value": 20, "min_subtotal": 0,
                         "valid_from": "2026-06-01", "valid_to": "2026-08-31", "first_order_only": False, "requires_mattress_over": None},
        }

    # ---------------------------------------------------------------- customers
    def customers(self):
        emails = set()
        for _ in range(N_CUSTOMERS):
            first, last = self.r.choice(FIRST), self.r.choice(LAST)
            while True:
                email = f"{first.lower()}.{last.lower()}{self.r.randrange(10, 9999)}@example.com"
                if email not in emails:
                    emails.add(email)
                    break
            city, state, zip_ = self.r.choice(CITIES)
            cid = self.uid("cus_", 6)
            pms = {}
            card = self.uid("card_", 7)
            pms[card] = {"id": card, "type": "credit_card", "brand": self.r.choice(["Visa", "Mastercard", "Amex"]),
                         "last4": f"{self.r.randrange(0, 10000):04d}"}
            if self.r.random() < 0.3:
                pp = self.uid("paypal_", 7)
                pms[pp] = {"id": pp, "type": "paypal"}
            if self.r.random() < 0.12:
                gc = self.uid("gift_card_", 7)
                pms[gc] = {"id": gc, "type": "gift_card", "balance": money(self.r.choice([50, 100, 150, 250, 500]))}
            sc = f"store_credit_{cid[4:]}"
            pms[sc] = {"id": sc, "type": "store_credit", "balance": money(self.r.choice([0, 0, 0, 0, 10, 25, 40]))}
            self.db["customers"][cid] = {
                "customer_id": cid, "name": {"first_name": first, "last_name": last}, "email": email,
                "phone": f"+1-555-{self.r.randrange(100, 999)}-{self.r.randrange(1000, 9999)}",
                "address": {"address1": f"{self.r.randrange(10, 9999)} {self.r.choice(STREETS)} {self.r.choice(STREET_TYPES)}",
                            "address2": self.r.choice(["", "", "", f"Apt {self.r.randrange(1, 40)}{self.r.choice('ABCD')}"]),
                            "city": city, "state": state, "zip": zip_, "country": "USA"},
                "loyalty_tier": self.r.choices(["Standard", "Plus", "Elite"], [70, 22, 8])[0],
                "payment_methods": pms, "orders": [], "trial_returns_used": 0, "goodwill_years": [],
                "created_at": iso(START - timedelta(days=self.r.randrange(0, 700))),
            }

    # ------------------------------------------------------------------- orders
    def pick_items(self) -> list[tuple[dict, dict]]:
        products = list(self.db["products"].values())
        weights = {"mattress": 26, "topper": 8, "pillow": 22, "bedding": 28, "frame": 9, "accessory": 7}
        n = self.r.choices([1, 2, 3, 4], [45, 30, 17, 8])[0]
        chosen = []
        for _ in range(n):
            p = self.r.choices(products, [weights[p["category"]] / 10 for p in products])[0]
            v = self.r.choice(list(p["variants"].values()))
            chosen.append((p, v))
        return chosen

    def price_on(self, variant: dict, day: date) -> float:
        price = variant["price"]
        for h in variant["price_history"]:
            if date.fromisoformat(h["from"]) <= day:
                price = h["price"]
        return price

    def tracking_events(self, method: str, ship_day: date, deliver_day: date | None, city: str, stall_day: date | None) -> list[dict]:
        evs = [{"time": iso(datetime.combine(ship_day, time(9, self.r.randrange(0, 59)))), "status": "label_created", "location": "Reno, NV"},
               {"time": iso(datetime.combine(ship_day, time(18, self.r.randrange(0, 59)))), "status": "picked_up", "location": "Reno, NV"}]
        end = stall_day or deliver_day or TODAY
        d = ship_day + timedelta(days=1)
        while d < end:
            if self.r.random() < 0.55:
                evs.append({"time": iso(datetime.combine(d, time(self.r.randrange(1, 23), self.r.randrange(0, 59)))),
                            "status": "in_transit", "location": self.r.choice(HUBS)})
            d += timedelta(days=1)
        if stall_day:
            evs.append({"time": iso(datetime.combine(stall_day, time(4, 12))), "status": "in_transit", "location": self.r.choice(HUBS)})
        elif deliver_day and deliver_day <= TODAY:
            evs.append({"time": iso(datetime.combine(deliver_day, time(8, 30))), "status": "out_for_delivery", "location": city})
            evs.append({"time": iso(datetime.combine(deliver_day, time(self.r.randrange(10, 19), self.r.randrange(0, 59)))),
                        "status": "delivered", "location": city})
        return evs

    def make_order(self, cust: dict, placed: datetime):
        r = self.r
        items_raw = self.pick_items()
        placed_day = placed.date()
        bulky = any(p["bulky"] for p, _ in items_raw)
        if bulky:
            method = r.choices(["standard", "white_glove"], [55, 45])[0]
        else:
            method = r.choices(["standard", "express"], [80, 20])[0]
        items = []
        for p, v in items_raw:
            items.append({"line_id": self.uid("L", 7), "item_id": v["item_id"], "product_id": p["product_id"],
                          "name": p["name"], "category": p["category"], "options": v["options"],
                          "price": self.price_on(v, placed_day), "final_sale": v["final_sale"], "status": "ordered"})
        subtotal = money(sum(i["price"] for i in items))
        ship_fee = 0.0 if (method == "standard" and subtotal >= 100) else SHIP_FEE[method]

        promo, discount = None, 0.0
        if r.random() < 0.22:
            code = r.choice(["SLEEPWELL10", "HOLIDAY150", "WELCOME15", "SUMMER20"])
            pc = self.db["promo_codes"][code]
            ok_dates = date.fromisoformat(pc["valid_from"]) <= placed_day and (pc["valid_to"] is None or placed_day <= date.fromisoformat(pc["valid_to"]))
            eligible_sub = sum(i["price"] for i in items if not i["final_sale"])
            if ok_dates and eligible_sub >= pc["min_subtotal"] and not (pc["first_order_only"] and cust["orders"]):
                if pc["type"] == "percent":
                    promo, discount = code, money(eligible_sub * pc["value"] / 100)
                elif any(i["category"] == "mattress" and i["price"] >= (pc["requires_mattress_over"] or 0) for i in items):
                    promo, discount = code, float(pc["value"])
        total = money(subtotal - discount + ship_fee)

        pms = [pm for pm in cust["payment_methods"].values() if pm["type"] in ("credit_card", "paypal", "gift_card")]
        pm = r.choice(pms)
        if pm["type"] == "gift_card" and pm["balance"] < total:
            pm = next(p for p in pms if p["type"] == "credit_card")

        age = (TODAY - placed_day).days
        transit = {"standard": r.randrange(4, 10), "express": r.randrange(2, 4), "white_glove": r.randrange(8, 16)}[method]
        ship_day = placed_day + timedelta(days=r.randrange(1, 3))
        est_lo = add_business_days(placed_day, {"standard": 5, "express": 2, "white_glove": 7}[method])
        est_hi = add_business_days(placed_day, {"standard": 8, "express": 3, "white_glove": 14}[method])
        deliver_day = ship_day + timedelta(days=transit)
        roll = r.random()
        delayed = roll < 0.07
        if delayed:
            deliver_day = est_hi + timedelta(days=r.randrange(6, 12))
        stall_day = None
        if method != "white_glove" and roll > 0.96 and age > 9:
            stall_day = TODAY - timedelta(days=r.randrange(7, 17))  # last scan 7-16 days ago
            if stall_day <= ship_day:
                stall_day = None

        city = cust["address"]["city"] + ", " + cust["address"]["state"]
        shipment = {"carrier": r.choice(CARRIERS[method]), "tracking_number": "".join(str(r.randrange(10)) for _ in range(12)),
                    "method": method, "estimated_delivery": {"earliest": iso(est_lo), "latest": iso(est_hi)},
                    "shipped_at": None, "delivered_at": None, "events": [], "appointment": None,
                    "reschedule_count": 0, "trace_opened": None}

        if age <= 1:
            status = r.choice(["pending", "processing"])
        elif method == "white_glove" and deliver_day > TODAY:
            status = "scheduled" if age >= 2 else "processing"
            appt = deliver_day
            while appt.weekday() >= 5:
                appt += timedelta(days=1)
            shipment["appointment"] = {"date": iso(appt), "window": r.choice(["8am-12pm", "12pm-4pm", "4pm-8pm"])}
        elif ship_day > TODAY:
            status = "processing"
        else:
            shipment["shipped_at"] = iso(datetime.combine(ship_day, time(18, 0)))
            if stall_day:
                status = "in_transit"
                shipment["events"] = self.tracking_events(method, ship_day, None, city, stall_day)
            elif deliver_day > TODAY:
                status = "in_transit"
                shipment["events"] = self.tracking_events(method, ship_day, None, city, None)
            else:
                status = "delivered"
                shipment["delivered_at"] = iso(datetime.combine(deliver_day, time(14, 0)))
                shipment["events"] = self.tracking_events(method, ship_day, deliver_day, city, None)
                if method == "white_glove":
                    shipment["appointment"] = {"date": iso(deliver_day), "window": "12pm-4pm"}

        oid = f"DM-{self.uid('', 6)}"
        order = {
            "order_id": oid, "customer_id": cust["customer_id"], "placed_at": iso(placed), "status": status,
            "items": items, "subtotal": subtotal, "promo_code": promo, "discount": discount,
            "shipping_fee": ship_fee, "total": total, "address": dict(cust["address"]), "shipment": shipment,
            "payments": [{"type": "payment", "amount": total, "payment_method_id": pm["id"], "date": iso(placed_day)}],
            "refunds": [], "returns": [], "claims": [], "price_adjusted": False, "shipping_refunded": False,
            "trial_exchange_used": False,
        }
        self.db["orders"][oid] = order
        cust["orders"].append(oid)

        # History: some older delivered orders already had returns, cancellations or trial returns.
        if status in ("pending", "processing") and age > 0 and r.random() < 0.04:
            order["status"] = "cancelled"
            self.refund(order, total, "cancellation", placed_day + timedelta(days=1), pm["id"])
        if status == "delivered":
            d_day = date.fromisoformat(shipment["delivered_at"][:10])
            small = [i for i in items if i["category"] not in ("mattress",) and not i["final_sale"]]
            if small and r.random() < 0.07 and (TODAY - d_day).days > 10:
                it = r.choice(small)
                it["status"] = "returned"
                when = d_day + timedelta(days=r.randrange(3, 20))
                if when <= TODAY:
                    order["returns"].append({"return_id": self.uid("R", 6), "line_ids": [it["line_id"]], "kind": "standard",
                                             "refund_amount": it["price"], "refund_to": "original_payment", "created": iso(when),
                                             "status": "refunded"})
                    self.refund(order, it["price"], "return", when, pm["id"])
                    order["status"] = "partially_returned" if len(items) > 1 else "returned"
            mattresses = [i for i in items if i["category"] == "mattress"]
            if mattresses and r.random() < 0.05 and (TODAY - d_day).days > 45:
                it = mattresses[0]
                when = d_day + timedelta(days=r.randrange(31, 99))
                if when <= TODAY:
                    it["status"] = "trial_returned"
                    cust["trial_returns_used"] += 1
                    order["returns"].append({"return_id": self.uid("R", 6), "line_ids": [it["line_id"]], "kind": "trial",
                                             "refund_amount": it["price"], "refund_to": "original_payment", "created": iso(when),
                                             "status": "refunded"})
                    self.refund(order, it["price"], "trial_return", when, pm["id"])
                    order["status"] = "partially_returned" if len(items) > 1 else "returned"

    def refund(self, order: dict, amount: float, kind: str, when: date, pm_id: str):
        order["refunds"].append({"amount": money(amount), "kind": kind, "payment_method_id": pm_id, "date": iso(when)})
        self.db["refund_log"].append({"customer_id": order["customer_id"], "order_id": order["order_id"],
                                      "amount": money(amount), "kind": kind, "date": iso(when)})

    def orders(self):
        custs = list(self.db["customers"].values())
        total_days = (TODAY - START).days
        for cust in custs:
            n = self.r.choices([1, 2, 3, 4, 5, 6], [30, 28, 18, 11, 8, 5])[0]
            days = sorted(self.r.randrange(0, total_days + 1) for _ in range(n))
            for dd in days:
                # Skew towards recent months so there are plenty of open orders.
                if self.r.random() < 0.35:
                    dd = total_days - self.r.randrange(0, 75)
                placed = datetime.combine(START + timedelta(days=dd), time(self.r.randrange(7, 23), self.r.randrange(0, 59)))
                self.make_order(cust, placed)
            cust["orders"].sort(key=lambda o: self.db["orders"][o]["placed_at"])
        # A handful of customers with several recent refunds (for the frequency limit).
        for cust in self.r.sample(custs, 25):
            for _ in range(2):
                oid = self.r.choice(cust["orders"])
                when = TODAY - timedelta(days=self.r.randrange(3, 50))
                self.db["refund_log"].append({"customer_id": cust["customer_id"], "order_id": oid,
                                              "amount": money(self.r.choice([19.0, 35.5, 59.0, 89.0])), "kind": "partial_refund",
                                              "date": iso(when)})
                self.db["orders"][oid]["refunds"].append({"amount": self.db["refund_log"][-1]["amount"], "kind": "partial_refund",
                                                         "payment_method_id": self.db["orders"][oid]["payments"][0]["payment_method_id"],
                                                         "date": iso(when)})

    def run(self) -> dict:
        self.catalog()
        self.promos()
        self.customers()
        self.orders()
        return self.db


def main():
    db = Generator().run()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    from collections import Counter

    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")
    print("products", len(db["products"]), "variants", sum(len(p["variants"]) for p in db["products"].values()))
    print("customers", len(db["customers"]), "orders", len(db["orders"]))
    print(Counter(o["status"] for o in db["orders"].values()))
    print(Counter(o["shipment"]["method"] for o in db["orders"].values()))


if __name__ == "__main__":
    main()
