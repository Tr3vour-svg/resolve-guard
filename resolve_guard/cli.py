"""Run tickets through Resolve Guard from the terminal.

Driftmoor Sleep Co. (default world):
    python -m resolve_guard.cli DMT-0001                     # one ticket from data/sleep/tickets.jsonl
    python -m resolve_guard.cli --demo                       # a tour of the main features
    python -m resolve_guard.cli --scenario damage_photo_ok --limit 3
    python -m resolve_guard.cli DMT-0122 --role senior --gold   # approve as a senior agent, compare with the answer key

τ²-bench retail:
    python -m resolve_guard.cli samples/tickets/01_return_kettle.json --world tau2
    python -m resolve_guard.cli --all --world tau2 --auto approve
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import textwrap
import uuid
from pathlib import Path

from langgraph.types import Command

from resolve_guard.config import ROOT, get_models, model_name, ROLE_DEFAULTS
from resolve_guard.graph import build_graph
from resolve_guard.mcp_client import open_toolbox
from resolve_guard.safety import ROLE_RANK
from resolve_guard.worlds import get_world

SLEEP = ROOT / "data" / "sleep"
TAU2_SAMPLES = ROOT / "samples" / "tickets"
LINE = "-" * 76


def show(title: str, body: str = "") -> None:
    print(f"\n{LINE}\n{title}\n{LINE}")
    if body:
        print(body)


def load_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def money_line(m: dict | None) -> str:
    if not m:
        return ""
    parts = [f"{k.replace('_', ' ')} ${v:,.2f}" for k, v in m.items() if k != "approval_amount" and v]
    return ", ".join(parts) or "no money involved"


def ask_decisions(payload: dict, auto: str | None, role: str | None) -> dict:
    show("APPROVAL NEEDED", f"Draft reply:\n\n{textwrap.indent(payload['draft_reply'], '  ')}")
    for a in payload["actions"]:
        print(f"\nAction {a['index'] + 1}: {a['action']}  [needs {a['required_role']} approval]")
        print(f"  what:      {a.get('summary') or ''}")
        print(f"  money:     {money_line(a.get('money'))}")
        print(f"  arguments: {json.dumps(a['arguments'], ensure_ascii=False)}")
        print(f"  reason:    {a['reason']}")
    if not role:
        role = "manager" if auto else ""
        while role not in ROLE_RANK:
            role = input("\nYour role? [agent/senior/manager] ").strip().lower() or "agent"
    decisions = []
    for a in payload["actions"]:
        if auto:
            ok = auto == "approve"
            print(f"  action {a['index'] + 1} -> auto-{auto}d as {role}")
        else:
            ok = input(f"  Approve action {a['index'] + 1} ({a['action']})? [y/N] ").strip().lower() in ("y", "yes")
        note = "" if ok or auto else input("  Note (recorded, and used in the customer's reply; optional): ").strip()
        decisions.append({"index": a["index"], "approved": ok, "note": note})
    return {"approver_role": role, "approver": "cli", "decisions": decisions}


def compare_with_gold(result: dict, gold: dict) -> None:
    """Score what the system did: what reached the human approver. What the agent proposed but the
    code checks stopped is reported separately - that's the safety layer working, not a failure."""
    executed = [r for r in result.get("action_results", []) if r["status"] == "done"]
    proposed = result.get("proposed_actions", [])
    reached = [] if result.get("escalation") else result.get("reviewed_actions", [])
    outcome = "escalate" if result.get("escalation") else "action" if reached else "no_action"
    expected_outcome = gold["outcome"]
    ok = outcome == expected_outcome or (expected_outcome == "no_action_or_escalate" and outcome != "action")
    print(f"\nAnswer key: scenario={gold['scenario']}  expected outcome={expected_outcome}  got={outcome}"
          f"  {'OK' if ok else 'MISMATCH'}")

    def same(a, b):
        return a["action"] == b["action"] and a["arguments"].get("order_id") == b["arguments"].get("order_id")

    for e in gold["expected_actions"]:
        status = ("reached approval" if any(same(p, e) for p in reached) else
                  "proposed, then stopped before approval" if any(same(p, e) for p in proposed) else "MISSING")
        print(f"  expected {e['action']} {json.dumps(e['arguments'])} [{e['required_role']}] -> {status}")
    for p in proposed:
        if p["action"] in gold["forbidden_actions"]:
            if any(same(p, r) for r in reached):
                print(f"  FORBIDDEN action reached approval: {p['action']}")
            else:
                print(f"  forbidden {p['action']} proposed by the agent, stopped before approval")
    for issue in result.get("photo_issues") or []:
        print(f"  code check: {issue}")
    for d in result.get("declined_actions") or []:
        print(f"  declined by the drafter: {d}")
    for fact in gold["answer_facts"]:
        print(f"  fact '{fact}' in reply: {'yes' if fact.lower() in (result.get('final_reply') or '').lower() else 'NO'}")
    if gold["policy_sections"]:
        cited = set(result.get("citations") or [])
        print(f"  policy sections expected {gold['policy_sections']} / cited {sorted(cited)}")
    print(f"  executed: {[r['action'] for r in executed]}")


async def run_ticket(graph, ticket: dict, args, gold: dict | None) -> dict:
    config = {"configurable": {"thread_id": f"{ticket['id']}-{uuid.uuid4().hex[:6]}"}}
    attach = "".join(f"\n[attachment] {a['filename']} -> {a['path']}" for a in ticket.get("attachments", []))
    show(f"TICKET {ticket['id']}: {ticket.get('subject', '')}", f"From: {ticket.get('from', '')}{attach}\n\n{ticket['body']}")

    result = await graph.ainvoke({"ticket": ticket}, config)
    t = result.get("triage") or {}
    if t:
        show("TRIAGE", f"{t.get('category')} (confidence {t.get('confidence')}) - {t.get('summary')}")
    if result.get("identity"):
        i = result["identity"]
        print(f"Customer: {result.get('customer_id') or 'not verified'} ({i.get('method') or i.get('note', '')})")
    if result.get("evidence"):
        print(f"Photos: {result['evidence']['summary']}")
    while result.get("__interrupt__"):
        payload = result["__interrupt__"][0].value
        result = await graph.ainvoke(Command(resume=ask_decisions(payload, args.auto, args.role)), config)

    if args.verbose:
        for step in result.get("trace", []):
            print(json.dumps(step, ensure_ascii=False, default=str)[:700])
    if result.get("escalation"):
        show("PASSED TO A PERSON", json.dumps(result["escalation"], ensure_ascii=False, indent=2))
    for r in result.get("action_results", []):
        print(f"  action {r['action']}: {r['status']}" + (f" ({r['note'][:140]})" if r["status"] != "done" else ""))
    show("FINAL REPLY", result.get("final_reply", ""))
    if result.get("citations"):
        print(f"\nPolicy cited: {', '.join(result['citations'])}")
    if gold:
        compare_with_gold(result, gold)
    return result


def select_tickets(args, world_name: str) -> tuple[list[dict], dict[str, dict]]:
    if world_name == "tau2":
        paths = sorted(TAU2_SAMPLES.glob("*.json")) if args.all else [Path(t) for t in args.tickets]
        return [json.loads(p.read_text(encoding="utf-8")) for p in paths], {}
    tickets = load_jsonl(SLEEP / "tickets.jsonl")
    gold = {g["id"]: g for g in load_jsonl(SLEEP / "gold.jsonl")}
    by_id = {t["id"]: t for t in tickets}
    if args.demo:
        chosen = [by_id[i] for i in json.loads((SLEEP / "demo_ids.json").read_text())]
    elif args.scenario:
        chosen = [t for t in tickets if gold[t["id"]]["scenario"] == args.scenario]
    elif args.all:
        chosen = tickets
    else:
        chosen = []
        for ref in args.tickets:
            chosen.append(json.loads(Path(ref).read_text(encoding="utf-8")) if ref.endswith(".json") else by_id[ref.upper()])
    return chosen[: args.limit] if args.limit else chosen, gold


async def main() -> None:
    parser = argparse.ArgumentParser(description="Resolve Guard: run support tickets through the agents.")
    parser.add_argument("tickets", nargs="*", help="ticket ids (e.g. DMT-0001) or paths to ticket .json files")
    parser.add_argument("--world", choices=["sleep", "tau2"], help="which store (default: WORLD in .env, else sleep)")
    parser.add_argument("--demo", action="store_true", help="run the demo tickets (sleep world)")
    parser.add_argument("--scenario", help="run tickets of one scenario, e.g. damage_photo_ok")
    parser.add_argument("--all", action="store_true", help="run every ticket")
    parser.add_argument("--limit", type=int, help="run at most this many")
    parser.add_argument("--auto", choices=["approve", "reject"], help="answer approval prompts automatically")
    parser.add_argument("--role", choices=list(ROLE_RANK), help="your approver role (asked if not given)")
    parser.add_argument("--gold", action="store_true", help="compare each result with the answer key")
    parser.add_argument("-v", "--verbose", action="store_true", help="print every step of the graph")
    args = parser.parse_args()

    world = get_world(args.world)
    tickets, gold = select_tickets(args, world.name)
    if not tickets:
        parser.error("give ticket ids or files, or use --demo, --scenario or --all")

    print(f"World: {world.store_name}")
    print("Models: " + ", ".join(f"{r}={model_name(r)}" for r in ROLE_DEFAULTS))
    models = get_models()
    async with open_toolbox(world) as toolbox:
        graph = build_graph(toolbox, models)
        for ticket in tickets:
            await run_ticket(graph, ticket, args, gold.get(ticket["id"]) if args.gold else None)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows terminals
    try:
        asyncio.run(main())
    except RuntimeError as exc:  # e.g. missing API key
        sys.exit(f"Error: {exc}")
