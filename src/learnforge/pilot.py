"""A pinned public repository replay for live model and Feishu smoke tests."""

from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from learnforge.acceptance import (
    compare_probes,
    manifest_hash,
    run_probes,
    validate_acceptance,
    validate_baseline,
)
from learnforge.agent_tools import artifact_json
from learnforge.config import Settings
from learnforge.documents import archive_file
from learnforge.repository import git, run_check
from learnforge.store import Store

PROJECT = "pilot-chunked-strict"
UPSTREAM = "https://github.com/more-itertools/more-itertools.git"
BASE = "88819736f52dde20a7c570c84c84f7b3987114f3"  # 8.5.0
REFERENCE = "4d2e1db8eced66fa797832b2b2d720b4f6ae6483"  # v8.6.0
RELEASE_REFS = {BASE: "refs/tags/8.5.0", REFERENCE: "refs/tags/v8.6.0"}
FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = FIXTURES / "pep618_excerpt.md"
SOURCE_URL = "https://peps.python.org/pep-0618/#specification"
GOAL = (
    "参考资料中 opt-in strict 长度检查的设计，为 more-itertools 的 chunked 添加 strict=False 选项。"
    "默认仍惰性返回列表批次，允许最后一批较短。启用 strict 时先正常产生完整批次，"
    "在消费到不足一批的数据时抛出 ValueError。恰好整除和空输入可以正常迭代完毕。"
    "维护对应类型标注，并在允许范围内新增回归测试。"
)
CHECKS = [["python3", "-m", "unittest", "discover", "-s", "tests"]]
EDITABLE = ["more_itertools/more.py", "more_itertools/more.pyi", "tests/test_chunked_strict_pilot.py"]


def acceptance_manifest() -> dict:
    # Provide the operator's program through argv, outside the editable source tree.
    probe = (FIXTURES / "chunked_strict_probe.py").read_text(encoding="utf-8")
    program = probe + "\nmain()\n"
    return validate_acceptance(
        {
            "version": 1,
            "cases": [
                {"id": name, "kind": kind, "argv": ["python3", "-I", "-c", program, name]}
                for name, kind in (
                    ("strict_incomplete_tail", "improvement"),
                    ("strict_complete_and_empty", "improvement"),
                    ("default_lists_and_laziness", "invariant"),
                )
            ],
        }
    )


def require_checkout(path: Path, revision: str) -> None:
    if not (path / ".git").is_dir() or git(path, "rev-parse", "HEAD") != revision:
        raise ValueError(f"Expected checkout {revision} at {path}")
    if git(path, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError(f"Pilot checkout must be clean: {path}")


def checkout(path: Path, revision: str) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="fetch-", dir=path.parent) as temporary:
            repo = Path(temporary) / "repo"
            repo.mkdir()
            git(repo, "init", "--quiet")
            fetch_release(repo, RELEASE_REFS[revision])
            git(repo, "checkout", "--quiet", "--detach", "FETCH_HEAD")
            require_checkout(repo, revision)
            repo.rename(path)
    require_checkout(path, revision)


def fetch_release(repo: Path, ref: str) -> None:
    # The pilot alone needs network access. Forward proxy configuration to this
    # fixed public fetch without using it for Git commands on user repositories.
    proxy = {
        key: value
        for key, value in os.environ.items()
        if key.lower() in {"http_proxy", "https_proxy", "no_proxy"}
    }
    try:
        process = subprocess.run(
            [
                "git",
                "-c",
                "http.version=HTTP/1.1",
                "-C",
                str(repo),
                "fetch",
                "--quiet",
                "--depth=1",
                "--no-tags",
                UPSTREAM,
                ref,
            ],
            env={
                **proxy,
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "LANG": "C.UTF-8",
                "HOME": "/tmp",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_TERMINAL_PROMPT": "0",
            },
            capture_output=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Public pilot download timed out. Check GitHub or proxy connectivity.") from exc
    if process.returncode:
        raise RuntimeError(f"Public pilot fetch failed for {ref} (exit {process.returncode})")


def pilot_root(settings: Settings) -> Path:
    return settings.home / "pilots" / PROJECT


def describe_pilot(settings: Settings) -> dict:
    root = pilot_root(settings)
    return {
        "project": PROJECT,
        "repository": str(root / "baseline"),
        "base": BASE,
        "reference": REFERENCE,
        "source_url": SOURCE_URL,
        "attachment": str(SOURCE),
        "goal": GOAL,
        "preflight_report": str(root / "preflight.json"),
    }


def check_registration(settings: Settings, store: Store) -> None:
    project = store.project(PROJECT)
    if (
        Path(project["repo"]) != (pilot_root(settings) / "baseline").resolve()
        or project["commands"] != CHECKS
        or project["editable"] != EDITABLE
        or project["acceptance"] != acceptance_manifest()
    ):
        raise ValueError(f"Existing project {PROJECT} does not match the pinned pilot configuration")


def prepare_pilot(settings: Settings, store: Store) -> dict:
    repo = pilot_root(settings) / "baseline"
    if any(project["id"] == PROJECT for project in store.projects()):
        check_registration(settings, store)
        require_checkout(repo, BASE)
    else:
        checkout(repo, BASE)
        store.add_project(PROJECT, repo, CHECKS, EDITABLE, acceptance_manifest())
    return describe_pilot(settings)


async def verify_pilot(settings: Settings, store: Store) -> dict:
    check_registration(settings, store)
    root = pilot_root(settings)
    baseline, reference = root / "baseline", root / "upstream-reference"
    await asyncio.to_thread(require_checkout, baseline, BASE)
    await asyncio.to_thread(checkout, reference, REFERENCE)
    manifest = acceptance_manifest()

    async def measure(repo: Path, revision: str) -> tuple[list[dict], list[dict]]:
        checks = [await run_check(repo, argv, settings) for argv in CHECKS]
        require_checkout(repo, revision)
        if any(check["exit_code"] != 0 for check in checks):
            raise ValueError(f"Native tests failed at {revision[:12]}: {checks[-1]['output'][-1000:]}")
        probes = await run_probes(repo, manifest, settings, lambda: require_checkout(repo, revision))
        return checks, probes

    baseline_checks, before = await measure(baseline, BASE)
    validate_baseline(before)
    reference_checks, after = await measure(reference, REFERENCE)
    comparison = compare_probes(before, after)
    if comparison["status"] != "behavior_verified":
        raise ValueError("Pinned upstream reference failed the independent behavior probes")
    report = {
        **describe_pilot(settings),
        "mode": "upstream_reference_preflight",
        "execution": settings.execution,
        "runner_image": settings.runner_image,
        "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "acceptance_sha256": manifest_hash(manifest),
        "baseline_checks": baseline_checks,
        "reference_checks": reference_checks,
        "comparison": comparison,
    }
    artifact_json(root / "preflight.json", report)
    return report


def submit_pilot(settings: Settings, store: Store) -> str:
    if not settings.chat.configured or not settings.coder.configured:
        raise ValueError(
            "Configure LF_CHAT_* and, optionally, LF_CODER_* in the local .env before a live run"
        )
    check_registration(settings, store)
    require_checkout(pilot_root(settings) / "baseline", BASE)
    payload = {"goal": GOAL, "attachments": [archive_file(SOURCE, settings.home)]}
    return store.enqueue(PROJECT, "cli:local", "improve", payload)
