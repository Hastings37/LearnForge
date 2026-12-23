from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path

from learnforge.code_view import committed_code
from learnforge.config import Settings
from learnforge.documents import archive_file
from learnforge.review import candidate_review, review_text
from learnforge.store import Store, encode

HELP = """LearnForge 命令：
/projects：列出项目
/use 项目ID：选择项目
上传 PDF/Markdown/图片：保存并入库（可同时附上 /improve 指令）
/ask 问题：基于资料回答
/learn 问题：结合资料和代码讲解、给出练习
/code 函数名或路径:起始行-结束行：查看当前提交的源码
/improve 目标：论文关联代码 → 分支修改 → 测试 → 候选提交
/maintain：刷新代码索引并标记失效关联
/status [任务ID]：查看本人任务
/cancel 任务ID：取消本人任务
/diff 任务ID：查看变更摘要
/review 任务ID：查看候选审阅与验收结果
普通文本默认作为 /learn。资料和任务按所选项目组织。
"""


class Gateway:
    def __init__(self, settings: Settings, store: Store):
        self.settings, self.store = settings, store

    def handle(self, message) -> str | None:
        try:
            return self._handle(message)
        except (ValueError, FileNotFoundError) as exc:
            message_id = message.metadata.get("message_id")
            if not message_id or (
                message.sender_id not in self.settings.allow_from and "*" not in self.settings.allow_from
            ):
                return None
            owner = f"{message.channel}:{message.sender_id}:{message.chat_id}"
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                inserted = db.execute(
                    "INSERT OR IGNORE INTO inbox VALUES(?,?,?)",
                    (f"{message.channel}:{message_id}", owner, time.time()),
                )
                if inserted.rowcount:
                    db.execute(
                        "INSERT INTO outbox(channel,chat_id,content,due,metadata) VALUES(?,?,?,?,?)",
                        (
                            message.channel,
                            message.chat_id,
                            f"请求未提交：{exc}",
                            time.time(),
                            encode(message.metadata),
                        ),
                    )
            return None

    def _handle(self, message) -> str | None:
        """One transaction commits deduplication, task submission and acknowledgement."""
        if message.sender_id not in self.settings.allow_from and "*" not in self.settings.allow_from:
            return None
        message_id = message.metadata.get("message_id")
        if not message_id:
            raise ValueError("A stable platform message_id is required")
        event_key = f"{message.channel}:{message_id}"
        owner = f"{message.channel}:{message.sender_id}:{message.chat_id}"
        with self.store.connect() as db:
            if db.execute("SELECT 1 FROM inbox WHERE event_key=?", (event_key,)).fetchone():
                return None
        if (
            message.channel == "feishu"
            and message.metadata.get("msg_type") in {"file", "image", "audio", "media"}
            and not message.media
        ):
            raise ValueError("飞书附件下载失败。请检查应用的消息读取权限，并重新发送附件。")
        content = message.content.strip()
        # Commands must start the actual message; a command embedded in quoted text is not executable.
        command_line = content
        command, _, argument = command_line.partition(" ")
        argument = argument.strip()
        project = self.store.binding(owner)
        binding, cancel, task, kind, payload = None, None, None, None, None
        if command in {"/help", "/start"}:
            reply = HELP
        elif command == "/projects":
            reply = (
                "\n".join(f"{p['id']}" for p in self.store.projects())
                or "尚未注册项目，请在服务端执行 project-add。"
            )
        elif command == "/use":
            self.store.project(argument)
            binding = argument
            reply = f"已选择项目 {argument}"
        elif command == "/status":
            if argument:
                value = self.store.get_task(argument, owner)
                reply = f"{value['id']} {value['status']} / {value['stage']}\n" + (
                    value["result"].get("summary", "") if value["result"] else value.get("error") or ""
                )
            else:
                reply = (
                    "\n".join(
                        f"{t['id']} {t['kind']} {t['status']} / {t['stage']}"
                        for t in self.store.recent_tasks(owner)
                    )
                    or "暂无任务"
                )
        elif command == "/cancel":
            self.store.get_task(argument, owner)
            cancel = argument
        elif command == "/review":
            value = self.store.get_task(argument, owner)
            reply = review_text(candidate_review(self.settings.home, value))
        elif command == "/diff":
            value = self.store.get_task(argument, owner)
            path = self.settings.home / "artifacts" / value["id"] / "patch.diff"
            reply = path.read_text()[:10000] if path.exists() else "尚未生成代码差异"
        elif not project:
            reply = "请先发送 /projects，再发送 /use 项目ID。"
        elif command == "/code":
            reply = committed_code(Path(self.store.project(project)["repo"]), argument)
        else:
            attachments = [archive_file(Path(p), self.settings.home) for p in message.media]
            kinds = {"/ask": "ask", "/learn": "learn", "/improve": "improve", "/maintain": "maintain"}
            if command.startswith("/") and command not in kinds and command != "/ingest":
                reply = "未知命令。\n" + HELP
            else:
                kind = kinds.get(command, "ingest" if attachments else "learn")
                goal = argument if command in kinds else content
                if kind in {"ask", "learn", "improve"} and not goal:
                    reply = "请在命令后填写问题或改进目标。"
                    kind = None
                else:
                    task = uuid.uuid4().hex[:16]
                    payload = {
                        "goal": goal,
                        "attachments": attachments,
                        "channel": message.channel,
                        "chat_id": message.chat_id,
                    }
                    reply = f"已接收任务 {task}（{kind}）。可用 /status {task} 查看进度。"
        now = time.time()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM inbox WHERE event_key=?", (event_key,)).fetchone():
                return None
            db.execute("INSERT INTO inbox VALUES(?,?,?)", (event_key, owner, now))
            if binding:
                db.execute("INSERT OR REPLACE INTO bindings VALUES(?,?)", (owner, binding))
            if cancel:
                state = self.store.request_cancel(db, cancel, owner)
                reply = {
                    "cancellation_requested": f"已请求取消 {cancel}",
                    "cancelled": f"任务 {cancel} 已取消",
                }.get(state, f"任务 {cancel} 已结束（{state}）")
            if task:
                db.execute(
                    "INSERT INTO tasks(id,project,owner,kind,payload,created,updated) VALUES(?,?,?,?,?,?,?)",
                    (task, project, owner, kind, encode(payload), now, now),
                )
            db.execute(
                "INSERT INTO outbox(task,channel,chat_id,content,due,metadata) VALUES(?,?,?,?,?,?)",
                (task, message.channel, message.chat_id, reply, now, encode(message.metadata)),
            )
        return task


def message_namespace(value):
    from types import SimpleNamespace

    if isinstance(value, dict):
        return SimpleNamespace(**{k: message_namespace(v) for k, v in value.items()})
    if isinstance(value, list):
        return [message_namespace(x) for x in value]
    return value


def create_feishu_channel(settings: Settings, store: Store):
    import os

    from learnforge._vendor.nanobot.bus.queue import MessageBus
    from learnforge._vendor.nanobot.channels.feishu import FEISHU_AVAILABLE, FeishuChannel, FeishuConfig

    if not FEISHU_AVAILABLE:
        raise ValueError("Install Feishu support: uv sync --extra feishu")
    if not settings.feishu_app_id or not settings.feishu_app_secret or not settings.allow_from:
        raise ValueError(
            "Configure LF_FEISHU_APP_ID, LF_FEISHU_APP_SECRET or its _FILE variant, and LF_FEISHU_ALLOW_FROM"
        )
    os.environ["LF_HOME"] = str(settings.home)
    gateway = Gateway(settings, store)

    class DurableBus(MessageBus):
        async def publish_inbound(self, message):
            await asyncio.to_thread(gateway.handle, message)

    class DurableChannel(FeishuChannel):
        def _send_message_sync(self, receive_id_type, receive_id, msg_type, content):
            result = super()._send_message_sync(receive_id_type, receive_id, msg_type, content)
            if not result:
                raise RuntimeError("Feishu rejected delivery; retry through the persistent outbox")
            return result

        def _on_message_sync(self, data):
            # SDK callback returns only after raw input is durable, before downloads/model work.
            event = data.event
            sender = event.sender.sender_id.open_id if event.sender.sender_id else "unknown"
            if not self.is_allowed(sender) or event.sender.sender_type == "bot":
                return
            if event.message.chat_type == "group" and not self._is_group_message_for_bot(event.message):
                return
            raw = json.dumps(data, default=lambda obj: vars(obj), ensure_ascii=False)
            with store.connect() as db:
                db.execute(
                    "INSERT OR IGNORE INTO raw_events(event_key,payload,due) VALUES(?,?,?)",
                    (f"feishu:{event.message.message_id}", raw, time.time()),
                )

    return DurableChannel(
        FeishuConfig(
            enabled=True,
            app_id=settings.feishu_app_id,
            app_secret=settings.feishu_app_secret,
            allow_from=list(settings.allow_from),
            streaming=False,
            group_policy="mention",
        ),
        DurableBus(),
    )


async def serve_feishu(settings: Settings, store: Store):
    from learnforge._vendor.nanobot.bus.events import OutboundMessage
    from learnforge.workflows import Worker

    channel = create_feishu_channel(settings, store)

    async def receive():
        while True:
            with store.connect() as db:
                row = db.execute(
                    "SELECT * FROM raw_events WHERE status='pending' AND due<=? ORDER BY due LIMIT 1",
                    (time.time(),),
                ).fetchone()
            if not row or not channel._client:
                await asyncio.sleep(0.3)
                continue
            event_key = row["event_key"]
            data = message_namespace(json.loads(row["payload"]))
            channel._processed_message_ids.pop(data.event.message.message_id, None)
            await channel._on_message(data)
            with store.connect() as db:
                accepted = db.execute("SELECT 1 FROM inbox WHERE event_key=?", (event_key,)).fetchone()
                attempts = row["attempts"] + 1
                status = "delivered" if accepted else "failed" if attempts >= 6 else "pending"
                db.execute(
                    "UPDATE raw_events SET status=?,attempts=?,due=?,error=? WHERE event_key=?",
                    (
                        status,
                        attempts,
                        time.time() + min(2**attempts, 60),
                        "" if accepted else "Message could not be normalized or routed",
                        event_key,
                    ),
                )

    async def deliver():
        while True:
            if not channel._client:
                await asyncio.sleep(0.3)
                continue
            with store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "UPDATE outbox SET status='pending' WHERE status='sending' AND due<?", (time.time(),)
                )
                row = db.execute(
                    "SELECT * FROM outbox WHERE channel='feishu' AND status='pending' AND due<=? ORDER BY id LIMIT 1",
                    (time.time(),),
                ).fetchone()
                if row:
                    db.execute(
                        "UPDATE outbox SET status='sending',due=? WHERE id=?", (time.time() + 120, row["id"])
                    )
            if row is None:
                await asyncio.sleep(0.3)
                continue
            try:
                await channel.send(
                    OutboundMessage(
                        channel="feishu",
                        chat_id=row["chat_id"],
                        content=row["content"],
                        metadata=json.loads(row["metadata"]),
                    )
                )
            except Exception:
                attempts = row["attempts"] + 1
                with store.connect() as db:
                    db.execute(
                        "UPDATE outbox SET status=?,attempts=?,due=? WHERE id=?",
                        (
                            "failed" if attempts >= 6 else "pending",
                            attempts,
                            time.time() + min(2**attempts, 120),
                            row["id"],
                        ),
                    )
            else:
                with store.connect() as db:
                    db.execute("UPDATE outbox SET status='delivered' WHERE id=?", (row["id"],))

    tasks = [
        asyncio.create_task(channel.start()),
        asyncio.create_task(receive()),
        asyncio.create_task(deliver()),
        asyncio.create_task(Worker(settings, store, "feishu-worker").serve()),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        await channel.stop()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
