import sqlite3

import pytest

from learnforge.workflows import Worker, Workflow


def queue_task(store):
    return store.enqueue("test", "alice", "ask", {"channel": "feishu", "chat_id": "chat", "goal": "q"})


def notifications(store, task):
    with store.connect() as db:
        return [row[0] for row in db.execute("SELECT content FROM outbox WHERE task=?", (task,))]


def test_final_receipt_and_task_status_roll_back_together(store):
    task = queue_task(store)
    assert store.claim("worker")["id"] == task
    with store.connect() as db:
        db.execute(
            "CREATE TRIGGER reject_receipt BEFORE INSERT ON outbox BEGIN SELECT RAISE(ABORT, 'fault'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="fault"):
        store.finish(task, "worker", "completed", {"summary": "answer"})
    assert store.get_task(task)["status"] == "running"
    assert notifications(store, task) == []
    with store.connect() as db:
        db.execute("DROP TRIGGER reject_receipt")
    assert store.finish(task, "worker", "completed", {"summary": "answer"})
    assert not store.finish(task, "worker", "completed", {"summary": "duplicate"})
    assert notifications(store, task) == [f"任务 {task} completed\nanswer"]


def test_expired_owner_cannot_finish_or_renew_and_cancelled_recovery_emits_receipt(store):
    task = queue_task(store)
    assert store.claim("worker")["id"] == task
    assert store.cancel(task, "alice") == "cancellation_requested"
    with store.connect() as db:
        db.execute("UPDATE tasks SET lease_until=0 WHERE id=?", (task,))
    assert not store.heartbeat(task, "worker")
    assert not store.finish(task, "worker", "completed", {"summary": "stale"})
    assert store.claim("new-worker") is None
    assert store.get_task(task)["status"] == "cancelled"
    assert notifications(store, task) == [f"任务 {task} cancelled\n任务已取消。"]


def test_cancellation_and_completion_use_write_order(store):
    first = queue_task(store)
    store.claim("worker")
    assert store.cancel(first, "alice") == "cancellation_requested"
    assert store.finish(first, "worker", "completed", {"summary": "discarded"})
    assert store.get_task(first)["result"] is None
    assert notifications(store, first) == [f"任务 {first} cancelled\n任务已取消。"]
    second = queue_task(store)
    store.claim("worker")
    assert store.finish(second, "worker", "completed", {"summary": "answer"})
    assert store.cancel(second, "alice") == "completed"
    assert not store.get_task(second)["cancel_requested"]
    assert notifications(store, second) == [f"任务 {second} completed\nanswer"]


def test_targeted_claim_leaves_other_jobs_and_project_lock_intact(store):
    first, selected = queue_task(store), queue_task(store)
    assert store.claim("targeted", task_id=selected)["id"] == selected
    assert store.get_task(first)["status"] == "queued"
    assert store.claim("other-worker", task_id=first) is None
    assert store.finish(selected, "targeted", "completed", {"summary": "done"})
    assert store.claim("other-worker")["id"] == first


async def test_result_export_failure_keeps_final_receipt_and_worker_usable(settings, store, monkeypatch):
    first = queue_task(store)

    async def answer(self):
        return {"summary": "answer"}

    def fail_export(path, value):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(Workflow, "run", answer)
    monkeypatch.setattr("learnforge.workflows.artifact_json", fail_export)
    worker = Worker(settings, store)
    assert await worker.once()
    assert store.get_task(first)["status"] == "completed"
    assert notifications(store, first) == [f"任务 {first} completed\nanswer"]
    second = queue_task(store)
    assert await worker.once()
    assert store.get_task(second)["status"] == "completed"
