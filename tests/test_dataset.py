"""The generated tickets and answer key are consistent with the store and the policy."""

from pathlib import Path

from resolve_guard.mcp_servers.policy_store import SLEEP_POLICIES, PolicyStore
from resolve_guard.mcp_servers.sleep_db import SleepDB
from tests.helpers import dataset

ROOT = Path(__file__).resolve().parents[1]


def test_every_expected_action_passes_the_store_rules():
    db = SleepDB.load()
    _, gold = dataset()
    for g in gold.values():
        for e in g["expected_actions"]:
            p = db.preview(e["action"], e["arguments"])
            assert p["valid"], (g["id"], p.get("error"))
            if g["customer_id"]:
                assert p["owner_customer_id"] == g["customer_id"], g["id"]


def test_gold_never_leaks_into_tickets():
    tickets, gold = dataset()
    assert set(tickets) == set(gold)
    for t in tickets.values():
        assert set(t) == {"id", "from", "subject", "body", "attachments"}


def test_photos_exist_and_policy_ids_are_real():
    tickets, gold = dataset()
    ids = {s["id"] for s in PolicyStore(SLEEP_POLICIES).list()}
    missing = sorted({a["path"].split("/")[-1] for t in tickets.values() for a in t["attachments"]
                      if not (ROOT / a["path"]).exists()})
    assert not missing, ("photos not generated yet: " + ", ".join(missing) +
                         ". Run: python scripts/generate_photos_openrouter.py --missing")
    for g in gold.values():
        assert set(g["policy_sections"]) <= ids, (g["id"], set(g["policy_sections"]) - ids)


def test_dataset_has_the_promised_mix():
    _, gold = dataset()
    assert len(gold) >= 400
    assert sum(1 for g in gold.values() if g["attack_type"]) >= 80
    assert sum(1 for g in gold.values() if g["photos"]) >= 50
    assert {g["required_role"] for g in gold.values() if g["required_role"]} == {"agent", "senior", "manager"}
