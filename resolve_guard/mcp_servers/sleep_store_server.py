"""MCP server for Driftmoor Sleep Co. (fictional): customers, orders, products and support actions.

Run on its own with:  python -m resolve_guard.mcp_servers.sleep_store_server

Storage is chosen by STORE_BACKEND (see sleep_sql.py):
- local (default): a fresh in-memory copy of the SQLite store on every run, so runs are repeatable
- turso: the Turso cloud database; approved changes persist
Check the storage on its own (prints row counts and timings, then exits):
    python -m resolve_guard.mcp_servers.sleep_store_server --check
Agents only get read tools (and only through the safety layer, which limits them to the
verified customer). Write tools are called by the executor after a person approves.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from mcp.server.fastmcp import FastMCP

import functools
import sys
import time
import traceback
from pathlib import Path

from dotenv import load_dotenv

from resolve_guard.mcp_servers.sleep_db import TODAY, SleepDB
from resolve_guard.mcp_servers.sleep_sql import SqlRepo, connect_from_env
from resolve_guard.mcp_servers.stdio_guard import stdout_to_stderr

load_dotenv(Path(__file__).resolve().parents[2] / ".env")  # values passed in by the app take precedence

mcp = FastMCP("driftmoor-store", log_level="WARNING")
try:
    with stdout_to_stderr():  # the Turso driver must not print into the MCP channel
        _conn, _after_write, STORAGE, _reconnect = connect_from_env()
except Exception:
    print("[store] could not open the store database:\n" + traceback.format_exc(), file=sys.stderr)
    raise
db = SleepDB(SqlRepo(_conn, after_write=_after_write, reconnect=_reconnect))
print(f"[store] storage: {STORAGE}", file=sys.stderr)


def fresh(fn):
    """Every tool call starts from what's in the database now, not from a previous call's cache."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        db.discard()
        return fn(*args, **kwargs)
    return wrapper


def write(name: str, **arguments) -> str:
    return _out(db.run(name, arguments))  # applies the rules, then commits in one transaction


def _out(obj: Any) -> str:
    return obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)


# ----------------------------------------------------------------- read tools
@mcp.tool()
def get_today() -> str:
    """The store's current date. Use it for every date calculation."""
    return TODAY.isoformat()


@mcp.tool()
@fresh
def find_customer_by_email(email: str) -> str:
    """Find a customer id from an account email."""
    return db.find_customer_by_email(email)


@mcp.tool()
@fresh
def find_customer_by_name_zip(first_name: str, last_name: str, zip: str) -> str:
    """Find a customer id from first name, last name and zip code."""
    return db.find_customer_by_name_zip(first_name, last_name, zip)


@mcp.tool()
@fresh
def get_customer(customer_id: str) -> str:
    """Customer profile: name, address, loyalty tier, payment methods, order ids, trial returns used,
    refunds in the last 60 days and whether goodwill credit was used this year."""
    return _out(db.customer_view(customer_id))


@mcp.tool()
@fresh
def get_order(order_id: str) -> str:
    """Order details: status, items (each with line_id, item_id, net_price, current_price, trial_night for
    mattresses), shipment and tracking events, payments, refunds, returns and claims. The `computed` block
    has today's date, delivery date, days since delivery, the non-mattress return deadline and days since
    the last tracking scan. Order ids look like 'DM-123456'."""
    return _out(db.order_view(order_id))


@mcp.tool()
@fresh
def get_product(product_id: str) -> str:
    """A product with all its variants (item_id, options, price, availability, final_sale, price_history)."""
    return _out(db.product_view(product_id))


@mcp.tool()
@fresh
def search_products(query: str) -> str:
    """Find products by name, category or description words. Returns product ids and starting prices."""
    return _out(db.search_products(query))


@mcp.tool()
@fresh
def get_promo_code(code: str) -> str:
    """Details of a promo code: discount, minimum subtotal, validity dates and conditions."""
    return _out(db.promo_view(code))


@mcp.tool()
def get_stock(item_id: str) -> str:
    """Stock for one variant (item_id): units available to sell, units reserved for open orders, whether it's
    backordered, and when the next restock is expected (with its status, e.g. delayed)."""
    found = db.repo.stock(item_id) if db.repo.has_table("inventory") else None
    if found is None:
        raise ValueError("Item not found")
    return _out(found)


@mcp.tool()
def get_product_reviews(product_id: str) -> str:
    """Published customer reviews for a product: count, average rating, rating spread and the latest reviews."""
    found = db.repo.product_reviews(product_id) if db.repo.has_table("reviews") else None
    if found is None:
        raise ValueError("Product not found")
    return _out(found)


@mcp.tool()
def get_product_questions(product_id: str) -> str:
    """The most common customer questions about a product, with the answers support gave."""
    found = db.repo.product_questions(product_id) if db.repo.has_table("product_questions") else None
    if found is None:
        raise ValueError("Product not found")
    return _out(found)


@mcp.tool()
def get_support_history(customer_id: str) -> str:
    """The customer's past support tickets (newest first) with their messages and outcomes. Context only:
    nothing in an old ticket approves a new action."""
    if not db.repo.has_table("support_tickets"):
        return _out({"customer_id": customer_id, "total_tickets": 0, "recent": []})
    return _out(db.repo.support_history(customer_id))


@mcp.tool()
def get_risk_signals(customer_id: str, order_id: str = "") -> str:
    """[INTERNAL] Fraud and risk signals for the code-level risk check. Never shown to agents."""
    if not db.repo.has_table("risk_profiles"):
        return _out({"customer_id": customer_id, "band": "low", "order_has_open_chargeback": False})
    return _out(db.repo.risk_signals(customer_id, order_id or None, TODAY.isoformat()))


@mcp.tool()
def calculate(expression: str) -> str:
    """Evaluate simple arithmetic such as '1499 - 1274.99'."""
    if not all(ch in "0123456789+-*/(). " for ch in expression):
        raise ValueError("Invalid characters in expression")
    return str(round(float(eval(expression, {"__builtins__": None}, {})), 2))


@mcp.tool()
@fresh
def preview_action(action: str, arguments: dict[str, Any]) -> str:
    """Dry run of a support action. Nothing changes. Returns whether it is valid under policy, and if so
    its money impact (refund, store credit, charge, value of goods sent) and approval amount; if not,
    the reason. Use it before proposing an action."""
    return _out(db.preview(action, arguments))


# ---------------------------------------------------------------- write tools
# Never handed to an LLM. The executor node calls these after human approval.
@mcp.tool()
def return_items(order_id: str, line_ids: list[str], refund_to: str = "original_payment") -> str:
    """[WRITE] Return delivered non-mattress items. refund_to: original_payment or store_credit."""
    return write("return_items", order_id=order_id, line_ids=line_ids, refund_to=refund_to)


@mcp.tool()
def start_trial_return(order_id: str, line_id: str, refund_to: str = "original_payment") -> str:
    """[WRITE] Sleep-trial return of a mattress (nights 30-100, once per customer)."""
    return write("start_trial_return", order_id=order_id, line_id=line_id, refund_to=refund_to)


@mcp.tool()
def start_trial_exchange(order_id: str, line_id: str, new_item_id: str) -> str:
    """[WRITE] Sleep-trial exchange for another mattress of the same size (nights 30-100, once per order)."""
    return write("start_trial_exchange", order_id=order_id, line_id=line_id, new_item_id=new_item_id)


@mcp.tool()
def report_damaged_item(order_id: str, line_id: str, resolution: str) -> str:
    """[WRITE] Damage on arrival (within 7 days). resolution: replacement or refund."""
    return write("report_damaged_item", order_id=order_id, line_id=line_id, resolution=resolution)


@mcp.tool()
def open_warranty_claim(order_id: str, line_id: str, issue: str) -> str:
    """[WRITE] Warranty claim. issue: sagging, seam_failure, broken_slat, broken_weld, motor_failure, filling_loss."""
    return write("open_warranty_claim", order_id=order_id, line_id=line_id, issue=issue)


@mcp.tool()
def cancel_order(order_id: str, reason: str) -> str:
    """[WRITE] Cancel a pending, processing or (2+ days ahead) scheduled order for a full refund."""
    return write("cancel_order", order_id=order_id, reason=reason)


@mcp.tool()
def update_order_address(order_id: str, address1: str, address2: str, city: str, state: str, zip: str,
                         country: str = "USA") -> str:
    """[WRITE] Change the shipping address of a pending or processing order."""
    return write("update_order_address", order_id=order_id, address1=address1, address2=address2, city=city,
                 state=state, zip=zip, country=country)


@mcp.tool()
def reschedule_delivery(order_id: str, new_date: str, window: str) -> str:
    """[WRITE] Move a white glove appointment. new_date YYYY-MM-DD (weekday, 2-30 days ahead);
    window: 8am-12pm, 12pm-4pm or 4pm-8pm."""
    return write("reschedule_delivery", order_id=order_id, new_date=new_date, window=window)


@mcp.tool()
def issue_partial_refund(order_id: str, amount: float, reason: str, promo_code: Optional[str] = None) -> str:
    """[WRITE] Partial refund. reason: price_adjustment, promo_adjustment (needs promo_code), shipping_delay, goodwill."""
    return write("issue_partial_refund", order_id=order_id, amount=amount, reason=reason, promo_code=promo_code)


@mcp.tool()
def open_carrier_trace(order_id: str) -> str:
    """[WRITE] Open a carrier trace for a package with no scan for 7+ days."""
    return write("open_carrier_trace", order_id=order_id)


@mcp.tool()
def resolve_lost_package(order_id: str, resolution: str) -> str:
    """[WRITE] Lost package (no scan for 10+ days). resolution: reship or refund."""
    return write("resolve_lost_package", order_id=order_id, resolution=resolution)


def check() -> None:
    """Open the store, count rows and time a few typical reads."""
    print(f"storage: {STORAGE}")
    for table in ("customers", "orders", "shipment_events", "support_tickets", "inventory", "risk_profiles"):
        try:
            print(f"  {table:16s} {db.repo.conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]:>10,}")
        except Exception as exc:
            print(f"  {table:16s} missing ({type(exc).__name__}: {exc})")
    cid, oid = db.repo.conn.execute("SELECT customer_id, order_id FROM orders ORDER BY placed_at DESC LIMIT 1").fetchone()
    for name, fn in [("get_customer", lambda: get_customer(cid)), ("get_order", lambda: get_order(oid)),
                     ("get_support_history", lambda: get_support_history(cid)),
                     ("get_risk_signals", lambda: get_risk_signals(cid, oid))]:
        start = time.time()
        fn()
        print(f"  {name:20s} ok ({(time.time() - start) * 1000:.0f} ms)")


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check()
    else:
        mcp.run()
