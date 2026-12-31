"""Deploys the public demo to a Hugging Face Space: builds the Space folder, uploads it, and waits for it to run.

    python scripts/deploy_space.py                                 # Tr3vour/resolve-guard, then waits
    python scripts/deploy_space.py --space someone/other --no-wait

GitHub Actions runs this after the tests pass on every push to main (.github/workflows/ci-cd.yml), with the
HF_TOKEN repository secret: a fine-grained Hugging Face token that can write to this one Space. Locally it uses
HF_TOKEN or the token saved by `hf auth login`.

The upload is one commit that names the GitHub commit it came from. Files the project no longer has are deleted from
the Space in the same commit. With --wait, the script fails if the Space doesn't build and start, so a broken
deploy shows as a red mark on GitHub instead of a broken demo nobody noticed.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_space import build  # noqa: E402

DEFAULT_SPACE = "Tr3vour/resolve-guard"
# What the build owns on the Space; anything else (like the Space's own .gitattributes) is left alone.
OWNED = ["resolve_guard/**", "scripts/**", "data/**", "app.py", "requirements.txt", "README.md", "LICENSE"]
FAILED = {"BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "NO_APP_FILE"}
STARTING = {"BUILDING", "APP_STARTING", "RUNNING_BUILDING", "RUNNING_APP_STARTING"}


def commit_message() -> tuple[str, str]:
    sha = os.getenv("GITHUB_SHA", "")[:7]
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if sha and repo:
        run = f"https://github.com/{repo}/actions/runs/{os.getenv('GITHUB_RUN_ID', '')}"
        return f"Deploy {sha} from GitHub", f"Commit https://github.com/{repo}/commit/{os.getenv('GITHUB_SHA')}\nRun {run}"
    return "Deploy from a local build", ""


def wait_until_running(api, space: str, commit: str | None, timeout: float) -> None:
    """Waits for the Space to rebuild and run the new commit. Raises SystemExit if it fails or takes too long."""
    start, seen_start, last = time.time(), False, None
    time.sleep(15)  # give the Hub a moment to notice the commit
    while time.time() - start < timeout:
        rt = api.get_space_runtime(space)
        stage = str(getattr(rt.stage, "value", rt.stage))
        deployed = (rt.raw or {}).get("sha")
        if stage != last:
            print(f"  {int(time.time() - start):>4}s  {stage}", flush=True)
            last = stage
        if stage in FAILED:
            message = (rt.raw or {}).get("errorMessage") or "see the Space's Logs tab"
            raise SystemExit(f"The Space failed: {stage}. {message}")
        seen_start = seen_start or stage in STARTING
        if stage == "RUNNING" and (deployed == commit or (deployed is None and seen_start)):
            print(f"The Space is running the new version: https://huggingface.co/spaces/{space}")
            return
        if stage == "RUNNING" and deployed is None and not seen_start and time.time() - start > 180:
            print("The Space is running; it didn't report which commit, and no rebuild was seen (nothing changed?).")
            return
        time.sleep(10)
    raise SystemExit(f"The Space didn't start within {timeout / 60:.0f} minutes (last stage: {last}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and deploy the Hugging Face Space.")
    parser.add_argument("--space", default=os.getenv("HF_SPACE") or DEFAULT_SPACE, help="owner/name of the Space")
    parser.add_argument("--no-wait", action="store_true", help="don't wait for the Space to build and start")
    parser.add_argument("--timeout", type=float, default=900, help="seconds to wait for the Space (default 900)")
    args = parser.parse_args()

    from huggingface_hub import HfApi

    api = HfApi(token=os.getenv("HF_TOKEN") or None)
    try:
        who = api.whoami()["name"]
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"No working Hugging Face token (set HF_TOKEN or run `hf auth login`): {exc}") from exc
    print(f"Deploying to https://huggingface.co/spaces/{args.space} as {who}")

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "space"
        files = build(folder)
        print(f"Built the Space folder: {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB")
        title, description = commit_message()
        info = api.upload_folder(repo_id=args.space, repo_type="space", folder_path=folder,
                                 commit_message=title, commit_description=description, delete_patterns=OWNED)
    commit = getattr(info, "oid", None)
    print(f"Uploaded: {getattr(info, 'commit_url', '') or 'no changes'}")
    if not args.no_wait:
        wait_until_running(api, args.space, commit, args.timeout)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    main()
