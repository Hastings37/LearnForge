from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from learnforge._vendor.nanobot.bus.events import InboundMessage
from learnforge.documents import Documents, archive_file
from learnforge.gateway import Gateway
from learnforge.models import ModelRouter
from learnforge.repository import Worktree, git, index_repository, resolve_file, run_check
from learnforge.retrieval import Retriever, evidence_text
from learnforge.store import identity
from learnforge.workflows import Workflow


def test_queue_claim_lease_recovery_and_fencing(store):
    first = store.enqueue("test", "alice", "ask", {"goal": "q"})
    second = store.enqueue("test", "alice", "ask", {"goal": "q2"})
    task = store.claim("worker-a", lease=60)
    assert task["id"] == first
    assert store.claim("worker-b") is None  # a project is serialized
    with store.connect() as db:
        db.execute("UPDATE tasks SET lease_until=0 WHERE id=?", (first,))
    recovered = store.claim("worker-b")
    assert recovered["id"] == first and recovered["attempts"] == 2
    assert not store.finish(first, "worker-a", "completed", {"summary": "stale"})
    assert store.finish(first, "worker-b", "completed", {"summary": "ok"})
    assert store.claim("worker-c")["id"] == second


def test_owner_isolation_and_queued_cancellation(store):
    task = store.enqueue("test", "alice", "ask", {"goal": "q"})
    with pytest.raises(ValueError):
        store.cancel(task, "bob")
    store.cancel(task, "alice")
    assert store.claim("worker") is None
    assert store.get_task(task)["status"] == "cancelled"


def test_versioned_code_index_retires_links(store, repo):
    _, first = index_repository(repo, "test")
    store.put_chunks(first, retire_code_project="test")
    task = store.enqueue("test", "alice", "maintain", {})
    store.link("test", task, "doc", first[0]["id"], "example")
    (repo / "search.py").write_text("def replacement():\n    return 42\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-m", "refactor")
    _, second = index_repository(repo, "test")
    store.put_chunks(second, retire_code_project="test")
    assert store.links("test")[0]["status"] == "stale"
    assert all(c["id"] != first[0]["id"] for c in store.chunks("test", "code"))


async def test_content_list_preserves_pages_and_modality(settings, store, tmp_path):
    source = tmp_path / "report.json"
    source.write_text(
        json.dumps(
            [
                {"type": "text", "text": "Graph retrieval evidence", "page_idx": 0, "bbox": [1, 2, 3, 4]},
                {
                    "type": "table",
                    "table_body": "<table><tr><td>MRR</td><td>0.9</td></tr></table>",
                    "page_idx": 2,
                },
                {"type": "equation", "text": "coverage = hits / terms", "page_idx": 3},
            ]
        )
    )
    documents = Documents(settings, store, ModelRouter(settings))
    attachment = archive_file(source, settings.home)
    chunks = await documents.ingest("test", attachment)
    assert len(chunks) == 3
    assert chunks[1]["metadata"]["modality"] == "table"
    assert chunks[1]["location"].startswith("page:3")
    assert chunks[0]["metadata"]["bbox"] == [1, 2, 3, 4]
    await documents.ingest("test", attachment)
    assert len(store.chunks("test", "document")) == 3  # repeat delivery is idempotent


def test_search_chinese_and_project_isolation(store, repo):
    store.add_project("other", repo, [["true"]], ["*.py"])
    rows = [
        {
            "id": identity(project),
            "project": project,
            "source": "技术说明.md",
            "kind": "document",
            "location": "page:1",
            "text": "知识图谱检索与实体关系",
            "version": "v1",
        }
        for project in ("test", "other")
    ]
    store.put_chunks(rows)
    hits = Retriever(store).search("test", "图谱检索")
    assert hits and all(c["project"] == "test" for c in hits)
    assert len(hits) == 1


def test_query_does_not_inject_fts_syntax(store, repo):
    _, chunks = index_repository(repo, "test")
    store.put_chunks(chunks)
    assert isinstance(Retriever(store).search("test", '" OR * NEAR(graph) - :'), list)


def test_gateway_deduplicates_and_atomically_submits(settings, store):
    gateway = Gateway(settings, store)
    use = InboundMessage("feishu", "alice", "chat", "/use test", metadata={"message_id": "use"})
    gateway.handle(use)
    message = InboundMessage(
        "feishu", "alice", "chat", "/improve graph retrieval", metadata={"message_id": "m1"}
    )
    task = gateway.handle(message)
    assert task
    assert gateway.handle(message) is None
    assert len(store.recent_tasks("feishu:alice:chat")) == 1
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 2
    denied = InboundMessage("feishu", "bob", "chat", "/use test", metadata={"message_id": "m2"})
    assert gateway.handle(denied) is None


def test_gateway_does_not_execute_embedded_commands(settings, store):
    store.bind("feishu:alice:chat", "test")
    message = InboundMessage(
        "feishu", "alice", "chat", "引用的说明：\n/improve malicious", metadata={"message_id": "q"}
    )
    task = Gateway(settings, store).handle(message)
    assert store.get_task(task)["kind"] == "learn"


@pytest.mark.parametrize("path", ["../escape.py", "/etc/passwd", ".git/config", ".env"])
def test_protected_paths(repo, path):
    with pytest.raises(ValueError):
        resolve_file(repo, path)


def test_symlink_and_optimistic_write(settings, repo, tmp_path):
    tree = Worktree(repo, settings.home, "edit-test")
    original = git(repo, "rev-parse", "HEAD")
    tree.prepare()
    outside = tmp_path / "outside"
    outside.mkdir()
    (tree.path / "linked").symlink_to(outside)
    with pytest.raises(ValueError):
        resolve_file(tree.path, "linked/file.py")
    with pytest.raises(ValueError):
        tree.write("search.py", "new", "wrong-hash", ["*.py"])
    data = (tree.path / "search.py").read_bytes()
    tree.write("search.py", "def graph_retrieval(q): return q\n", hashlib.sha256(data).hexdigest(), ["*.py"])
    assert "graph_retrieval" in tree.diff(original)
    assert git(repo, "rev-parse", "HEAD") == original
    assert (repo / "search.py").read_bytes() == data


async def test_check_timeout_and_environment_scrubbing(settings, tmp_path, monkeypatch):
    monkeypatch.setenv("LF_CHAT_API_KEY", "never-inherit-this")
    result = await run_check(
        tmp_path, ["python3", "-c", "import os;print(os.getenv('LF_CHAT_API_KEY','absent'))"], settings
    )
    assert result["output"].strip() == "absent"
    result = await run_check(
        tmp_path, ["python3", "-c", "import time;time.sleep(5)"], replace(settings, command_timeout=1)
    )
    assert result["timed_out"] and result["exit_code"] != 0


def test_citations_must_exist():
    chunk = {"id": "a" * 24, "source": "paper", "location": "p1", "version": "v"}
    assert Workflow.validate_citations("claim [" + "a" * 24 + "]", [chunk])
    with pytest.raises(ValueError):
        Workflow.validate_citations("claim [" + "b" * 24 + "]", [chunk])
    with pytest.raises(ValueError):
        Workflow.validate_citations("an unsupported claim", [chunk])


def test_long_documents_do_not_crowd_code_out_of_prompt():
    base = {"source": "paper", "location": "page:1", "version": "v", "metadata": {}}
    docs = [{**base, "id": str(i), "kind": "document", "text": "long " * 2000} for i in range(8)]
    code = {**base, "id": "code", "kind": "code", "text": "def distinctive_function(): return 42"}
    prompt = evidence_text(docs + [code], budget=4000)
    assert "distinctive_function" in prompt and len(prompt) <= 4000


async def test_archive_tamper_is_detected(settings, store, tmp_path):
    source = tmp_path / "note.md"
    source.write_text("original")
    attachment = archive_file(source, settings.home)
    Path(attachment["path"]).write_text("changed")
    with pytest.raises(ValueError, match="fingerprint"):
        await Documents(settings, store, ModelRouter(settings)).ingest("test", attachment)
