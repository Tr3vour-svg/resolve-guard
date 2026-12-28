"""Generate the Driftmoor policy library: about 2,000 sections of realistic, deliberately confusing content.

    python scripts/generate_policy_library.py

Writes data/sleep/policies/library/**.md next to the 14 core policy files. The core files are the
current US retail policy that the agents must apply; the library adds what a real support knowledge
base also contains: archived editions, other audiences (wholesale, hospitality) and regions (Canada,
UK), state addenda, product pages and spec sheets, carrier procedures, a promo archive full of
lookalike codes, FAQs, canned replies, internal procedures, resolved case notes, legal terms and notices.
Every document has frontmatter saying who and when it applies to, so the agents can tell a
distractor from the policy that governs. Same seed -> same library.
"""

from __future__ import annotations

import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.library import cases, catalogs, content, parallel  # noqa: E402
from scripts.library.common import Phrase  # noqa: E402

OUT = ROOT / "data" / "sleep" / "policies" / "library"


def main():
    p = Phrase(20261220)
    docs = parallel.build() + catalogs.build(p, ROOT / "data" / "sleep" / "db.json") + content.build(p) + cases.build(p)
    if OUT.exists():
        shutil.rmtree(OUT)
    for d in docs:
        path = OUT / d.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(d.markdown(), encoding="utf-8")
    sections = [s for d in docs for s in d.sections]
    words = sum(len(s.text.split()) + len(s.title.split()) for s in sections)
    print(f"{len(docs)} documents, {len(sections)} sections, {words:,} words -> {OUT.relative_to(ROOT)}")
    for kind, n in sorted(Counter(d.path.split("/")[0] for d in docs for _ in d.sections).items(), key=lambda x: -x[1]):
        print(f"  {kind:12s} {n}")


if __name__ == "__main__":
    main()
