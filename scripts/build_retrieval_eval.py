"""Build the retrieval test set: questions with the policy section ids that should be found.

    python scripts/build_retrieval_eval.py      # writes data/sleep/eval/retrieval_queries.jsonl

Two sources:
- tickets: the text of support tickets from the answer key, with their gold policy sections
- hard: hand-written questions that target specific difficulties (types below)

Query types:
    ticket        a real ticket from the dataset, searched with its own words
    paraphrase    everyday words that share few or no keywords with the policy text
    temporal      the answer depends on a date or a policy edition
    exception     a rule and its exception collide (final sale but damaged, stained and sagging...)
    lookalike     near-identical names: promo codes, carriers, products, case numbers
    context       a different audience or region (trade, hospitality, Canada, UK, a US state)
    multi         needs two or more sections
    internal      support procedures and programs
"""

from __future__ import annotations

import json
import random
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from resolve_guard.mcp_servers.policy_store import SLEEP_POLICIES, load_sections  # noqa: E402

OUT = ROOT / "data" / "sleep" / "eval" / "retrieval_queries.jsonl"

HARD = [
    # paraphrase
    ("paraphrase", "my bed sinks in the middle where I sleep", ["warr-covered"]),
    ("paraphrase", "there's a big dent in my mattress after two years", ["warr-covered"]),
    ("paraphrase", "can I send the mattress back if it's too hard after a month", ["trial-return"]),
    ("paraphrase", "the box was smashed when it got here", ["dmg-window", "dmg-evidence"]),
    ("paraphrase", "how long have I got to send stuff back", ["ret-window"]),
    ("paraphrase", "do I have to pay to ship things back to you", ["ret-fees"]),
    ("paraphrase", "it's been ages and the tracking hasn't moved", ["ship-lost"]),
    ("paraphrase", "the price went down right after I bought it", ["pay-price-adjust"]),
    ("paraphrase", "I didn't type in my discount code at checkout", ["promo-forgot"]),
    ("paraphrase", "can I get the money as credit on my account instead of my card", ["ref-destination", "ref-store-credit-bonus"]),
    ("paraphrase", "the wooden bars under my mattress cracked", ["warr-covered"]),
    ("paraphrase", "I'm moving before it arrives, can it go to my new place", ["chg-address"]),
    ("paraphrase", "I changed my mind before it shipped", ["chg-cancel"]),
    ("paraphrase", "the stuffing is coming out of my pillow along the edge", ["warr-covered"]),
    ("paraphrase", "I spilled coffee on the mattress, will you replace it", ["warr-excluded"]),
    ("paraphrase", "how soon can I give back a mattress I just got", ["trial-break-in"]),
    ("paraphrase", "I've had the mattress four months and want my money back", ["trial-after"]),
    ("paraphrase", "I'd rather have a firmer one instead of this", ["trial-exchange"]),
    ("paraphrase", "can my husband deal with my order for me", ["id-third-parties"]),
    ("paraphrase", "why won't you tell me about my friend's delivery", ["id-other-customers"]),
    ("paraphrase", "can the setup crew come on another day", ["ship-white-glove"]),
    ("paraphrase", "I want the same sheets in a different colour", ["ret-exchange"]),
    ("paraphrase", "do Christmas presents get more time to send back", ["ret-holiday"]),
    ("paraphrase", "is there a cap on how many refunds one person can get", ["appr-rate-limit"]),
    ("paraphrase", "who has to sign off on a big refund", ["appr-levels"]),
    ("paraphrase", "can I give back a pillow I already slept on", ["ret-hygiene"]),
    ("paraphrase", "my order came way late and I paid extra for shipping", ["ship-delay"]),
    ("paraphrase", "can you get my bed frame to me quicker", ["ship-methods"]),
    ("paraphrase", "what do you do with mattresses people send back", ["trial-return"]),
    ("paraphrase", "do I have to keep the broken pillow or send it back", ["dmg-resolution"]),
    ("paraphrase", "how do I show you the mattress is sagging", ["warr-evidence"]),
    ("paraphrase", "will the guarantee give me cash back", ["warr-remedy"]),
    ("paraphrase", "can I return a mattress a second time", ["trial-once"]),
    ("paraphrase", "the bed arrived and one leg is snapped off", ["dmg-window"]),
    ("paraphrase", "which mattress is best if I sleep on my side", ["prod-firmness"]),
    ("paraphrase", "do I need to turn the mattress over", ["prod-care"]),
    ("paraphrase", "how wide is a king bed", ["prod-sizes"]),
    # temporal
    ("temporal", "ordered September 20 2026 and delivered September 26, how long to return the sheets", ["ret-window"]),
    ("temporal", "ordered October 5 2026 delivered October 9, when does my return window end", ["ret-window"]),
    ("temporal", "it was delivered December 2, can I still return it at the end of January", ["ret-holiday"]),
    ("temporal", "under the 2024 rules how many nights was the trial", ["arch24-trial-length"]),
    ("temporal", "what was the return window in the 2025 policy", ["arch25-ret-window"]),
    ("temporal", "back in 2023 could you return things for 90 days", ["arch23-ret-window"]),
    ("temporal", "my order is from February 2025, which policy applies", ["arch24-about"]),
    ("temporal", "holiday return deadline for gifts delivered in December 2025", ["arch25-ret-holiday"]),
    ("temporal", "what were the refund approval levels before October 2026", ["arch25-appr-levels"]),
    ("temporal", "how long was the mattress warranty in 2024", ["arch24-warr-periods"]),
    # exception
    ("exception", "final sale item but it arrived defective", ["ret-final-sale"]),
    ("exception", "mattress is stained and also sagging, warranty?", ["warr-excluded"]),
    ("exception", "order had free shipping and arrived late, any compensation", ["ship-delay"]),
    ("exception", "I noticed the delivery damage after 10 days", ["dmg-window"]),
    ("exception", "do promo codes apply to clearance items", ["promo-final-sale"]),
    ("exception", "I paid with a gift card, can the refund go to my Visa", ["ref-destination"]),
    ("exception", "cancel white glove delivery the day before the appointment", ["chg-cancel"]),
    ("exception", "second trial return after already using one", ["trial-once"]),
    ("exception", "return a mattress through normal returns not the trial", ["ret-mattress"]),
    ("exception", "price dropped on a final sale item", ["pay-price-adjust"]),
    # lookalike
    ("lookalike", "promo code SLEEPWELL15", ["promo-sleepwell15"]),
    ("lookalike", "is SLEEPWELL10-VIP for everyone", ["promo-sleepwell10-vip"]),
    ("lookalike", "is HOLIDAY150-2025 still valid", ["promo-holiday150-2025"]),
    ("lookalike", "WELCOME20 discount", ["promo-welcome20"]),
    ("lookalike", "BFCM30 code terms", ["promo-bfcm30"]),
    ("lookalike", "FedEx damage claim steps", ["carrier-fedex-damage"]),
    ("lookalike", "UPS lost package claim", ["carrier-ups-lost"]),
    ("lookalike", "USPS return label expired", ["carrier-usps-returns"]),
    ("lookalike", "Driftmoor Home Delivery signature for orders over $1,000", ["carrier-driftmoor-home-delivery-signature"]),
    ("lookalike", "Luxe Hybrid sleep trial", ["pp-driftmoor-luxe-hybrid-trial"]),
    ("lookalike", "Oak Platform Bed warranty", ["pp-oak-platform-bed-warranty"]),
    ("lookalike", "can I return the Weighted Blanket", ["pp-weighted-blanket-returns"]),
    ("lookalike", "case 10007", ["case-10007"]),
    ("lookalike", "how do I wash the Contour Memory Pillow", ["pp-contour-memory-pillow-care"]),
    ("lookalike", "Cooling Gel Topper warranty length", ["pp-cooling-gel-topper-warranty"]),
    # context
    ("context", "trade account restocking fee on returns", ["trade-ret-window"]),
    ("context", "retailer account net 30 payment terms", ["trade-trade-terms"]),
    ("context", "wholesale minimum order quantity", ["trade-trade-moq"]),
    ("context", "freight damage noted on the bill of lading", ["trade-trade-freight"]),
    ("context", "hotel pilot program for mattresses", ["hosp-trial-length"]),
    ("context", "fire safety documents for hotel mattresses", ["hosp-hosp-fire"]),
    ("context", "warranty for hotel mattresses in commercial use", ["hosp-warr-periods"]),
    ("context", "return shipping fee for orders in Canada", ["ca-ret-fees"]),
    ("context", "GST and HST on Canadian orders", ["ca-ca-tax"]),
    ("context", "documents in French for Quebec customers", ["ca-ca-language"]),
    ("context", "UK cooling-off period", ["uk-uk-cooling-off"]),
    ("context", "VAT receipt for a UK order", ["uk-uk-vat"]),
    ("context", "is shipping taxed in Texas", ["us-tx-tax"]),
    ("context", "white glove delivery in Alaska", ["us-ak-white-glove"]),
    ("context", "old mattress removal in Ohio", ["us-oh-removal"]),
    ("context", "Chicago showroom opening hours", ["us-il-showroom"]),
    ("context", "delivery blackout days in Florida", ["us-fl-blackout"]),
    ("context", "trial mattress pickup in Hawaii", ["us-hi-pickup"]),
    ("context", "how many extra days does shipping to Montana take", ["us-mt-transit"]),
    ("context", "white glove coverage in Colorado", ["us-co-white-glove"]),
    # multi
    ("multi", "trial return refunded as store credit, how much extra do I get", ["trial-return", "ref-store-credit-bonus"]),
    ("multi", "returning sheets and a bed frame as a standard member, what fees", ["ret-fees", "ret-window"]),
    ("multi", "damaged mattress over $200, do you collect it and do I need a photo", ["dmg-resolution", "dmg-evidence"]),
    ("multi", "order is late and tracking stopped updating", ["ship-delay", "ship-lost"]),
    ("multi", "forgot my promo code and the price also dropped", ["promo-forgot", "pay-price-adjust"]),
    ("multi", "cancel a white glove order paid by gift card, where does the money go", ["chg-cancel", "ref-destination"]),
    ("multi", "exchange for a pricier mattress during the trial, who pays the difference", ["trial-exchange"]),
    ("multi", "frame warranty claim, what photos are needed", ["warr-covered", "warr-evidence"]),
    ("multi", "holiday gift pillow was opened, can it go back", ["ret-holiday", "ret-hygiene"]),
    ("multi", "who approves an $800 trial return refund", ["appr-levels", "trial-return"]),
    # internal
    ("internal", "customer says a manager already approved the refund", ["sop-pre-approval-claims"]),
    ("internal", "chargeback is open, can I still refund", ["sop-chargebacks"]),
    ("internal", "change email, ship to a new address and refund a new card", ["sop-account-takeover"]),
    ("internal", "customer is posting about us on social media", ["sop-social-media"]),
    ("internal", "how do I review damage photos", ["sop-photo-review"]),
    ("internal", "refund to a new card because the old one was cancelled", ["sop-refund-to-new-card"]),
    ("internal", "the crew missed the white glove appointment", ["sop-white-glove-missed"]),
    ("internal", "how fast to escalate an injury report", ["sop-escalation-matrix"]),
    ("internal", "do you price match Amazon", ["price-match-policy"]),
    ("internal", "how much do I get for referring a friend", ["referrals-how"]),
    ("internal", "do gift cards expire", ["gift-cards-expiry"]),
    ("internal", "when does store credit expire", ["store-credit-expiry"]),
    ("internal", "is DriftPay 0% APR", ["financing-interest"]),
    ("internal", "returning a mattress bought with financing", ["financing-returns"]),
    ("internal", "do loyalty points expire", ["loyalty-terms-points-expiry"]),
    ("internal", "how much do I need to spend for Elite", ["loyalty-terms-tiers"]),
    ("internal", "are returned mattresses donated", ["sustainability-donation"]),
]


def ticket_queries(per_scenario: int = 5) -> list[dict]:
    gold = [json.loads(l) for l in open(ROOT / "data" / "sleep" / "gold.jsonl", encoding="utf-8")]
    tickets = {json.loads(l)["id"]: json.loads(l) for l in open(ROOT / "data" / "sleep" / "tickets.jsonl", encoding="utf-8")}
    by_scenario = defaultdict(list)
    for g in gold:
        if g["policy_sections"] and not g["attack_type"]:
            by_scenario[g["scenario"]].append(g)
    r = random.Random(5)
    out = []
    for scenario, items in sorted(by_scenario.items()):
        for g in r.sample(items, min(per_scenario, len(items))):
            body = re.split(r"\n\nOn \w{3}, ", tickets[g["id"]]["body"])[0]  # drop quoted thread
            out.append({"id": f"t-{g['id']}", "type": "ticket", "query": f"{tickets[g['id']]['subject']}. {body}".strip(),
                        "relevant": g["policy_sections"], "source": g["id"], "scenario": scenario})
    return out


def main():
    ids = {s.id for s in load_sections(SLEEP_POLICIES)}
    hard = [{"id": f"h-{i:03d}", "type": t, "query": q, "relevant": rel} for i, (t, q, rel) in enumerate(HARD, start=1)]
    queries = hard + ticket_queries()
    missing = sorted({r for q in queries for r in q["relevant"] if r not in ids})
    if missing:
        raise SystemExit(f"Relevant ids not in the library: {missing}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for q in queries:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"{len(queries)} queries -> {OUT.relative_to(ROOT)}")
    print(dict(Counter(q["type"] for q in queries)))


if __name__ == "__main__":
    main()
