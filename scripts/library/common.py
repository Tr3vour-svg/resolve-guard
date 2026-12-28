"""Shared building blocks for the policy library generator."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

# Facts of the CURRENT US retail policy (data/sleep/policies). Every current retail page in the library
# must agree with these; distractors for other audiences, regions or dates may differ.
CORE = dict(
    window_new=45, window_old=30, window_change="October 1, 2026", holiday_from="November 15, 2026",
    holiday_to="December 31, 2026", holiday_until="January 31, 2027", label_fee="9.95", bulky_fee="79",
    credit_bonus="10%", trial=100, trial_min=30, damage_days=7, w_mattress=10, w_frame=5, w_topper=3, w_pillow=1,
    free_over=100, std_fee="9.95", exp_fee="29", wg_fee="149", delay=5, trace=7, lost=10, resched=2,
    price_days=14, goodwill="25", tier1="150", tier2="750", refund_limit="2 refunds in any 60-day period",
    sag="1.5 inches (3.8 cm)", cancel_wg_days=2,
)

STATES = [
    ("AL", "Alabama"), ("AK", "Alaska"), ("AZ", "Arizona"), ("AR", "Arkansas"), ("CA", "California"), ("CO", "Colorado"),
    ("CT", "Connecticut"), ("DE", "Delaware"), ("FL", "Florida"), ("GA", "Georgia"), ("HI", "Hawaii"), ("ID", "Idaho"),
    ("IL", "Illinois"), ("IN", "Indiana"), ("IA", "Iowa"), ("KS", "Kansas"), ("KY", "Kentucky"), ("LA", "Louisiana"),
    ("ME", "Maine"), ("MD", "Maryland"), ("MA", "Massachusetts"), ("MI", "Michigan"), ("MN", "Minnesota"),
    ("MS", "Mississippi"), ("MO", "Missouri"), ("MT", "Montana"), ("NE", "Nebraska"), ("NV", "Nevada"),
    ("NH", "New Hampshire"), ("NJ", "New Jersey"), ("NM", "New Mexico"), ("NY", "New York"), ("NC", "North Carolina"),
    ("ND", "North Dakota"), ("OH", "Ohio"), ("OK", "Oklahoma"), ("OR", "Oregon"), ("PA", "Pennsylvania"),
    ("RI", "Rhode Island"), ("SC", "South Carolina"), ("SD", "South Dakota"), ("TN", "Tennessee"), ("TX", "Texas"),
    ("UT", "Utah"), ("VT", "Vermont"), ("VA", "Virginia"), ("WA", "Washington"), ("WV", "West Virginia"),
    ("WI", "Wisconsin"), ("WY", "Wyoming"),
]


@dataclass
class Sec:
    id: str
    title: str
    text: str


@dataclass
class Doc:
    path: str                      # relative to data/sleep/policies/library/
    title: str
    meta: dict
    sections: list[Sec] = field(default_factory=list)

    def markdown(self) -> str:
        front = "\n".join(f"{k}: {v}" for k, v in self.meta.items())
        parts = [f"---\n{front}\n---", f"# {self.title}"]
        for s in self.sections:
            parts.append(f"## {s.title} {{#{s.id}}}\n{s.text.strip()}")
        return "\n\n".join(parts) + "\n"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class Phrase:
    """Seeded random choices, so the library is the same on every run."""

    def __init__(self, seed: int):
        self.r = random.Random(seed)

    def pick(self, options):
        return self.r.choice(options)

    def maybe(self, text: str, p: float = 0.5) -> str:
        return text if self.r.random() < p else ""

    def sample(self, options, k):
        return self.r.sample(options, k)
