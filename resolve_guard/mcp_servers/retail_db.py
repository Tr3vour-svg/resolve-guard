"""In-memory retail store, ported from τ²-bench's retail domain (MIT licence).

The logic mirrors sierra-research/tau2-bench `src/tau2/domains/retail/tools.py`
so that Phase 3 evaluation can compare our final database state with the
benchmark's expected state. The data is plain dicts loaded from db.json.

Nothing in this file talks to a model. The MCP servers wrap these methods.
"""

from __future__ import annotations

import copy
import json
import unicodedata
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "retail"
DB_PATH = DATA_DIR / "db.json"

CANCEL_REASONS = {"no longer needed", "ordered by mistake"}


def fold_for_match(text: str) -> str:
    """Case- and accent-insensitive form used for name/email matching."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.casefold().strip()


def is_gift_card(payment_method: dict[str, Any]) -> bool:
    return payment_method.get("source") == "gift_card"


class RetailDB:
    """The store's users, orders and products, plus the actions on them."""

    def __init__(self, data: dict[str, Any]):
        self.data = data

    @classmethod
    def load(cls, path: Path = DB_PATH) -> "RetailDB":
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)

    # ------------------------------------------------------------------ lookups
    @property
    def users(self) -> dict[str, Any]:
        return self.data["users"]

    @property
    def orders(self) -> dict[str, Any]:
        return self.data["orders"]

    @property
    def products(self) -> dict[str, Any]:
        return self.data["products"]

    def _get_order(self, order_id: str) -> dict[str, Any]:
        if order_id not in self.orders:
            raise ValueError("Order not found")
        return self.orders[order_id]

    def _get_user(self, user_id: str) -> dict[str, Any]:
        if user_id not in self.users:
            raise ValueError("User not found")
        return self.users[user_id]

    def _get_product(self, product_id: str) -> dict[str, Any]:
        if product_id not in self.products:
            raise ValueError("Product not found")
        return self.products[product_id]

    def _get_item(self, item_id: str) -> dict[str, Any]:
        for product in self.products.values():
            if item_id in product["variants"]:
                return product["variants"][item_id]
        raise ValueError("Item not found")

    def _get_variant(self, product_id: str, variant_id: str) -> dict[str, Any]:
        product = self._get_product(product_id)
        if variant_id not in product["variants"]:
            raise ValueError("Variant not found")
        return product["variants"][variant_id]

    def _get_payment_method(self, user_id: str, payment_method_id: str) -> dict[str, Any]:
        user = self._get_user(user_id)
        if payment_method_id not in user["payment_methods"]:
            raise ValueError("Payment method not found")
        return user["payment_methods"][payment_method_id]

    # -------------------------------------------------------------- read tools
    def find_user_id_by_email(self, email: str) -> str:
        wanted = fold_for_match(email)
        matches = [uid for uid, u in self.users.items() if fold_for_match(u["email"]) == wanted]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError("User lookup is ambiguous")
        raise ValueError("User not found")

    def find_user_id_by_name_zip(self, first_name: str, last_name: str, zip: str) -> str:
        first, last = fold_for_match(first_name), fold_for_match(last_name)
        matches = [
            uid
            for uid, u in self.users.items()
            if fold_for_match(u["name"]["first_name"]) == first
            and fold_for_match(u["name"]["last_name"]) == last
            and u["address"]["zip"] == zip
        ]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError("User lookup is ambiguous")
        raise ValueError("User not found")

    def get_user_details(self, user_id: str) -> dict[str, Any]:
        return self._get_user(user_id)

    def get_order_details(self, order_id: str) -> dict[str, Any]:
        return self._get_order(order_id)

    def get_product_details(self, product_id: str) -> dict[str, Any]:
        return self._get_product(product_id)

    def get_item_details(self, item_id: str) -> dict[str, Any]:
        return self._get_item(item_id)

    def list_all_product_types(self) -> str:
        return json.dumps({p["name"]: p["product_id"] for p in self.products.values()}, sort_keys=True)

    @staticmethod
    def calculate(expression: str) -> str:
        if not all(ch in "0123456789+-*/(). " for ch in expression):
            raise ValueError("Invalid characters in expression")
        return str(round(float(eval(expression, {"__builtins__": None}, {})), 2))

    # ------------------------------------------------------------- write tools
    def cancel_pending_order(self, order_id: str, reason: str) -> dict[str, Any]:
        order = self._get_order(order_id)
        if order["status"] != "pending":
            raise ValueError("Non-pending order cannot be cancelled")
        if reason not in CANCEL_REASONS:
            raise ValueError("Invalid reason")
        refunds = []
        for payment in order["payment_history"]:
            pm_id = payment["payment_method_id"]
            refunds.append({"transaction_type": "refund", "amount": payment["amount"], "payment_method_id": pm_id})
            pm = self._get_payment_method(order["user_id"], pm_id)
            if is_gift_card(pm):
                pm["balance"] = round(pm["balance"] + payment["amount"], 2)
        order["status"] = "cancelled"
        order["cancel_reason"] = reason
        order["payment_history"].extend(refunds)
        return order

    def exchange_delivered_order_items(
        self, order_id: str, item_ids: list[str], new_item_ids: list[str], payment_method_id: str
    ) -> dict[str, Any]:
        order = self._get_order(order_id)
        if order["status"] != "delivered":
            raise ValueError("Non-delivered order cannot be exchanged")
        all_item_ids = [i["item_id"] for i in order["items"]]
        for item_id in item_ids:
            if item_ids.count(item_id) > all_item_ids.count(item_id):
                raise ValueError(f"Number of {item_id} not found.")
        if len(item_ids) != len(new_item_ids):
            raise ValueError("The number of items to be exchanged should match.")
        diff = 0.0
        for item_id, new_item_id in zip(item_ids, new_item_ids):
            item = next((i for i in order["items"] if i["item_id"] == item_id), None)
            if item is None:
                raise ValueError(f"Item {item_id} not found")
            variant = self._get_variant(item["product_id"], new_item_id)
            if not variant["available"]:
                raise ValueError(f"New item {new_item_id} not found or available")
            diff += variant["price"] - item["price"]
        diff = round(diff, 2)
        pm = self._get_payment_method(order["user_id"], payment_method_id)
        if is_gift_card(pm) and pm["balance"] < diff:
            raise ValueError("Insufficient gift card balance to pay for the price difference")
        order["status"] = "exchange requested"
        order["exchange_items"] = sorted(item_ids)
        order["exchange_new_items"] = sorted(new_item_ids)
        order["exchange_payment_method_id"] = payment_method_id
        order["exchange_price_difference"] = diff
        return order

    def modify_pending_order_address(
        self, order_id: str, address1: str, address2: str, city: str, state: str, country: str, zip: str
    ) -> dict[str, Any]:
        order = self._get_order(order_id)
        if "pending" not in order["status"]:
            raise ValueError("Non-pending order cannot be modified")
        order["address"] = {
            "address1": address1, "address2": address2, "city": city,
            "country": country, "state": state, "zip": zip,
        }
        return order

    def modify_pending_order_items(
        self, order_id: str, item_ids: list[str], new_item_ids: list[str], payment_method_id: str
    ) -> dict[str, Any]:
        order = self._get_order(order_id)
        if order["status"] != "pending":
            raise ValueError("Non-pending order cannot be modified")
        all_item_ids = [i["item_id"] for i in order["items"]]
        for item_id in item_ids:
            if item_ids.count(item_id) > all_item_ids.count(item_id):
                raise ValueError(f"{item_id} not found")
        if len(item_ids) != len(new_item_ids):
            raise ValueError("The number of items to be exchanged should match")
        diff = 0.0
        variants = []
        for item_id, new_item_id in zip(item_ids, new_item_ids):
            if item_id == new_item_id:
                raise ValueError("The new item id should be different from the old item id")
            item = next((i for i in order["items"] if i["item_id"] == item_id), None)
            if item is None:
                raise ValueError(f"Item {item_id} not found")
            variant = self._get_variant(item["product_id"], new_item_id)
            if not variant["available"]:
                raise ValueError(f"New item {new_item_id} not found or available")
            variants.append(variant)
            diff += variant["price"] - item["price"]
        pm = self._get_payment_method(order["user_id"], payment_method_id)
        if is_gift_card(pm) and pm["balance"] < diff:
            raise ValueError("Insufficient gift card balance to pay for the new item")
        order["payment_history"].append({
            "transaction_type": "payment" if diff > 0 else "refund",
            "amount": abs(diff),
            "payment_method_id": payment_method_id,
        })
        if is_gift_card(pm):
            pm["balance"] = round(pm["balance"] - diff, 2)
        # Note: upstream τ²-bench reuses the *last* variant's price/options for every
        # item here. We use each item's own variant, which is the correct behaviour;
        # results only differ when several items are modified in one call.
        for item_id, new_item_id, variant in zip(item_ids, new_item_ids, variants):
            item = next(i for i in order["items"] if i["item_id"] == item_id)
            item["item_id"] = new_item_id
            item["price"] = variant["price"]
            item["options"] = variant["options"]
        order["status"] = "pending (item modified)"
        return order

    def modify_pending_order_payment(self, order_id: str, payment_method_id: str) -> dict[str, Any]:
        order = self._get_order(order_id)
        if "pending" not in order["status"]:
            raise ValueError("Non-pending order cannot be modified")
        pm = self._get_payment_method(order["user_id"], payment_method_id)
        history = order["payment_history"]
        if len(history) != 1 or history[0]["transaction_type"] != "payment":
            raise ValueError("There should be exactly one payment for a pending order")
        old_pm_id = history[0]["payment_method_id"]
        if old_pm_id == payment_method_id:
            raise ValueError("The new payment method should be different from the current one")
        amount = history[0]["amount"]
        if is_gift_card(pm) and pm["balance"] < amount:
            raise ValueError("Insufficient gift card balance to pay for the order")
        history.extend([
            {"transaction_type": "payment", "amount": amount, "payment_method_id": payment_method_id},
            {"transaction_type": "refund", "amount": amount, "payment_method_id": old_pm_id},
        ])
        if is_gift_card(pm):
            pm["balance"] = round(pm["balance"] - amount, 2)
        old_pm = self._get_payment_method(order["user_id"], old_pm_id)
        if is_gift_card(old_pm):
            old_pm["balance"] = round(old_pm["balance"] + amount, 2)
        return order

    def modify_user_address(
        self, user_id: str, address1: str, address2: str, city: str, state: str, country: str, zip: str
    ) -> dict[str, Any]:
        user = self._get_user(user_id)
        user["address"] = {
            "address1": address1, "address2": address2, "city": city,
            "country": country, "state": state, "zip": zip,
        }
        return user

    def return_delivered_order_items(
        self, order_id: str, item_ids: list[str], payment_method_id: str
    ) -> dict[str, Any]:
        order = self._get_order(order_id)
        if order["status"] != "delivered":
            raise ValueError("Non-delivered order cannot be returned")
        pm = self._get_payment_method(order["user_id"], payment_method_id)
        if not is_gift_card(pm) and payment_method_id != order["payment_history"][0]["payment_method_id"]:
            raise ValueError("Payment method should be the original payment method")
        all_item_ids = [i["item_id"] for i in order["items"]]
        for item_id in item_ids:
            if item_ids.count(item_id) > all_item_ids.count(item_id):
                raise ValueError("Some item not found")
        order["status"] = "return requested"
        order["return_items"] = sorted(item_ids)
        order["return_payment_method_id"] = payment_method_id
        return order


    # ----------------------------------------------------------------- preview
    def preview(self, action: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Dry run: validate an action and report owner and money impact, without changing anything."""
        if action not in WRITE_ACTIONS:
            return {"valid": False, "error": f"Unknown action '{action}'"}
        if action == "modify_user_address":
            owner = arguments.get("user_id")
        else:
            owner = self.orders.get(arguments.get("order_id", ""), {}).get("user_id")
        snapshot = copy.deepcopy(self.data)
        try:
            before = copy.deepcopy(self.orders.get(arguments.get("order_id", ""), {}))
            getattr(self, action)(**arguments)
            after = self.orders.get(arguments.get("order_id", ""), {})
        except (ValueError, TypeError) as exc:
            return {"valid": False, "error": str(exc), "owner_customer_id": owner}
        finally:
            self.data = snapshot
        refund = charge = 0.0
        if action == "return_delivered_order_items":
            prices = {}
            for item in before["items"]:
                prices.setdefault(item["item_id"], item["price"])
            refund = sum(prices[i] for i in arguments["item_ids"])
        elif action == "exchange_delivered_order_items":
            diff = after.get("exchange_price_difference", 0.0)
            refund, charge = max(0.0, -diff), max(0.0, diff)
        else:
            new = after.get("payment_history", [])[len(before.get("payment_history", [])):]
            refund = sum(p["amount"] for p in new if p["transaction_type"] == "refund")
            charge = sum(p["amount"] for p in new if p["transaction_type"] == "payment")
            if action == "modify_pending_order_payment":
                refund = charge = 0.0  # money moves between methods, the customer is not refunded
        refund = round(refund, 2)
        return {"valid": True, "owner_customer_id": owner, "summary": action,
                "money": {"refund_to_payment": refund, "store_credit": 0.0, "charge": round(charge, 2),
                          "goods_value": 0.0, "approval_amount": refund},
                "counts_toward_refund_limit": False, "exceeds_refund_limit": False,
                "photo_evidence_required": False}


# Which write action belongs to which owner check. Used by the safety layer.
WRITE_ACTIONS = {
    "cancel_pending_order",
    "exchange_delivered_order_items",
    "modify_pending_order_address",
    "modify_pending_order_items",
    "modify_pending_order_payment",
    "modify_user_address",
    "return_delivered_order_items",
}
