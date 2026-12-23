"""Local LearnForge UI. Demo and personal servers never share a store or model settings."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from learnforge.config import Settings
from learnforge.demo import run_demo
from learnforge.documents import MAX_DOCUMENT_BYTES, archive_file
from learnforge.retrieval import Retriever
from learnforge.review import candidate_review
from learnforge.store import Store
from learnforge.workflows import Worker

STATIC = Path(__file__).with_name("web")
WEB_OWNER = "web:local"
DEMO_TITLE = "优化检索评分，消除重复词干扰"


def brief(row):
    payload = row["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    names = [a["name"] for a in payload.get("attachments", [])]
    source = row["owner"].split(":")[0]
    title = payload.get("goal") or "、".join(names) or "刷新代码索引"
    if row["owner"] == "cli:demo":
        title = DEMO_TITLE
        source = "demo"
    return {
        **{k: row[k] for k in ("id", "project", "kind", "status", "stage", "created", "updated")},
        "source": source,
        "title": title[:260],
        "attachments": names,
        "can_cancel": row["owner"] == WEB_OWNER and row["status"] in ("queued", "running"),
        "cancelling": bool(row["cancel_requested"]),
    }


def excerpt(c):
    meta = c.get("metadata", {})
    return {
        "id": c["id"],
        "kind": c["kind"],
        "source": c["source"],
        "location": c["location"],
        "text": c["text"][:20000],
        "symbol": meta.get("qualified_name") or meta.get("symbol"),
        "version": c["version"][:10],
    }


def artifact(folder, name, default):
    path = folder / name
    if path.is_symlink() or not path.is_file():
        return default
    if name.endswith(".diff"):
        with path.open(encoding="utf8", errors="replace") as f:
            return f.read(1_000_000)
    try:
        return json.loads(path.read_bytes())
    except (OSError, ValueError):
        return default


def detail(settings, store, row):
    folder = settings.home / "artifacts" / row["id"]
    result = row["result"] or {}
    events = []
    for ev in store.events(row["id"]):
        data = ev["data"]
        tools = [t.get("name") or t.get("tool") for t in data.get("tools", []) if isinstance(t, dict)]
        events.append({"stage": ev["stage"], "at": ev["created"], "tools": [t for t in tools if t]})
    exp = artifact(folder, "experiment.json", {})
    review = {}
    if row["kind"] == "improve":
        review = candidate_review(settings.home, row)
        review.pop("error", None)
    return {
        **brief(row),
        "events": events,
        "summary": result.get("summary", ""),
        "goal": row["payload"].get("goal", ""),
        "error": row["error"] or "",
        "review": review,
        "budget": result.get("budget", {}),
        "plan": result.get("plan") or artifact(folder, "plan.json", {}),
        "evidence": [excerpt(c) for c in artifact(folder, "evidence.json", [])],
        "patch": artifact(folder, "patch.diff", ""),
        "experiment": {k: exp[k] for k in ("before", "after", "base_unchanged") if k in exp},
        "checks": [
            str(c.get("stdout", "") or c.get("stderr", "") or c.get("output", ""))[-3000:]
            for c in artifact(folder, "checks.json", [])
        ],
    }


def run_submission(settings, store, task_id):
    # A project can be leased by a Feishu worker. Wait for that lease to clear.
    worker = Worker(settings, store, "web")
    while store.get_task(task_id, WEB_OWNER)["status"] == "queued":
        if asyncio.run(worker.once(task_id=task_id)):
            return
        time.sleep(1)


def create_app(settings: Settings, *, demo: bool, port: int, key: str = ""):
    if demo:
        settings = Settings(home=settings.home, execution="local")
    if not demo and not key:
        raise ValueError("Personal sessions require a local access key")
    settings.prepare()
    store = Store(settings.database_path)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    replay_lock = threading.Lock()

    @app.middleware("http")
    async def local_only(req: Request, call_next):
        host = req.headers.get("host")
        if host not in hosts or req.headers.get("origin", "http://" + host) != "http://" + host:
            return JSONResponse({"detail": "仅允许本机访问"}, 403)
        if req.url.path.startswith("/api/"):
            if req.headers.get("x-learnforge") != "1" or (
                key and not secrets.compare_digest(req.headers.get("authorization", ""), "Bearer " + key)
            ):
                return JSONResponse({"detail": "请通过本机启动入口重新打开工作台"}, 401)
            if req.method == "POST":
                length = req.headers.get("content-length", "")
                if not length.isdigit() or int(length) > MAX_DOCUMENT_BYTES + 65536:
                    return JSONResponse({"detail": "单次上传上限为 25 MB"}, 413)
        res = await call_next(req)
        res.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
            }
        )
        return res

    def get_task(task_id):
        if not re.fullmatch(r"[0-9a-f]{16}", task_id):
            raise HTTPException(404, "未找到任务")
        try:
            return store.get_task(task_id)
        except ValueError:
            raise HTTPException(404, "未找到任务") from None

    def project_exists(project):
        try:
            store.project(project)
        except ValueError:
            raise HTTPException(404, "请先选择已注册的项目") from None

    @app.get("/api/state")
    def state():
        with store.connect() as db:
            rows = db.execute(
                "SELECT id,owner,kind,project,status,stage,payload,created,updated,cancel_requested "
                "FROM tasks ORDER BY created DESC LIMIT 300"
            ).fetchall()
            projects = [r[0] for r in db.execute("SELECT id FROM projects ORDER BY created DESC")]
        return {
            "demo": demo,
            "projects": projects,
            "tasks": [brief(r) for r in rows],
            "chat": settings.chat.configured,
            "vision": settings.vision.configured,
            "dense": settings.use_dense,
            "parser": settings.document_backend,
            "execution": settings.execution,
            "replaying": replay_lock.locked(),
        }

    @app.get("/api/task/{task_id}")
    def task(task_id: str):
        return detail(settings, store, get_task(task_id))

    @app.get("/api/library")
    def library(project: str, kind: str, q: str = "", offset: int = 0):
        project_exists(project)
        if kind not in ("code", "document") or offset < 0 or len(q) > 240:
            raise HTTPException(400, "检索条件无效")
        if q.strip():
            hits = Retriever(store).search(project, q, kind, limit=40, mode="structural")
            return {"items": [excerpt(x) for x in hits], "total": len(hits)}
        with store.connect() as db:
            args = (project, kind)
            cond = " FROM chunks WHERE active=1 AND project=? AND kind=?"
            total = db.execute("SELECT COUNT(*)" + cond, args).fetchone()[0]
            rows = db.execute(
                "SELECT id,kind,source,text,location,metadata,version"
                + cond
                + " ORDER BY source,rowid LIMIT 40 OFFSET ?",
                (*args, offset),
            )
            return {
                "total": total,
                "items": [excerpt({**dict(r), "metadata": json.loads(r["metadata"])}) for r in rows],
            }

    @app.post("/api/replay")
    def replay():
        if not demo or not replay_lock.acquire(blocking=False):
            raise HTTPException(409, "当前无法重复启动演示")
        ready = threading.Event()
        ids = []

        def started(task_id):
            ids.append(task_id)
            ready.set()

        def run():
            try:
                asyncio.run(run_demo(settings, on_queued=started))
            finally:
                replay_lock.release()
                ready.set()

        threading.Thread(target=run, daemon=True).start()
        ready.wait(15)
        if not ids:
            raise HTTPException(503, "演示仓库初始化失败，请检查 Git 环境和终端日志")
        return {"id": ids[0]}

    @app.post("/api/task/{task_id}/cancel")
    def cancel(task_id: str):
        if get_task(task_id)["owner"] != WEB_OWNER:
            raise HTTPException(403, "仅可取消从本工作台提交的任务")
        return {"status": store.cancel(task_id, WEB_OWNER)}

    @app.post("/api/tasks", status_code=202)
    def submit(
        project: str = Form(),
        kind: str = Form(),
        goal: str = Form(""),
        file: UploadFile | None = File(None),
        confirm: str = Form(""),
    ):
        project_exists(project)
        with store.connect() as db:
            if (
                db.execute(
                    "SELECT count(*) FROM tasks WHERE owner=? AND status IN ('queued','running')",
                    (WEB_OWNER,),
                ).fetchone()[0]
                >= 4
            ):
                raise HTTPException(429, "已有 4 个任务正在处理，请稍后再试")
        if kind not in ("ingest", "maintain", "learn", "ask", "improve"):
            raise HTTPException(400, "未知任务类型")
        if demo and kind not in ("ingest", "maintain"):
            raise HTTPException(403, "离线演示只支持内置示例、资料入库和索引更新")
        if kind in ("ask", "learn", "improve") and not (goal.strip() and settings.chat.configured):
            raise HTTPException(400, "请配置模型并填写任务目标")
        if kind == "improve" and confirm != "yes":
            raise HTTPException(400, "请先确认允许生成候选变更并执行检查")
        if len(goal) > 4000 or (kind == "ingest" and file is None):
            raise HTTPException(400, "请检查任务描述和上传资料")
        files = []
        if file is not None:
            name = file.filename or ""
            if not re.fullmatch(r"[^/\\:\x00-\x1f]{1,180}", name) or name in (".", ".."):
                raise HTTPException(400, "文件名不合法")
            allowed = {".md", ".txt", ".pdf", ".json"}
            if settings.vision.configured:
                allowed.update({".png", ".jpg", ".jpeg", ".webp"})
            if Path(name).suffix.lower() not in allowed or not file.size or file.size > MAX_DOCUMENT_BYTES:
                raise HTTPException(400, "请上传支持的非空文件，最大 25 MB")
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / name
                with path.open("wb") as target:
                    shutil.copyfileobj(file.file, target)
                files.append(archive_file(path, settings.home))
        task_id = store.enqueue(project, WEB_OWNER, kind, {"goal": goal.strip(), "attachments": files})

        threading.Thread(target=run_submission, args=(settings, store, task_id), daemon=True).start()
        return {"id": task_id}

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/{name}")
    def asset(name: str):
        if name not in {"style.css", "app.js", "logo.svg"}:
            raise HTTPException(404)
        return FileResponse(STATIC / name)

    return app


def open_browser(url):
    if os.getenv("WSL_DISTRO_NAME") and shutil.which("rundll32.exe"):
        subprocess.Popen(["rundll32.exe", "url.dll,FileProtocolHandler", url])
    else:
        webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(description="LearnForge 本地工作台")
    parser.add_argument("--personal", action="store_true", help="连接本机的个人资料和飞书任务")
    parser.add_argument("--port", type=int)
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = parser.parse_args()
    port = args.port or (8766 if args.personal else 8765)
    if not 1024 <= port <= 65535:
        parser.error("请选择 1024–65535 之间的端口")
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            if args.open and not args.personal:
                open_browser(f"http://127.0.0.1:{port}/")
                return
            parser.error(f"端口 {port} 已被占用，请使用原窗口或更换 --port")
    key = secrets.token_urlsafe(32) if args.personal else ""
    settings = (
        Settings.load()
        if args.personal
        else Settings(home=(Path.cwd() / ".learnforge-showcase").resolve(), execution="local")
    )
    app = create_app(settings, demo=not args.personal, port=port, key=key)
    if not args.personal:
        store = Store(settings.database_path)
        with store.connect() as db:
            ready = db.execute("SELECT 1 FROM tasks WHERE owner='cli:demo' AND status='completed'").fetchone()
        if not ready:
            asyncio.run(run_demo(settings))
    url = f"http://127.0.0.1:{port}/" + ("#key=" + key if key else "")
    print("LearnForge", url, flush=True)
    if args.open:
        threading.Timer(1, open_browser, args=(url,)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)


if __name__ == "__main__":
    main()
