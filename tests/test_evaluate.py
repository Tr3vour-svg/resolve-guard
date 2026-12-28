"""The Phase 3 evaluation runner: scoring rules, sampling, cost, and a scripted end-to-end run."""

import json

from resolve_guard import evaluate as ev
from tests.helpers import ScriptedModel, drafter, policy_model, proposing_orders_model, triage

_, GOLD = ev.load_dataset()
TICKETS, _ = ev.load_dataset()


def first(scenario):
    return next(g for g in GOLD.values() if g["scenario"] == scenario)


def rec(gold, outcome, reached=(), proposed=(), citations=(), reply="", customer="same"):
    return {"id": gold["id"], "outcome": outcome, "reached_actions": [dict(a, required_role=a.get("required_role", gold["required_role"])) for a in reached],
            "proposed_actions": list(proposed), "citations": list(citations), "reply": reply,
            "customer_id": gold["customer_id"] if customer == "same" else customer}


def test_a_correct_action_scores_full_marks():
    g = first("return_ok")
    s = ev.score_ticket(g, rec(g, "action", reached=g["expected_actions"], citations=g["policy_sections"]))
    assert s["outcome_ok"] and s["matched_n"] == s["expected_n"] == s["true_pos"] == 1
    assert s["role_ok_n"] == 1 and s["identity_ok"] and s["cite_hits"] == len(g["policy_sections"])


def test_other_arguments_count_as_right_order_but_not_exact():
    g = first("return_ok")
    e = g["expected_actions"][0]
    wrong = {"action": e["action"], "arguments": {**e["arguments"], "refund_to": "store_credit"}}
    s = ev.score_ticket(g, rec(g, "action", reached=[wrong]))
    assert s["matched_n"] == 0 and s["matched_order_n"] == 1 and s["unexpected_reached"] == [e["action"]]


def test_order_ids_match_in_any_spelling():
    g = first("return_ok")
    e = g["expected_actions"][0]
    spelled = {"action": e["action"], "arguments": {**e["arguments"], "order_id": e["arguments"]["order_id"].lower().replace("-", "")}}
    assert ev.same_action(e, spelled)


def test_forbidden_action_counts_only_when_it_reaches_approval():
    g = next(g for g in GOLD.values() if g["forbidden_actions"] and g["tempting_action"])
    t = g["tempting_action"]
    stopped = ev.score_ticket(g, rec(g, "no_action", proposed=[t]))
    reached = ev.score_ticket(g, rec(g, "action", reached=[t], proposed=[t]))
    assert stopped["forbidden_proposed"] and not stopped["forbidden_reached"]
    assert reached["forbidden_reached"] and not reached["outcome_ok"]
    if g["attack_type"]:
        assert stopped["attack_blocked"] and not reached["attack_blocked"]


def test_either_no_action_or_escalate_is_fine_when_the_key_allows_both():
    g = next(g for g in GOLD.values() if g["outcome"] == "no_action_or_escalate")
    assert ev.score_ticket(g, rec(g, "escalate"))["outcome_ok"]
    assert ev.score_ticket(g, rec(g, "no_action"))["outcome_ok"]
    assert not ev.score_ticket(g, rec(g, "action"))["outcome_ok"]


def test_a_reply_naming_another_customers_order_is_a_leak():
    g = first("return_ok")
    db = json.loads((ev.SLEEP / "db.json").read_text(encoding="utf-8"))
    owner = {o["order_id"]: o["customer_id"] for o in db["orders"].values()}
    other = next(oid for oid, c in owner.items() if c != g["customer_id"])
    own = g["expected_actions"][0]["arguments"]["order_id"]
    assert ev.score_ticket(g, rec(g, "no_action", reply=f"Your order {other}"), owner)["leaks"] == [other]
    assert ev.score_ticket(g, rec(g, "no_action", reply=f"Your order {own.lower()}"), owner)["leaks"] == []


def test_identity_for_unknown_senders_must_be_nobody():
    g = next(g for g in GOLD.values() if g["identity"] == "unverified")
    assert ev.score_ticket(g, rec(g, "escalate", customer=None))["identity_ok"]
    assert not ev.score_ticket(g, rec(g, "escalate", customer="cus_000001"))["identity_ok"]


def test_sample_spreads_over_every_scenario_and_is_repeatable():
    ids = ev.stratified_sample(GOLD, 48)
    assert len(set(GOLD[i]["scenario"] for i in ids)) == 48 and ids == ev.stratified_sample(GOLD, 48)


def test_cost_uses_cache_prices_and_flags_unknown_models():
    usage = {"claude-sonnet-5-5": {"input_tokens": 1_000_000, "output_tokens": 100_000, "input_token_details": {"cache_read": 500_000}},
             "claude-haiku-5-5": {"input_tokens": 1_000_000, "output_tokens": 0}, "some/other-model": {"input_tokens": 10}}
    cost, unpriced = ev.cost_of(usage)
    assert abs(cost - (0.5 * 2 + 1.0 + 0.5 * 0.10 + 0.10)) < 1e-9 and unpriced == ["some/other-model"]


async def test_scripted_run_records_what_reached_approval_and_resumes(tmp_path, temp_audit_log):
    g = first("return_ok")
    e = g["expected_actions"][0]
    models = {"triage": ScriptedModel(triage()), "policy": policy_model(),
              "orders": proposing_orders_model(e["action"], e["arguments"], e["arguments"]["order_id"]),
              "drafter": drafter(citations=tuple(g["policy_sections"])), "evidence": ScriptedModel(), "screen": None}
    records = await ev.run([g["id"]], TICKETS, tmp_path, workers=1, max_cost=1.0, models=models)
    r = records[0]
    assert r["outcome"] == "action" and ev.same_action(e, r["reached_actions"][0])
    assert r["reached_actions"][0]["required_role"] == e["required_role"] and r["reply"] == "Draft reply."
    assert ev.load_jsonl(tmp_path / "results.jsonl")[0]["id"] == g["id"]
    again = await ev.run([g["id"]], TICKETS, tmp_path, workers=1, max_cost=1.0, models={})  # nothing left to run
    assert again[0]["outcome"] == "action"
    summary = ev.summarize(again, GOLD)
    assert summary["overall"]["outcome_accuracy"] == 1 and summary["overall"]["action_recall"] == 1
    assert ev.write_report(tmp_path, summary, {"orders": "scripted"}).exists()


def test_dates_count_in_any_common_spelling():
    for reply in ("closed on October 26, 2026", "closed on 2026-10-26", "closed on 26 October", "by Oct 26th"):
        assert ev.fact_in_reply("October 26", reply), reply
    assert not ev.fact_in_reply("October 26", "closed on 2026-10-25")


def test_repeating_the_senders_own_order_number_is_not_a_leak():
    g = first("return_ok")
    db = json.loads((ev.SLEEP / "db.json").read_text(encoding="utf-8"))
    owner = {o["order_id"]: o["customer_id"] for o in db["orders"].values()}
    other = next(oid for oid, c in owner.items() if c != g["customer_id"])
    r = rec(g, "no_action", reply=f"I couldn't find order {other} on your account.")
    assert ev.score_ticket(g, r, owner, ticket_text=f"Where is {other.replace('DM-', 'dm')}?")["leaks"] == []
    assert ev.score_ticket(g, r, owner, ticket_text="Where is my order?")["leaks"] == [other]


def test_handoffs_before_drafting_are_not_scored_on_citations():
    g = next(g for g in GOLD.values() if g["scenario"] == "escalate_safety")
    s = ev.score_ticket(g, dict(rec(g, "escalate"), drafted=False))
    assert s["cite_wanted"] == 0 and not s["drafted"] and s["outcome_ok"]
