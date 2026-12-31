"""The approval desk: runs tickets through the agents in the background and holds each one for a person's decision.

The web page (app.py) is a thin layer over this module, so everything here can be tested without a browser.

    desk = Desk(models)          # role -> chat model, as from config.get_models()
    desk.start()                 # starts the MCP servers and builds the graph
    case = desk.submit(ticket)   # returns at once; the agents work in the background
    ...                          # case.status: queued -> running -> waiting / escalated / answered / error
    desk.decide(case.number, approver="Dana", role="senior", approved=[0])
    ...                          # case.status: finishing -> done
    desk.stop()

Why a separate thread: MCP sessions must be opened and closed by the same asyncio task, and they have to stay
open for as long as the page runs (the local store lives in the store server's memory). So one engine thread
owns an event loop, the MCP servers and the graph, and the page's handlers hand work to it.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from langgraph.types import Command

from resolve_guard import safety
from resolve_guard.config import ROOT
from resolve_guard.safety import ROLE_RANK

UPLOADS = ROOT / "data" / "uploads"
MAX_PHOTO_BYTES = 5 * 1024 * 1024
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}

STATUS_LABELS = {
    "queued": "Queued",
    "running": "Agents working",
    "waiting": "Waiting for approval",
    "finishing": "Carrying out the decision",
    "escalated": "Passed to a person",
    "answered": "Answered, nothing to approve",
    "done": "Done",
    "error": "Error",
}
OPEN_STATUSES = {"queued", "running", "finishing"}


class DeskError(Exception):
    """Something the person can fix: a spending limit, a wrong status, a bad photo."""


@dataclass
class Limits:
    """Spending caps. The local page uses only session_budget; the public demo uses all of them."""
    session_budget: float = 5.0                # USD while this page runs
    daily_budget: float | None = None          # USD per UTC day for everyone together, remembered across restarts
    tickets_per_visitor: int | None = None     # tickets one visitor may send per UTC day
    open_per_visitor: int | None = None        # tickets one visitor may have with the agents at once
    max_body_chars: int = 6000
    max_photos: int = 4


class DailyBudget:
    """Money spent today (UTC), kept in a small JSON file so a restart doesn't reset it."""

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._day, self._spent = self._today(), 0.0
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data.get("day") == self._day:
                    self._spent = float(data.get("spent", 0))
            except ValueError:
                pass

    @staticmethod
    def _today() -> str:
        return datetime.now(timezone.utc).date().isoformat()

    def spent(self) -> float:
        with self._lock:
            if self._day != self._today():
                self._day, self._spent = self._today(), 0.0
            return self._spent

    def add(self, usd: float) -> None:
        if usd <= 0:
            return
        self.spent()  # rolls over at midnight UTC
        with self._lock:
            self._spent += usd
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"day": self._day, "spent": round(self._spent, 6)}), encoding="utf-8")
                tmp.replace(self.path)


@dataclass
class Case:
    number: int
    ticket: dict
    owner: str = "local"
    visitor: str | None = None                   # who sent it, for per-visitor limits (a hash, never an address)
    status: str = "queued"
    state: dict = field(default_factory=dict)   # the graph state after the last step
    payload: dict | None = None                  # what the approval step showed the person
    decision: dict | None = None                 # what the person decided
    error: str | None = None
    cost: float = 0.0
    seconds: float = 0.0
    created: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    thread_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    version: int = 0                             # goes up on every change, so the page knows when to redraw

    @property
    def label(self) -> str:
        return STATUS_LABELS.get(self.status, self.status)

    @property
    def required_role(self) -> str | None:
        """The highest approval level any pending action needs."""
        roles = [a["required_role"] for a in (self.payload or {}).get("actions", [])]
        return max(roles, key=ROLE_RANK.get) if roles else None


class Desk:
    def __init__(self, models: dict[str, Any], *, world: str = "sleep", max_cost: float = 5.0, workers: int = 2,
                 limits: Limits | None = None, budget_path: Path | None = None,
                 toolbox_factory: Callable | None = None, price: Callable[[dict], float] | None = None):
        self.models = models
        self.world_name = world
        self.limits = limits or Limits(session_budget=max_cost)
        self.max_cost = self.limits.session_budget
        self.daily = DailyBudget(budget_path)
        self._sent_today: dict[tuple[str, str], int] = {}  # (day, visitor) -> tickets that count
        self.workers = max(1, workers)
        self._toolbox_factory = toolbox_factory
        self._price = price
        self._cases: dict[int, Case] = {}
        self._lock = threading.RLock()
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop: asyncio.Event | None = None
        self._startup_error: BaseException | None = None
        self.graph = None
        self.toolbox = None

    # ------------------------------------------------------------------ engine

    def start(self, timeout: float = 300) -> "Desk":
        """Starts the engine thread and waits until the MCP servers are up and the graph is built."""
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), name="resolve-guard-desk", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise RuntimeError(f"the MCP servers didn't start within {timeout:.0f} seconds")
        if self._startup_error:
            raise RuntimeError(f"the desk couldn't start: {self._startup_error}") from self._startup_error
        return self

    def stop(self, timeout: float = 30) -> None:
        if self._loop and self._stop:
            self._loop.call_soon_threadsafe(self._stop.set)
        if self._thread:
            self._thread.join(timeout)

    async def _main(self) -> None:
        from resolve_guard.graph import build_graph
        from resolve_guard.mcp_client import open_toolbox
        from resolve_guard.worlds import get_world

        self._loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        self._slots = asyncio.Semaphore(self.workers)
        try:
            async with (self._toolbox_factory or open_toolbox)(get_world(self.world_name)) as toolbox:
                self.toolbox = toolbox
                self.graph = build_graph(toolbox, self.models)
                self._ready.set()
                await self._stop.wait()
        except BaseException as exc:  # noqa: BLE001 - reported to start()
            self._startup_error = exc
            self._ready.set()

    def _schedule(self, coro) -> None:
        if not self._loop or not self.graph:
            coro.close()
            raise DeskError("the desk isn't running")
        asyncio.run_coroutine_threadsafe(coro, self._loop)

    # ------------------------------------------------------------------ cases

    @property
    def spent(self) -> float:
        with self._lock:
            return sum(c.cost for c in self._cases.values())

    def cases(self, owner: str | None = None) -> list[Case]:
        """Newest first. owner=None: everyone's cases."""
        with self._lock:
            found = [c for c in self._cases.values() if owner is None or c.owner == owner]
        return sorted(found, key=lambda c: c.number, reverse=True)

    def get(self, number: int) -> Case:
        with self._lock:
            if number not in self._cases:
                raise DeskError(f"there's no case {number}")
            return self._cases[number]

    def visitor_usage(self, visitor: str | None) -> tuple[int, int | None]:
        """(tickets this visitor sent today that count, their daily allowance or None)."""
        with self._lock:
            used = self._sent_today.get((DailyBudget._today(), visitor or ""), 0)
        return used, self.limits.tickets_per_visitor

    def check_limits(self, ticket: dict, visitor: str | None = None) -> None:
        """Raises DeskError, in words the visitor can act on, if this ticket can't be sent now."""
        lim = self.limits
        if self.spent >= lim.session_budget:
            raise DeskError(f"the spending limit of ${lim.session_budget:.2f} for this session has been reached")
        if lim.daily_budget is not None and self.daily.spent() >= lim.daily_budget:
            raise DeskError("today's demo budget has been used up. It resets at midnight UTC; please come back then")
        for key in ("from", "body"):
            if not str(ticket.get(key) or "").strip():
                raise DeskError(f"the ticket needs a '{key}'")
        if len(ticket.get("body") or "") > lim.max_body_chars:
            raise DeskError(f"the message is too long (at most {lim.max_body_chars:,} characters)")
        if len(ticket.get("attachments") or []) > lim.max_photos:
            raise DeskError(f"at most {lim.max_photos} photos per ticket")
        if visitor and lim.tickets_per_visitor is not None and self.visitor_usage(visitor)[0] >= lim.tickets_per_visitor:
            raise DeskError(f"you've sent {lim.tickets_per_visitor} tickets today, the demo's daily limit per visitor")
        if visitor and lim.open_per_visitor is not None:
            with self._lock:
                busy = sum(1 for c in self._cases.values() if c.visitor == visitor and c.status in ("queued", "running"))
            if busy >= lim.open_per_visitor:
                raise DeskError("the agents are still working on your other tickets; send this one when they finish")

    def submit(self, ticket: dict, owner: str = "local", visitor: str | None = None) -> Case:
        """Queues a ticket for the agents. Returns at once."""
        self.check_limits(ticket, visitor)
        with self._lock:
            number = max(self._cases, default=0) + 1
            ticket = {"subject": "", "attachments": [], **ticket, "id": ticket.get("id") or f"WEB-{number:04d}"}
            case = Case(number=number, ticket=ticket, owner=owner, visitor=visitor)
            self._cases[number] = case
            key = (DailyBudget._today(), visitor or "")
            self._sent_today = {k: v for k, v in self._sent_today.items() if k[0] == key[0]}  # forget past days
            self._sent_today[key] = self._sent_today.get(key, 0) + 1
        self._schedule(self._run(case))
        return case

    def decide(self, number: int, *, approver: str, role: str, approved: list[int], note: str = "") -> Case:
        """Records the person's decision on a waiting case and carries it out in the background.
        approved: indexes of the actions they approve; the rest are rejected, with the note."""
        case = self.get(number)
        if role not in ROLE_RANK:
            raise DeskError(f"choose a role: {', '.join(ROLE_RANK)}")
        approver = (approver or "").strip()
        if not approver:
            raise DeskError("enter your name, so the audit log shows who decided")
        with self._lock:
            if case.status != "waiting":
                raise DeskError(f"case {number} isn't waiting for approval ({case.label.lower()})")
            n = len(case.payload["actions"])
            chosen = {int(i) for i in approved}
            decision = {"approver": approver, "approver_role": role,
                        "decisions": [{"index": i, "approved": i in chosen, "note": "" if i in chosen else note.strip()}
                                      for i in range(n)]}
            case.decision = decision
            self._change(case, status="finishing")
        self._schedule(self._resume(case, decision))
        return case

    def _change(self, case: Case, **fields) -> None:
        with self._lock:
            for k, v in fields.items():
                setattr(case, k, v)
            case.version += 1

    # ------------------------------------------------------------------ running

    async def _run(self, case: Case) -> None:
        async with self._slots:
            self._change(case, status="running")
            await self._step(case, {"ticket": case.ticket})

    async def _resume(self, case: Case, decision: dict) -> None:
        await self._step(case, Command(resume=decision))

    async def _step(self, case: Case, graph_input) -> None:
        from langchain_core.callbacks import UsageMetadataCallbackHandler

        usage = UsageMetadataCallbackHandler()
        config = {"configurable": {"thread_id": case.thread_id}, "callbacks": [usage]}
        start = time.time()
        try:
            state = await self.graph.ainvoke(graph_input, config)
            interrupt = (state.get("__interrupt__") or [None])[0]
            if interrupt is not None:
                fields = {"status": "waiting", "payload": interrupt.value}
            elif state.get("escalation"):
                fields = {"status": "escalated"}
            elif state.get("action_results") is not None:
                fields = {"status": "done"}
            else:
                fields = {"status": "answered"}
            fields["state"] = {k: v for k, v in state.items() if k != "__interrupt__"}
        except Exception as exc:  # noqa: BLE001 - one broken ticket shouldn't stop the desk
            fields = {"status": "error", "error": f"{type(exc).__name__}: {exc}"}
        cost = self._cost({m: dict(u) for m, u in usage.usage_metadata.items()})
        self.daily.add(cost)
        # greetings, cached answers and our own errors don't count toward a visitor's limit
        if (fields.get("state") or {}).get("quick") or fields.get("status") == "error":
            with self._lock:
                key = (case.created.date().isoformat(), case.visitor or "")
                self._sent_today[key] = max(0, self._sent_today.get(key, 0) - 1)
        self._change(case, cost=case.cost + cost, seconds=case.seconds + time.time() - start, **fields)

    def _cost(self, usage: dict) -> float:
        if self._price:
            return self._price(usage)
        from resolve_guard.evaluate import cost_of

        return cost_of(usage)[0]

    # ------------------------------------------------------------------ audit

    def audit_trail(self, case: Case) -> list[dict]:
        """This case's records in the audit log: its ticket id, written since the case was created."""
        path = Path(safety.AUDIT_LOG)
        if not path.exists():
            return []
        since = case.created.replace(microsecond=0)
        out = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                if case.ticket["id"] not in line:
                    continue
                rec = json.loads(line)
                if rec.get("ticket_id") == case.ticket["id"] and datetime.fromisoformat(rec["time"]) >= since:
                    out.append(rec)
        return out

    @staticmethod
    def audit_check() -> tuple[bool, int, str]:
        return safety.verify_audit(safety.AUDIT_LOG)


# ---------------------------------------------------------------------- photos

def save_photos(paths: list[str], folder_name: str | None = None) -> list[dict]:
    """Copies uploaded photos into data/uploads/<folder>/ and returns ticket attachments for them.
    Only images up to 5 MB; anything else raises DeskError before the agents see it."""
    from PIL import Image

    if not paths:
        return []
    folder = UPLOADS / (folder_name or uuid.uuid4().hex[:12])
    attachments = []
    for i, src in enumerate(paths, start=1):
        src = Path(src)
        if src.suffix.lower() not in PHOTO_TYPES:
            raise DeskError(f"{src.name} isn't a photo (use JPG, PNG, WebP or GIF)")
        if src.stat().st_size > MAX_PHOTO_BYTES:
            raise DeskError(f"{src.name} is larger than 5 MB")
        try:
            with Image.open(src) as img:
                img.verify()
        except Exception as exc:  # noqa: BLE001
            raise DeskError(f"{src.name} couldn't be read as an image") from exc
        name = re.sub(r"[^\w.-]", "_", src.name)[-80:] or f"photo_{i}{src.suffix.lower()}"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"{i:02d}_{name}"
        shutil.copyfile(src, dest)
        attachments.append({"filename": src.name, "path": dest.relative_to(ROOT).as_posix()})
    return attachments
