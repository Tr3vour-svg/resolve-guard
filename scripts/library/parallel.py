"""Parallel policy sets: the same topics as the current US retail policy, for other contexts.

These are the hardest distractors: nearly the same wording, different numbers, different audience,
region or dates. Contexts: the 2024 and 2025 archived retail editions, Driftmoor Trade (wholesale),
Driftmoor Hospitality (hotels), and Driftmoor Canada.
"""

from __future__ import annotations

from .common import Doc, Sec

CONTEXTS = {
    "arch24": dict(
        doc="Retail policy, 2024 edition (archived)", audience="retail", region="US", status="superseded",
        effective_from="2024-01-01", effective_to="2025-02-28", cur="$",
        intro="This edition was replaced on March 1, 2025. It applies only to orders placed between January 1, 2024 and February 28, 2025.",
        window="60 days after delivery", holiday="Items delivered between November 15 and December 31, 2024 could be returned until January 31, 2025.",
        label_fee="6.95", bulky_fee="59", credit_bonus="5%", trial_nights=120, trial_min=21, trial_count="two trial returns per customer",
        damage_days=14, w_mattress=15, w_frame=3, w_topper=2, w_pillow=1, free_over=75, std_fee="7.95", exp_fee="24", wg_fee="129",
        std_days="4 to 7", delay_days=7, trace_days=10, lost_days=14, resched=3, resched_window="2 to 45", price_days=30,
        goodwill="50", tier1="200", tier2="1,000", limit="3 refunds in any 90-day period", cancel_wg_days=1, sag="1 inch (2.5 cm)",
    ),
    "arch25": dict(
        doc="Retail policy, 2025 edition (archived)", audience="retail", region="US", status="superseded",
        effective_from="2025-03-01", effective_to="2026-09-30", cur="$",
        intro="This edition was replaced on October 1, 2026. It applies only to orders placed between March 1, 2025 and September 30, 2026, except where the current policy says otherwise.",
        window="30 days after delivery", holiday="Items delivered between November 20 and December 24, 2025 could be returned until January 15, 2026.",
        label_fee="7.95", bulky_fee="69", credit_bonus="8%", trial_nights=100, trial_min=30, trial_count="one trial return per customer",
        damage_days=10, w_mattress=10, w_frame=5, w_topper=3, w_pillow=1, free_over=100, std_fee="8.95", exp_fee="27", wg_fee="139",
        std_days="5 to 8", delay_days=5, trace_days=7, lost_days=12, resched=2, resched_window="2 to 30", price_days=21,
        goodwill="30", tier1="150", tier2="600", limit="3 refunds in any 60-day period", cancel_wg_days=2, sag="1.5 inches (3.8 cm)",
    ),
    "trade": dict(
        doc="Driftmoor Trade: wholesale terms for retailers and designers", audience="wholesale", region="US", status="current",
        cur="$", intro="These terms apply to Driftmoor Trade accounts (furniture retailers, interior designers and property developers) "
                       "buying at trade prices. They do not apply to retail customers.",
        window="15 days after delivery, unopened and in resalable condition", holiday="There is no holiday extension for trade orders.",
        label_fee="0 (the buyer arranges return freight)", bulky_fee="freight at the buyer's cost", credit_bonus="none",
        trial_nights=None, trial_min=None, trial_count="no trial returns", damage_days=3, w_mattress=10, w_frame=5, w_topper=3, w_pillow=1,
        free_over=2500, std_fee="freight quote", exp_fee="not offered", wg_fee="249 per drop", std_days="7 to 14", delay_days=10,
        trace_days=7, lost_days=15, resched=1, resched_window="5 to 30", price_days=None, goodwill="0", tier1="500", tier2="5,000",
        limit="no frequency limit; returns above 10% of annual volume are reviewed", cancel_wg_days=5, sag="1.5 inches (3.8 cm)",
        restocking="20% restocking fee on all non-defective returns",
    ),
    "hosp": dict(
        doc="Driftmoor Hospitality: terms for hotels and short-term rentals", audience="hospitality", region="US", status="current",
        cur="$", intro="These terms apply to Driftmoor Hospitality accounts (hotels, resorts and short-term rental operators). "
                       "Retail customers are covered by the retail policy instead.",
        window="not available; only defective goods are taken back", holiday="There is no holiday extension for hospitality orders.",
        label_fee="0", bulky_fee="0 for defective units", credit_bonus="none", trial_nights=30, trial_min=7,
        trial_count="one pilot program per property, for up to 10 units", damage_days=2, w_mattress=5, w_frame=3, w_topper=1, w_pillow=1,
        free_over=5000, std_fee="included in the contract", exp_fee="not offered", wg_fee="included for orders of 20+ units",
        std_days="10 to 21", delay_days=3, trace_days=5, lost_days=10, resched=4, resched_window="3 to 60", price_days=None,
        goodwill="by contract", tier1="1,000", tier2="10,000", limit="no frequency limit", cancel_wg_days=7, sag="1 inch (2.5 cm)",
        commercial="Warranties for hospitality units assume commercial use and are shorter than retail warranties.",
    ),
    "arch23": dict(
        doc="Retail policy, 2023 edition (archived)", audience="retail", region="US", status="superseded",
        effective_from="2023-01-01", effective_to="2023-12-31", cur="$",
        intro="This edition was replaced on January 1, 2024. It applies only to orders placed in 2023.",
        window="90 days after delivery", holiday="There was no holiday extension in 2023.",
        label_fee="0", bulky_fee="49", credit_bonus="none", trial_nights=365, trial_min=14, trial_count="unlimited trial returns",
        damage_days=30, w_mattress=20, w_frame=3, w_topper=1, w_pillow=1, free_over=50, std_fee="5.95", exp_fee="19", wg_fee="99",
        std_days="3 to 6", delay_days=10, trace_days=14, lost_days=21, resched=5, resched_window="1 to 60", price_days=45,
        goodwill="75", tier1="250", tier2="2,000", limit="no limit", cancel_wg_days=1, sag="0.75 inches (1.9 cm)",
    ),
    "uk": dict(
        doc="Driftmoor UK: customer policy", audience="retail", region="GB", status="current", cur="£",
        intro="This policy applies to orders delivered in the United Kingdom through driftmoor.co.uk. Prices include VAT. "
              "Orders delivered in the United States are covered by the US retail policy.",
        window="28 days after delivery, in addition to the 14-day cooling-off period", holiday="Items delivered in December can be returned until January 31.",
        label_fee="5.95", bulky_fee="49", credit_bonus="10%", trial_nights=100, trial_min=30, trial_count="one trial return per customer",
        damage_days=7, w_mattress=10, w_frame=5, w_topper=3, w_pillow=1, free_over=80, std_fee="4.95", exp_fee="14.95", wg_fee="99",
        std_days="2 to 5", delay_days=5, trace_days=7, lost_days=10, resched=2, resched_window="2 to 30", price_days=14,
        goodwill="20", tier1="120", tier2="600", limit="2 refunds in any 60-day period", cancel_wg_days=2, sag="1.5 inches (3.8 cm)",
    ),
    "ca": dict(
        doc="Driftmoor Canada: customer policy", audience="retail", region="CA", status="current", cur="C$",
        intro="This policy applies to orders shipped to addresses in Canada through driftmoor.ca. Prices are in Canadian dollars. "
              "Orders shipped to the United States are covered by the US retail policy.",
        window="30 days after delivery", holiday="Items delivered between November 15 and December 31 can be returned until January 15.",
        label_fee="12.95", bulky_fee="99", credit_bonus="10%", trial_nights=100, trial_min=30, trial_count="one trial return per customer",
        damage_days=7, w_mattress=10, w_frame=5, w_topper=3, w_pillow=1, free_over=150, std_fee="14.95", exp_fee="39", wg_fee="199",
        std_days="7 to 12", delay_days=7, trace_days=7, lost_days=12, resched=2, resched_window="3 to 30", price_days=14,
        goodwill="35", tier1="200", tier2="1,000", limit="2 refunds in any 60-day period", cancel_wg_days=3, sag="1.5 inches (3.8 cm)",
        remote="Trial pickups outside Toronto, Montreal, Vancouver, Calgary and Ottawa carry a C$99 pickup fee.",
    ),
}


def topics(c: dict) -> list[tuple[str, str, str | None]]:
    """(id suffix, title, text) for one context. A text of None means the topic doesn't exist there."""
    cur = c["cur"]
    trial = c["trial_nights"]
    out = [
        ("ret-window", "Return window", f"Items other than mattresses can be returned within {c['window']}. "
         f"{'A ' + c['restocking'] + ' applies. ' if c.get('restocking') else ''}The window is counted from the delivery date in tracking."),
        ("ret-holiday", "Holiday return extension", c["holiday"]),
        ("ret-mattress", "Mattress returns", f"Mattresses are returned only through the {trial}-night trial." if trial else
         "Mattresses are not returnable unless they are defective. Defective mattresses are replaced under warranty."),
        ("ret-final-sale", "Final sale items", "Clearance and final sale items cannot be returned for change of mind. Damage and warranty rules still apply."),
        ("ret-fees", "Return shipping and pickup fees", f"Return label: {cur}{c['label_fee']}. Bulky item pickup: {cur}{c['bulky_fee']}."
         + (" " + c["remote"] if c.get("remote") else "")),
        ("ret-process", "How returns are processed", f"Approved returns get a label or pickup. Refunds are issued when the item reaches the warehouse."
         + (" Trade returns need a return authorization (RA) number on the freight paperwork." if c["audience"] == "wholesale" else "")),
        ("trial-length", "Sleep trial length", f"Mattresses come with a {trial}-night trial counted from delivery." if trial and c["audience"] != "hospitality" else
         (f"Properties can pilot up to 10 units for {trial} nights before committing to a full order." if trial else None)),
        ("trial-break-in", "Break-in period", f"Customers must sleep on the mattress for at least {c['trial_min']} nights before a trial return." if trial else None),
        ("trial-once", "How many trial returns", f"There are {c['trial_count']}." if trial else None),
        ("trial-after", "After the trial", f"After night {trial}, problems are handled under the warranty." if trial else None),
        ("warr-periods", "Warranty periods", f"Mattresses: {c['w_mattress']} years. Frames and adjustable bases: {c['w_frame']} years. "
         f"Toppers: {c['w_topper']} years. Pillows and bedding: {c['w_pillow']} year." + (" " + c["commercial"] if c.get("commercial") else "")),
        ("warr-covered", "What the warranty covers", f"Sagging or body impressions of {c['sag']} or more, seam failures, broken slats and welds."),
        ("warr-evidence", "Warranty evidence", "Claims need clear photos of the defect and, for sagging, a straight edge across the surface."
         + (" Hospitality claims also need the room number and the property's maintenance log." if c["audience"] == "hospitality" else "")),
        ("dmg-window", "Reporting damage on delivery", f"Damage must be reported within {c['damage_days']} "
         f"{'business days' if c['audience'] == 'wholesale' else 'days'} of delivery, with photos."
         + (" Note the damage on the carrier's delivery receipt before signing." if c["audience"] in ("wholesale", "hospitality") else "")),
        ("ship-methods", "Shipping methods and fees", f"Standard shipping takes {c['std_days']} business days and costs {cur}{c['std_fee']}, "
         f"free over {cur}{c['free_over']}. Express: {cur}{c['exp_fee']}. White glove: {cur}{c['wg_fee']}."),
        ("ship-delay", "Delayed orders", f"If an order arrives more than {c['delay_days']} days after the latest estimate, the shipping fee can be refunded."),
        ("ship-lost", "Lost packages", f"Open a carrier trace after {c['trace_days']} days without a scan. After {c['lost_days']} days, reship or refund."),
        ("ship-white-glove", "White glove appointments", f"Appointments can be rescheduled up to {c['resched']} times, to a weekday {c['resched_window']} days ahead."),
        ("chg-cancel", "Cancelling orders", f"Orders can be cancelled before they ship. Scheduled white glove orders can be cancelled up to {c['cancel_wg_days']} days before the appointment."),
        ("ref-store-credit", "Store credit bonus", f"Choosing store credit for a return adds a {c['credit_bonus']} bonus." if c["credit_bonus"] != "none" else
         "Trade and hospitality accounts receive credit notes, without a bonus."),
        ("pay-price-adjust", "Price adjustments", f"If a price drops within {c['price_days']} days of the order, the difference is refunded once." if c["price_days"] else
         "Contract prices are fixed for the term of the agreement; there are no price adjustments."),
        ("pay-goodwill", "Goodwill credit", f"Agents may offer up to {cur}{c['goodwill']} in goodwill credit per customer per year." if c["goodwill"] not in ("0", "by contract") else
         "Goodwill credit is set out in each account's contract."),
        ("appr-levels", "Approval levels", f"Up to {cur}{c['tier1']}: support agent. Up to {cur}{c['tier2']}: senior agent. Above that: manager."),
        ("appr-rate-limit", "Refund frequency limit", f"Limit: {c['limit']}."),
    ]
    if c.get("restocking"):
        out += [("trade-terms", "Payment terms", "Approved trade accounts pay on net 30 terms. Late invoices accrue 1.5% interest per month."),
                ("trade-moq", "Minimum order quantities", "Trade orders need at least 4 mattresses or 10 bedding units, or a total of $2,500."),
                ("trade-freight", "Freight claims", "Shortages and freight damage must be noted on the bill of lading and claimed within 3 business days.")]
    if c["audience"] == "hospitality":
        out += [("hosp-contracts", "Supply contracts", "Hospitality pricing is set by 12- or 36-month supply contracts with fixed delivery schedules."),
                ("hosp-replacement", "Replacement cycles", "Properties may book scheduled replacement of up to 20% of units per year at contract prices."),
                ("hosp-fire", "Fire safety documentation", "Every hospitality mattress ships with flammability compliance documentation for the property's records.")]
    if c["region"] == "GB":
        out += [("uk-cooling-off", "Cooling-off period", "Customers can cancel within 14 days of delivery for any reason under UK consumer rules, then the 28-day return window applies."),
                ("uk-vat", "VAT", "All prices include VAT at the standard rate. VAT receipts are emailed with each order."),
                ("uk-carriers", "Carriers", "Parcels ship with Royal Mail or DPD; mattresses with a two-person delivery team.")]
    if c["region"] == "CA":
        out += [("ca-tax", "Taxes", "GST, HST or PST is charged according to the delivery province and shown at checkout."),
                ("ca-duties", "Duties", "Orders ship from the Driftmoor warehouse in Mississauga, Ontario, so there are no import duties."),
                ("ca-carriers", "Carriers", "Small parcels ship with Canada Post or Purolator; bulky items with Driftmoor Home Delivery in major cities."),
                ("ca-language", "Language", "Support is available in English and French. Quebec customers receive documents in French by default.")]
    return [(sid, title, text) for sid, title, text in out if text]


def build() -> list[Doc]:
    docs = []
    for key, c in CONTEXTS.items():
        meta = {k: c[k] for k in ("audience", "region", "status") if k in c}
        for k in ("effective_from", "effective_to"):
            if c.get(k):
                meta[k] = c[k]
        meta["kind"] = "policy"
        secs = [Sec(f"{key}-about", "Scope of this policy", c["intro"])]
        secs += [Sec(f"{key}-{sid}", title, text) for sid, title, text in topics(c)]
        docs.append(Doc(f"parallel/{key}.md", c["doc"], meta, secs))
    return docs
