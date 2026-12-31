"""The deploy script GitHub Actions runs: what it uploads, and how it decides the Space is up or broken."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import deploy_space  # noqa: E402


class FakeApi:
    def __init__(self, stages):
        self.stages = list(stages)
        self.uploaded = None

    def whoami(self):
        return {"name": "Tr3vour"}

    def upload_folder(self, **kw):
        folder = Path(kw["folder_path"])
        self.uploaded = {**kw, "files": sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())}
        return SimpleNamespace(oid="abc123", commit_url="https://huggingface.co/spaces/Tr3vour/resolve-guard/commit/abc123")

    def get_space_runtime(self, space):
        stage, sha = self.stages.pop(0) if len(self.stages) > 1 else self.stages[0]
        return SimpleNamespace(stage=stage, raw={"sha": sha, "errorMessage": "boom" if "ERROR" in stage else None})


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(deploy_space.time, "sleep", lambda s: None)


def run(monkeypatch, api, *args):
    monkeypatch.setattr("huggingface_hub.HfApi", lambda token=None: api)
    monkeypatch.setattr(sys, "argv", ["deploy_space.py", *args])
    deploy_space.main()


def test_uploads_the_space_folder_and_waits_for_the_new_commit(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_SHA", "70c5eab1234567")
    monkeypatch.setenv("GITHUB_REPOSITORY", "Tr3vour-svg/resolve-guard")
    api = FakeApi([("RUNNING", "old"), ("BUILDING", None), ("APP_STARTING", None), ("RUNNING", "abc123")])
    run(monkeypatch, api)
    up = api.uploaded
    assert up["repo_id"] == "Tr3vour/resolve-guard" and up["repo_type"] == "space"
    assert up["commit_message"] == "Deploy 70c5eab from GitHub"
    assert "commit/70c5eab1234567" in up["commit_description"]
    assert "resolve_guard/**" in up["delete_patterns"] and ".gitattributes" not in up["delete_patterns"]
    assert {"app.py", "README.md", "requirements.txt", "resolve_guard/app.py", "data/sleep/db.json"} <= set(up["files"])
    assert not [f for f in up["files"] if f.endswith((".env", ".db")) or f.startswith("logs/")]
    assert "running the new version" in capsys.readouterr().out


def test_a_broken_build_fails_the_deploy(monkeypatch):
    api = FakeApi([("BUILDING", None), ("BUILD_ERROR", None)])
    with pytest.raises(SystemExit, match="BUILD_ERROR. boom"):
        run(monkeypatch, api)


def test_a_space_that_never_starts_fails_the_deploy(monkeypatch):
    clock = iter(range(0, 10_000, 30))
    monkeypatch.setattr(deploy_space.time, "time", lambda: next(clock))
    with pytest.raises(SystemExit, match="didn't start"):
        run(monkeypatch, FakeApi([("BUILDING", None)]), "--timeout", "300")


def test_no_wait_only_uploads(monkeypatch):
    api = FakeApi([("BUILD_ERROR", None)])
    run(monkeypatch, api, "--no-wait", "--space", "someone/other")
    assert api.uploaded["repo_id"] == "someone/other"


def test_space_readme_meets_the_hubs_rules():
    from build_space import README, SHORT_DESCRIPTION_MAX, check_metadata

    meta = check_metadata(README)
    assert len(meta["short_description"]) <= SHORT_DESCRIPTION_MAX
    assert meta["sdk"] == "gradio" and meta["app_file"] == "app.py"
    too_long = README.replace(meta["short_description"], "x" * 61)
    with pytest.raises(SystemExit, match="61 characters"):
        check_metadata(too_long)
