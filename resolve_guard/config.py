"""Settings and model setup.

Keys come from a .env file in the project root (copy .env.example to .env).
Each agent role can use a different model. A model name starting with
"openrouter:" goes through OpenRouter; anything else is a Claude model.

    SCREEN_MODEL=claude-haiku-5-5
    TRIAGE_MODEL=claude-haiku-5-5
    ORDERS_MODEL=claude-sonnet-5-5
    POLICY_MODEL=openrouter:openai/gpt-5-mini
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.language_models.chat_models import BaseChatModel

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

LOG_DIR = ROOT / "logs"
AUDIT_LOG = LOG_DIR / "audit.jsonl"

DEFAULT_MAIN = "claude-sonnet-5-5"
DEFAULT_FAST = "claude-haiku-5-5"

ROLE_DEFAULTS = {
    "screen": ("SCREEN_MODEL", DEFAULT_FAST),
    "triage": ("TRIAGE_MODEL", DEFAULT_FAST),
    "orders": ("ORDERS_MODEL", DEFAULT_MAIN),
    "policy": ("POLICY_MODEL", DEFAULT_FAST),
    "drafter": ("DRAFTER_MODEL", DEFAULT_MAIN),
    "evidence": ("EVIDENCE_MODEL", DEFAULT_MAIN),  # must support images
}

# Below this triage confidence, a ticket goes to a person instead of the agents.
MIN_TRIAGE_CONFIDENCE = float(os.getenv("MIN_TRIAGE_CONFIDENCE", "0.6"))
# Second, model-based injection screen after the rules (costs one cheap call per ticket).
SCREEN_WITH_MODEL = os.getenv("SCREEN_WITH_MODEL", "on").lower() not in ("off", "0", "false")
# The name the assistant uses with customers. It says it's an AI if asked, but never names the model behind it.
ASSISTANT_NAME = (os.getenv("ASSISTANT_NAME") or "Luna").strip()
# Max model calls per agent run, so a confused agent can't loop forever.
MAX_AGENT_STEPS = int(os.getenv("MAX_AGENT_STEPS", "16"))


def model_name(role: str) -> str:
    env_var, default = ROLE_DEFAULTS[role]
    return os.getenv(env_var) or default


def get_model(role: str) -> BaseChatModel:
    name = model_name(role)
    if name.startswith("openrouter:"):
        from langchain_openai import ChatOpenAI

        key = os.getenv("OPENROUTER_API_KEY")
        if not key:
            raise RuntimeError(f"{role} uses OpenRouter ({name}) but OPENROUTER_API_KEY is not set in .env")
        return ChatOpenAI(
            model=name.removeprefix("openrouter:"),
            api_key=key,
            base_url="https://openrouter.ai/api/v1",
            default_headers={"X-Title": "Resolve Guard"},
            max_tokens=2048,
        )

    from langchain_anthropic import ChatAnthropic

    key = os.getenv("CLAUDE_API_KEY") or os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("CLAUDE_API_KEY is not set. Copy .env.example to .env and add your key.")
    return ChatAnthropic(model=name, api_key=key, max_tokens=2048)


def get_models() -> dict[str, BaseChatModel]:
    return {role: get_model(role) for role in ROLE_DEFAULTS}
