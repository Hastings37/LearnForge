from pathlib import Path

import pytest

from learnforge._vendor.nanobot.bus.events import InboundMessage
from learnforge.cli import execute, parser
from learnforge.config import Settings
from learnforge.demo import run_demo
from learnforge.gateway import Gateway
from learnforge.repository import git, run_check
from learnforge.store import Store


async def test_end_to_end_paper_to_code_without_external_services(tmp_path):
    settings = Settings(home=tmp_path / "demo", execution="local")
    result = await run_demo(settings)
    assert result["synthetic_fixture"] is True
    assert result["before"]["recall_at_1"] == 0
    assert result["after"]["recall_at_1"] == 1
    assert result["base_unchanged"]
    artifacts = Path(result["result"]["artifacts"])
    for name in (
        "plan.json",
        "evidence.json",
        "baseline.json",
        "checks.json",
        "patch.diff",
        "report.md",
        "experiment.json",
        "method-contracts.json",
        "code-graph.json",
        "change-impact.json",
        "verification.json",
        "acceptance-baseline.json",
        "acceptance-candidate.json",
    ):
        assert (artifacts / name).is_file()
    store = Store(settings.home / "learnforge.sqlite3")
    assert store.get_task(result["task"])["status"] == "completed"
    assert store.links(result["project"])[0]["status"] == "behavior_verified"
    verification = result["result"]["verification"]
    assert verification["status"] == "behavior_verified"
    assert verification["cases"][0]["baseline_passed"] is False
    assert verification["cases"][0]["candidate_passed"] is True


async def test_review_exposes_verified_candidate_through_cli_and_owner_scoped_feishu(tmp_path, monkeypatch):
    settings = Settings(home=tmp_path / "demo", execution="local", allow_from=("alice",))
    demo = await run_demo(settings)
    task = demo["task"]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LF_HOME", str(settings.home))
    reviewed = await execute(parser().parse_args(["review", task]))
    assert reviewed["commit"] == demo["result"]["commit"]
    assert reviewed["baseline_checks"] == reviewed["candidate_checks"] == {"passed": 1, "total": 1}
    assert reviewed["verification"]["status"] == "behavior_verified"
    assert reviewed["patch_available"]

    store = Store(settings.home / "learnforge.sqlite3")
    gateway = Gateway(settings, store)
    gateway.handle(
        InboundMessage("feishu", "alice", "chat", f"/review {task}", metadata={"message_id": "denied"})
    )
    with store.connect() as db:
        assert "Task not found" in db.execute("SELECT content FROM outbox ORDER BY id DESC").fetchone()[0]
        db.execute("UPDATE tasks SET owner='feishu:alice:chat' WHERE id=?", (task,))
    message = InboundMessage("feishu", "alice", "chat", f"/review {task}", metadata={"message_id": "review"})
    gateway.handle(message)
    gateway.handle(message)
    with store.connect() as db:
        rows = db.execute("SELECT content FROM outbox ORDER BY id").fetchall()
    assert len(rows) == 2
    assert "behavior_verified" in rows[-1][0] and "未通过 → 通过" in rows[-1][0]


@pytest.mark.parametrize(
    ("drift", "error"),
    [
        ("candidate", "Verification commands changed candidate"),
        ("base", "Repository HEAD changed during implementation"),
    ],
)
async def test_verified_workflow_rejects_candidate_or_base_drift(tmp_path, monkeypatch, drift, error):
    settings = Settings(home=tmp_path / "demo", execution="local")

    async def changing_check(workspace, argv, config):
        result = await run_check(workspace, argv, config)
        candidate = workspace / "retrieval.py"
        if "query_terms =" in candidate.read_text():
            if drift == "candidate":
                candidate.write_text(candidate.read_text() + "\n# Modified by a check\n")
            else:
                (repo,) = (settings.home / "demo").iterdir()
                git(
                    repo,
                    "-c",
                    "user.name=test",
                    "-c",
                    "user.email=test@localhost",
                    "commit",
                    "--allow-empty",
                    "-m",
                    "Concurrent source update",
                )
        return result

    monkeypatch.setattr("learnforge.workflows.run_check", changing_check)
    with pytest.raises(RuntimeError, match=error):
        await run_demo(settings)
    store = Store(settings.home / "learnforge.sqlite3")
    (task,) = store.recent_tasks("cli:demo")
    assert task["status"] == "failed"
    worktree = settings.home / "worktrees" / task["id"]
    assert git(worktree, "log", "-1", "--format=%s") == "Demo baseline"
    assert (settings.home / "artifacts" / task["id"] / "patch.diff").is_file()
