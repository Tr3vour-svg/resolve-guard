"""Builds a folder ready to upload as a Hugging Face Space (the public demo).

    python scripts/build_space.py                      # -> ../resolve-guard-space
    python scripts/build_space.py --out D:/somewhere   # another folder

The folder holds only what the demo needs: the code, the Driftmoor data, an app.py that starts the approval page
in demo mode, and a README with the Space's settings. No .env, no keys, no store database (the Space builds it
when it starts). Keys go in the Space's settings as secrets; see the README section "Public demo".
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GRADIO_VERSION = "6.34.0"

COPY = [
    "resolve_guard",
    "scripts/__init__.py",
    "scripts/expand_store.py",
    "scripts/generate_sleep_world.py",
    "data/sleep/db.json",
    "data/sleep/tickets.jsonl",
    "data/sleep/gold.jsonl",
    "data/sleep/demo_ids.json",
    "data/sleep/photos",
    "data/sleep/policies",
    "LICENSE",
]
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", "*.tmp", ".DS_Store")
NEVER = (".env", "store.db", "store-core.db", "turso-replica", "audit.jsonl", "answer-cache.json")

APP = '''"""Hugging Face Spaces entry point: the Resolve Guard approval desk, in demo mode."""

from resolve_guard.app import main

if __name__ == "__main__":
    main(["--demo"])
'''

README = f"""---
title: Resolve Guard
emoji: 🛏️
colorFrom: indigo
colorTo: blue
sdk: gradio
sdk_version: {GRADIO_VERSION}
python_version: "3.12"
app_file: app.py
pinned: false
license: mit
short_description: Multi-agent support desk; a person approves each change
---

# Resolve Guard: approval desk demo

A multi-agent customer support system for a fictional mattress store, Driftmoor Sleep Co. Agents built with
LangGraph read each email and its photos, look up the order through MCP tools, check the store policy, and propose
actions. Nothing changes in the store until a person with the right approval level says yes, and every step is
written to a hash-chained audit log.

Try it: pick a sample ticket (the 16 demo tickets come first), send it to the agents, then review and approve or
reject what they propose. Say hello, or ask who you're talking to, to meet Luna, the store's assistant.

Each visitor can send a few tickets a day, and the demo has a daily budget. Greetings and repeated general questions
are answered instantly and don't count.

Code, tests and evaluation results: https://github.com/Tr3vour-svg/resolve-guard
"""


SHORT_DESCRIPTION_MAX = 60  # Hugging Face rejects the upload if short_description is longer


def check_metadata(readme: str) -> dict[str, str]:
    """The README's front matter as a dict, checked against the Hub's rules before anything is uploaded."""
    if not readme.startswith("---\n"):
        raise SystemExit("the Space README must start with front matter")
    meta = {}
    for line in readme.split("---\n", 2)[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip('"')
    for key in ("title", "sdk", "sdk_version", "app_file", "short_description"):
        if not meta.get(key):
            raise SystemExit(f"the Space README needs '{key}'")
    if len(meta["short_description"]) > SHORT_DESCRIPTION_MAX:
        raise SystemExit(f"short_description is {len(meta['short_description'])} characters; "
                         f"Hugging Face allows {SHORT_DESCRIPTION_MAX}")
    return meta


def requirements() -> str:
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    keep = [l for l in lines if l.strip() and not l.split("#")[0].strip().lower().startswith(("pytest", "gradio"))]
    return "\n".join(keep) + "\n"  # the Space installs Gradio itself, at sdk_version


def build(out: Path) -> list[Path]:
    check_metadata(README)
    if out.resolve() == ROOT or ROOT in out.resolve().parents:
        raise SystemExit("choose an output folder outside the project")
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for rel in COPY:
        src = ROOT / rel
        if not src.exists():
            raise SystemExit(f"missing: {rel}")
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest, ignore=SKIP)
        else:
            shutil.copy2(src, dest)
    (out / "app.py").write_text(APP, encoding="utf-8")
    (out / "README.md").write_text(README, encoding="utf-8")
    (out / "requirements.txt").write_text(requirements(), encoding="utf-8")
    files = sorted(p for p in out.rglob("*") if p.is_file())
    leaked = [p for p in files if any(n in p.name for n in NEVER)]
    if leaked:
        raise SystemExit(f"refusing to build: {leaked}")
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Hugging Face Space folder.")
    parser.add_argument("--out", type=Path, default=ROOT.parent / "resolve-guard-space")
    args = parser.parse_args()
    files = build(args.out)
    size = sum(p.stat().st_size for p in files) / 1e6
    print(f"Built {args.out} ({len(files)} files, {size:.1f} MB).")
    print("Upload it with:  hf upload <your-username>/resolve-guard \"" + str(args.out) + "\" . --repo-type=space")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
