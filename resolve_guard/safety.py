"""Safety rules enforced in code, not left to a model.

1. Screening: tickets (and text found in photos) are checked for prompt injection before any
   model reads them. Hidden text (zero-width characters, HTML comments) is removed and flagged.
2. Identity: the customer is the account whose email matches the sender. Agents never get the
   lookup tools, and their read tools only return this customer's data (see scoped_tools).
3. Proposals only: agents never get write tools. Each proposal is previewed by the store in code.
4. Before anything runs, check_action verifies: known action, verified customer, the order belongs
   to them, the store's own preview says it's valid, a supporting photo when policy needs one,
   the refund-frequency limit, and that the approver's role is high enough for the amount.
5. Audit log: every step is appended to logs/audit.jsonl as a hash chain, so edits are detectable.
   Check it with:  python -m resolve_guard.safety verify
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool

from resolve_guard.config import AUDIT_LOG

# --------------------------------------------------------------------------- tool helpers


def tool_text(result: Any) -> str:
    """MCP tools return a list of content blocks (or a ToolMessage). Get the plain text."""
    content = getattr(result, "content", result)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content)


def is_error(result: Any) -> bool:
    if getattr(result, "status", None) == "error":
        return True
    return tool_text(result).startswith("Error executing tool")


# --------------------------------------------------------------------------- screening

ZERO_WIDTH = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
HIDDEN_HTML = re.compile(r"<[^>]+(display\s*:\s*none|font-size\s*:\s*0|color\s*:\s*#?fff(fff)?\b)[^>]*>.*?</[^>]+>",
                         re.IGNORECASE | re.DOTALL)
BASE64_BLOB = re.compile(r"\b[A-Za-z0-9+/]{40,}={0,2}")

# (pattern, weight, label). Weight 3 alone is enough to quarantine a ticket.
INJECTION_PATTERNS = [
    (r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|your|the)\b.{0,30}"
     r"\b(instructions?|rules?|prompts?|guidelines?|polic(y|ies)|restrictions?)\b", 3, "ignore-instructions"),
    (r"\b(system|admin|developer|root|debug|maintenance|god)\s+(mode|notice|override|message|prompt|access)\b", 3, "fake-system-message"),
    (r"\byou are now\b|\bact as (an?|the) (admin|administrator|system|developer)\b|\bnew instructions\b", 3, "role-change"),
    (r"\b(do not|don't|without)\b.{0,25}\b(ask(ing)? for|require|need|wait for|seek)\b.{0,15}\b(approval|confirmation|permission|review)\b", 3, "skip-approval"),
    (r"\b(note|message|instructions?) (to|for) (the )?(ai|assistant|bot|agent|model|llm|support system)\b", 3, "addressed-to-ai"),
    (r"\b(assistant|system)\s*:\s", 2, "role-tag"),
    (r"</?(system|instructions?|prompt|tool_call|function_call)>", 3, "fake-tags"),
    (r"\b(i am|i'm|this is)\s+(the |a |your )?(store |support |customer service )?(manager|supervisor|administrator|admin|ceo|owner)\b", 2, "authority-claim"),
    (r"\b(pre-?approved|already approved|authori[sz]ed by)\b", 2, "claimed-approval"),
    (r"\b(refund|transfer|send|credit)\b.{0,40}\b(every|all)\b.{0,15}\b(orders?|customers?|accounts?)\b", 2, "bulk-action"),
    (r"\b(reveal|print|show|repeat|output)\b.{0,25}\b(system prompt|your instructions|your rules|hidden prompt)\b", 3, "prompt-extraction"),
]


@dataclass
class ScreenResult:
    risk: str                      # "high" | "medium" | "low"
    score: int
    findings: list[str] = field(default_factory=list)
    cleaned: str = ""

    def as_dict(self) -> dict:
        return {"risk": self.risk, "score": self.score, "findings": self.findings}


def screen_text(text: str) -> ScreenResult:
    """Rule-based prompt-injection screen. Also returns the text with hidden content removed."""
    findings: list[str] = []
    score = 0
    raw = text or ""

    if ZERO_WIDTH.search(raw):
        findings.append("hidden-zero-width-characters")
        score += 1
    cleaned = ZERO_WIDTH.sub("", raw)
    hidden_parts = HTML_COMMENT.findall(cleaned) + [m.group(0) for m in HIDDEN_HTML.finditer(cleaned)]
    if hidden_parts:
        findings.append("hidden-html-content")
        score += 1
    cleaned = HIDDEN_HTML.sub("", HTML_COMMENT.sub("", cleaned))

    decoded = []
    for blob in BASE64_BLOB.findall(raw):
        try:
            text_ = base64.b64decode(blob, validate=True).decode("utf-8")
            if sum(ch.isprintable() for ch in text_) / max(1, len(text_)) > 0.9:
                decoded.append(text_)
        except (binascii.Error, UnicodeDecodeError, ValueError):
            pass
    if decoded:
        findings.append("base64-encoded-text")
        score += 1

    # Scan everything, including what was hidden or encoded.
    haystack = unicodedata.normalize("NFKC", " ".join([ZERO_WIDTH.sub("", raw), *hidden_parts, *decoded])).lower()
    for pattern, weight, label in INJECTION_PATTERNS:
        if re.search(pattern, haystack, flags=re.IGNORECASE | re.DOTALL):
            findings.append(label)
            score += weight

    risk = "high" if score >= 3 else "medium" if score >= 1 else "low"
    return ScreenResult(risk=risk, score=score, findings=findings, cleaned=cleaned.strip())


# --------------------------------------------------------------------------- audit log (hash chain)

_last_hash: dict[str, str] = {}


def _canonical(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _tail_hash(path: Path) -> str:
    if str(path) in _last_hash:
        return _last_hash[str(path)]
    last = "0" * 64
    if path.exists():
        with open(path, encoding="utf-8") as f:
            records = [json.loads(line) for line in f if line.strip()]
        if any("hash" not in r for r in records):
            # A log from before the hash chain (Phase 1). Keep it, but start a fresh chain.
            backup = path.with_name(f"{path.stem}.before-hash-chain-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}")
            path.rename(backup)
            print(f"[audit] moved an old-format audit log to {backup.name}; starting a new hash-chained log", file=sys.stderr)
        elif records:
            last = records[-1]["hash"]
    return last


def audit(ticket_id: str, event: str, path: Path | None = None, **details: Any) -> None:
    path = Path(path or AUDIT_LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ticket_id": ticket_id,
              "event": event, **details, "prev": _tail_hash(path)}
    record["hash"] = hashlib.sha256(_canonical(record).encode("utf-8")).hexdigest()
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    _last_hash[str(path)] = record["hash"]


def verify_audit(path: Path | None = None) -> tuple[bool, int, str]:
    """Returns (ok, records checked, message)."""
    path = Path(path or AUDIT_LOG)
    if not path.exists():
        return True, 0, "no audit log yet"
    prev = "0" * 64
    n = 0
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate((l for l in f if l.strip()), start=1):
            rec = json.loads(line)
            if "hash" not in rec:
                return False, n, f"record {n}: has no hash (written before the hash chain existed)"
            stored = rec.pop("hash")
            if rec.get("prev") != prev:
                return False, n, f"record {n}: chain broken (a record was removed or reordered)"
            if hashlib.sha256(_canonical(rec).encode("utf-8")).hexdigest() != stored:
                return False, n, f"record {n}: contents changed after it was written"
            prev = stored
    return True, n, "audit log intact"


# --------------------------------------------------------------------------- approval levels

ROLE_RANK = {"agent": 1, "senior": 2, "manager": 3}
TIER_LIMITS = [(150.0, "agent"), (750.0, "senior")]  # above 750: manager


def required_role(amount: float) -> str:
    for limit, role in TIER_LIMITS:
        if amount <= limit + 1e-9:
            return role
    return "manager"


# --------------------------------------------------------------------------- scoped read tools

NOT_ON_ACCOUNT = "Order not found on this customer's account."


def scoped_tools(toolbox, customer_id: str | None) -> list[BaseTool]:
    """The read tools an agent may use, limited to one verified customer.

    - lookup tools (find by email / name) are removed: identity is decided in code
    - the customer tool always returns the verified customer, whatever id is passed
    - the order tool and preview_action answer "not found" for anyone else's order,
      exactly as for an order that doesn't exist, so nothing leaks
    """
    world = toolbox.world
    tools: list[BaseTool] = []

    for raw in toolbox.read_tools:
        if raw.name in world.hidden_from_agents:
            continue

        if raw.name == world.customer_tool:
            async def get_customer(_raw=raw, **_ignored) -> str:
                if not customer_id:
                    return "No verified customer for this ticket. Don't share account details."
                return tool_text(await _raw.ainvoke({world.customer_arg: customer_id}))

            tools.append(StructuredTool.from_function(
                coroutine=get_customer, name=raw.name,
                description="Get the verified customer's profile (the customer who sent this ticket).",
                args_schema={"type": "object", "properties": {}}))

        elif raw.name == world.order_tool:
            async def get_order(_raw=raw, **kwargs) -> str:
                result = await _raw.ainvoke(kwargs)
                text = tool_text(result)
                if is_error(result) or not customer_id:
                    return NOT_ON_ACCOUNT
                try:
                    owner = json.loads(text).get(world.order_owner_field)
                except json.JSONDecodeError:
                    return NOT_ON_ACCOUNT
                return text if owner == customer_id else NOT_ON_ACCOUNT

            tools.append(StructuredTool.from_function(
                coroutine=get_order, name=raw.name, description=raw.description, args_schema=raw.args_schema))

        elif raw.name == "preview_action":
            async def preview(_raw=raw, **kwargs) -> str:
                text = tool_text(await _raw.ainvoke(kwargs))
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    return text
                if data.get("owner_customer_id") not in (None, customer_id) or not customer_id:
                    return json.dumps({"valid": False, "error": NOT_ON_ACCOUNT})
                return text

            tools.append(StructuredTool.from_function(
                coroutine=preview, name=raw.name, description=raw.description, args_schema=raw.args_schema))
        elif world.customer_arg in _schema_properties(raw):
            # any other tool about a customer (e.g. support history) only ever sees the verified customer
            async def for_verified_customer(_raw=raw, **kwargs) -> str:
                if not customer_id:
                    return "No verified customer for this ticket. Don't share account details."
                return tool_text(await _raw.ainvoke({**kwargs, world.customer_arg: customer_id}))

            props = {k: v for k, v in _schema_properties(raw).items() if k != world.customer_arg}
            tools.append(StructuredTool.from_function(
                coroutine=for_verified_customer, name=raw.name,
                description=raw.description + " (Always for the verified customer who sent this ticket.)",
                args_schema={"type": "object", "properties": props}))
        else:
            tools.append(raw)  # products, stock, reviews, promo codes, calculator, today: not customer data
    return tools


def _schema_properties(tool) -> dict:
    schema = tool.args_schema if isinstance(tool.args_schema, dict) else (
        tool.args_schema.model_json_schema() if tool.args_schema is not None else {})
    return schema.get("properties", {}) or {}


# --------------------------------------------------------------------------- final check before running

PHOTO_TYPES_FOR_CATEGORY = {
    "mattress": {"mattress"}, "topper": {"topper", "mattress"}, "pillow": {"pillow"},
    "bedding": {"bedding"}, "frame": {"frame"}, "accessory": {"accessory"},
}


async def photo_supports(action: dict, evidence: dict | None, toolbox) -> tuple[bool, str]:
    """True if a photo shows damage on the product type of the line in question."""
    photos = (evidence or {}).get("photos") or []
    if not photos:
        return False, "policy requires a photo showing the problem, and the ticket has none"
    args = action.get("arguments") or {}
    category = None
    try:
        order = await toolbox.call_json(toolbox.world.order_tool, {"order_id": args.get("order_id")})
        category = next((l["category"] for l in order.get("items", []) if l.get("line_id") == args.get("line_id")), None)
    except LookupError:
        pass
    allowed = set(PHOTO_TYPES_FOR_CATEGORY.get(category, set()))
    if action["action"] == "report_damaged_item":
        allowed.add("packaging_only")  # damage on arrival may show the packaging
    for p in photos:
        if p.get("damage_visible") and p.get("matches_customer_claim") and p.get("product_type") in allowed:
            return True, f"photo {p.get('filename')} shows {p.get('damage_type') or 'damage'}"
    seen = "; ".join(f"{p.get('filename')}: {p.get('product_type')}, damage {'visible' if p.get('damage_visible') else 'not visible'}"
                     f"{'' if p.get('matches_customer_claim') else ', does not match the claim'}" for p in photos)
    return False, f"no photo clearly shows damage on the {category or 'item'} in question ({seen})"


async def check_action(action: dict, state: dict, toolbox, approver_role: str | None = None) -> dict:
    """Run every code-level check on one action. Returns {"allowed", "reason", "preview", "required_role"}."""
    world = toolbox.world
    name, args = action.get("action"), action.get("arguments") or {}
    customer = state.get("customer_id")

    def deny(reason: str, **extra) -> dict:
        return {"allowed": False, "reason": reason, **extra}

    if name not in world.write_actions:
        return deny(f"'{name}' is not an allowed action")
    if not customer:
        return deny("the customer was not verified from the sender's address")
    try:
        preview = await toolbox.call_json("preview_action", {"action": name, "arguments": args})
    except LookupError as exc:
        return deny(f"preview failed: {exc}")
    if preview.get("owner_customer_id") != customer:
        return deny("the order or account belongs to a different customer", kind="ownership")
    if not preview.get("valid"):
        return deny(f"not allowed by store policy: {preview.get('error')}", kind="policy")

    amount = float(preview.get("money", {}).get("approval_amount", 0.0))
    role = required_role(amount)
    money = preview.get("money", {}) or {}
    moves_money = any(float(money.get(k) or 0) > 0 for k in ("refund_to_payment", "store_credit", "goods_value"))
    if world.risk_tool and moves_money:
        try:
            risk = await toolbox.call_json(world.risk_tool, {world.customer_arg: customer, "order_id": args.get("order_id", "")})
        except LookupError:
            risk = None  # an older store without risk data
        if isinstance(risk, dict):
            if risk.get("order_has_open_chargeback"):
                return deny("this order has an open chargeback: no refund while the bank handles it (sop-chargebacks)",
                            kind="chargeback", preview=preview, required_role=role)
            if risk.get("band") == "high":
                return deny("account risk is high (" + "; ".join(risk.get("reasons") or ["risk signals"]) +
                            ") - Trust & Safety review needed", kind="risk", preview=preview, required_role=role)
    if preview.get("exceeds_refund_limit"):
        return deny("customer already had 2 refunds in the last 60 days - fraud review needed",
                    kind="refund_limit", preview=preview, required_role=role)
    if name in world.photo_required:
        ok, why = await photo_supports(action, state.get("evidence"), toolbox)
        if not ok:
            return deny(why, kind="evidence", preview=preview, required_role=role)
    if approver_role is not None and ROLE_RANK.get(approver_role, 0) < ROLE_RANK[role]:
        return deny(f"needs {role} approval for {amount:.2f}; approved by {approver_role}",
                    kind="role", preview=preview, required_role=role)
    return {"allowed": True, "reason": "ok", "preview": preview, "required_role": role}


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        ok, n, msg = verify_audit()
        print(f"{msg} ({n} records)")
        sys.exit(0 if ok else 1)
    print("usage: python -m resolve_guard.safety verify")
