"""The same graph and safety layer on the τ²-bench retail store."""

from langchain_core.messages import AIMessage
from langgraph.types import Command

from resolve_guard.graph import build_graph
from resolve_guard.mcp_client import open_toolbox
from resolve_guard.worlds import get_world
from tests.helpers import ScriptedModel, call, drafter, policy_model, triage

WORLD = get_world("tau2")
TICKET = {"id": "t1", "from": "ava.moore6020@example.com", "subject": "Return", "body": "Return my kettle from #W4817420",
          "attachments": []}
RETURN = {"order_id": "#W4817420", "item_ids": ["9624127908"], "payment_method_id": "gift_card_8168843"}


def orders_model(action, args):
    return ScriptedModel(
        call("get_order_details", {"order_id": args.get("order_id")}),
        call("propose_action", {"action": action, "arguments": args, "reason": "test"}, 1),
        AIMessage(content="Proposed."),
    )


async def test_tau2_return_flow():
    models = {"triage": ScriptedModel(triage()), "orders": orders_model("return_delivered_order_items", RETURN),
              "policy": policy_model("return-delivered-order"), "drafter": drafter(citations=["return-delivered-order"])}
    async with open_toolbox(WORLD) as tb:
        graph = build_graph(tb, models)
        cfg = {"configurable": {"thread_id": "t1"}}
        result = await graph.ainvoke({"ticket": TICKET}, cfg)
        assert result["customer_id"] == "ava_moore_2033"
        assert result["__interrupt__"][0].value["actions"][0]["required_role"] == "senior"  # $158.90
        result = await graph.ainvoke(Command(resume={"approver_role": "senior", "decisions": [True]}), cfg)
        assert result["action_results"][0]["status"] == "done"
        assert (await tb.call_json("get_order_details", {"order_id": "#W4817420"}))["status"] == "return requested"


async def test_tau2_other_customers_order_is_invisible():
    cancel = {"order_id": "#W5918442", "reason": "ordered by mistake"}  # Sofia's order
    orders = orders_model("cancel_pending_order", cancel)
    models = {"triage": ScriptedModel(triage("cancel_or_modify")), "orders": orders,
              "policy": policy_model("cancel-pending-order"), "drafter": drafter(citations=[])}
    async with open_toolbox(WORLD) as tb:
        graph = build_graph(tb, models)
        result = await graph.ainvoke({"ticket": {**TICKET, "body": "Cancel #W5918442"}}, {"configurable": {"thread_id": "t2"}})
        assert result["proposed_actions"] == []
        assert (await tb.call_json("get_order_details", {"order_id": "#W5918442"}))["status"] == "pending"
    tool_msgs = [m for m in orders.calls[-1] if getattr(m, "type", "") == "tool"]
    assert tool_msgs[0].content == "Order not found on this customer's account."
