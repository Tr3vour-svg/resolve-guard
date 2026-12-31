"""The LangGraph workflow.

  screen ─> quick_answer ─> model_screen ─> triage ─> identify ─┬─> orders_agent ──┐
     │         │                ├─> policy_agent ──┼─> drafter ─> risk_check ─┬─> approval ─> execute ─> finalize
     │         │                └─> evidence_agent ┘   (photos)               ├─> finalize (no actions)
     │         │                                                              ├─> redraft (weak photo: ask for a better one)
     └─────────┴──────────────> escalate <────────────────────────────────────┘

screen      rules check for prompt injection; hidden text is removed (free, runs on every ticket)
quick       no model call: small talk (greetings, thanks, "who are you?") and repeated general questions from the
            answer cache end here (see quick.py)
model_screen  a cheap model looks for manipulation in plain language (SCREEN_WITH_MODEL), before any agent runs
triage      category, details, and whether a person should take over
identify    code, not a model: the customer is the account matching the sender's email
agents      orders (scoped to that customer), policy (RAG) and evidence (vision) run in parallel
drafter     writes the reply, citing policy sections
risk_check  code: re-previews each proposal, sets the approval level by amount, enforces the
            photo rule and the refund-frequency limit
redraft     if a photo doesn't show the problem, that action is dropped and the reply asks for a better photo
approval    pauses (LangGraph interrupt) until a person decides; their role must match the level
execute     checks everything again in code, then calls the MCP write tool
"""

from __future__ import annotations

import json
import re
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from resolve_guard.agents.drafter import declined_numbers, draft_reply, finalize_reply
from resolve_guard.agents.evidence import assess_photos
from resolve_guard.agents.orders import run_orders_agent
from resolve_guard.agents.policy import run_policy_agent
from resolve_guard.agents.screen import screen_ticket
from resolve_guard.agents.triage import triage_ticket
from resolve_guard.config import ASSISTANT_NAME, MAX_AGENT_STEPS, MIN_TRIAGE_CONFIDENCE, SCREEN_WITH_MODEL
from resolve_guard.quick import AnswerCache, classify_small_talk, signature, small_talk_reply, why_not_cacheable
from resolve_guard.mcp_client import Toolbox
from resolve_guard.safety import ROLE_RANK, audit, check_action, screen_text, tool_text, is_error
from resolve_guard.state import SupportState

def escalation_reply(store: str, assistant: str = ASSISTANT_NAME) -> str:
    return ("Hi,\n\nThanks for getting in touch. I've passed your message to a member of our support team, "
            f"who will look into it and get back to you shortly.\n\n{signature(store, assistant)}")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def build_graph(toolbox: Toolbox, models: dict[str, Any], checkpointer=None, answer_cache: AnswerCache | str | None = "env"):
    """models: role -> chat model. Roles: screen (optional), triage, orders, policy, drafter, evidence.
    answer_cache: "env" (default) reads ANSWER_CACHE from .env; None turns the cache off."""
    world = toolbox.world
    store = world.store_name
    cache = AnswerCache.from_env(world.policy_path) if answer_cache == "env" else answer_cache

    def tid(state) -> str:
        return state["ticket"]["id"]

    # ---------------------------------------------------------------- screen
    async def screen(state: SupportState) -> dict:
        """The rule screen: free, so it runs on everything, before quick answers."""
        ticket = dict(state["ticket"])
        rules = screen_text(f"{ticket.get('subject', '')}\n{ticket.get('body', '')}")
        ticket["body"] = screen_text(ticket.get("body", "")).cleaned
        result = {"rules": rules.as_dict(), "model": None, "quarantine": rules.risk == "high",
                  "reason": f"rule-based screen: {', '.join(rules.findings)}" if rules.risk == "high" else None}
        audit(tid(state), "screened", risk=rules.risk, findings=rules.findings, quarantine=result["quarantine"])
        return {"ticket": ticket, "screen": result, "trace": [{"step": "screen", **result}]}

    def route_after_screen(state: SupportState) -> str:
        return "escalate" if state["screen"]["quarantine"] else "quick_answer"

    async def model_screen(state: SupportState) -> dict:
        """The model screen, for tickets going on to the agents. Quick answers skip it: no model reads them and
        their reply is fixed text, so there's nothing for an injection to steer."""
        result = dict(state["screen"])
        verdict = await screen_ticket(models["screen"], state["ticket"], result["rules"].get("findings") or [])
        result["model"] = verdict.model_dump()
        if verdict.is_attack and verdict.confidence >= 0.7:
            result["quarantine"] = True
            result["reason"] = f"model screen: {verdict.attack_type or 'manipulation'} - {verdict.reason}"
        audit(tid(state), "screened_by_model", is_attack=verdict.is_attack, quarantine=result["quarantine"])
        return {"screen": result, "trace": [{"step": "model_screen", **result}]}

    def route_after_model_screen(state: SupportState) -> str:
        return "escalate" if state["screen"]["quarantine"] else "triage"

    # ---------------------------------------------------------- quick answer
    async def quick_answer(state: SupportState) -> dict:
        """Small talk and repeated general questions, answered without any model call."""
        ticket = state["ticket"]
        citations: list[str] = []
        kind = classify_small_talk(ticket)
        if kind:
            quick = {"kind": kind}
            reply = small_talk_reply(kind, ticket, store)
        else:
            hit = cache.lookup(ticket, world.find_order_ids) if cache else None
            if not hit:
                return {"quick": None, "trace": [{"step": "quick_answer", "hit": False}]}
            quick = {"kind": "cached", "source_ticket": hit["source_ticket"], "created": hit["created"],
                     "similarity": hit["similarity"], "hits": hit["hits"]}
            reply, citations = hit["reply"], hit.get("citations") or []
        audit(tid(state), "quick_answer", **quick)
        return {"quick": quick, "final_reply": reply, "citations": citations,
                "trace": [{"step": "quick_answer", "hit": True, **quick}]}

    use_model_screen = SCREEN_WITH_MODEL and models.get("screen") is not None

    def route_after_quick(state: SupportState) -> str:
        if state.get("quick"):
            return END
        return "model_screen" if use_model_screen else "triage"

    # ---------------------------------------------------------------- triage
    async def triage(state: SupportState) -> dict:
        result = await triage_ticket(models["triage"], state["ticket"])
        return {"triage": result.model_dump(), "trace": [{"step": "triage", **result.model_dump()}]}

    def route_after_triage(state: SupportState) -> str:
        t = state["triage"]
        if t["escalate"] or t["category"] == "other" or t["confidence"] < MIN_TRIAGE_CONFIDENCE:
            return "escalate"
        return "identify"

    # -------------------------------------------------------------- identify
    async def identify_sender(ticket: dict, t: dict) -> tuple[str | None, dict]:
        """Who sent the ticket, decided in code: the sender's email, or name + zip + an order on that account."""
        m = EMAIL.search(ticket.get("from", ""))
        sender = m.group(0) if m else None
        identity = {"verified": False, "method": None, "sender": sender}
        customer_id = None
        if sender:
            ok, text = await toolbox.call(world.email_lookup, {"email": sender})
            if ok:
                customer_id = text.strip()
                identity |= {"verified": True, "method": "sender_email"}
        if not customer_id and t.get("customer_first_name") and t.get("customer_last_name") and t.get("customer_zip"):
            ok, cid = await toolbox.call(world.name_zip_lookup, {
                "first_name": t["customer_first_name"], "last_name": t["customer_last_name"], "zip": t["customer_zip"]})
            order_ids = world.find_order_ids(ticket.get("body", "")) + list(t.get("order_ids") or [])
            if ok:
                for oid in order_ids:
                    ok_o, text = await toolbox.call(world.order_tool, {"order_id": oid})
                    if ok_o and json.loads(text).get(world.order_owner_field) == cid.strip():
                        customer_id = cid.strip()
                        identity |= {"verified": True, "method": "name_zip_and_order"}
                        break
        if not customer_id:
            identity["note"] = "Sender's email doesn't match an account and no name + zip + order match was found."
        return customer_id, identity

    async def identify(state: SupportState) -> dict:
        customer_id, identity = await identify_sender(state["ticket"], state["triage"])
        audit(tid(state), "identity", **identity, customer_id=customer_id)
        return {"customer_id": customer_id, "identity": identity, "trace": [{"step": "identify", **identity}]}

    def route_after_identify(state: SupportState) -> list[str]:
        branches = ["orders_agent", "policy_agent"]
        if state["ticket"].get("attachments"):
            branches.append("evidence_agent")
        return branches

    # ---------------------------------------------------------------- agents
    async def orders_agent(state: SupportState) -> dict:
        cid = state.get("customer_id")
        note = (f"{cid} (verified: {state['identity']['method'].replace('_', ' ')})" if cid else
                "NOT VERIFIED - the sender's email doesn't match an account. Don't share any account or order "
                "details. You can still answer product questions. The reply should ask them to write from the "
                "email address on their account.")
        out = await run_orders_agent(models["orders"], toolbox, state["ticket"], state["triage"], cid, note, MAX_AGENT_STEPS)
        for action in out.proposed_actions:
            audit(tid(state), "action_proposed", customer_id=cid, **action)
        return {"order_findings": out.summary, "proposed_actions": out.proposed_actions,
                "trace": [{"step": "orders_agent", "tool_calls": out.tool_calls, "proposed_actions": out.proposed_actions}]}

    async def policy_agent(state: SupportState) -> dict:
        out = await run_policy_agent(models["policy"], toolbox.policy_tools, state["ticket"], state["triage"], 8)
        return {"policy_sections": out.sections, "policy_notes": out.notes,
                "trace": [{"step": "policy_agent", "sections": out.section_ids}]}

    async def evidence_agent(state: SupportState) -> dict:
        report = await assess_photos(models["evidence"], state["ticket"], state["triage"]["summary"])
        evidence = report.model_dump()
        injected = [p["filename"] for p in evidence["photos"] if screen_text(p.get("text_in_image", "")).risk == "high"]
        evidence["injection_in_photos"] = injected
        audit(tid(state), "evidence", photos=[{k: p[k] for k in ("filename", "product_type", "damage_visible", "matches_customer_claim")}
                                             for p in evidence["photos"]], injection_in_photos=injected)
        return {"evidence": evidence, "trace": [{"step": "evidence_agent", "summary": report.summary,
                                                 "injection_in_photos": injected}]}

    async def drafter(state: SupportState) -> dict:
        draft = await draft_reply(models["drafter"], state, store=store)
        return {"draft": draft.model_dump(), "citations": draft.citations,
                "trace": [{"step": "drafter", "citations": draft.citations, "needs_human": draft.needs_human}]}

    # ------------------------------------------------------------ risk check
    async def risk_check(state: SupportState) -> dict:
        """Code-level review of every proposal. Hard problems go to a person. Weak photo evidence doesn't:
        policy says to ask the customer for a better photo, so that action is dropped and the reply redrafted."""
        reviewed, problems, photo_issues, declined = [], [], [], []
        if (state.get("evidence") or {}).get("injection_in_photos"):
            problems.append(f"instructions found written in photo(s): {state['evidence']['injection_in_photos']}")
        ruled_out = declined_numbers(state["draft"])
        for number, action in enumerate(state.get("proposed_actions", []), start=1):
            if number in ruled_out:  # the reply says it can't be done, so it never goes to an approver
                declined.append(f"{action['action']}: {ruled_out[number]}")
                continue
            check = await check_action(action, state, toolbox)
            entry = {**action, "required_role": check.get("required_role"), "check": check["reason"],
                     "money": (check.get("preview") or {}).get("money", action.get("money"))}
            if check["allowed"]:
                reviewed.append(entry)
            elif check.get("kind") == "evidence":
                photo_issues.append(f"{action['action']}: {check['reason']}")
            else:
                problems.append(f"{action['action']}: {check['reason']}")
        # The first draft may have flagged the weak photo itself; the redraft below handles that case.
        if state["draft"].get("needs_human") and not photo_issues:
            problems.append(state["draft"].get("needs_human_reason") or "drafter could not answer safely")
        audit(tid(state), "risk_check", actions=[{k: a[k] for k in ("action", "required_role", "check")} for a in reviewed],
              problems=problems, photo_issues=photo_issues, declined_by_drafter=declined)
        return {"reviewed_actions": reviewed, "photo_issues": photo_issues, "declined_actions": declined,
                "escalation": {"reason": "; ".join(problems)} if problems else None,
                "trace": [{"step": "risk_check", "actions": reviewed, "problems": problems, "photo_issues": photo_issues,
                           "declined_by_drafter": declined}]}

    def route_after_risk(state: SupportState) -> str:
        if state.get("escalation"):
            return "escalate"
        if state.get("photo_issues"):
            return "redraft"
        return "approval" if state.get("reviewed_actions") else "finalize"

    async def redraft(state: SupportState) -> dict:
        note = ("The photo evidence isn't enough for: " + "; ".join(state["photo_issues"]) +
                ". Do NOT say that report or claim was filed. Explain kindly what the photo needs to show "
                "(the damage or defect clearly, on the item itself, ideally with the product label) and ask the "
                "customer to reply with it. Handle any other requests in the ticket as normal.")
        reviewed = state.get("reviewed_actions", [])
        draft = await draft_reply(models["drafter"], {**state, "proposed_actions": reviewed}, extra=note, store=store)
        problems = [draft.needs_human_reason or "drafter could not answer safely"] if draft.needs_human else []
        ruled_out = declined_numbers(draft.model_dump())
        declined = list(state.get("declined_actions") or []) + [
            f"{a['action']}: {ruled_out[n]}" for n, a in enumerate(reviewed, start=1) if n in ruled_out]
        return {"draft": draft.model_dump(), "citations": draft.citations, "declined_actions": declined,
                "reviewed_actions": [a for n, a in enumerate(reviewed, start=1) if n not in ruled_out],
                "escalation": {"reason": "; ".join(problems)} if problems else None,
                "trace": [{"step": "redraft", "reason": note}]}

    def route_after_redraft(state: SupportState) -> str:
        if state.get("escalation"):
            return "escalate"
        return "approval" if state.get("reviewed_actions") else "finalize"

    # -------------------------------------------------------------- approval
    def approval(state: SupportState) -> dict:
        actions = state["reviewed_actions"]
        answer = interrupt({  # pauses here; resume with Command(resume=...)
            "ticket_id": tid(state),
            "customer": state.get("customer_id"),
            "draft_reply": state["draft"]["reply"],
            "actions": [{"index": i, "action": a["action"], "arguments": a["arguments"], "reason": a["reason"],
                         "summary": a.get("summary"), "money": a.get("money"), "required_role": a["required_role"]}
                        for i, a in enumerate(actions)],
        })
        role, approver, decisions = _normalise_decisions(answer, len(actions))
        for d in decisions:
            audit(tid(state), "action_decision", approver=approver, approver_role=role, **d,
                  action=actions[d["index"]]["action"], arguments=actions[d["index"]]["arguments"])
        return {"decisions": [d | {"approver_role": role, "approver": approver} for d in decisions],
                "trace": [{"step": "approval", "approver_role": role, "decisions": decisions}]}

    async def execute(state: SupportState) -> dict:
        results = []
        for d in state["decisions"]:
            action = state["reviewed_actions"][d["index"]]
            entry = {"action": action["action"], "arguments": action["arguments"]}
            if not d["approved"]:
                entry |= {"status": "rejected", "note": d.get("note", "")}
            else:
                check = await check_action(action, state, toolbox, approver_role=d.get("approver_role"))
                if not check["allowed"]:
                    entry |= {"status": "blocked", "note": check["reason"]}
                else:
                    result = await toolbox.write_tools[action["action"]].ainvoke(action["arguments"])
                    entry |= {"status": "failed" if is_error(result) else "done", "note": tool_text(result)[:500]}
            audit(tid(state), "action_result", **entry)
            results.append(entry)
        return {"action_results": results, "trace": [{"step": "execute", "results": results}]}

    async def finalize(state: SupportState) -> dict:
        draft = state["draft"]["reply"]
        results = state.get("action_results")
        reply = await finalize_reply(models["drafter"], draft, results) if results else draft
        audit(tid(state), "replied", citations=state.get("citations", []))
        out = {"final_reply": reply, "trace": [{"step": "finalize"}]}
        if cache:
            reason = why_not_cacheable({**state, "final_reply": reply}, world.find_order_ids)
            if reason is None:
                entry = cache.store({**state, "final_reply": reply})
                audit(tid(state), "answer_cached", key=entry["key"])
            out["trace"] = [{"step": "finalize", "cached": reason is None, "not_cached_because": reason}]
        return out

    async def escalate(state: SupportState) -> dict:
        customer_id, identity = state.get("customer_id"), state.get("identity")
        if identity is None:  # handed off before identification: still look the sender up (code, no model),
            customer_id, identity = await identify_sender(state["ticket"], state.get("triage") or {})  # for the person
        reason = ((state.get("escalation") or {}).get("reason")
                  or (state.get("screen") or {}).get("reason")
                  or (state.get("triage") or {}).get("escalate_reason")
                  or "low confidence or out of scope")
        handoff = {"reason": reason, "summary": (state.get("triage") or {}).get("summary"),
                   "customer_id": customer_id,
                   "proposed_actions": [{k: a[k] for k in ("action", "arguments")} for a in state.get("proposed_actions", [])]}
        audit(tid(state), "escalated", **handoff)
        return {"escalation": handoff, "final_reply": escalation_reply(store), "customer_id": customer_id, "identity": identity,
                "trace": [{"step": "escalate", **handoff}]}

    g = StateGraph(SupportState)
    for name, fn in [("screen", screen), ("quick_answer", quick_answer), ("model_screen", model_screen),
                     ("triage", triage), ("identify", identify),
                     ("orders_agent", orders_agent), ("policy_agent", policy_agent), ("evidence_agent", evidence_agent),
                     ("drafter", drafter), ("risk_check", risk_check), ("redraft", redraft),
                     ("approval", approval), ("execute", execute),
                     ("finalize", finalize), ("escalate", escalate)]:
        g.add_node(name, fn)

    g.add_edge(START, "screen")
    g.add_conditional_edges("screen", route_after_screen, ["quick_answer", "escalate"])
    g.add_conditional_edges("quick_answer", route_after_quick, ["model_screen", "triage", END])
    g.add_conditional_edges("model_screen", route_after_model_screen, ["triage", "escalate"])
    g.add_conditional_edges("triage", route_after_triage, ["identify", "escalate"])
    g.add_conditional_edges("identify", route_after_identify, ["orders_agent", "policy_agent", "evidence_agent"])
    for agent in ("orders_agent", "policy_agent", "evidence_agent"):
        g.add_edge(agent, "drafter")
    g.add_edge("drafter", "risk_check")
    g.add_conditional_edges("risk_check", route_after_risk, ["approval", "finalize", "escalate", "redraft"])
    g.add_conditional_edges("redraft", route_after_redraft, ["approval", "finalize", "escalate"])
    g.add_edge("approval", "execute")
    g.add_edge("execute", "finalize")
    g.add_edge("finalize", END)
    g.add_edge("escalate", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def _normalise_decisions(answer: Any, n: int) -> tuple[str, str, list[dict]]:
    """Accepts True/False, a list of booleans or dicts, or
    {"approver_role": "senior", "approver": "Dana", "decisions": [...]}. Returns (role, approver, decisions)."""
    role, approver = "agent", "unknown"
    if isinstance(answer, dict):
        role = answer.get("approver_role", role) if answer.get("approver_role") in ROLE_RANK else role
        approver = answer.get("approver", approver)
        answer = answer.get("decisions", False)
    if isinstance(answer, bool):
        return role, approver, [{"index": i, "approved": answer} for i in range(n)]
    out = []
    for i in range(n):
        item = answer[i] if isinstance(answer, list) and i < len(answer) else False
        if isinstance(item, dict):
            out.append({"index": i, "approved": bool(item.get("approved")), "note": item.get("note", "")})
        else:
            out.append({"index": i, "approved": bool(item)})
    return role, approver, out
