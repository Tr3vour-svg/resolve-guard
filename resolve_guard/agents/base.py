"""A small tool-calling loop shared by the agents.

Written by hand instead of using a prebuilt agent so every step is visible:
the model either calls tools (we run them and send back the results) or
answers in plain text (we stop). There is a step limit so it can't loop forever.
"""

from __future__ import annotations

from typing import Any, Callable, Sequence

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool

from resolve_guard.safety import is_error, tool_text


def structured(model: BaseChatModel, schema):
    """Ask the model for output that matches a Pydantic schema.

    Claude models use JSON-schema mode: the answer is guaranteed to fit the schema, and it works
    while the model is thinking (forced tool calling doesn't). Other models use LangChain's default.
    """
    if type(model).__name__ == "ChatAnthropic":
        return model.with_structured_output(schema, method="json_schema")
    return model.with_structured_output(schema)


def message_text(msg: BaseMessage) -> str:
    content = msg.content
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


async def run_tool_loop(
    model: BaseChatModel,
    tools: Sequence[BaseTool],
    system: str,
    user: str,
    max_steps: int,
    on_tool_result: Callable[[dict[str, Any], str, bool], None] | None = None,
) -> tuple[str, list[BaseMessage]]:
    """Returns (final answer text, full message list)."""
    bound = model.bind_tools(list(tools))
    by_name = {t.name: t for t in tools}
    messages: list[BaseMessage] = [SystemMessage(system), HumanMessage(user)]

    for _ in range(max_steps):
        ai: AIMessage = await bound.ainvoke(messages)
        messages.append(ai)
        if not ai.tool_calls:
            return message_text(ai), messages

        for call in ai.tool_calls:
            tool = by_name.get(call["name"])
            if tool is None:
                text, failed = f"Error: unknown tool '{call['name']}'", True
            else:
                try:
                    result = await tool.ainvoke(call)
                    text, failed = tool_text(result), is_error(result)
                except Exception as exc:  # a bad argument shouldn't crash the whole run
                    text, failed = f"Error: {exc}", True
            # Plain-string content keeps every model provider happy.
            messages.append(
                ToolMessage(content=text, tool_call_id=call["id"], name=call["name"],
                            status="error" if failed else "success")
            )
            if on_tool_result:
                on_tool_result(call, text, failed)

    return "Stopped: the agent reached its step limit before finishing.", messages
