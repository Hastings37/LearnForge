"""Local UI integration and data-boundary tests. No live credentials or API calls."""

import time
from pathlib import Path

import httpx
import pytest

from learnforge.config import Endpoint, Settings
from learnforge.demo import run_demo

pytest.importorskip("fastapi")
pytest.importorskip("multipart")
from learnforge.webapp import create_app  # noqa: E402

URL = "http://127.0.0.1:8765"
HEADERS = {"x-learnforge": "1"}
pytestmark = pytest.mark.asyncio


def client(settings, demo=True):
    app = create_app(settings, port=8765, demo=demo, key="" if demo else "test-session")
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=URL, headers=HEADERS)


async def test_local_boundary(settings):
    async with client(settings) as c:
        for url in ("/", "/style.css", "/app.js", "/logo.svg"):
            response = await c.get(url)
            assert response.status_code == 200
            assert "no-store" in response.headers["cache-control"]
        assert (await c.get("/.env")).status_code == 404
        assert (await c.get("/api/state", headers={"host": "example.invalid"})).status_code == 403
        assert (await c.post("/api/replay", headers={"origin": "https://example.invalid"})).status_code == 403
        assert (await c.get("/api/task/invalid")).status_code == 404
        c.headers.clear()
        assert (await c.get("/api/state")).status_code == 401


async def test_private_session_and_feishu(settings, store):
    project = store.projects()[0]["id"]
    task = store.enqueue(project, "feishu:private-user:private-chat", "ask", {"goal": "test"})
    with pytest.raises(ValueError):
        create_app(settings, port=8765, demo=False)
    async with client(settings, demo=False) as c:
        assert (await c.get("/api/state")).status_code == 401
        c.headers["authorization"] = "Bearer test-session"
        res = await c.get("/api/state")
        assert res.json()["tasks"][0]["source"] == "feishu"
        assert "private-user" not in res.text and "private-chat" not in res.text
        assert str(settings.home) not in res.text
        assert (await c.post(f"/api/task/{task}/cancel")).status_code == 403
        assert (await c.post("/api/replay")).status_code == 409
        assert (
            await c.post("/api/tasks", data={"project": project, "kind": "learn", "goal": "query"})
        ).status_code == 400


async def test_demo_no_private_settings(tmp_path):
    settings = Settings(
        home=tmp_path / "demo",
        database=tmp_path / "private.db",
        chat=Endpoint("https://example.invalid", "model", "test-placeholder"),
    )
    async with client(settings) as c:
        data = (await c.get("/api/state")).json()
        assert data["demo"] and not data["chat"] and data["projects"] == []
        assert not settings.database_path.exists()


async def test_upload_search_and_queue(settings, store):
    project = store.projects()[0]["id"]
    async with client(settings) as c:
        fields = {"project": project, "kind": "ingest"}
        for name in ("../bad.md", ".env", "x.py"):
            response = await c.post("/api/tasks", data=fields, files={"file": (name, b"data")})
            assert response.status_code == 400
        ids = []
        for name in ["a.md", "b.md"]:
            res = await c.post(
                "/api/tasks", data=fields, files={"file": (name, b"learnforge coverage " + name.encode())}
            )
            assert res.status_code == 202
            ids.append(res.json()["id"])
        import asyncio

        started = time.monotonic()
        while any(store.get_task(task)["status"] != "completed" for task in ids):
            assert time.monotonic() - started < 14
            await asyncio.sleep(0.2)
        results = (
            await c.get("/api/library", params={"project": project, "kind": "document", "q": "coverage"})
        ).json()
        assert {row["source"] for row in results["items"]} == {"a.md", "b.md"}
        assert "embedding" not in results["items"][0]
        assert (await c.post("/api/tasks", data={"project": project, "kind": "improve"})).status_code == 403


async def test_real_demo_outputs(settings):
    report = await run_demo(settings)
    async with client(settings) as c:
        data = (await c.get("/api/task/" + report["task"])).json()
        assert data["experiment"]["after"] == report["after"]
        assert data["experiment"]["base_unchanged"]
        assert "retrieval.py" in data["patch"] and data["review"]["candidate_checks"]["passed"]
        assert data["review"]["verification"]["status"] == "behavior_verified"
        assert data["plan"]["mappings"] and data["events"]
        assert {c["kind"] for c in data["evidence"]} == {"document", "code"}
        assert "worktree" not in data and "artifacts" not in data
        assert all(str(Path(settings.home)) not in ev.get("stage", "") for ev in data["events"])
