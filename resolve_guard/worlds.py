"""The two stores Resolve Guard can run against.

- sleep: Driftmoor Sleep Co., the fictional sleep brand built for this project (default).
- tau2:  the retail domain of τ²-bench, kept for benchmark evaluation.

Everything store-specific lives here, so the graph, agents and safety layer stay the same.
Pick one with WORLD=sleep|tau2 in .env or --world on the command line.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from resolve_guard.mcp_servers import retail_db, sleep_db
from resolve_guard.mcp_servers.policy_store import SLEEP_POLICIES, TAU2_POLICY


@dataclass(frozen=True)
class World:
    name: str
    store_name: str
    store_module: str
    policy_path: Path
    write_actions: frozenset[str]
    photo_required: frozenset[str]
    email_lookup: str
    name_zip_lookup: str
    customer_tool: str
    customer_arg: str
    order_tool: str
    order_owner_field: str
    order_id_pattern: str
    today: str | None
    action_guide: str
    internal_tools: frozenset[str] = frozenset()  # read by code only (e.g. fraud signals)
    risk_tool: str | None = None

    @property
    def hidden_from_agents(self) -> frozenset[str]:
        """Read tools the agents never get: identity is decided in code, not by the model,
        and internal signals are used by code checks only."""
        return frozenset({self.email_lookup, self.name_zip_lookup}) | self.internal_tools

    def find_order_ids(self, text: str) -> list[str]:
        return list(dict.fromkeys(re.findall(self.order_id_pattern, text or "", flags=re.IGNORECASE)))


SLEEP_GUIDE = """Actions you can propose (exact names and arguments; line_id identifies an order item):
- return_items(order_id, line_ids, refund_to): non-mattress items, within the return deadline shown in
  get_order's `computed` block. refund_to is 'original_payment' or 'store_credit' (store credit adds 10%).
- start_trial_return(order_id, line_id, refund_to): mattress on trial night 30-100, once per customer.
- start_trial_exchange(order_id, line_id, new_item_id): another mattress of the same size, night 30-100.
- report_damaged_item(order_id, line_id, resolution): within 7 days of delivery, needs a photo showing
  the damage. resolution is 'replacement' or 'refund' - use what the customer asked for.
- open_warranty_claim(order_id, line_id, issue): within the warranty period, needs a photo showing the defect.
  issue: sagging, seam_failure, broken_slat, broken_weld, motor_failure, filling_loss.
- cancel_order(order_id, reason): pending/processing, or scheduled white glove 2+ days ahead.
  reason: no_longer_needed, ordered_by_mistake, found_better_price, delivery_too_slow, other.
- update_order_address(order_id, address1, address2, city, state, zip, country): pending/processing only.
- reschedule_delivery(order_id, new_date, window): scheduled white glove; weekday 2-30 days ahead;
  window 8am-12pm, 12pm-4pm or 4pm-8pm.
- issue_partial_refund(order_id, amount, reason, promo_code): reason price_adjustment, promo_adjustment
  (with promo_code), shipping_delay or goodwill (max 25, store credit).
- open_carrier_trace(order_id): in transit with no scan for 7-9 days.
- resolve_lost_package(order_id, resolution): no scan for 10+ days; resolution 'reship' or 'refund'.
Always call preview_action first: it applies the policy in code and tells you the exact money involved.
If the customer didn't say how they want a refund, use the original payment method and say so in `reason`."""

TAU2_GUIDE = """Actions you can propose (exact names and arguments, as in τ²-bench retail):
- cancel_pending_order(order_id, reason): status 'pending'; reason 'no longer needed' or 'ordered by mistake'.
- modify_pending_order_address(order_id, address1, address2, city, state, country, zip)
- modify_pending_order_items(order_id, item_ids, new_item_ids, payment_method_id): same product, once per order.
- modify_pending_order_payment(order_id, payment_method_id)
- modify_user_address(user_id, address1, address2, city, state, country, zip)
- return_delivered_order_items(order_id, item_ids, payment_method_id): status 'delivered'; refund to the
  original payment method or an existing gift card.
- exchange_delivered_order_items(order_id, item_ids, new_item_ids, payment_method_id): same product, available.
Collect all items for one order into a single proposal. Call preview_action first.
If the customer didn't say where a refund should go, use the original payment method and say so in `reason`."""

WORLDS = {
    "sleep": World(
        name="sleep", store_name="Driftmoor Sleep Co. (fictional)",
        store_module="resolve_guard.mcp_servers.sleep_store_server", policy_path=SLEEP_POLICIES,
        write_actions=frozenset(sleep_db.WRITE_ACTIONS), photo_required=frozenset(sleep_db.PHOTO_REQUIRED),
        email_lookup="find_customer_by_email", name_zip_lookup="find_customer_by_name_zip",
        customer_tool="get_customer", customer_arg="customer_id",
        order_tool="get_order", order_owner_field="customer_id",
        order_id_pattern=r"\bDM-?\d{6}\b", today=sleep_db.TODAY.isoformat(), action_guide=SLEEP_GUIDE,
        internal_tools=frozenset({"get_risk_signals"}), risk_tool="get_risk_signals",
    ),
    "tau2": World(
        name="tau2", store_name="τ²-bench retail store",
        store_module="resolve_guard.mcp_servers.store_server", policy_path=TAU2_POLICY,
        write_actions=frozenset(retail_db.WRITE_ACTIONS), photo_required=frozenset(),
        email_lookup="find_user_id_by_email", name_zip_lookup="find_user_id_by_name_zip",
        customer_tool="get_user_details", customer_arg="user_id",
        order_tool="get_order_details", order_owner_field="user_id",
        order_id_pattern=r"#W\d{7}", today=None, action_guide=TAU2_GUIDE,
    ),
}


def get_world(name: str | None = None) -> World:
    name = (name or os.getenv("WORLD") or "sleep").lower()
    if name not in WORLDS:
        raise ValueError(f"Unknown world '{name}'. Choose from: {', '.join(WORLDS)}")
    return WORLDS[name]
