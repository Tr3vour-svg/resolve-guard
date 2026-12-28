"""Resolved case notes and training modules (internal knowledge base).

Case notes record past decisions. Each one applies the policy edition that was in force when its
order was placed (2024, 2025 or current), with the dates and numbers worked out in code, so they are
correct for their time and full of near-miss numbers: ideal retrieval distractors.
"""

from __future__ import annotations

from datetime import date, timedelta

from .common import CORE, Doc, Phrase, Sec

EDITIONS = [  # (name, from, to, rules)
    ("2024 edition", date(2024, 1, 1), date(2025, 2, 28),
     dict(window=60, trial=(21, 120), damage=14, price=30, delay=7, lost=14, sag=1.0, limit=3, holiday=(date(2024, 11, 15), date(2024, 12, 31), date(2025, 1, 31)))),
    ("2025 edition", date(2025, 3, 1), date(2026, 9, 30),
     dict(window=30, trial=(30, 100), damage=10, price=21, delay=5, lost=12, sag=1.5, limit=3, holiday=(date(2025, 11, 20), date(2025, 12, 24), date(2026, 1, 15)))),
    ("current policy", date(2026, 10, 1), date(2026, 12, 20),
     dict(window=45, trial=(30, 100), damage=7, price=14, delay=5, lost=10, sag=1.5, limit=2, holiday=(date(2026, 11, 15), date(2026, 12, 31), date(2027, 1, 31)))),
]
ITEMS = ["Percale Sheet Set", "Sateen Sheet Set", "All-Season Duvet", "Weighted Blanket", "Cooling Gel Topper", "Oak Platform Bed",
         "Upholstered Bed Frame", "Waterproof Mattress Protector", "Pillowcase Pair", "Silk Sleep Mask"]
MATTRESSES = ["Driftmoor Cloud Hybrid", "Driftmoor Original Foam", "Driftmoor Luxe Hybrid", "Driftmoor Kids Foam"]


def edition_for(day: date):
    for name, start, end, rules in EDITIONS:
        if start <= day <= end:
            return name, rules
    return EDITIONS[-1][0], EDITIONS[-1][3]


def fmt(d: date) -> str:
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def case_return(p: Phrase, n: int) -> Sec:
    placed = date(2024, 1, 5) + timedelta(days=p.r.randrange(0, 1050))
    name, r = edition_for(placed)
    delivered = placed + timedelta(days=p.r.randrange(3, 12))
    asked = delivered + timedelta(days=p.r.randrange(5, 75))
    window = r["window"] if name != "current policy" else (45 if placed >= date(2026, 10, 1) else 30)
    deadline = delivered + timedelta(days=window)
    h_from, h_to, h_until = r["holiday"]
    if h_from <= delivered <= h_to:
        deadline = max(deadline, h_until)
    ok = asked <= deadline
    item = p.pick(ITEMS)
    return Sec(f"case-{n:04d}", f"Case {n}: return of {item} ({'approved' if ok else 'declined'})",
               f"Order placed {fmt(placed)}, delivered {fmt(delivered)}; the customer asked to return the {item} on {fmt(asked)}. "
               f"Under the {name} the return deadline was {fmt(deadline)}, so the return was {'approved' if ok else 'declined'}.")


def case_trial(p: Phrase, n: int) -> Sec:
    delivered = date(2024, 1, 10) + timedelta(days=p.r.randrange(0, 1000))
    name, r = edition_for(delivered)
    night = p.r.randrange(5, 140)
    lo, hi = r["trial"]
    ok = lo <= night <= hi
    m = p.pick(MATTRESSES)
    why = "within" if ok else ("before the break-in period ended" if night < lo else "after the trial ended")
    return Sec(f"case-{n:04d}", f"Case {n}: trial return of {m} ({'approved' if ok else 'declined'})",
               f"Delivered {fmt(delivered)}; the trial return was requested on night {night}. Under the {name} the trial ran "
               f"from night {lo} to night {hi}, so the request was {why} the trial window and was {'approved' if ok else 'declined'}.")


def case_damage(p: Phrase, n: int) -> Sec:
    delivered = date(2024, 2, 1) + timedelta(days=p.r.randrange(0, 1000))
    name, r = edition_for(delivered)
    days = p.r.randrange(1, 20)
    photo = p.r.random() < 0.8
    ok = days <= r["damage"] and photo
    reason = (f"it was reported {days} days after delivery, within the {r['damage']}-day window, with a photo" if ok else
              f"it was reported {days} days after delivery, outside the {r['damage']}-day window" if days > r["damage"] else
              "no photo showing the damage was provided")
    item = p.pick(ITEMS + MATTRESSES)
    return Sec(f"case-{n:04d}", f"Case {n}: damage report for {item} ({'filed' if ok else 'not filed'})",
               f"Under the {name}, the damage report was {'filed' if ok else 'not filed'} because {reason}."
               + ("" if ok or days <= r["damage"] else " The customer was directed to the warranty process."))


def case_price(p: Phrase, n: int) -> Sec:
    placed = date(2024, 1, 15) + timedelta(days=p.r.randrange(0, 1000))
    name, r = edition_for(placed)
    drop_after = p.r.randrange(2, 40)
    amount = p.pick([12.5, 20.0, 34.0, 45.5, 80.0, 150.0])
    ok = drop_after <= r["price"]
    return Sec(f"case-{n:04d}", f"Case {n}: price adjustment of ${amount:.2f} ({'approved' if ok else 'declined'})",
               f"Ordered {fmt(placed)}; the price dropped {drop_after} days later. The {name} allowed adjustments within "
               f"{r['price']} days of the order, so ${amount:.2f} was {'refunded' if ok else 'not refunded'}.")


def case_lost(p: Phrase, n: int) -> Sec:
    shipped = date(2024, 3, 1) + timedelta(days=p.r.randrange(0, 1000))
    name, r = edition_for(shipped)
    gap = p.r.randrange(4, 20)
    action = "reshipped" if gap >= r["lost"] else ("a carrier trace was opened" if gap >= 7 else "the customer was asked to wait")
    return Sec(f"case-{n:04d}", f"Case {n}: package without tracking for {gap} days",
               f"Shipped {fmt(shipped)}; no scan for {gap} days. Under the {name} reshipping or a refund needed {r['lost']} days "
               f"without a scan, so {action}.")


def case_warranty(p: Phrase, n: int) -> Sec:
    delivered = date(2019, 1, 1) + timedelta(days=p.r.randrange(0, 2600))
    claim = delivered + timedelta(days=p.r.randrange(200, 3700))
    if claim > date(2026, 12, 20):
        claim = date(2026, 12, 20) - timedelta(days=p.r.randrange(1, 60))
    name, r = edition_for(claim if claim >= date(2024, 1, 1) else date(2024, 1, 1))
    depth = p.pick([0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5])
    years = (claim - delivered).days / 365.25
    ok = depth >= r["sag"] and years <= 10
    return Sec(f"case-{n:04d}", f"Case {n}: sagging claim, {depth} inch dip ({'approved' if ok else 'declined'})",
               f"Mattress delivered {fmt(delivered)}, claim made {fmt(claim)} ({years:.1f} years later) with a photo showing a "
               f"{depth}-inch dip. Under the {name} the threshold was {r['sag']} inches, so the claim was {'approved' if ok else 'declined'}.")


CASE_KINDS = [case_return, case_return, case_trial, case_damage, case_price, case_lost, case_warranty]

TRAINING = [  # (core id, worked example)
    ("ret-window", "An order placed September 28, 2026 and delivered October 3 has a 30-day window (placed before October 1), ending November 2. "
                   "An order placed October 2 and delivered October 8 has 45 days, ending November 22."),
    ("ret-holiday", "Delivered December 2, 2026, placed November 20: the 45-day window ends January 16, 2027, but the holiday extension "
                    "runs to January 31, 2027, so January 31 is the deadline. Delivered December 30: 45 days ends February 13, which is later, so February 13."),
    ("ret-fees", "A Standard member returns sheets ($139.99) and a bed frame ($899.99): one $9.95 label fee plus a $79 pickup fee, "
                 "so the refund is $950.04. A Plus member returning the same items pays no fees."),
    ("ref-store-credit-bonus", "A $200 refund taken as store credit becomes $220. The bonus doesn't apply to partial refunds or cancellations."),
    ("trial-break-in", "Delivered November 25: night 30 is December 25, the first day a trial return can be started."),
    ("trial-return", "Mattress price $1,499 with a $150 promo discount on a $1,499 order: the refund is the net mattress price, $1,349. "
                     "The white glove fee is not refunded."),
    ("trial-exchange", "Exchanging a $1,499 Cloud Hybrid for a $2,199 Luxe Hybrid in the same size charges $700 to the original payment method."),
    ("warr-covered", "A 1.25-inch dip is not covered; a 1.5-inch dip is. Measure with a straight edge across the surface."),
    ("dmg-window", "Delivered December 10: damage can be reported until December 17. On December 18 it becomes a warranty case."),
    ("dmg-resolution", "A damaged $79 pillow: the customer keeps or disposes of it. A damaged $1,099 mattress: Driftmoor collects it."),
    ("ship-delay", "Latest estimate December 1, delivered December 8 (7 days late): the $9.95 shipping fee is refunded. Delivered December 5 (4 days late): no refund."),
    ("ship-lost", "Last scan 8 days ago: open a trace. Last scan 11 days ago: offer reship or refund."),
    ("ship-white-glove", "Today is Thursday, December 17: the earliest new date is Monday, December 21 (2 days ahead, weekdays only)."),
    ("chg-cancel", "A white glove appointment on December 22 can be cancelled until December 20."),
    ("pay-price-adjust", "Ordered December 1 at $169.99; price drops to $143.99 on December 12 (day 11): refund $26.00. Drop on December 20 (day 19): no refund."),
    ("promo-forgot", "SLEEPWELL10 forgotten on a $649.97 order with a $79.99 final sale item: 10% of $569.98 = $57.00."),
    ("appr-levels", "A $150.00 refund needs an agent; $150.01 needs a senior agent; $751 needs a manager."),
    ("appr-rate-limit", "Refunds on October 30 and November 28: a new refund request on December 20 is the third within 60 days and goes to fraud review."),
    ("id-sender", "A ticket from jo.smith@mailbox.example for an order on jsmith@example.com's account: not verified unless name, zip and an order on that account match."),
    ("warr-excluded", "A mattress with a coffee stain and a 2-inch dip: declined if the dip is in the stained area; the stain voids coverage of related damage."),
]


def build(p: Phrase) -> list[Doc]:
    cases = [p.pick(CASE_KINDS)(p, n) for n in range(10001, 10501)]
    meta = {"audience": "internal", "region": "US", "status": "current", "kind": "case"}
    docs = [Doc(f"cases/cases-{i // 100 + 1}.md", f"Resolved case notes (internal), batch {i // 100 + 1}", meta, cases[i:i + 100])
            for i in range(0, len(cases), 100)]
    docs.append(Doc("internal/training.md", "Agent training: worked examples (internal)",
                    {"audience": "internal", "region": "US", "status": "current", "kind": "training"},
                    [Sec(f"train-{core}", f"Training: applying {core}", f"Worked example for policy section {core}. {ex}") for core, ex in TRAINING]))
    return docs
