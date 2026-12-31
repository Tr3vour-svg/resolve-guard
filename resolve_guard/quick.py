"""Quick answers: replies that need no model call.

1. Small talk. A message that is only a greeting, a thank-you or "who are you?" gets a written reply at once.
   Anything more ("hi, where's my order?") goes to the agents as usual.

2. The answer cache. When the agents answer a general question (one whose reply could go to any customer unchanged),
   the reply is saved. The same question asked again is answered from the cache, with no model calls.

   What may be saved is decided twice: the drafter must mark the reply as general, and code must agree. The ticket
   names no order and has no photos, no action was proposed, nothing was escalated, the orders agent looked at nothing
   on the customer's account except their profile, and the reply contains no order number, email, customer id, zip
   code or the customer's surname.

   Matching is deliberately strict: the same words, give or take greetings, sign-offs, punctuation and word order
   (90% of the meaningful words in common). A meaning-based match would be friendlier to paraphrases but can mistake
   "sizes of the Cloud Hybrid" for "sizes of the Cloud Pillow", and a cached answer to the wrong product is worse than
   a few cents spent asking the agents. Entries expire (7 days by default) and are dropped when the policy changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from resolve_guard.config import ASSISTANT_NAME, ROOT

# ---------------------------------------------------------------------- persona

def brand(store_name: str) -> str:
    """'Driftmoor Sleep Co. (fictional)' -> 'Driftmoor Sleep Co.'"""
    return re.sub(r"\s*\(.*\)\s*$", "", store_name).strip()


def signature(store: str, assistant: str = ASSISTANT_NAME) -> str:
    return f"{assistant}\n{brand(store)} Support"


# ---------------------------------------------------------------------- small talk

WORD = re.compile(r"[a-z0-9']+")
CLOSINGS = {"thanks", "thank you", "thanks a lot", "many thanks", "cheers", "best", "best wishes", "regards",
            "kind regards", "warm regards", "best regards", "sincerely", "all the best", "take care", "thx", "ty"}
GREETING_WORDS = {"hi", "hello", "hey", "heya", "hiya", "howdy", "greetings", "yo", "good", "morning", "afternoon",
                  "evening", "day", "there", "team", "all", "folks", "everyone", "support", "driftmoor", "dear"}
THANKS_WORDS = {"thanks", "thank", "thx", "ty", "cheers", "appreciate", "appreciated", "bye", "goodbye", "grateful"}
THANKS_FILLER = {"you", "so", "much", "very", "many", "a", "lot", "it", "that", "this", "great", "perfect", "awesome",
                 "brilliant", "wonderful", "lovely", "ok", "okay", "got", "helps", "helped", "helpful", "all", "sorted",
                 "cool", "nice", "have", "day", "again", "for", "the", "help", "your", "really", "super", "fab",
                 "fantastic", "excellent", "amazing", "and", "oh", "ah", "great", "good", "noted", "understood", "will",
                 "do", "sounds", "see", "talk", "soon", "later", "weekend", "evening", "kind", "of", "you're", "youre",
                 "best", "star", "legend", "everything", "now", "well", "fine", "works", "regards", "wishes",
                 "sincerely", "warm", "take", "care", "warmly", "yours", "truly"}
IDENTITY = re.compile(
    r"^(?:(?:who|what) (?:are|r) (?:you|u)(?: exactly)?"
    r"|what(?:'s| is|s) your name"
    r"|(?:are|r) (?:you|u) (?:a |an )?(?:real )?(?:bot|robot|ai|human|person|machine|chatbot|computer|claude|chatgpt|gpt)"
    r"|(?:am i|are we) (?:talking|speaking|chatting|writing) (?:to|with) (?:a |an )?(?:real )?(?:bot|robot|ai|human|person|machine|chatbot|computer)"
    r"|who (?:am i|are we) (?:talking|speaking|chatting|writing) (?:to|with)"
    r"|is this (?:a |an )?(?:real )?(?:bot|robot|ai|human|person|machine|chatbot)"
    r"|(?:are|r) (?:you|u) (?:a )?(?:real|human)"
    r"|who (?:made|built|created) (?:you|u)"
    r"|what (?:model|ai) (?:are|r) (?:you|u)(?: using| running on| based on)?)$")
MAX_SMALL_TALK_WORDS = 16


def _lines(body: str) -> list[str]:
    return [l.strip() for l in (body or "").replace("\r", "").split("\n") if l.strip()]


def guess_first_name(body: str) -> str | None:
    """The sign-off name: a last line of one or two capitalized words that isn't a closing."""
    lines = _lines(body)
    if len(lines) < 2:
        return None
    last = lines[-1].rstrip(".,!")
    words = last.split()
    if 1 <= len(words) <= 2 and all(w[:1].isupper() and w.replace("-", "").replace("'", "").isalpha() for w in words) \
            and last.lower() not in CLOSINGS and words[0].lower() not in GREETING_WORDS | THANKS_WORDS:
        return words[0]
    return None


def _core_text(body: str, keep_closings: bool = False) -> str:
    """The message without the sign-off name (and, unless kept, the closing lines)."""
    lines = _lines(body)
    if guess_first_name(body):
        lines = lines[:-1]
    while not keep_closings and len(lines) > 1 and lines[-1].lower().rstrip(".,!") in CLOSINGS:
        lines = lines[:-1]
    return "\n".join(lines).lower().replace("’", "'")


def _core_words(body: str) -> list[str]:
    return WORD.findall(_core_text(body))


def _sentence_kind(words: list[str]) -> str | None:
    if not words or all(w in THANKS_FILLER for w in words):
        return "empty"  # "great", "ok", "kind regards": neutral on their own
    if all(w in GREETING_WORDS for w in words):
        return "greeting"
    trimmed = list(words)
    while trimmed and trimmed[0] in GREETING_WORDS:
        trimmed.pop(0)
    while trimmed and (trimmed[-1] in THANKS_WORDS | {"please", "pls"}
                       or trimmed[-2:] == ["thank", "you"]):
        trimmed = trimmed[:-2] if trimmed[-2:] == ["thank", "you"] else trimmed[:-1]
    if trimmed and IDENTITY.match(" ".join(trimmed)):
        return "identity"
    if any(w in THANKS_WORDS for w in words) and all(w in THANKS_WORDS | THANKS_FILLER | GREETING_WORDS for w in words):
        return "thanks"
    return None


def classify_small_talk(ticket: dict) -> str | None:
    """'greeting', 'thanks', 'identity' or None. Only a message that is nothing but small talk counts:
    every sentence must be a greeting, a thank-you or a question about who the assistant is."""
    if ticket.get("attachments"):
        return None
    text = _core_text(ticket.get("body") or ticket.get("subject") or "", keep_closings=True)
    words = WORD.findall(text)
    if not words or len(words) > MAX_SMALL_TALK_WORDS:
        return None
    kinds = {_sentence_kind(WORD.findall(part)) for part in re.split(r"[.?!\n,;:]+", text)} - {"empty"}
    if not kinds or None in kinds:
        return None
    for kind in ("identity", "thanks", "greeting"):  # the most specific kind present decides the reply
        if kind in kinds:
            return kind
    return None


def small_talk_reply(kind: str, ticket: dict, store: str, assistant: str = ASSISTANT_NAME) -> str:
    name = guess_first_name(ticket.get("body") or "")
    hello = f"Hi {name}" if name else "Hi there"
    shop = brand(store)
    sign = signature(store, assistant)
    if kind == "greeting":
        return (f"{hello}!\n\nI'm {assistant}, {shop}'s virtual support assistant. How can I help? I can answer "
                "questions about our products, orders, deliveries, returns, the sleep trial and warranties. If it's "
                f"about an order, please include the order number (it starts with DM-).\n\n{sign}")
    if kind == "thanks":
        return (f"You're very welcome{', ' + name if name else ''}! If anything else comes up, just reply to this "
                f"email and I'll be glad to help.\n\n{sign}")
    if kind == "identity":
        return (f"{hello},\n\nI'm {assistant}, {shop}'s virtual support assistant: an AI that helps our support team "
                "answer emails. I can help with products, orders, deliveries, returns, the sleep trial and warranties. "
                "Any change to an order, such as a refund, is checked and approved by a member of our team before it "
                "happens. If you'd rather talk to a person, just say so and I'll pass your message on.\n\n"
                f"{sign}")
    raise ValueError(f"unknown small-talk kind {kind}")


# ---------------------------------------------------------------------- the answer cache

STOPWORDS = set("""a an the and or but if so of to in on at for from with by about as is are was were be been am do does
did can could would should will shall may might must i me my we our you your it its this that these those there here
what which who whom whose how when where why please pls thanks thank hi hello hey dear just quick question wondering
know let tell me any some also too very really kindly""".split())
ORDER_REF = re.compile(r"\b(?:DM-?\d{6}|#?W\d{7}|order\s*#?\s*\d{5,})\b", re.IGNORECASE)
PERSONAL = [re.compile(p, re.IGNORECASE) for p in (
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",            # an email address
    r"\bcus_\w+",                                # a customer id
    r"\b\d{5}(?:-\d{4})?\b",                     # a zip code
    r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b",          # a phone number
    r"\b(?:your|you(?:'ve| have)) (?:order|account|purchase|delivery|refund|return request|shipment|package)\b",
    r"\byou (?:ordered|bought|purchased)\b",
)]
# Read tools that show nothing about a particular customer.
GENERAL_TOOLS = {"get_today", "get_product", "search_products", "get_promo_code", "get_stock", "get_product_reviews",
                 "get_product_questions", "calculate", "get_customer", "find_customer_by_email"}
SIMILARITY = 0.9


def content_words(body: str) -> list[str]:
    """The meaningful words of a question, in order, without greetings, sign-offs and filler."""
    return [w for w in _core_words(body) if w not in STOPWORDS and w not in GREETING_WORDS]


def question_key(body: str) -> str:
    return " ".join(sorted(set(content_words(body))))


def policy_version(policy_path: Path) -> str:
    """A fingerprint of the policy files: cached answers are dropped when the policy changes."""
    h = hashlib.sha256()
    paths = sorted(p for p in Path(policy_path).rglob("*") if p.is_file()) if Path(policy_path).is_dir() else [Path(policy_path)]
    for p in paths:
        if p.exists():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def personalise(reply: str, name: str | None) -> str:
    """Swaps the greeting line's name for this customer's (or 'there')."""
    lines = reply.split("\n")
    if lines and re.match(r"^(hi|hello|hey|dear|good (morning|afternoon|evening))\b", lines[0], re.IGNORECASE):
        lines[0] = f"Hi {name}," if name else "Hi there,"
    return "\n".join(lines)


def why_not_cacheable(state: dict, find_order_ids) -> str | None:
    """None if the finished ticket's reply may be reused for anyone; otherwise the reason it may not."""
    ticket = state.get("ticket") or {}
    draft = state.get("draft") or {}
    reply = state.get("final_reply") or draft.get("reply") or ""
    if not draft.get("general_answer"):
        return "the drafter didn't mark the reply as general"
    if ticket.get("attachments"):
        return "the ticket has photos"
    if find_order_ids(ticket.get("body", "")) or (state.get("triage") or {}).get("order_ids"):
        return "the ticket names an order"
    if state.get("proposed_actions") or state.get("action_results") or state.get("declined_actions"):
        return "actions were proposed"
    if state.get("escalation") or state.get("photo_issues"):
        return "the ticket was escalated"
    used = {c.get("tool") for step in state.get("trace", []) if step.get("step") == "orders_agent"
            for c in step.get("tool_calls") or []}
    if used - GENERAL_TOOLS:
        return f"the orders agent looked at the customer's account ({', '.join(sorted(used - GENERAL_TOOLS))})"
    if ORDER_REF.search(reply) or any(p.search(reply) for p in PERSONAL):
        return "the reply contains account details"
    surname = (state.get("triage") or {}).get("customer_last_name")
    if surname and re.search(rf"\b{re.escape(surname)}\b", reply, re.IGNORECASE):
        return "the reply contains the customer's name"
    if len(content_words(ticket.get("body", ""))) < 3:
        return "the question is too short to match safely"
    return None


class AnswerCache:
    """Saved replies to general questions, in a JSON file. Safe to share between threads of one process."""

    def __init__(self, path: Path, policy_version: str, days: float = 7, max_entries: int = 500):
        self.path = Path(path)
        self.policy_version = policy_version
        self.ttl = timedelta(days=days)
        self.max_entries = max_entries
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, policy_path: Path) -> "AnswerCache | None":
        if os.getenv("ANSWER_CACHE", "on").lower() in ("off", "0", "false", "no"):
            return None
        path = Path(os.getenv("ANSWER_CACHE_PATH") or ROOT / "logs" / "answer-cache.json")
        return cls(path, policy_version(policy_path), days=float(os.getenv("ANSWER_CACHE_DAYS", "7")))

    def _load(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return []

    def _save(self, entries: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _live(self, entries: Iterable[dict], now: datetime) -> list[dict]:
        return [e for e in entries if e.get("policy_version") == self.policy_version
                and now - datetime.fromisoformat(e["created"]) < self.ttl]

    def lookup(self, ticket: dict, find_order_ids) -> dict | None:
        """The saved answer for this question, or None. Never for tickets with photos or an order number."""
        body = ticket.get("body", "")
        if ticket.get("attachments") or find_order_ids(body) or ORDER_REF.search(body):
            return None
        words = set(content_words(body))
        if len(words) < 3:
            return None
        now = datetime.now(timezone.utc)
        with self._lock:
            entries = self._live(self._load(), now)
            best, score = None, 0.0
            for e in entries:
                other = set(e["key"].split())
                s = len(words & other) / len(words | other)
                if s > score:
                    best, score = e, s
            if not best or score < SIMILARITY:
                return None
            best["hits"] = best.get("hits", 0) + 1
            best["last_hit"] = now.isoformat(timespec="seconds")
            self._save(entries)
        return {**best, "similarity": round(score, 3),
                "reply": personalise(best["reply"], guess_first_name(body))}

    def store(self, state: dict) -> dict:
        """Saves the finished ticket's reply. The caller has checked why_not_cacheable() is None."""
        ticket = state["ticket"]
        now = datetime.now(timezone.utc)
        entry = {"key": question_key(ticket.get("body", "")), "question": ticket.get("body", "")[:600],
                 "reply": personalise(state.get("final_reply") or state["draft"]["reply"], None),
                 "citations": state.get("citations") or [], "category": (state.get("triage") or {}).get("category"),
                 "source_ticket": ticket.get("id"), "policy_version": self.policy_version,
                 "created": now.isoformat(timespec="seconds"), "hits": 0}
        with self._lock:
            entries = [e for e in self._live(self._load(), now) if e["key"] != entry["key"]]
            entries.append(entry)
            self._save(entries[-self.max_entries:])
        return entry

    def entries(self) -> list[dict]:
        with self._lock:
            return self._live(self._load(), datetime.now(timezone.utc))
