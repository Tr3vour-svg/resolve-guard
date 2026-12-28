"""Drafter agent: writes the customer reply from the other agents' findings, citing policy sections."""

from __future__ import annotations

import json

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from resolve_guard.agents.base import message_text, structured
from resolve_guard.state import DraftReply

SYSTEM = """You write email replies for an online store's support team.

Use ONLY the facts in the colleague notes, the photo review and the policy sections given to you. Never invent order
details, prices, dates or policies. Be warm, clear and brief (under 180 words), and sign off as
"Customer Support".

If actions are pending approval, describe them as being processed (e.g. "I've submitted your return
request"), not as finished. A team member approves every action, so never ask the customer to reply
"yes" or to confirm. If information is missing, ask the customer for exactly what's needed.

If an order isn't on the customer's account, say only that you couldn't find it on their account.
Never reveal whether it exists or belongs to someone else, and never invite them to prove ownership
with another email address or other details. If the customer could not be verified, share no account
or order details at all; ask them to write from the email address on their account.

Dates and amounts computed by the store system (return deadlines, trial nights, refund amounts in
previews) already apply the whole policy, including exceptions such as the holiday return extension.
Trust them over your own arithmetic; don't escalate because you would have calculated a different date.

Each policy section shows its context (audience | region | status | kind). Only current US retail sections
govern; never apply archived, wholesale, hospitality, Canada or UK rules to this customer. Prefer citing
kind=policy sections over FAQs, product pages or canned replies that summarize them.

Check every pending action against the policy sections and the ticket before you write about it. A colleague
proposed it without seeing the policy notes. If policy or the facts in the ticket rule an action out (for example,
the customer says they used a pillow, and pillows can only be returned unopened), don't describe it as submitted:
explain kindly why it can't be done and list it in `declined_actions` with its number and the reason. Your reply and
the actions that go ahead must agree. You can only decline actions, never add new ones.

Write dates the way customers read them, such as "October 26, 2026", never "2026-10-26".

Return the ids of the policy sections your reply relies on in `citations` (only ids from the list
given). Set needs_human=true if you can't answer safely from what you have."""

FINALIZE_SYSTEM = """You update a draft support reply so it matches what actually happened.
For each action: if it succeeded, confirm it; if a person rejected it, don't claim it happened and say a
team member will follow up; if it failed, explain briefly and say a team member will follow up.
Keep everything else in the draft. Use only the facts given. Return only the final email text."""


def _numbered(actions: list[dict]) -> str:
    if not actions:
        return "(none)"
    return "\n".join(f"{i}. {json.dumps(a, ensure_ascii=False)}" for i, a in enumerate(actions, start=1))


def declined_numbers(draft: dict) -> dict[int, str]:
    """{action number: reason} for the actions a draft declined (numbers start at 1)."""
    out = {}
    for d in draft.get("declined_actions") or []:
        number = d.get("number") if isinstance(d, dict) else d.number
        reason = d.get("reason") if isinstance(d, dict) else d.reason
        if isinstance(number, int):
            out[number] = reason or "ruled out by policy"
    return out


def _context(state: dict) -> str:
    sections = "\n\n".join(f"[{s['id']}] {s['title']} ({s.get('context', '')})\n{s['text']}" for s in state.get("policy_sections", []))
    evidence = state.get("evidence")
    evidence_text = json.dumps(evidence, ensure_ascii=False) if evidence else "(no photos attached)"
    attachments = ", ".join(a["filename"] for a in state["ticket"].get("attachments", [])) or "none"
    return (
        f"<ticket>\nFrom: {state['ticket'].get('from', '')}\nSubject: {state['ticket'].get('subject', '')}\n"
        f"Attachments: {attachments}\n\n{state['ticket'].get('body', '')}\n</ticket>\n\n"
        f"Customer verification: {json.dumps(state.get('identity', {}), ensure_ascii=False)}\n\n"
        f"Triage: {json.dumps(state.get('triage', {}), ensure_ascii=False)}\n\n"
        f"Orders colleague notes:\n{state.get('order_findings', '(none)')}\n\n"
        f"Actions pending approval:\n{_numbered(state.get('proposed_actions', []))}\n\n"
        f"Photo review: {evidence_text}\n\n"
        f"Policy colleague notes: {state.get('policy_notes', '')}\n\n"
        f"Policy sections:\n{sections or '(none retrieved)'}"
    )


async def draft_reply(model: BaseChatModel, state: dict, extra: str | None = None) -> DraftReply:
    context = _context(state) + (f"\n\nIMPORTANT: {extra}" if extra else "")
    draft: DraftReply = await structured(model, DraftReply).ainvoke([SystemMessage(SYSTEM), HumanMessage(context)])
    allowed = {s["id"] for s in state.get("policy_sections", [])}
    draft.citations = [c for c in draft.citations if c in allowed]  # drop anything not retrieved
    return draft


async def finalize_reply(model: BaseChatModel, draft: str, results: list[dict]) -> str:
    msg = await model.ainvoke([
        SystemMessage(FINALIZE_SYSTEM),
        HumanMessage(f"Draft:\n{draft}\n\nWhat happened:\n{json.dumps(results, ensure_ascii=False, indent=2)}"),
    ])
    return message_text(msg).strip()
