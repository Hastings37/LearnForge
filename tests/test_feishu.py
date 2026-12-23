import json
from dataclasses import replace

import pytest

from learnforge._vendor.nanobot.bus.events import InboundMessage
from learnforge.cli import execute, parser
from learnforge.config import Settings
from learnforge.gateway import Gateway, create_feishu_channel, message_namespace
from learnforge.repository import git


def event(message_id="feishu-event", sender="alice", content="/use test"):
    return message_namespace(
        {
            "event": {
                "sender": {"sender_type": "user", "sender_id": {"open_id": sender}},
                "message": {
                    "message_id": message_id,
                    "chat_id": "oc_chat",
                    "chat_type": "p2p",
                    "message_type": "text",
                    "content": json.dumps({"text": content}),
                    "mentions": [],
                },
            }
        }
    )


def test_feishu_secret_can_be_loaded_from_a_private_file(tmp_path, monkeypatch):
    key_file = tmp_path / "app-secret"
    key_file.write_text("test-secret\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LF_FEISHU_APP_SECRET", raising=False)
    monkeypatch.setenv("LF_FEISHU_APP_SECRET_FILE", str(key_file))
    settings = Settings.load()
    assert settings.feishu_app_secret == "test-secret"
    assert "test-secret" not in repr(settings)

    monkeypatch.setenv("LF_FEISHU_APP_SECRET", "injected-secret")
    assert Settings.load().feishu_app_secret == "injected-secret"


async def test_cli_uses_the_configured_database_instead_of_the_artifact_directory(tmp_path, monkeypatch):
    home = tmp_path / "artifacts-home"
    database = tmp_path / "runtime" / "learnforge.sqlite3"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LF_HOME", str(home))
    monkeypatch.setenv("LF_DB_PATH", str(database))

    assert await execute(parser().parse_args(["projects"])) == []
    assert database.is_file()
    assert (home / "worktrees").is_dir()
    assert not (home / "learnforge.sqlite3").exists()


def test_raw_events_are_durable_before_callback_returns(settings, store):
    channel = create_feishu_channel(
        replace(settings, feishu_app_id="test-id", feishu_app_secret="test-secret"), store
    )
    channel._on_message_sync(event())
    channel._on_message_sync(event())
    channel._on_message_sync(event("denied", "bob"))
    with store.connect() as db:
        rows = db.execute("SELECT * FROM raw_events").fetchall()
    assert len(rows) == 1 and rows[0]["status"] == "pending"
    assert json.loads(rows[0]["payload"])["event"]["message"]["message_id"] == "feishu-event"


async def test_upstream_feishu_normalization_reaches_transactional_gateway(settings, store):
    channel = create_feishu_channel(
        replace(settings, feishu_app_id="test-id", feishu_app_secret="test-secret"), store
    )
    await channel._on_message(event())
    assert store.binding("feishu:alice:alice") == "test"
    await channel._on_message(event("task-event", content="/improve graph retrieval"))
    tasks = store.recent_tasks("feishu:alice:alice")
    assert len(tasks) == 1 and tasks[0]["kind"] == "improve"


async def test_feishu_code_view_returns_committed_source_and_deduplicates(settings, store, repo):
    channel = create_feishu_channel(
        replace(settings, feishu_app_id="test-id", feishu_app_secret="test-secret"), store
    )
    revision = git(repo, "rev-parse", "HEAD")
    (repo / "search.py").write_text("uncommitted draft\n", encoding="utf-8")

    await channel._on_message(event())
    message = event("code-view", content="/code search.py:2-3")
    await channel._on_message(message)
    await channel._on_message(message)

    with store.connect() as db:
        rows = db.execute(
            "SELECT content FROM outbox WHERE json_extract(metadata, '$.message_id')='code-view'"
        )
        replies = [row[0] for row in rows]
    assert len(replies) == 1
    assert f"提交 {revision}" in replies[0] and "第 2–3 行" in replies[0]
    assert '    """Retrieve graph entities."""\n    return query' in replies[0]
    assert "uncommitted draft" not in replies[0] and not store.recent_tasks("feishu:alice:alice")


async def test_failed_attachment_download_returns_an_error_without_enqueuing_a_task(
    settings, store, monkeypatch
):
    channel = create_feishu_channel(
        replace(settings, feishu_app_id="test-id", feishu_app_secret="test-secret"), store
    )
    await channel._on_message(event())

    async def fail_download(*args):
        return None, "[file: download failed]"

    monkeypatch.setattr(channel, "_download_and_save_media", fail_download)
    attachment = event("attachment-event")
    attachment.event.message.message_type = "file"
    attachment.event.message.content = json.dumps({"file_key": "test-file", "file_name": "example.pdf"})
    await channel._on_message(attachment)
    await channel._on_message(attachment)

    assert not store.recent_tasks("feishu:alice:alice")
    with store.connect() as db:
        assert (
            db.execute("SELECT COUNT(*) FROM inbox WHERE event_key='feishu:attachment-event'").fetchone()[0]
            == 1
        )
        replies = db.execute(
            "SELECT content FROM outbox WHERE json_extract(metadata, '$.message_id')='attachment-event'"
        ).fetchall()
    assert len(replies) == 1 and "附件下载失败" in replies[0][0]


def test_rejected_platform_send_remains_retryable(settings, store, monkeypatch):
    from learnforge._vendor.nanobot.channels.feishu import FeishuChannel

    channel = create_feishu_channel(
        replace(settings, feishu_app_id="test-id", feishu_app_secret="test-secret"), store
    )
    monkeypatch.setattr(FeishuChannel, "_send_message_sync", lambda *args: None)
    with pytest.raises(RuntimeError, match="retry"):
        channel._send_message_sync("chat_id", "oc_chat", "text", "{}")


def test_bad_commands_return_a_durable_error_instead_of_retrying_forever(settings, store):
    message = InboundMessage("feishu", "alice", "chat", "/use missing", metadata={"message_id": "invalid"})
    Gateway(settings, store).handle(message)
    Gateway(settings, store).handle(message)
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM inbox").fetchone()[0] == 1
        rows = db.execute("SELECT content FROM outbox").fetchall()
    assert len(rows) == 1 and "请求未提交" in rows[0][0]
