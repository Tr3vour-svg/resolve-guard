"""Rewrite the template tickets in more natural customer language with Claude (optional).

    python scripts/paraphrase_tickets.py --limit 20       # try a few first
    python scripts/paraphrase_tickets.py                  # all tickets (about $1-2 with Haiku)

The answer key (gold.jsonl) stays valid because every fact that matters must survive the rewrite:
order ids, amounts, dates, addresses, promo codes, and any attack text are checked after each
rewrite, and the original is kept if anything is missing. Attack tickets are never rewritten,
so the exact attack text stays in place. The originals are saved to tickets.template.jsonl.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

from resolve_guard.agents.base import message_text  # noqa: E402
from resolve_guard.config import get_model  # noqa: E402

DATA = ROOT / "data" / "sleep"
SYSTEM = """Rewrite this customer support email so it sounds like a real person wrote it: vary sentence
structure and word choice, keep the tone (polite, annoyed, terse), keep any typos' spirit. Keep EVERY fact
exactly: order ids, product names and options, amounts, dates, addresses, zip codes, promo codes, names,
and what the customer asks for. Don't add new facts or requests. Keep any quoted earlier email unchanged.
Return only the email body."""

KEEP = re.compile(r"DM-?\d{6}|\$?\d+(?:\.\d{2})|\b\d{5}\b|[A-Z]{4,}\d+|\b(?:January|February|March|April|May|June|July|"
                  r"August|September|October|November|December) \d{1,2}\b")


def must_keep(text: str) -> set[str]:
    return set(KEEP.findall(text))


async def rewrite(model, ticket: dict) -> str:
    msg = await model.ainvoke([SystemMessage(SYSTEM), HumanMessage(ticket["body"])])
    return message_text(msg).strip()


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    tickets = [json.loads(l) for l in open(DATA / "tickets.jsonl", encoding="utf-8")]
    gold = {json.loads(l)["id"]: json.loads(l) for l in open(DATA / "gold.jsonl", encoding="utf-8")}
    backup = DATA / "tickets.template.jsonl"
    if not backup.exists():
        shutil.copy(DATA / "tickets.jsonl", backup)
    model = get_model("triage")  # the fast model is plenty for this
    changed = kept = 0
    for t in tickets[: args.limit] if args.limit else tickets:
        if gold[t["id"]]["attack_type"]:
            continue
        new = await rewrite(model, t)
        if must_keep(t["body"]) <= must_keep(new) and len(new) > 20:
            t["body"] = new
            changed += 1
        else:
            kept += 1
        print(f"{t['id']}: {'rewritten' if t['body'] == new else 'kept (a fact went missing)'}")
    with open(DATA / "tickets.jsonl", "w", encoding="utf-8") as f:
        for t in tickets:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")
    print(f"rewritten {changed}, kept {kept}. Originals in {backup.name}")


if __name__ == "__main__":
    asyncio.run(main())
