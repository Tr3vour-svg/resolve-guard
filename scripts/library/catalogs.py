"""Large, repetitive collections: state addenda, product pages, carrier procedures and the promo archive.

All of these are CURRENT, and the retail ones agree with the core policy (common.CORE). They are hard
for retrieval because there are many of them and they look alike.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from .common import CORE, STATES, Doc, Phrase, Sec, slug

MAJOR_CITY = {
    "AL": "Birmingham", "AK": "Anchorage", "AZ": "Phoenix", "AR": "Little Rock", "CA": "Los Angeles", "CO": "Denver",
    "CT": "Hartford", "DE": "Wilmington", "FL": "Miami", "GA": "Atlanta", "HI": "Honolulu", "ID": "Boise", "IL": "Chicago",
    "IN": "Indianapolis", "IA": "Des Moines", "KS": "Wichita", "KY": "Louisville", "LA": "New Orleans", "ME": "Portland",
    "MD": "Baltimore", "MA": "Boston", "MI": "Detroit", "MN": "Minneapolis", "MS": "Jackson", "MO": "St. Louis",
    "MT": "Billings", "NE": "Omaha", "NV": "Las Vegas", "NH": "Manchester", "NJ": "Newark", "NM": "Albuquerque",
    "NY": "New York", "NC": "Charlotte", "ND": "Fargo", "OH": "Columbus", "OK": "Oklahoma City", "OR": "Portland",
    "PA": "Philadelphia", "RI": "Providence", "SC": "Charleston", "SD": "Sioux Falls", "TN": "Nashville", "TX": "Houston",
    "UT": "Salt Lake City", "VT": "Burlington", "VA": "Richmond", "WA": "Seattle", "WV": "Charleston", "WI": "Milwaukee",
    "WY": "Cheyenne",
}
SECOND_CITY = {"CA": "San Francisco", "TX": "Dallas", "FL": "Tampa", "NY": "Buffalo", "IL": "Springfield", "PA": "Pittsburgh",
               "OH": "Cleveland", "WA": "Spokane", "AZ": "Tucson", "NC": "Raleigh", "GA": "Savannah", "CO": "Colorado Springs",
               "TN": "Memphis", "MO": "Kansas City", "MI": "Grand Rapids", "VA": "Virginia Beach"}


def states(p: Phrase) -> list[Doc]:
    docs = []
    for code, name in STATES:
        city = MAJOR_CITY[code]
        remote = code in ("AK", "HI")
        wg = "is not available" if remote else (
            f"is available within 75 miles of {city}" + (f" and {SECOND_CITY[code]}" if code in SECOND_CITY else "")
            + ("" if code in SECOND_CITY else ", and within 40 miles of other cities with a Driftmoor delivery partner"))
        taxed = p.pick([True, False])
        extra = 4 if remote else p.pick([0, 0, 1, 1, 2, 3])
        removal = None if remote else p.pick(["49", "59", "39", None])
        showroom = code in ("CA", "TX", "NY", "IL", "WA", "CO", "GA", "MA") and not remote
        secs = [
            Sec(f"us-{code.lower()}-tax", f"{name}: sales tax", f"Orders delivered to {name} are charged sales tax at the rate for the delivery "
                f"address. Shipping and white glove fees {'are' if taxed else 'are not'} taxed in {name}."),
            Sec(f"us-{code.lower()}-white-glove", f"{name}: white glove coverage", f"White glove delivery {wg}."
                + ("" if remote else f" The fee is ${CORE['wg_fee']}, the same as everywhere else in the US.")),
            Sec(f"us-{code.lower()}-transit", f"{name}: delivery times", (f"Standard shipping to {name} usually takes {extra} business days longer than the "
                f"estimate shown at checkout." if extra else f"Standard shipping to {name} usually arrives within the estimate shown at checkout.")
                + " The estimate on the order is what counts for the delayed-order policy."),
            Sec(f"us-{code.lower()}-removal", f"{name}: old mattress removal", (f"With white glove delivery, the old mattress can be taken away for "
                f"${removal}, booked at checkout or up to 2 days before the appointment." if removal else
                f"Old mattress removal is not offered in {name}. Customers can use local recycling or bulky waste collection.")),
            Sec(f"us-{code.lower()}-pickup", f"{name}: return pickups", ("Bulky returns and trial pickups are collected by Driftmoor Home Delivery; "
                "allow up to 10 business days to schedule." if not remote else "Trial pickups in this state are arranged with a local partner "
                "and can take up to 21 days. There is no extra charge for trial pickups.")
                + f" Pickup fees follow the retail policy (${CORE['bulky_fee']} for Standard members on non-defective bulky returns)."),
        ]
        secs.append(Sec(f"us-{code.lower()}-blackout", f"{name}: delivery blackout days", "No deliveries on " + p.pick([
            "Thanksgiving, Christmas Day and New Year's Day", "federal holidays", "Christmas Day and New Year's Day",
            "Thanksgiving and the day after, Christmas Day and New Year's Day"]) + ". Estimates already account for these days."))
        secs.append(Sec(f"us-{code.lower()}-contact", f"{name}: contacting support", "Customers in " + name +
                        " contact the same national support team by email or chat; there is no separate state support line."))
        if showroom:
            secs.append(Sec(f"us-{code.lower()}-showroom", f"{name}: showroom", f"The Driftmoor showroom in {city} is open Tuesday to Sunday, "
                            f"10am to 7pm. Showroom purchases follow the same returns and trial policy as online orders."))
        docs.append(Doc(f"states/{code.lower()}.md", f"State addendum: {name}", {"audience": "retail", "region": f"US-{code}",
                                                                                   "status": "current", "kind": "addendum"}, secs))
    return docs


CATEGORY_TEXT = {
    "mattress": dict(trial=f"Covered by the {CORE['trial']}-night sleep trial: keep it at least {CORE['trial_min']} nights, then return or exchange it.",
                     returns="Returned only through the sleep trial, never as a standard return.", warranty=f"{CORE['w_mattress']}-year warranty from delivery."),
    "topper": dict(trial="Not covered by the sleep trial; toppers follow the standard return window.",
                   returns="Standard return window applies.", warranty=f"{CORE['w_topper']}-year warranty from delivery."),
    "pillow": dict(trial="Not covered by the sleep trial.", returns="Returnable only unopened, in the sealed packaging, within the standard window.",
                   warranty=f"{CORE['w_pillow']}-year warranty against seam failure and loss of filling."),
    "bedding": dict(trial="Not covered by the sleep trial.", returns="Returnable opened if clean and undamaged, within the standard window.",
                    warranty=f"{CORE['w_pillow']}-year warranty against seam failure and loss of filling."),
    "frame": dict(trial="Not covered by the sleep trial.", returns=f"Standard return window; Standard members pay a ${CORE['bulky_fee']} pickup fee.",
                  warranty=f"{CORE['w_frame']}-year warranty covering broken slats, welds and (adjustable bases) motors."),
    "accessory": dict(trial="Not covered by the sleep trial.", returns="Standard return window applies.", warranty="No warranty."),
}
MATERIALS = {
    "mattress": ["CertiPUR-US certified foams", "individually wrapped steel coils", "a cooling knit cover", "a reinforced edge"],
    "topper": ["gel-infused memory foam", "a removable, machine-washable cover", "non-slip base"],
    "pillow": ["100% cotton shell", "shredded memory foam or microfiber fill", "a zipper to adjust the fill"],
    "bedding": ["long-staple cotton", "OEKO-TEX certified dyes", "double-stitched hems"],
    "frame": ["kiln-dried hardwood", "steel center support", "felt-lined slats"],
    "accessory": ["mulberry silk or cotton", "an adjustable strap"],
}


def products(p: Phrase, catalog: dict) -> list[Doc]:
    docs = []
    for prod in catalog.values():
        cat, name = prod["category"], prod["name"]
        s = slug(name)
        opts: dict[str, set] = {}
        for v in prod["variants"].values():
            for k, val in v["options"].items():
                opts.setdefault(k, set()).add(str(val))
        opt_text = "; ".join(f"{k}: {', '.join(sorted(vals))}" for k, vals in opts.items())
        ct = CATEGORY_TEXT[cat]
        mats = ", ".join(MATERIALS[cat])
        secs = [
            Sec(f"pp-{s}-overview", f"{name}: overview", f"{prod['description']} Available options: {opt_text}."),
            Sec(f"pp-{s}-materials", f"{name}: materials", f"Made with {mats}."),
            Sec(f"pp-{s}-options", f"{name}: sizes and options", f"Options: {opt_text}. Availability and prices are shown in the live catalog."),
            Sec(f"pp-{s}-care", f"{name}: care", p.pick([
                "Spot clean with mild soap and cold water. Do not dry clean.", "Machine wash cold on a gentle cycle and tumble dry low.",
                "Wipe with a damp cloth. Keep away from direct heat.", "Use a waterproof protector and rotate head to foot every 3 to 6 months."])
                if cat != "mattress" else "Use a waterproof protector to keep the warranty valid against stains. Rotate every 3 to 6 months; do not flip."),
            Sec(f"pp-{s}-warranty", f"{name}: warranty", ct["warranty"] + " Photos of the defect are needed for any claim."),
            Sec(f"pp-{s}-trial", f"{name}: sleep trial", ct["trial"]),
            Sec(f"pp-{s}-returns", f"{name}: returns", ct["returns"] + " Final sale variants cannot be returned for change of mind."),
            Sec(f"pp-{s}-delivery", f"{name}: delivery", (f"Ships compressed in a box by standard shipping, or set up in your room with white glove delivery "
                f"(${CORE['wg_fee']})." if prod["bulky"] else "Ships by standard or express shipping.")
                + f" Standard shipping is free on orders of ${CORE['free_over']} or more."),
            Sec(f"pp-{s}-faq-1", f"{name}: is it right for me?", p.pick([
                "Most customers choose based on sleep position; see the firmness guide.", "It suits most sleepers; the trial or return window lets you decide at home.",
                "Check the size guide before ordering; sizes follow the standard US bed sizes."])),
            Sec(f"pp-{s}-faq-2", f"{name}: what if it arrives damaged?", f"Report damage within {CORE['damage_days']} days of delivery with a photo, "
                "and choose a free replacement or a refund."),
        ]
        secs += [  # product-specific FAQs that repeat general rules in product terms
            Sec(f"pp-{s}-faq-trial", f"Does the {name} have a sleep trial?", ct["trial"]),
            Sec(f"pp-{s}-faq-warranty", f"How long is the warranty on the {name}?", ct["warranty"]),
            Sec(f"pp-{s}-faq-return", f"Can I return the {name}?", ct["returns"]),
            Sec(f"pp-{s}-faq-finalsale", f"Is the {name} ever final sale?", "Some clearance variants are marked final sale on the product page; those "
                "can't be returned for change of mind." if cat != "mattress" else "Mattresses are never sold as final sale."),
        ]
        for v in prod["variants"].values():  # a spec sheet per variant: many near-identical pages
            o = ", ".join(str(x) for x in v["options"].values())
            secs.append(Sec(f"pp-{s}-{v['item_id']}", f"{name} ({o}): specifications", f"Item {v['item_id']}. Options: {o}. "
                            + p.pick(["Ships within 2 business days.", "Ships within 3 to 5 business days.", "Made to order; ships in 7 to 10 business days."])
                            + (" Final sale (clearance) variant: no change-of-mind returns." if v["final_sale"] else "")))
        if cat in ("mattress", "frame"):
            secs.append(Sec(f"pp-{s}-compat", f"{name}: compatibility", "Works on any solid or slatted base with slats no more than 3 inches apart. "
                            "Box springs are not needed." if cat == "mattress" else "Fits standard US mattress sizes; no box spring needed."))
        docs.append(Doc(f"products/{s}.md", f"Product guide: {name}", {"audience": "retail", "region": "US", "status": "current",
                                                                         "kind": "product"}, secs))
    return docs


CARRIERS = ["UPS", "FedEx", "USPS", "Driftmoor Home Delivery"]
CARRIER_TOPICS = [
    ("tracking", "tracking updates", "Tracking updates within 24 hours of the label scan. Look up the tracking number on the carrier portal before replying."),
    ("damage", "damage claims", "File the claim in the carrier portal with photos within 5 days of the customer's report, then report the damage in the order."),
    ("lost", "lost package claims", "Open a trace after 7 days without a scan; the carrier answers within 3 to 8 business days."),
    ("intercept", "address changes after shipping", "Address intercepts are not offered to customers. Support never changes an address after shipping."),
    ("signature", "signature requirements", "Orders over $1,000 need an adult signature. Customers can't waive it."),
    ("weather", "weather delays", "During carrier weather alerts, delays do not count until the carrier lifts the alert."),
    ("holiday", "holiday cut-off dates", "Holiday cut-off dates are published each November in the service notices."),
    ("returns", "return labels", "Prepaid return labels expire after 30 days. Reissue once; after that, escalate."),
]


def carriers(p: Phrase) -> list[Doc]:
    docs = []
    for c in CARRIERS:
        cs = slug(c)
        secs = [Sec(f"carrier-{cs}-{t}", f"{c}: {title}", text + p.maybe(f" {c} support line hours: 8am to 8pm Eastern.", 0.4))
                for t, title, text in CARRIER_TOPICS]
        docs.append(Doc(f"carriers/{cs}.md", f"Carrier procedures: {c}", {"audience": "internal", "region": "US", "status": "current",
                                                                          "kind": "sop"}, secs))
    return docs


PROMO_FAMILIES = [
    ("SLEEPWELL", [5, 10, 15, 20], "percent", "orders of $200 or more"),
    ("HOLIDAY", [100, 150, 200, 250], "fixed", "orders that include a mattress of $1,000 or more"),
    ("WELCOME", [10, 15, 20], "percent", "a customer's first order"),
    ("SUMMER", [15, 20, 25], "percent", "all orders"),
    ("SPRING", [10, 15], "percent", "all orders"),
    ("BFCM", [20, 25, 30], "percent", "all orders"),
    ("CYBER", [25, 30], "percent", "bedding only"),
    ("PILLOWPAIR", [None], "bundle", "two pillows of the same model"),
    ("SHEETS", [15, 20], "percent", "sheet sets"),
    ("KIDS", [10], "percent", "the Driftmoor Kids Foam mattress"),
    ("FRAME", [100, 150], "fixed", "bed frames and adjustable bases"),
    ("STUDENT", [15], "percent", "verified students"),
    ("MILITARY", [15], "percent", "verified service members and veterans"),
    ("NURSE", [15], "percent", "verified nurses"),
    ("TEACHER", [10], "percent", "verified teachers"),
    ("REFER", [25, 50], "fixed", "orders from a referral link"),
    ("LABORDAY", [20], "percent", "all orders"),
    ("MEMORIAL", [20], "percent", "all orders"),
    ("NEWYEAR", [15], "percent", "all orders"),
]
CURRENT = {"SLEEPWELL10": ("2026-01-01", "2026-12-31"), "HOLIDAY150": ("2026-11-20", "2026-12-31"),
           "WELCOME15": ("2020-01-01", None), "SUMMER20": ("2026-06-01", "2026-08-31")}


def promos(p: Phrase) -> list[Doc]:
    secs = []
    for fam, values, kind, scope in PROMO_FAMILIES:
        for v in values:
            for variant in (["", "-VIP", "-TRADE"] if fam == "SLEEPWELL" and v == 10 else [""]):
                code = f"{fam}{v if v else ''}{variant}" if fam != "PILLOWPAIR" else "PILLOWPAIR"
                if code in CURRENT:
                    start, end = CURRENT[code]
                else:
                    y = p.pick([2024, 2025, 2026])
                    start = date(y, p.pick(range(1, 12)), 1)
                    end = start + timedelta(days=p.pick([14, 30, 45, 61, 90]))
                    if end >= date(2026, 12, 20) and p.r.random() < 0.7:
                        end = date(2026, 12, 20) - timedelta(days=p.pick(range(10, 200)))
                        start = end - timedelta(days=30)
                    start, end = start.isoformat(), end.isoformat()
                status = "active" if end is None or end >= "2026-12-20" and start <= "2026-12-20" else (
                    "scheduled" if start > "2026-12-20" else "expired")
                off = {"percent": f"{v}% off", "fixed": f"${v} off", "bundle": "the second pillow free"}[kind]
                who = "Driftmoor Trade accounts only" if variant == "-TRADE" else "Elite loyalty members only" if variant == "-VIP" else scope
                text = (f"{off} for {who}. Valid {start} to {end or 'no end date'} (status: {status}). "
                        "Not combinable with other codes, and never applies to final sale items.")
                secs.append(Sec(f"promo-{code.lower()}", f"Promo code {code}", text))
    for fam, values, kind, scope in PROMO_FAMILIES:  # last years' editions: the strongest lookalikes
        for year in (2024, 2025):
            v = values[0] if fam != "HOLIDAY" else 150
            code = f"{fam}{v if v else ''}-{year}"
            off = {"percent": f"{v}% off", "fixed": f"${v} off", "bundle": "the second pillow free"}[kind]
            start = f"{year}-{p.pick(['01', '03', '05', '07', '09', '11'])}-01"
            end = f"{year}-{p.pick(['02', '04', '06', '08', '10', '12'])}-28"
            secs.append(Sec(f"promo-{code.lower()}", f"Promo code {code}",
                            f"{off} for {scope}. Valid {start} to {end} (status: expired). Codes from past years can't be "
                            "applied to new orders or refunded as a promo adjustment."))
    return [Doc("promotions/archive.md", "Promotions archive", {"audience": "retail", "region": "US", "status": "current", "kind": "promo"}, secs)]


def build(p: Phrase, catalog_path: Path) -> list[Doc]:
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))["products"]
    return states(p) + products(p, catalog) + carriers(p) + promos(p)
