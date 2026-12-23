import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_models import mock_http

from learnforge.config import Endpoint
from learnforge.demo import ScriptedDemoProvider, run_demo
from learnforge.repository import git
from learnforge.workflows import Worker, Workflow


async def test_failed_baseline_never_invokes_coding_agent(settings, store, tmp_path):
    from learnforge.documents import archive_file

    paper = tmp_path / "paper.md"
    paper.write_text("graph retrieval changes query scoring")
    with store.connect() as db:
        db.execute(
            "UPDATE projects SET commands=? WHERE id='test'",
            (json.dumps([["python3", "-c", "raise SystemExit(2)"]]),),
        )
    task = store.enqueue(
        "test",
        "owner",
        "improve",
        {"goal": "graph retrieval", "attachments": [archive_file(paper, settings.home)]},
    )

    class NoCoding(ScriptedDemoProvider):
        def plan(self, evidence):
            doc = next(c for c in evidence if c["kind"] == "document")
            code = next(c for c in evidence if c["kind"] == "code")
            return {
                "summary": "test",
                "acceptance": ["tests pass"],
                "mappings": [
                    {
                        "document_id": doc["id"],
                        "code_id": code["id"],
                        "rationale": "test",
                        "method": self.method(doc),
                    }
                ],
            }

        async def chat(self, *args, **kwargs):
            pytest.fail("coding must not run after a failing baseline")

    await Worker(settings, store, provider_override=NoCoding()).once()
    result = store.get_task(task)
    assert result["status"] == "failed" and "Baseline checks failed" in result["error"]
    assert (settings.home / "artifacts" / task / "baseline.json").exists()


async def test_running_task_cancellation_is_persisted(settings, store, monkeypatch):
    task = store.enqueue("test", "alice", "ask", {"goal": "q"})

    async def slow_run(self):
        store.cancel(task, "alice")
        await asyncio.sleep(10)

    monkeypatch.setattr(Workflow, "run", slow_run)
    await Worker(settings, store).once()
    assert store.get_task(task)["status"] == "cancelled"


async def test_query_embedding_failure_preserves_structural_evidence(settings, store, repo, monkeypatch):
    from learnforge.repository import index_repository

    _, chunks = index_repository(repo, "test")
    store.put_chunks(chunks)
    task_id = store.enqueue("test", "alice", "ask", {"goal": "graph retrieval"})
    settings = replace(settings, embed=Endpoint("https://model.invalid/v1", "vectors"))
    flow = Workflow(settings, store, store.claim("worker", task_id=task_id))

    async def unavailable(texts):
        raise RuntimeError("Embedding endpoint HTTP 503")

    monkeypatch.setattr(flow.router, "embeddings", unavailable)
    evidence = await flow.retrieve("graph retrieval")
    assert evidence[0]["metadata"]["qualified_name"] == "graph_retrieval"
    assert any(event["stage"] == "embedding_fallback" for event in store.events(task_id))


async def test_completed_changes_become_owner_scoped_learning_evidence(settings):
    result = await run_demo(settings)
    from learnforge.store import Store

    db = Store(settings.home / "learnforge.sqlite3")
    task_id = db.enqueue(result["project"], "cli:demo", "learn", {"goal": "解释这次变更"})
    task = db.claim("learner")
    flow = Workflow(settings, db, task)
    evidence = flow.change_evidence("解释这次变更")
    assert evidence and "query_terms" in evidence[0]["text"]
    assert evidence[0]["version"] == result["result"]["commit"]
    db.finish(task_id, "learner", "completed", {"summary": "test"})
    db.enqueue(result["project"], "someone-else", "learn", {"goal": "q"})
    other = db.claim("learner")
    assert Workflow(settings, db, other).change_evidence("q") == []


async def test_live_transport_workflow_with_mocked_model_endpoint(
    settings, store, repo, tmp_path, monkeypatch
):
    """Exercise actual role routing and HTTP tool-call adaptation, with no external requests."""
    import httpx

    from learnforge.documents import archive_file

    # Use the demo's tiny repo and its ordinary tests, but no provider_override in Worker.
    fixture = Path(__file__).parents[1] / "src/learnforge/fixtures/retrieval_lab"
    import shutil

    shutil.copy(fixture / "retrieval.py", repo / "retrieval.py")
    shutil.copytree(fixture / "tests", repo / "tests")
    (repo / ".gitignore").write_text("__pycache__/\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-m", "fixture")
    with store.connect() as db:
        db.execute(
            "UPDATE projects SET commands=? WHERE id='test'",
            (json.dumps([["python3", "-m", "unittest", "discover", "-s", "tests"]]),),
        )
    paper = tmp_path / "paper.md"
    paper.write_text(
        "query term coverage: score should use distinct terms instead of repeated term frequency"
    )
    settings = replace(
        settings,
        chat=Endpoint("https://model.invalid/v1", "planner"),
        coder=Endpoint("https://model.invalid/v1", "coder"),
    )
    scripted = ScriptedDemoProvider()

    async def handler(request):
        import re

        body = json.loads(request.content)
        if body["model"] == "planner":
            text = body["messages"][-1]["content"]
            doc_id = re.search(r"\[(D\d+)\] document", text).group(1)
            code_id = re.search(r"\[(C\d+)\] code retrieval.py", text).group(1)
            answer = {
                "summary": "coverage adaptation",
                "steps": ["edit", "test"],
                "acceptance": ["regression passes"],
                "mappings": [
                    {
                        "document_id": doc_id,
                        "code_id": code_id,
                        "rationale": "coverage scoring",
                        "method": scripted.method({"text": paper.read_text()}),
                    }
                ],
            }
            message = {"content": json.dumps(answer)}
        else:
            value = await scripted.chat(body["messages"])
            message = {"content": value.content}
            if value.tool_calls:
                message["tool_calls"] = [c.to_openai_tool_call() for c in value.tool_calls]
        return httpx.Response(
            200,
            json={
                "choices": [{"message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 10},
            },
        )

    mock_http(monkeypatch, handler)
    task = store.enqueue(
        "test",
        "alice",
        "improve",
        {"goal": "score query term coverage", "attachments": [archive_file(paper, settings.home)]},
    )
    await Worker(settings, store).once()
    value = store.get_task(task)
    assert value["status"] == "completed", value["error"]
    assert value["result"]["budget"]["calls"] == 6
    assert len(value["result"]["plan"]["mappings"][0]["document_id"]) == 24
    assert (settings.home / "artifacts" / task / "budget.json").is_file()
