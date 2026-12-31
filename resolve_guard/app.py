"""Resolve Guard approval desk: a web page where tickets go to the agents and wait for a person's decision.

    python -m resolve_guard.app                     # opens http://127.0.0.1:7860 (local store copy)
    python -m resolve_guard.app --store turso       # approved actions change the Turso database
    python -m resolve_guard.app --max-cost 2        # stop accepting tickets after $2 of model calls
    python -m resolve_guard.app --demo              # the public demo's settings (used on Hugging Face Spaces)

Left: the queue, and a form to send a ticket (start from any of the 465 sample tickets, edit it, or add photos).
Right: the selected ticket: what the agents found, the actions they propose, the draft reply, and the decision.
Everything the agents and the person do is written to the hash-chained audit log, shown under each ticket.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import uuid
from pathlib import Path

import gradio as gr

from resolve_guard.config import ROOT
from resolve_guard.desk import Case, Desk, DeskError, Limits, OPEN_STATUSES, save_photos
from resolve_guard.safety import ROLE_RANK

SLEEP = ROOT / "data" / "sleep"
ROLES = list(ROLE_RANK)
LIMITS = "Agents can approve up to $150, senior agents up to $750, managers anything above."
RESULT_LABELS = {"done": "Done", "rejected": "Rejected", "blocked": "Blocked by the code checks", "failed": "Failed"}
PLACEHOLDER = "### No ticket selected\nPick a ticket from the queue, or send one with the form on the left."

CSS = """
.gradio-container {max-width: 1500px !important}
#queue table {font-size: 0.9rem}
.small-note {color: var(--body-text-color-subdued); font-size: 0.85rem}
"""


# ---------------------------------------------------------------------- samples

def load_samples() -> tuple[dict[str, dict], list[tuple[str, str]]]:
    """The sample tickets, and dropdown choices with the 16 demo tickets first."""
    tickets = {json.loads(l)["id"]: json.loads(l) for l in open(SLEEP / "tickets.jsonl", encoding="utf-8")}
    gold = {json.loads(l)["id"]: json.loads(l) for l in open(SLEEP / "gold.jsonl", encoding="utf-8")}
    demo = json.loads((SLEEP / "demo_ids.json").read_text(encoding="utf-8"))

    def label(tid: str) -> str:
        t, scenario = tickets[tid], gold.get(tid, {}).get("scenario", "")
        photos = " · photo" if t.get("attachments") else ""
        return f"{tid} · {t.get('subject') or '(no subject)'} · {scenario.replace('_', ' ')}{photos}"

    order = demo + [t for t in tickets if t not in demo]
    return tickets, [("Blank ticket", "")] + [(label(t), t) for t in order]


# ---------------------------------------------------------------------- formatting

def cell(text) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def money_line(m: dict | None) -> str:
    if not m:
        return ""
    parts = [f"{k.replace('_', ' ')} ${v:,.2f}" for k, v in m.items() if k != "approval_amount" and v]
    return ", ".join(parts) or "no money involved"


def status_text(case: Case) -> str:
    quick = (case.state.get("quick") or {}).get("kind")
    if quick:
        return "Answered from the cache" if quick == "cached" else "Answered instantly"
    if case.status == "waiting" and case.required_role:
        return f"Waiting for {case.required_role} approval"
    return case.label


def queue_rows(cases: list[Case]) -> list[list]:
    return [[c.number, c.ticket["id"], status_text(c), f"${c.cost:.3f}"] for c in cases]


def photo_items(case: Case) -> list[tuple[str, str]]:
    findings = {p["filename"]: p for p in ((case.state.get("evidence") or {}).get("photos") or [])}
    items = []
    for att in case.ticket.get("attachments") or []:
        path = Path(att["path"]) if Path(att["path"]).is_absolute() else ROOT / att["path"]
        p = findings.get(att["filename"])
        if p:
            damage = f"{p.get('damage_type') or 'damage'} ({p.get('severity')})" if p.get("damage_visible") else "no damage visible"
            caption = f"{att['filename']}: {p.get('shows', '')} Damage: {damage}. Matches the claim: " \
                      f"{'yes' if p.get('matches_customer_claim') else 'no'}."
        else:
            caption = att["filename"]
        if path.exists():
            items.append((str(path), caption))
    return items


def findings_md(case: Case) -> str:
    s = case.state
    lines = []
    if case.status in ("queued", "running"):
        return "The agents are working on this ticket. This usually takes 20 to 40 seconds."
    if case.status == "error":
        return f"**Something went wrong:** {case.error}"
    quick = s.get("quick") or {}
    if quick.get("kind") == "cached":
        return (f"- **Answered from the cache:** the same question as {quick.get('source_ticket')}, answered by the "
                f"agents on {str(quick.get('created'))[:10]} ({round(quick.get('similarity', 1) * 100)}% of the words "
                "match). No model calls, no cost.\n- Only general answers are saved: nothing about a customer, their "
                "orders or photos. Saved answers expire after a week and whenever the policy changes.")
    if quick.get("kind"):
        what = {"greeting": "a greeting", "thanks": "a thank-you", "identity": "a question about who the assistant is"}
        return (f"- **Answered instantly:** the message is only {what.get(quick['kind'], 'small talk')}, so it got a "
                "written reply without running the agents. No model calls, no cost.")
    screen = s.get("screen") or {}
    if screen.get("quarantine"):
        lines.append(f"- **Screen:** flagged as an attack. {screen.get('reason') or ''}")
    t = s.get("triage") or {}
    if t:
        lines.append(f"- **Request:** {t.get('category', '').replace('_', ' ')} "
                     f"({round((t.get('confidence') or 0) * 100)}% sure). {t.get('summary') or ''}")
    ident = s.get("identity") or {}
    if s.get("customer_id"):
        lines.append(f"- **Customer:** `{s['customer_id']}`, verified by {str(ident.get('method') or '').replace('_', ' ')}")
    elif ident:
        lines.append(f"- **Customer:** not verified. {ident.get('note') or ''}")
    if s.get("evidence"):
        lines.append(f"- **Photos:** {s['evidence'].get('summary', '')}")
        for p in s["evidence"].get("photos") or []:
            damage = f"{p.get('damage_type') or 'damage'}, {p.get('severity')}" if p.get("damage_visible") else "no damage visible"
            lines.append(f"    - {p['filename']}: {p.get('product_type')}; {damage}; matches the claim: "
                         f"{'yes' if p.get('matches_customer_claim') else '**no**'}")
    sections = s.get("policy_sections") or []
    if sections:
        cited = set(s.get("citations") or [])
        names = [f"`{x['id']}`" + (f" {x.get('title')}" if x.get("title") else "") + (" (cited)" if x["id"] in cited else "")
                 for x in sections[:6]]
        lines.append("- **Policy found:** " + "; ".join(names))
    for issue in s.get("photo_issues") or []:
        lines.append(f"- **Stopped by the photo check:** {issue}")
    for d in s.get("declined_actions") or []:
        lines.append(f"- **Ruled out by the drafter:** {d}")
    if case.status == "escalated":
        lines.append(f"- **Passed to a person because:** {(s.get('escalation') or {}).get('reason') or 'out of scope'}")
    return "\n".join(lines) or "Nothing to show yet."


def actions_md(case: Case) -> str:
    actions = (case.payload or {}).get("actions") or []
    if not actions:
        return ""
    checks = case.state.get("reviewed_actions") or []
    blocks = ["#### Proposed actions"]
    for a in actions:
        i = a["index"]
        check = checks[i].get("check") if i < len(checks) else ""
        lines = [f"**{i + 1}. `{a['action']}`** · needs **{a['required_role']}** approval"]
        if a.get("summary"):
            lines.append(cell(a["summary"]))
        if a.get("money"):
            lines.append(f"Money: {money_line(a['money'])}")
        lines.append(f"Agent's reason: {cell(a.get('reason'))}")
        if check:
            lines.append(f"Code check: {cell(check)}")
        blocks.append("  \n".join(lines))
    if case.status == "waiting":
        blocks.append(f"<span class='small-note'>{LIMITS} Nothing has changed in the store yet: these are "
                      "previews.</span>")
    return "\n\n".join(blocks)


def result_note(r: dict) -> str:
    """The store's answer, in words: its summary line if it sent JSON."""
    note = (r.get("note") or "").strip()
    if note.startswith("{"):
        try:
            data = json.loads(note)
            note = data.get("summary") or data.get("message") or note
        except ValueError:  # cut off at 500 characters: take the "summary" field if it's there
            m = re.search(r'"summary":\s*"([^"]+)"', note)
            note = m.group(1) if m else note
    return cell(note)[:300]


def outcome_md(case: Case) -> str:
    results = case.state.get("action_results") or []
    d = case.decision or {}
    lines = [f"Decided by **{d.get('approver')}** as **{d.get('approver_role')}**."] if d else []
    for i, r in enumerate(results, start=1):
        detail = result_note(r)
        lines.append(f"**{i}. `{r['action']}`**: {RESULT_LABELS.get(r['status'], r['status'])}" +
                     (f". {detail}" if detail else ""))
    if case.status == "escalated":
        lines.append("Passed to a person: the customer got a holding reply, and nothing was changed.")
    elif case.state.get("quick"):
        lines.append("Nothing to approve: the reply was written without the agents.")
    elif case.status == "answered":
        lines.append("Nothing needed approval: the reply was sent as drafted.")
    return "\n\n".join(lines)


def audit_md(desk: Desk, case: Case) -> str:
    records = desk.audit_trail(case)
    if not records:
        return "No audit records for this ticket yet."
    rows = ["| Time (UTC) | Event | Details |", "|---|---|---|"]
    for r in records:
        details = {k: v for k, v in r.items() if k not in ("time", "ticket_id", "event", "prev", "hash")}
        text = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False, default=str)}" for k, v in details.items())
        rows.append(f"| {r['time'][11:19]} | {r['event']} | {cell(text)[:260]} |")
    ok, n, message = desk.audit_check()
    return "\n".join(rows) + f"\n\n<span class='small-note'>Hash chain: {message} ({n} records in the log).</span>"


def role_warning(case: Case | None, role: str | None, approved: list[int] | None) -> str:
    if not case or not case.payload or role not in ROLE_RANK:
        return ""
    notes = []
    for a in case.payload["actions"]:
        if a["index"] in (approved or []) and ROLE_RANK[a["required_role"]] > ROLE_RANK[role]:
            notes.append(f"Action {a['index'] + 1} needs **{a['required_role']}** approval. "
                         f"Approved by {'an' if role == 'agent' else 'a'} {role}, the code checks will block it.")
    return "\n\n".join(f"⚠️ {n}" for n in notes)


# ---------------------------------------------------------------------- the page

def visitor_key(request: gr.Request | None, salt: bytes) -> str | None:
    """A hash of the visitor's address, for per-visitor limits. The address itself is never kept."""
    if request is None:
        return None
    headers = getattr(request, "headers", {}) or {}
    forwarded = headers.get("x-forwarded-for", "") if hasattr(headers, "get") else ""
    host = forwarded.split(",")[0].strip() or getattr(getattr(request, "client", None), "host", "") or ""
    return hashlib.sha256(salt + host.encode()).hexdigest()[:16] if host else None


def build_app(desk: Desk, *, shared: bool = True, store_label: str = "", samples=None, demo: bool = False) -> gr.Blocks:
    tickets, choices = samples or load_samples()
    salt = os.urandom(16)
    lim = desk.limits

    def owner_filter(owner: str):
        return None if shared else owner

    def header(owner: str, request: gr.Request | None = None) -> str:
        ok, n, message = desk.audit_check()
        audit = "intact" if ok else f"**PROBLEM: {message}**"
        if not demo:
            return (f"**Store:** {store_label} · **Spent this session:** ${desk.spent:.2f} of ${desk.max_cost:.2f} · "
                    f"**Audit log:** {audit} ({n} records)")
        parts = [f"**Store:** {store_label}"]
        if lim.daily_budget is not None:
            parts.append(f"**Demo budget today:** ${max(lim.daily_budget - desk.daily.spent(), 0):.2f} "
                         f"of ${lim.daily_budget:.2f} left")
        used, allowed = desk.visitor_usage(visitor_key(request, salt))
        if allowed is not None:
            parts.append(f"**Your tickets today:** {used} of {allowed}")
        parts.append(f"**Audit log:** {audit}")
        return " · ".join(parts)

    def render(number: int | None):
        """Updates for every review component, in REVIEW order."""
        if not number:
            return [gr.update(value=PLACEHOLDER), gr.update(visible=False)] + [gr.skip()] * (len(REVIEW) - 2)
        case = desk.get(number)
        t = case.ticket
        waiting = case.status == "waiting"
        finished = case.status in ("done", "answered", "escalated")
        title = f"### Case {case.number} · {t['id']} · {status_text(case)}"
        if case.status in OPEN_STATUSES:
            title += " …"
        actions = (case.payload or {}).get("actions") or []
        reply = case.state.get("final_reply") or (case.payload or {}).get("draft_reply") or ""
        reply_label = "Reply sent to the customer" if case.state.get("final_reply") else "Draft reply (rewritten to match your decision)"
        return [
            gr.update(value=title),
            gr.update(visible=True),
            gr.update(value=f"**From:** {t.get('from', '')}  \n**Subject:** {t.get('subject') or '(none)'}"),
            gr.update(value=t.get("body", "")),
            gr.update(value=photo_items(case), visible=bool(t.get("attachments"))),
            gr.update(value=findings_md(case)),
            gr.update(value=actions_md(case), visible=bool(actions)),
            gr.update(value=reply, label=reply_label, visible=bool(reply)),
            gr.update(visible=waiting),
            gr.update(choices=[(f"{a['index'] + 1}. {a['action']}: {a.get('summary') or ''}"[:120], a["index"]) for a in actions],
                      value=[a["index"] for a in actions]) if waiting else gr.skip(),
            gr.update(value="" if not waiting else role_warning(case, ROLES[0], [a["index"] for a in actions])),
            gr.update(visible=finished or case.status == "finishing"),
            gr.update(value=outcome_md(case) if case.status != "finishing" else "Carrying out your decision…"),
            gr.update(value=audit_md(desk, case)),
        ]

    def key(number: int | None) -> str:
        if not number:
            return ""
        case = desk.get(number)
        return f"{case.number}:{case.version}"

    def tick(selected, rendered, queue_sig, owner, request: gr.Request):
        rows = queue_rows(desk.cases(owner_filter(owner)))
        sig = json.dumps(rows)
        k = key(selected)
        review = render(selected) if k != rendered else [gr.skip()] * len(REVIEW)
        return [header(owner, request), rows if sig != queue_sig else gr.skip(), sig, *review, k]

    def pick(evt: gr.SelectData, owner):
        row = getattr(evt, "row_value", None)
        if not row:
            cases = desk.cases(owner_filter(owner))
            row = queue_rows(cases)[evt.index[0]] if evt.index and evt.index[0] < len(cases) else None
        number = int(row[0]) if row else None
        return [number, *render(number), key(number)]

    def load_sample(sample_id):
        t = tickets.get(sample_id or "")
        if not t:
            return "", "", "", gr.update(value=[], visible=False), gr.update(value=True, visible=False)
        shots = [(str(ROOT / a["path"]), a["filename"]) for a in t.get("attachments", []) if (ROOT / a["path"]).exists()]
        return (t["from"], t.get("subject", ""), t["body"], gr.update(value=shots, visible=bool(shots)),
                gr.update(value=True, visible=bool(shots)))

    def gallery_paths(value) -> list[str]:
        paths = []
        for item in value or []:
            if isinstance(item, (list, tuple)):
                item = item[0]
            if isinstance(item, dict):
                item = item.get("path") or (item.get("image") or {}).get("path")
            if item:
                paths.append(str(item))
        return paths

    def send(sender, subject, body, uploads, sample_id, keep_sample_photos, owner, request: gr.Request):
        sample = tickets.get(sample_id or "")
        sample_photos = (sample or {}).get("attachments", []) if keep_sample_photos else []
        try:
            paths = gallery_paths(uploads)
            if len(paths) + len(sample_photos) > lim.max_photos:
                raise DeskError(f"at most {lim.max_photos} photos per ticket")
            uploaded = save_photos(paths)
            unchanged = bool(sample) and not uploaded and keep_sample_photos and \
                (sender, subject, body) == (sample["from"], sample.get("subject", ""), sample["body"])
            case = desk.submit({"id": sample_id if unchanged else None, "from": (sender or "").strip(),
                                "subject": (subject or "").strip(), "body": body or "",
                                "attachments": list(sample_photos) + uploaded}, owner=owner,
                               visitor=visitor_key(request, salt))
        except DeskError as exc:
            raise gr.Error(str(exc)) from exc
        return [case.number, *render(case.number), key(case.number)]

    def send_demo(owner):
        demo_ids = json.loads((SLEEP / "demo_ids.json").read_text(encoding="utf-8"))
        number = None
        try:
            for tid in demo_ids:
                number = desk.submit(tickets[tid], owner=owner).number
        except DeskError as exc:
            if number is None:
                raise gr.Error(str(exc)) from exc
            gr.Warning(f"Stopped early: {exc}")
        return [number, *render(number), key(number)]

    def decide(selected, approver, role, approved, note):
        if not selected:
            raise gr.Error("Pick a ticket first")
        try:
            desk.decide(selected, approver=approver, role=role, approved=approved or [], note=note or "")
        except DeskError as exc:
            raise gr.Error(str(exc)) from exc
        return [*render(selected), key(selected)]

    def warn(selected, role, approved):
        return role_warning(desk.get(selected) if selected else None, role, approved)

    with gr.Blocks(title="Resolve Guard · approval desk", analytics_enabled=False) as app:
        owner = gr.State("local")
        selected = gr.State(None)
        rendered = gr.State("")
        queue_sig = gr.State("")

        gr.Markdown("# Resolve Guard · approval desk\nDriftmoor Sleep Co. support tickets. The agents read each email "
                    "and its photos, look up the order and the policy, and propose actions. Nothing changes in the "
                    "store until a person with the right approval level says yes.")
        if demo:
            gr.Markdown(
                "**This is a public demo.** Driftmoor Sleep Co. and its customers are fictional, and you play the "
                "approver. Each visitor sees only their own tickets, but everyone shares one copy of the store, which "
                "starts fresh when the demo restarts. Please don't write real personal details or upload personal "
                f"photos. To keep costs down, each visitor can send {lim.tickets_per_visitor} tickets a day; "
                "greetings and questions answered from the cache don't count. The code is on "
                "[GitHub](https://github.com/Tr3vour-svg/resolve-guard).")
        status = gr.Markdown(header("local"))

        with gr.Row(equal_height=False):
            with gr.Column(scale=5, min_width=420):
                queue = gr.Dataframe(headers=["Case", "Ticket", "Status", "Cost"],
                                     datatype=["number", "str", "str", "str"], value=[], interactive=False,
                                     label="Queue (click a row to review it)", elem_id="queue", wrap=True, max_height=420,
                                     column_widths=["12%", "22%", "48%", "18%"])
                with gr.Accordion("Send a ticket", open=True):
                    sample = gr.Dropdown(choices=choices, value=None, label="Start from a sample ticket (optional)",
                                         info="Type a ticket id or a word to search. The 16 demo tickets come first; you can edit "
                                              "everything before sending.",
                                         filterable=True)
                    sender = gr.Textbox(label="From", placeholder="customer@example.com")
                    subject = gr.Textbox(label="Subject")
                    body = gr.Textbox(label="Message", lines=7, max_length=lim.max_body_chars)
                    sample_photos = gr.Gallery(label="The sample's photos", columns=4, height=140,
                                               interactive=False, visible=False)
                    keep_photos = gr.Checkbox(value=True, label="Include the sample's photos", visible=False)
                    photos = gr.Gallery(label="Add your own photos (JPG or PNG, up to 5 MB each)", type="filepath",
                                        interactive=True, columns=4, height=140)
                    with gr.Row():
                        send_btn = gr.Button("Send to the agents", variant="primary")
                        demo_btn = gr.Button("Send all 16 demo tickets (about $0.70)", visible=not demo)
                    gr.Markdown("<span class='small-note'>Only a sender whose email matches a customer account is "
                                "verified. Unknown senders get general answers, never account details.</span>")

            with gr.Column(scale=7, min_width=520):
                review_title = gr.Markdown(PLACEHOLDER)
                with gr.Column(visible=False) as review_body:
                    with gr.Row(equal_height=False):
                        with gr.Column(scale=3):
                            email_head = gr.Markdown()
                            email_body = gr.Textbox(label="The customer's email", lines=7, interactive=False)
                        with gr.Column(scale=2):
                            evidence = gr.Gallery(label="Photos", columns=2,
                                                  height=230, interactive=False, visible=False)
                    with gr.Accordion("What the agents found", open=True):
                        found = gr.Markdown()
                    proposed = gr.Markdown(visible=False)
                    reply = gr.Textbox(label="Draft reply", lines=9, interactive=False, visible=False)
                    with gr.Group(visible=False) as decision_box:
                        gr.Markdown("#### Your decision")
                        with gr.Row():
                            approver = gr.Textbox(label="Your name", placeholder="e.g. Dana", scale=2)
                            role = gr.Radio(ROLES, value=ROLES[0], label="Your approval level", scale=3)
                        approve = gr.CheckboxGroup(label="Approve these actions (unticked ones are rejected)",
                                                   type="value", show_select_all=True)
                        warning = gr.Markdown()
                        note = gr.Textbox(label="Note for rejected actions (recorded, and used in the reply)", lines=2)
                        decide_btn = gr.Button("Submit decision", variant="primary")
                    with gr.Column(visible=False) as outcome_box:
                        gr.Markdown("#### Outcome")
                        outcome = gr.Markdown()
                    with gr.Accordion("Audit trail for this ticket", open=False):
                        trail = gr.Markdown()

        REVIEW = [review_title, review_body, email_head, email_body, evidence, found, proposed, reply,
                  decision_box, approve, warning, outcome_box, outcome, trail]

        timer = gr.Timer(2)
        timer.tick(tick, [selected, rendered, queue_sig, owner], [status, queue, queue_sig, *REVIEW, rendered],
                   show_progress="hidden")
        queue.select(pick, [owner], [selected, *REVIEW, rendered])
        sample.change(load_sample, [sample], [sender, subject, body, sample_photos, keep_photos])
        send_btn.click(send, [sender, subject, body, photos, sample, keep_photos, owner], [selected, *REVIEW, rendered])
        demo_btn.click(send_demo, [owner], [selected, *REVIEW, rendered])
        decide_btn.click(decide, [selected, approver, role, approve, note], [*REVIEW, rendered])
        role.change(warn, [selected, role, approve], [warning], show_progress="hidden")
        approve.change(warn, [selected, role, approve], [warning], show_progress="hidden")
        if not shared:  # each visitor sees only their own tickets
            app.load(lambda: uuid.uuid4().hex, None, [owner])
    return app


# ---------------------------------------------------------------------- main

def demo_state_dir() -> Path:
    """Where the demo keeps its budget, cache and audit log: Hugging Face's persistent /data if the Space has it."""
    data = Path("/data")
    if data.is_dir() and os.access(data, os.W_OK):
        return data / "resolve-guard"
    return ROOT / "logs"


def demo_limits() -> Limits:
    """The public demo's caps, adjustable with Space variables."""
    def env(name, default, cast):
        try:
            return cast(os.getenv(name) or default)
        except ValueError:
            return cast(default)

    return Limits(session_budget=env("DEMO_TOTAL_BUDGET", 25.0, float),
                  daily_budget=env("DEMO_DAILY_BUDGET", 2.0, float),
                  tickets_per_visitor=env("DEMO_TICKETS_PER_VISITOR", 5, int),
                  open_per_visitor=env("DEMO_OPEN_PER_VISITOR", 2, int),
                  max_body_chars=env("DEMO_MAX_CHARS", 3000, int),
                  max_photos=env("DEMO_MAX_PHOTOS", 3, int))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Resolve Guard approval desk (web page).")
    parser.add_argument("--store", choices=["local", "turso"], default="local",
                        help="local (default): a fresh copy, changes vanish when the page stops. turso: real changes")
    parser.add_argument("--max-cost", type=float, default=5.0, help="stop accepting tickets after this many USD (default 5)")
    parser.add_argument("--workers", type=int, default=2, help="tickets the agents work on at once (default 2)")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "7860")))
    parser.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    parser.add_argument("--demo", action="store_true",
                        help="public demo: local store only, each visitor sees only their own tickets, daily budget and "
                             "per-visitor limits (on by itself on Hugging Face Spaces)")
    args = parser.parse_args(argv)
    on_space = bool(os.getenv("SPACE_ID"))
    demo = args.demo or on_space

    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    if demo:  # the demo never touches the real database, whatever the settings say
        args.store = "local"
        for name in ("TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN"):
            os.environ.pop(name, None)
        state = demo_state_dir()
        os.environ.setdefault("ANSWER_CACHE_PATH", str(state / "answer-cache.json"))
    os.environ["STORE_BACKEND"] = args.store
    os.environ.setdefault("STORE_SIZE", "full")

    from resolve_guard import safety
    from resolve_guard.config import ROLE_DEFAULTS, get_models, model_name

    if demo:
        safety.AUDIT_LOG = state / "demo-audit.jsonl"
        limits, budget_path = demo_limits(), state / "demo-budget.json"
        label = "demo copy (shared by visitors, starts fresh when the demo restarts)"
    else:
        if args.store == "local":  # approvals on a throwaway copy don't belong in the real audit log
            safety.AUDIT_LOG = ROOT / "logs" / "desk-local-audit.jsonl"
        limits, budget_path = Limits(session_budget=args.max_cost), None
        label = ("Turso (approved actions are saved)" if args.store == "turso"
                 else "local copy (approved actions vanish when the page stops)")
    print("Models: " + ", ".join(f"{r}={model_name(r)}" for r in ROLE_DEFAULTS))
    print(f"Store: {label}. Audit log: {safety.AUDIT_LOG}")
    if demo:
        print(f"Demo limits: ${limits.daily_budget:.2f} a day, {limits.tickets_per_visitor} tickets per visitor a day, "
              f"${limits.session_budget:.2f} until restart")
    if args.store == "local":  # build the store file first (about a minute on a fresh Space), not inside a server
        from resolve_guard.mcp_servers.sleep_sql import local_store_path

        local_store_path(os.environ["STORE_SIZE"])
    print("Starting the MCP servers...")
    try:
        desk = Desk(get_models(), workers=args.workers, limits=limits, budget_path=budget_path).start()
    except RuntimeError as exc:
        sys.exit(f"Error: {exc}")
    try:
        build_app(desk, store_label=label, shared=not demo, demo=demo).launch(
            server_name="0.0.0.0" if on_space else "127.0.0.1", server_port=args.port,
            inbrowser=not (args.no_browser or on_space), theme=gr.themes.Soft(), css=CSS,
            allowed_paths=[str(ROOT / "data")])
    finally:
        desk.stop()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
