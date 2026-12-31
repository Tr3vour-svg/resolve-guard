"""Shared test setup. Tests need no API key: models are replaced by ScriptedModel."""

import os

# Tests never touch cloud services, whatever is in .env: local SQLite store, local keyword search.
os.environ["STORE_BACKEND"] = "local"
os.environ["POLICY_BACKEND"] = "local"
os.environ["STORE_SIZE"] = "core"  # the 1,500 original customers plus their new records: quick to copy
os.environ["ANSWER_CACHE"] = "off"  # tests that use the answer cache give it a temporary file

import pytest  # noqa: E402

import resolve_guard.safety as safety  # noqa: E402


@pytest.fixture(autouse=True)
def temp_audit_log(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "AUDIT_LOG", tmp_path / "audit.jsonl")
    return tmp_path / "audit.jsonl"
