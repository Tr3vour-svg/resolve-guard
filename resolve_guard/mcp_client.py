"""Starts the store and policy MCP servers for a world and sorts their tools.

    async with open_toolbox(world) as tb:
        tb.read_tools     -> raw read tools (the safety layer wraps these before any agent sees them)
        tb.policy_tools   -> given to the policy agent
        tb.write_tools    -> used only by the executor node, after human approval

Sessions stay open for the whole `async with` block, so the store keeps its in-memory database
between tool calls (and across the approval pause).
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from resolve_guard.config import ROOT
from resolve_guard.worlds import World, get_world


# Settings the servers need. MCP starts servers with a minimal environment, so pass these on.
PASS_THROUGH = ("STORE_BACKEND", "STORE_SIZE", "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN", "TURSO_MODE",
                "POLICY_BACKEND", "PINECONE_API_KEY", "PINECONE_INDEX", "POLICY_RERANK", "POLICY_RERANK_MODEL",
                "OPENROUTER_API_KEY", "EMBEDDING_MODEL", "EMBEDDING_DIMENSIONS",
                "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")


def server_config(world: World, remote_policy: bool = True) -> dict:
    def stdio(module: str, env: dict | None = None) -> dict:
        env = {**{k: os.environ[k] for k in PASS_THROUGH if k in os.environ}, **(env or {})}
        return {"transport": "stdio", "command": sys.executable, "args": ["-m", module], "cwd": str(ROOT), "env": env}

    policy_env = {"POLICY_PATH": str(world.policy_path), "POLICY_NAMESPACE": world.name}
    if not remote_policy:
        policy_env["POLICY_BACKEND"] = "local"
    return {
        "store": stdio(world.store_module),
        "policy": stdio("resolve_guard.mcp_servers.policy_server", policy_env),
    }


@dataclass
class Toolbox:
    world: World
    read_tools: list[BaseTool]
    write_tools: dict[str, BaseTool]
    policy_tools: list[BaseTool]

    def read(self, name: str) -> BaseTool:
        for t in self.read_tools:
            if t.name == name:
                return t
        raise LookupError(f"no read tool named {name}")

    async def call(self, name: str, args: dict) -> tuple[bool, str]:
        """Call a read tool from code. Returns (ok, text)."""
        from resolve_guard.safety import is_error, tool_text

        result = await self.read(name).ainvoke(args)
        return not is_error(result), tool_text(result)

    async def call_json(self, name: str, args: dict) -> Any:
        ok, text = await self.call(name, args)
        if not ok:
            raise LookupError(text)
        return json.loads(text) if text[:1] in "{[" else text


@asynccontextmanager
async def open_toolbox(world: World | None = None) -> AsyncIterator[Toolbox]:
    world = world or get_world()
    async with AsyncExitStack() as stack:
        try:
            store = await stack.enter_async_context(MultiServerMCPClient(server_config(world)).session("store"))
        except Exception as exc:
            print(f"[store] the store server didn't start ({_root_cause(exc)}). Its own error is printed above;\n"
                  f"        to see it on its own, run:  python -m {world.store_module} --check", file=sys.stderr)
            raise
        try:
            policy = await stack.enter_async_context(MultiServerMCPClient(server_config(world)).session("policy"))
        except Exception as exc:  # e.g. the embedding model crashed the policy server on this machine
            print(f"[policy] the policy server didn't start ({_root_cause(exc)}). Retrying with local keyword search.\n"
                  "         To see why, run:  python -m resolve_guard.mcp_servers.policy_server --check", file=sys.stderr)
            policy = await stack.enter_async_context(
                MultiServerMCPClient(server_config(world, remote_policy=False)).session("policy"))
        store_tools = await load_mcp_tools(store)
        policy_tools = await load_mcp_tools(policy)
        yield Toolbox(
            world=world,
            read_tools=[t for t in store_tools if t.name not in world.write_actions],
            write_tools={t.name: t for t in store_tools if t.name in world.write_actions},
            policy_tools=policy_tools,
        )


def _root_cause(exc: BaseException) -> str:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return f"{type(exc).__name__}: {exc}"
