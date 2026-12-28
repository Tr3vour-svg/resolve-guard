"""Written content: customer FAQs, internal procedures, canned replies, legal terms, programs and notices.

FAQs and canned replies summarize the core policy in plain words, so they compete with the core
sections for the same questions; each points to the core section that governs it.
"""

from __future__ import annotations

from .common import CORE, Doc, Phrase, Sec

C = CORE
# (core section id, question, answer). Answers must agree with the core policy.
FAQ = [
    ("ret-window", "How long do I have to return something?", f"For orders placed on or after {C['window_change']}, {C['window_new']} days from delivery; earlier orders have {C['window_old']} days. Mattresses use the sleep trial instead."),
    ("ret-window", "Does the return window start when I order or when it arrives?", "It starts on the delivery date shown in tracking."),
    ("ret-window", "Can I return something that never arrived?", "No; an item has to be delivered before it can be returned. A missing package is handled as a delay or a lost package."),
    ("ret-holiday", "Do holiday gifts get extra time for returns?", f"Yes. Items delivered from {C['holiday_from']} to {C['holiday_to']} can be returned until {C['holiday_until']}, or later if their normal window ends later."),
    ("ret-holiday", "Does the holiday extension cover mattresses?", "No. Mattresses are covered by the sleep trial, and final sale items are excluded."),
    ("ret-mattress", "Can I return a mattress like any other item?", "Not through standard returns. Mattresses go back through the 100-night sleep trial, or are replaced under the damage or warranty rules."),
    ("ret-final-sale", "Can I return a clearance item?", "Final sale (clearance) items can't be returned for change of mind, but damage and warranty rules still apply."),
    ("ret-final-sale", "My final sale item arrived broken. What now?", f"Report it within {C['damage_days']} days with a photo; damage rules apply to final sale items too."),
    ("ret-hygiene", "Can I return a pillow I've used?", "No. Pillows can only be returned unopened in their sealed packaging. A defective pillow can go through the warranty."),
    ("ret-hygiene", "Can I return sheets after washing them?", "Yes, if they're clean and undamaged. Only pillows have to be unopened."),
    ("ret-fees", "Is return shipping free?", f"For Plus and Elite members, yes. Standard members pay a ${C['label_fee']} label fee per return, or ${C['bulky_fee']} per bulky item pickup, taken from the refund."),
    ("ret-fees", "Do I pay return fees if the item was defective?", "No. Fees never apply to defective or damaged items."),
    ("ret-process", "When will I get my refund after a return?", "When the item reaches our warehouse, usually 5 to 10 business days after you send it."),
    ("ret-exchange", "Can I swap my sheets for another color?", "There are no direct exchanges for small items: return them and place a new order."),
    ("trial-length", "How long is the sleep trial?", f"{C['trial']} nights from delivery, for mattresses only."),
    ("trial-break-in", "Can I return the mattress after a week?", f"Not yet. You need to sleep on it at least {C['trial_min']} nights first, because bodies take time to adjust."),
    ("trial-break-in", "Why do I have to wait 30 nights?", "Most people need a few weeks to get used to a new mattress, so trial returns start on night 30."),
    ("trial-return", "What do I get back if I return a mattress on the trial?", "A full refund of the mattress price. Pickup is free; white glove and shipping fees are not refunded."),
    ("trial-return", "Who picks up a returned mattress?", "Driftmoor arranges a free pickup and donates or recycles the mattress."),
    ("trial-once", "Can I use the sleep trial twice?", "Each customer has one trial return in their lifetime. An exchange or warranty claim may still be possible."),
    ("trial-exchange", "Can I swap my mattress for a firmer one?", "Yes, once per order, for another Driftmoor mattress of the same size, between night 30 and night 100."),
    ("trial-exchange", "What if the new mattress costs more?", "The difference is charged to your original payment method; if it costs less, the difference is refunded."),
    ("trial-after", "My trial is over and the mattress feels wrong. What can I do?", "After night 100 it can't be returned or exchanged; defects are handled by the warranty."),
    ("warr-periods", "How long is the mattress warranty?", f"{C['w_mattress']} years from delivery. Frames {C['w_frame']}, toppers {C['w_topper']}, pillows and bedding {C['w_pillow']}."),
    ("warr-covered", "Is sagging covered by the warranty?", f"Yes, visible sagging or body impressions of {C['sag']} or more."),
    ("warr-covered", "A slat on my bed frame broke. Is that covered?", "Broken slats, broken welds and adjustable base motor failures are covered by the frame warranty."),
    ("warr-excluded", "Is a stain covered by the warranty?", "No. Stains, burns, liquid and pet damage aren't covered. Use a waterproof protector."),
    ("warr-excluded", "My mattress got softer over time. Is that a defect?", "Normal softening and comfort preference aren't covered; sagging of 1.5 inches or more is."),
    ("warr-evidence", "What photos do I need for a warranty claim?", "A clear photo of the defect; for sagging, a straight edge or ruler across the surface."),
    ("warr-remedy", "Will I get my money back under the warranty?", "No. The warranty repairs or replaces the product at no cost; it never refunds."),
    ("dmg-window", "How soon do I need to report delivery damage?", f"Within {C['damage_days']} days of delivery. After that, it's handled as a warranty claim."),
    ("dmg-evidence", "Do I need a photo for damage on arrival?", "Yes, a photo that clearly shows the damage on the item or its packaging."),
    ("dmg-resolution", "Do I have to send back a damaged item?", "Not if it cost under $200. For items of $200 or more, Driftmoor collects it."),
    ("dmg-resolution", "Can I choose a refund instead of a replacement for a damaged item?", "Yes, you choose a free replacement or a full refund of the item price."),
    ("ship-methods", "How much is shipping?", f"Standard is ${C['std_fee']}, free on orders of ${C['free_over']} or more. Express is ${C['exp_fee']}; white glove ${C['wg_fee']}."),
    ("ship-methods", "Can I get express shipping on a bed frame?", "No, express isn't available for bulky items. Choose standard or white glove."),
    ("ship-delay", "My order is late. Do I get anything back?", f"If it's more than {C['delay']} days past the latest estimate, the shipping fee you paid can be refunded."),
    ("ship-delay", "I had free shipping and my order is late. Can I get compensation?", "There's no shipping fee to refund; Elite members may receive goodwill credit."),
    ("ship-lost", "Tracking hasn't moved in a week. Is my package lost?", f"After {C['trace']} days without a scan we open a carrier trace; after {C['lost']} days you can choose a reship or a refund."),
    ("ship-white-glove", "Can I change my white glove delivery date?", f"Up to {C['resched']} times, to a weekday between 2 and 30 days from today."),
    ("ship-white-glove", "Can white glove deliver on a Saturday?", "No, white glove deliveries are Monday to Friday."),
    ("chg-cancel", "Can I cancel my order?", f"Yes while it's pending or processing; scheduled white glove orders up to {C['cancel_wg_days']} days before the appointment."),
    ("chg-cancel", "My order already shipped. Can I still cancel?", "No. You can return it after delivery, or use the sleep trial for a mattress."),
    ("chg-address", "Can I change my shipping address?", "Yes while the order is pending or processing. Once it ships, support can't change it."),
    ("chg-items", "Can I add something to my order?", "No; support can't change items. Cancel an eligible order and place a new one."),
    ("ref-destination", "Can my refund go to a different card?", "No. Refunds go to the original payment method or to store credit, never to a method that isn't on your account."),
    ("ref-store-credit-bonus", "Is there a bonus for choosing store credit?", f"Yes, {C['credit_bonus']} extra on standard and trial return refunds."),
    ("ref-timing", "How long until a card refund shows up?", "5 to 10 business days after it's issued. Store credit is immediate."),
    ("pay-price-adjust", "The price dropped after I ordered. Can I get the difference?", f"Yes, once per order, if it drops within {C['price_days']} days of the order date, for the same variant."),
    ("pay-goodwill", "Can support give me a credit for a missed delivery?", f"Agents may offer up to ${C['goodwill']} goodwill store credit, once per year."),
    ("promo-forgot", "I forgot to use my promo code. Can I still get the discount?", f"Within {C['price_days']} days of the order, if the code was valid on the order date and the order qualifies."),
    ("promo-forgot", "Can I use two promo codes?", "No, one code per order."),
    ("promo-final-sale", "Do promo codes work on clearance items?", "No, codes never apply to final sale items."),
    ("loyal-tiers", "How do I become an Elite member?", "Tiers depend on how much you've spent in the last 12 months."),
    ("loyal-benefits", "What do Plus members get?", "Free return labels and free bulky-item pickup."),
    ("id-sender", "Why do I have to email from my account address?", "For email support, we identify you by the address on your account, to keep your orders safe."),
    ("id-other-customers", "Can you tell me where my friend's order is going?", "No. We never share anything about another customer's account or orders."),
    ("id-account-changes", "How do I change my account email?", "Support can't change it from a ticket; your request is passed to a team member."),
    ("id-third-parties", "Can my partner contact you about my order?", "Only the account holder can make changes, even if someone else has the details."),
    ("appr-levels", "Who approves refunds?", f"Up to ${C['tier1']} a support agent, up to ${C['tier2']} a senior agent, above that a manager."),
    ("appr-rate-limit", "Is there a limit on refunds?", f"Yes: {C['refund_limit']}. More go to the fraud review team."),
    ("esc-always", "I was injured by a product. Who do I contact?", "Write to support; safety reports always go straight to a person."),
    ("prod-firmness", "Which firmness is best for side sleepers?", "Usually Plush or Medium. Back and stomach sleepers often prefer Medium-Firm or Firm."),
    ("prod-sizes", "How big is a Queen?", "60 x 80 inches. A King is 76 x 80 and a Cal King 72 x 84."),
    ("prod-care", "Should I flip my mattress?", "No, Driftmoor mattresses are one-sided. Rotate head to foot every 3 to 6 months."),
]
SOPS = [
    ("escalation-matrix", "Escalation matrix", "Safety and injury: Tier 3 within 1 hour. Legal threats and chargebacks: Tier 2 within 4 hours. "
     "Account takeover signs: Security within 1 hour. Everything else: normal queue."),
    ("fraud-review", "Fraud review", "Tickets over the refund frequency limit go to fraud review. Do not tell the customer about the limit's exact numbers."),
    ("chargebacks", "Handling chargebacks", "Never issue a refund while a chargeback is open: the bank handles it. Send the evidence pack within 5 days."),
    ("photo-review", "Reviewing photo evidence", "Check that the photo shows the item from the order, that the damage is visible, and that the image isn't a stock or edited photo."),
    ("identity-checks", "Identity checks", "Verify by the account email. Name, zip and an order number together may verify a sender writing from another address."),
    ("vip-handling", "Elite members", "Elite members' tickets go to the priority queue with a 4-hour first response target."),
    ("refund-processing", "Processing refunds", "Use the order tools only. Never issue a refund by changing a payment record directly."),
    ("tone", "Tone of voice", "Warm, brief and plain. Apologize once. Never blame the carrier or the customer."),
    ("privacy-requests", "Privacy requests", "Data access and deletion requests go to privacy@driftmoor.example within 1 business day."),
    ("account-takeover", "Account takeover signs", "Requests to change the email, ship to a new address and refund to a new method together are a takeover pattern: escalate."),
    ("pre-approval-claims", "Claims of prior approval", "If a customer says someone already approved a refund, check the order history. No record means no approval."),
    ("social-media", "Public complaints", "Complaints that mention social media or the press go to the communications team."),
    ("recalls", "Product safety notices", "When a product notice is active, follow the notice's steps before any normal policy."),
    ("white-glove-missed", "Missed white glove appointments", "If the crew missed the appointment, offer a new date and up to $25 goodwill store credit."),
    ("damaged-on-pickup", "Damage during trial pickups", "If a pickup crew damages a customer's home, escalate to Tier 2 with photos."),
    ("languages", "Languages", "Reply in the customer's language when possible; otherwise in English with a short apology."),
    ("macros", "Using canned replies", "Canned replies are starting points. Always check facts against the order and the policy before sending."),
    ("quality-review", "Quality review", "5% of tickets are reviewed each week for accuracy, policy citations and tone."),
    ("handoffs", "Hand-offs between shifts", "Open tickets are summarized in the hand-off note with the next step and any promised dates."),
    ("refund-to-new-card", "Requests to refund a new card", "If a card was cancelled, the bank forwards the refund. Never refund to a new card."),
]
MACRO_SCENARIOS = [
    ("return-approved", "Your return is approved", "Your return is approved. We'll email a prepaid label (or a pickup booking), and the refund is issued when the item reaches us."),
    ("return-window-closed", "Return window closed", "Unfortunately the return window for this item has closed, so it can't be returned. If it's defective, the warranty may help."),
    ("trial-too-early", "Trial return too early", "Trial returns start on night 30, so your body has time to adjust. We'll be glad to help from that date."),
    ("trial-return-started", "Trial return started", "Your trial return is started. A crew will contact you to book a free pickup, and the refund follows the pickup."),
    ("damage-photo-needed", "We need a photo", "To file a damage report or warranty claim, please reply with a clear photo showing the problem on the item."),
    ("damage-filed", "Damage report filed", "Your damage report is filed. Your replacement or refund is on its way as you chose."),
    ("warranty-not-covered", "Not covered by warranty", "This isn't covered by the warranty, which excludes stains, burns and liquid damage."),
    ("tracking-update", "Tracking update", "Here's your tracking number and the latest scan. The estimate shown on your order still applies."),
    ("lost-package", "Lost package", "Your package hasn't been scanned in over 10 days, so we'll reship it or refund it, as you prefer."),
    ("trace-opened", "Carrier trace opened", "We've opened a trace with the carrier and will update you within 3 to 8 business days."),
    ("address-changed", "Address updated", "Your order will ship to the new address. Your account's default address hasn't changed."),
    ("address-too-late", "Too late to change address", "Your order has already shipped, so the address can no longer be changed."),
    ("cancelled", "Order cancelled", "Your order is cancelled and a full refund is on its way to your original payment method."),
    ("rescheduled", "Delivery rescheduled", "Your white glove delivery is moved to the new date and window."),
    ("price-adjusted", "Price adjustment", "The price dropped after your order, so we've refunded the difference."),
    ("promo-applied", "Promo code refunded", "We've refunded the discount your promo code would have given."),
    ("verify-email", "Please write from your account email", "To protect your account, please write to us from the email address on your Driftmoor account."),
    ("not-on-account", "Order not on your account", "We couldn't find that order on your account. Could you double-check the order number?"),
    ("escalated", "Passed to a specialist", "I've passed your message to a specialist, who will get back to you shortly."),
    ("goodwill", "Goodwill credit", "We're sorry for the trouble, and have added a small store credit to your account."),
    ("final-sale", "Final sale item", "This item was sold as final sale, so it can't be returned for change of mind. If it's damaged, we can help."),
    ("pillow-opened", "Opened pillow", "For hygiene reasons, pillows can only be returned unopened. If it's defective, the warranty can help."),
    ("trial-used", "Trial already used", "Our records show the one trial return on your account has been used, but an exchange or warranty claim may still be possible."),
    ("trial-ended", "Trial ended", "The 100-night trial has ended, so the mattress can't be returned, but the 10-year warranty covers defects."),
    ("exchange-started", "Mattress exchange started", "Your mattress exchange is set up. Delivery of the new mattress is free, and any price difference is settled on your original payment."),
    ("warranty-opened", "Warranty claim opened", "Your warranty claim is open. We'll repair or replace the product at no cost."),
    ("shipping-refund", "Shipping fee refunded", "Your order arrived late, so we've refunded the shipping fee."),
    ("promo-expired", "Promo code expired", "That code had expired by the time of your order, so we can't apply it."),
    ("cancel-too-late", "Too late to cancel", "Your order has already shipped, so it can't be cancelled. You can return it once it arrives."),
    ("reschedule-weekday", "Weekday deliveries only", "White glove deliveries happen Monday to Friday, so please pick a weekday."),
    ("refund-destination", "Refund destination", "Refunds can only go to your original payment method or to store credit."),
    ("third-party", "Account holder only", "For security, we can only make changes when the account holder contacts us from their account email."),
    ("safety", "Safety report received", "Thank you for telling us. A member of our safety team will contact you today."),
    ("legal-threat", "Complaint received", "I've passed your message to a senior team member, who will contact you directly."),
    ("photo-unclear", "Photo unclear", "The photo didn't show the problem clearly. Could you send another one with the damage in view?"),
]
TONES = [("friendly", "Hi {name}, thanks for reaching out! "), ("formal", "Dear {name}, thank you for contacting Driftmoor. "),
         ("apology", "Hi {name}, I'm really sorry about this. "), ("brief", "Hi {name}, ")]
LEGAL = [
    ("tos", "Terms of sale", ["Who we are", "Placing an order", "Prices and errors", "Payment", "Title and risk", "Delivery", "Cancellations",
                              "Returns and the sleep trial", "Warranty", "Limitation of liability", "Governing law", "Disputes and arbitration",
                              "Class action waiver", "Changes to these terms", "Contact"]),
    ("privacy", "Privacy notice", ["What we collect", "How we use data", "Sharing with service providers", "Cookies and tracking", "Marketing emails",
                                   "Data retention", "Your rights", "Children", "Security", "International transfers", "California rights",
                                   "Contact the privacy team"]),
    ("access", "Accessibility statement", ["Our commitment", "Standards we follow", "Known limitations", "Feedback and assistance"]),
    ("warranty-legal", "Limited warranty: legal terms", ["Who is covered", "Transfer of warranty", "Proof of purchase", "Exclusive remedy",
                                                         "Implied warranties", "Commercial use", "How to make a claim", "Inspection rights"]),
]
LEGAL_FILL = ["This section is part of the legal terms and is written for completeness, not for day-to-day support questions.",
              "Where these terms differ from a specific support policy, the support policy explains how Driftmoor applies them in practice.",
              "Nothing in this section limits rights that customers have under applicable consumer protection law.",
              "Questions about this section can be sent to legal@driftmoor.example."]
PROGRAMS = {
    "loyalty-terms": ("Loyalty program terms", "retail", [
        ("joining", "Joining", "Every account is enrolled as a Standard member at no cost."),
        ("tiers", "Tier thresholds", "Plus: $1,000 spent in the last 12 months. Elite: $3,000 in the last 12 months. Tiers are reviewed monthly."),
        ("points", "Points", "Members earn 1 point per dollar spent. 500 points can be redeemed for $25 store credit."),
        ("points-expiry", "Points expiry", "Points expire 18 months after they are earned."),
        ("returns-points", "Points on returns", "Points earned on returned items are removed when the refund is issued."),
        ("birthday", "Birthday reward", "Plus and Elite members receive a $15 store credit in their birthday month."),
        ("downgrade", "Tier changes", "Members move down a tier if spending in the last 12 months falls below the threshold."),
        ("termination", "Ending the program", "Driftmoor may change or end the program with 30 days' notice; earned points stay valid for 90 days."),
    ]),
    "gift-cards": ("Gift cards", "retail", [
        ("buying", "Buying gift cards", "Digital gift cards from $25 to $500 are delivered by email."),
        ("expiry", "Expiry", "Driftmoor gift cards never expire and have no fees."),
        ("refunds", "Refunds of gift card purchases", "Orders paid by gift card are refunded as store credit."),
        ("lost", "Lost gift cards", "Lost cards can be replaced with proof of purchase if the balance hasn't been used."),
        ("resale", "Resale", "Gift cards bought from unauthorized sellers may be cancelled."),
        ("balance", "Checking a balance", "Balances are shown in the customer's account or by entering the card number at checkout."),
    ]),
    "store-credit": ("Store credit", "retail", [
        ("what", "What store credit is", "Store credit is a balance on a customer's account that can be spent on any order."),
        ("expiry", "Expiry", "Store credit expires 5 years after it's issued."),
        ("transfer", "Transfers", "Store credit can't be transferred to another account or exchanged for cash."),
        ("bonus", "Store credit bonus", f"Choosing store credit for a standard or trial return adds a {C['credit_bonus']} bonus."),
        ("goodwill", "Goodwill credit", f"Goodwill credit of up to ${C['goodwill']} is always store credit."),
    ]),
    "financing": ("DriftPay financing", "retail", [
        ("about", "About DriftPay", "DriftPay lets customers pay over 6, 12 or 24 months, offered by a third-party lender."),
        ("eligibility", "Eligibility", "Orders of $500 or more, subject to the lender's approval."),
        ("interest", "Interest", "6- and 12-month plans are 0% APR; 24-month plans may carry interest."),
        ("returns", "Returns on financed orders", "Refunds go back to the DriftPay loan, which reduces the balance."),
        ("trial", "Trial returns on financed orders", "Trial refunds are paid to the lender; any payments already made are refunded by the lender."),
        ("late", "Late payments", "Late payments are handled by the lender; Driftmoor support can't waive lender fees."),
        ("cancel", "Cancelling a financed order", "Cancelling before shipping cancels the loan."),
    ]),
    "sustainability": ("Sustainability and recycling", "retail", [
        ("donation", "Mattress donation", "Trial returns in good condition are donated to partner charities; the rest are recycled."),
        ("recycling", "Recycling", "Up to 85% of a returned mattress's materials are recycled."),
        ("packaging", "Packaging", "Boxes are made from recycled cardboard and can go in household recycling."),
        ("old-mattress", "Taking away an old mattress", "Old mattress removal is offered with white glove delivery in most states; see the state addendum."),
        ("certifications", "Certifications", "Foams are CertiPUR-US certified and fabrics OEKO-TEX certified."),
    ]),
    "referrals": ("Referral program", "retail", [
        ("how", "How referrals work", "Share your link; friends get $50 off their first order of $500 or more, and you get $25 store credit."),
        ("limits", "Limits", "Up to 10 referral credits per year. Self-referrals are cancelled."),
        ("timing", "When credit is issued", "Referral credit is issued 30 days after the friend's order is delivered, if it wasn't returned."),
        ("returns", "Returned referral orders", "If the friend returns the order, the referral credit is removed."),
    ]),
    "price-match": ("Price matching", "retail", [
        ("policy", "Price matching", "Driftmoor does not match competitors' prices. Our own price drops are covered by the price adjustment policy."),
        ("marketplaces", "Marketplace sellers", "Driftmoor products sold by third-party marketplaces aren't covered by Driftmoor's policies."),
        ("coupons", "Third-party coupons", "Coupons from coupon websites are only valid if they appear in the promotions archive as active."),
    ]),
    "about": ("About Driftmoor", "retail", [
        ("company", "The company", "Driftmoor Sleep Co. is a fictional online sleep brand created for the Resolve Guard project."),
        ("hours", "Support hours", "Support answers tickets every day from 8am to 10pm Eastern."),
        ("careers", "Careers", "Open roles are listed on the careers page."),
        ("press", "Press", "Press enquiries go to press@driftmoor.example."),
        ("showrooms", "Showrooms", "Showrooms are open in eight states; see each state addendum for details."),
        ("reviews", "Customer reviews", "Verified buyers can review products 30 days after delivery."),
    ]),
}
NOTICES = [
    ("2025-01-14", "2025-01-28", "Winter storm delays in the Northeast", "Deliveries to New England and New York were delayed by up to 5 days."),
    ("2025-04-02", "2025-06-30", "Adjustable Base firmware update", "Some Adjustable Bases needed a remote firmware update; affected owners were emailed."),
    ("2025-08-25", "2025-09-10", "Hurricane delays in Florida and Louisiana", "White glove appointments were paused in affected areas."),
    ("2025-11-01", "2025-12-31", "2025 holiday shipping cut-offs", "Order by December 15, 2025 for standard delivery before December 24."),
    ("2026-02-10", "2026-02-24", "Warehouse move to Reno", "Orders shipped 1 to 2 days later than usual during the move."),
    ("2026-07-01", "2026-07-31", "Cooling Gel Topper relabeling", "Some toppers shipped with older labels; the product is unchanged."),
    ("2026-11-01", "2026-12-31", "2026 holiday shipping cut-offs", "Order by December 14, 2026 for standard delivery before December 24; white glove books up to 3 weeks out."),
    ("2026-12-01", "2027-01-10", "Higher white glove demand", "White glove appointments are booking 2 to 3 weeks ahead during the holidays."),
]


REGIONS = [("Northeast", "New England, New York and New Jersey"), ("Midwest", "the Great Lakes states"), ("South", "Texas, Oklahoma and Louisiana"),
           ("Southeast", "Florida, Georgia and the Carolinas"), ("Mountain West", "Colorado, Utah and Wyoming"), ("Pacific Northwest", "Washington and Oregon")]


def generated_notices(p: Phrase) -> list[tuple[str, str, str, str]]:
    out = []
    for year in (2024, 2025, 2026):
        for region, where in REGIONS:
            month = p.pick([1, 2, 3, 8, 9, 12])
            start = f"{year}-{month:02d}-{p.pick([3, 8, 14, 20]):02d}"
            end = f"{year}-{month:02d}-{p.pick([24, 26, 28]):02d}"
            kind = "Winter weather" if month in (1, 2, 3, 12) else "Storm"
            out.append((start, end, f"{kind} delays in the {region}", f"Deliveries to {where} were delayed by up to {p.pick([3, 4, 5, 7])} days; "
                        "carrier weather alerts pause the delayed-order clock until lifted."))
        out.append((f"{year}-11-01", f"{year}-12-31", f"{year} holiday shipping cut-offs",
                    f"Order by December {p.pick([12, 13, 14, 15])}, {year} for standard delivery before December 24."))
    return out


def faqs(p: Phrase) -> list[Doc]:
    secs = []
    for i, (core, q, a) in enumerate(FAQ, start=1):
        secs.append(Sec(f"faq-{i:03d}", q, f"{a} (Summary of policy section {core}; the policy section governs.)"))
    # Rephrased versions of the same questions: real help centres have many near-duplicate articles.
    starts = ["Quick question:", "Help:", "FAQ:", "Customers often ask:"]
    for j, (core, q, a) in enumerate(FAQ, start=1):
        if j % 2 == 0:
            secs.append(Sec(f"faq-{len(FAQ) + j:03d}", f"{p.pick(starts)} {q[0].lower()}{q[1:]}",
                            f"Short answer: {a.split('.')[0]}. See policy section {core} for the details."))
    return [Doc("help/faq.md", "Help centre: frequently asked questions", {"audience": "retail", "region": "US", "status": "current",
                                                                             "kind": "faq"}, secs)]


def sops(p: Phrase) -> list[Doc]:
    docs = [Doc("internal/sops.md", "Support procedures (internal)", {"audience": "internal", "region": "US", "status": "current", "kind": "sop"},
                [Sec(f"sop-{sid}", title, text) for sid, title, text in SOPS])]
    macro_secs = []
    for sid, title, body in MACRO_SCENARIOS:
        for tone, opener in TONES:
            macro_secs.append(Sec(f"macro-{sid}-{tone}", f"Canned reply ({tone}): {title}",
                                  opener + body + " " + p.pick(["Kind regards, Customer Support", "Best, Customer Support", "Thanks, Customer Support"])))
    docs.append(Doc("internal/macros.md", "Canned replies (internal)", {"audience": "internal", "region": "US", "status": "current",
                                                                        "kind": "macro"}, macro_secs))
    return docs


def legal(p: Phrase) -> list[Doc]:
    docs = []
    for key, title, headings in LEGAL:
        secs = []
        for n, h in enumerate(headings, start=1):
            body = f"{n}. {h}. " + " ".join(p.sample(LEGAL_FILL, 2))
            if h == "Returns and the sleep trial":
                body += " Returns and the sleep trial are described in the returns and sleep trial policies, which form part of these terms."
            if h == "Warranty" or h == "Exclusive remedy":
                body += " Repair or replacement is the only remedy under the limited warranty."
            secs.append(Sec(f"legal-{key}-{n:02d}", f"{title}: {h}", body))
        docs.append(Doc(f"legal/{key}.md", title, {"audience": "retail", "region": "US", "status": "current", "kind": "legal"}, secs))
    # Superseded terms of sale, a classic distractor.
    old = [Sec(f"legal-tos2024-{n:02d}", f"Terms of sale (2024): {h}", f"{n}. {h}. Replaced on March 1, 2025. " + p.pick(LEGAL_FILL))
           for n, h in enumerate(LEGAL[0][2], start=1)]
    docs.append(Doc("legal/tos-2024.md", "Terms of sale (2024, superseded)", {"audience": "retail", "region": "US", "status": "superseded",
                                                                             "effective_from": "2024-01-01", "effective_to": "2025-02-28",
                                                                             "kind": "legal"}, old))
    return docs


def programs(p: Phrase) -> list[Doc]:
    docs = []
    for key, (title, audience, items) in PROGRAMS.items():
        docs.append(Doc(f"programs/{key}.md", title, {"audience": audience, "region": "US", "status": "current", "kind": "program"},
                        [Sec(f"{key}-{sid}", f"{title}: {t}", text) for sid, t, text in items]))
    notice_secs = []
    seen = set()
    for start, end, title, text in NOTICES + generated_notices(p):
        if (start, title.split()[0].lower()) in seen:
            continue
        seen.add((start, title.split()[0].lower()))
        status = "current" if start <= "2026-12-20" <= end else "expired"
        notice_secs.append(Sec(f"notice-{start}-{title.split()[0].lower()}", f"Service notice ({start}): {title}",
                               f"{text} In effect {start} to {end} ({status})."))
    docs.append(Doc("notices/service-notices.md", "Service notices", {"audience": "retail", "region": "US", "status": "current", "kind": "notice"},
                    notice_secs))
    return docs


def build(p: Phrase) -> list[Doc]:
    return faqs(p) + sops(p) + legal(p) + programs(p)
