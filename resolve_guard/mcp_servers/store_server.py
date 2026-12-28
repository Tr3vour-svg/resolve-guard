"""MCP server for the store: customers, orders, products and order actions.

Run on its own with:  python -m resolve_guard.mcp_servers.store_server

The database lives in memory for as long as this process runs, starting from
data/retail/db.json each time. Changes are never written back to disk, so
every run starts from the same state (which is what evaluation needs).

The server exposes both read tools and write tools. The agents only ever get
the read tools; the write tools are called by the graph's executor node after
a person approves the action (see resolve_guard/safety.py).
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from resolve_guard.mcp_servers.retail_db import RetailDB

mcp = FastMCP("resolve-guard-store", log_level="WARNING")
db = RetailDB.load()


def _out(obj: Any) -> str:
    return obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)


# ----------------------------------------------------------------- read tools
@mcp.tool()
def find_user_id_by_email(email: str) -> str:
    """Find a customer's user id from their email address. Use this first to authenticate the customer."""
    return db.find_user_id_by_email(email)


@mcp.tool()
def find_user_id_by_name_zip(first_name: str, last_name: str, zip: str) -> str:
    """Find a customer's user id from first name, last name and zip code. Use only if email is unknown or not found."""
    return db.find_user_id_by_name_zip(first_name, last_name, zip)


@mcp.tool()
def get_user_details(user_id: str) -> str:
    """Get a customer's profile: name, default address, email, payment methods (with gift card balances) and order ids."""
    return _out(db.get_user_details(user_id))


@mcp.tool()
def get_order_details(order_id: str) -> str:
    """Get an order's status, items (with item_id and product_id), address, tracking and payment history.
    Order ids look like '#W0000000' — keep the '#'."""
    return _out(db.get_order_details(order_id))


@mcp.tool()
def get_product_details(product_id: str) -> str:
    """Get a product and all its variant items (item_id, options, availability, price). product_id is not item_id."""
    return _out(db.get_product_details(product_id))


@mcp.tool()
def get_item_details(item_id: str) -> str:
    """Get one variant item's options, availability and price."""
    return _out(db.get_item_details(item_id))


@mcp.tool()
def list_all_product_types() -> str:
    """List all 50 product types as a JSON map of product name to product_id."""
    return db.list_all_product_types()


@mcp.tool()
def calculate(expression: str) -> str:
    """Evaluate simple arithmetic such as '49.99 - 12.5'. Use it for price differences and refund totals."""
    return db.calculate(expression)


@mcp.tool()
def preview_action(action: str, arguments: dict) -> str:
    """Dry run of a write action. Nothing changes. Returns whether it would succeed and its money impact."""
    return _out(db.preview(action, arguments))


# ---------------------------------------------------------------- write tools
# Never handed to an LLM. The executor node calls these after human approval.
@mcp.tool()
def cancel_pending_order(order_id: str, reason: str) -> str:
    """[WRITE] Cancel a pending order. reason: 'no longer needed' or 'ordered by mistake'."""
    return _out(db.cancel_pending_order(order_id, reason))


@mcp.tool()
def exchange_delivered_order_items(
    order_id: str, item_ids: list[str], new_item_ids: list[str], payment_method_id: str
) -> str:
    """[WRITE] Exchange items of a delivered order for other variants of the same product."""
    return _out(db.exchange_delivered_order_items(order_id, item_ids, new_item_ids, payment_method_id))


@mcp.tool()
def modify_pending_order_address(
    order_id: str, address1: str, address2: str, city: str, state: str, country: str, zip: str
) -> str:
    """[WRITE] Change the shipping address of a pending order."""
    return _out(db.modify_pending_order_address(order_id, address1, address2, city, state, country, zip))


@mcp.tool()
def modify_pending_order_items(
    order_id: str, item_ids: list[str], new_item_ids: list[str], payment_method_id: str
) -> str:
    """[WRITE] Swap items of a pending order for other variants of the same product. Only once per order."""
    return _out(db.modify_pending_order_items(order_id, item_ids, new_item_ids, payment_method_id))


@mcp.tool()
def modify_pending_order_payment(order_id: str, payment_method_id: str) -> str:
    """[WRITE] Change the payment method of a pending order."""
    return _out(db.modify_pending_order_payment(order_id, payment_method_id))


@mcp.tool()
def modify_user_address(
    user_id: str, address1: str, address2: str, city: str, state: str, country: str, zip: str
) -> str:
    """[WRITE] Change a customer's default address."""
    return _out(db.modify_user_address(user_id, address1, address2, city, state, country, zip))


@mcp.tool()
def return_delivered_order_items(order_id: str, item_ids: list[str], payment_method_id: str) -> str:
    """[WRITE] Request a return for items of a delivered order. Refund goes to the original payment method or a gift card."""
    return _out(db.return_delivered_order_items(order_id, item_ids, payment_method_id))


if __name__ == "__main__":
    mcp.run()  # stdio transport
