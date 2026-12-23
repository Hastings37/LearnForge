from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
import uuid
from dataclasses import replace
from pathlib import Path

from learnforge.config import Settings
from learnforge.documents import archive_file
from learnforge.repository import git
from learnforge.store import Store


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="LearnForge：飞书驱动的论文到代码、证据学习工作流")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="检查配置和可选依赖；不调用外部模型")
    commands.add_parser("demo", help="无需密钥，运行明确标记的确定性演示")
    pilot = commands.add_parser("pilot", help="运行公开技术资料与真实仓库的历史重放案例")
    pilot.add_argument("action", choices=["prepare", "verify", "submit"])
    add = commands.add_parser("project-add", help="注册一个干净的 Git 仓库")
    add.add_argument("id")
    add.add_argument("repo", type=Path)
    add.add_argument(
        "--check", action="append", required=True, help='JSON argv，如 ["python3","-m","unittest","discover"]'
    )
    add.add_argument("--editable", action="append", default=None)
    add.add_argument(
        "--acceptance", type=Path, help="Operator-owned JSON behavioral probes, frozen on registration"
    )
    commands.add_parser("projects")
    submit = commands.add_parser("submit")
    submit.add_argument("project")
    submit.add_argument("kind", choices=["ingest", "ask", "learn", "improve", "maintain"])
    submit.add_argument("goal", nargs="?", default="")
    submit.add_argument("--file", action="append", type=Path, default=[])
    run = commands.add_parser("worker")
    run.add_argument("--once", action="store_true")
    run.add_argument("--task", help="配合 --once，只运行指定的排队任务")
    status = commands.add_parser("status")
    status.add_argument("task")
    status.add_argument("--events", action="store_true")
    review = commands.add_parser("review", help="查看改码任务的候选与验收摘要")
    review.add_argument("task")
    cancel = commands.add_parser("cancel")
    cancel.add_argument("task")
    search = commands.add_parser("search")
    search.add_argument("project")
    search.add_argument("query")
    search.add_argument("--kind", choices=["document", "code"])
    search.add_argument("--mode", choices=["lexical", "hybrid", "structural"], default="structural")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("project")
    evaluate.add_argument("dataset", type=Path)
    evaluate.add_argument("--mode", choices=["lexical", "hybrid", "structural", "all"], default="all")
    evaluate.add_argument("--k", type=int, default=5)
    experiment = evaluate.add_mutually_exclusive_group()
    experiment.add_argument("--compare-embeddings", action="store_true", help="比较结构检索加入向量前后的效果")
    experiment.add_argument("--compare-translation", type=Path, help="用固定翻译快照比较原文、译文和双路融合")
    embed = commands.add_parser("embed-index", help="为已索引的项目批量生成缺失向量")
    embed.add_argument("project")
    embed.add_argument("--max-calls", type=int, default=128)
    commands.add_parser("feishu", help="启动飞书长连接、持久化消息处理与任务 Worker")
    return root


async def execute(args) -> object:
    settings = Settings.load()
    settings.prepare()
    store = Store(settings.database_path)
    if args.command == "doctor":
        return {
            "home": str(settings.home),
            "database": str(settings.database_path),
            "python": sys.version.split()[0],
            "chat_configured": settings.chat.configured,
            "coder_configured": settings.coder.configured,
            "vision_configured": settings.vision.configured,
            "embedding_configured": settings.embed.configured,
            "embedding_retrieval_enabled": settings.use_dense,
            "feishu_credentials_configured": bool(settings.feishu_app_id and settings.feishu_app_secret),
            "feishu_allowlist_count": len(settings.allow_from),
            "execution": settings.execution,
            "document_backend": settings.document_backend,
            "lark_sdk_installed": importlib.util.find_spec("lark_oapi") is not None,
            "lightrag_installed": importlib.util.find_spec("lightrag") is not None,
        }
    if args.command == "demo":
        from learnforge.demo import run_demo

        return await run_demo(settings)
    if args.command == "pilot":
        from learnforge.pilot import prepare_pilot, submit_pilot, verify_pilot

        if args.action == "prepare":
            return await asyncio.to_thread(prepare_pilot, settings, store)
        if args.action == "verify":
            return await verify_pilot(settings, store)
        return {"task": await asyncio.to_thread(submit_pilot, settings, store)}
    if args.command == "project-add":
        git(args.repo, "rev-parse", "HEAD")
        commands = [json.loads(c) for c in args.check]
        acceptance = json.loads(args.acceptance.read_text()) if args.acceptance else None
        store.add_project(args.id, args.repo, commands, args.editable or ["*.py", "*.md"], acceptance)
        return {"project": args.id, "repo": str(args.repo.resolve())}
    if args.command == "projects":
        return store.projects()
    if args.command == "submit":
        if args.kind in {"ask", "learn", "improve"} and not args.goal:
            raise ValueError("This task requires a question or improvement goal")
        if args.kind == "ingest" and not args.file:
            raise ValueError("Ingestion needs --file")
        attachments = [archive_file(p, settings.home) for p in args.file]
        return {
            "task": store.enqueue(
                args.project, "cli:local", args.kind, {"goal": args.goal, "attachments": attachments}
            )
        }
    if args.command == "worker":
        from learnforge.workflows import Worker

        worker = Worker(settings, store, "cli-" + uuid.uuid4().hex[:8])
        if args.task and not args.once:
            raise ValueError("--task requires --once")
        if args.task and not await worker.once(task_id=args.task):
            task = store.get_task(args.task)
            raise ValueError(f"Task is not claimable: {task['id']} ({task['status']})")
        if args.task:
            return store.get_task(args.task)
        return await worker.once() if args.once else await worker.serve()
    if args.command == "status":
        task = store.get_task(args.task)
        return {**task, "events": store.events(args.task)} if args.events else task
    if args.command == "review":
        from learnforge.review import candidate_review

        return candidate_review(settings.home, store.get_task(args.task))
    if args.command == "cancel":
        state = store.cancel(args.task, "cli:local")
        return {"task": args.task, "cancellation": state}
    if args.command == "search":
        from learnforge.retrieval import Retriever

        return Retriever(store).search(args.project, args.query, args.kind, mode=args.mode)
    if args.command == "evaluate":
        from learnforge.evaluation import evaluate_ablation, evaluate_embeddings, evaluate_retrieval

        if args.compare_embeddings:
            return await evaluate_embeddings(settings, store, args.project, args.dataset, args.k)
        if args.compare_translation:
            from learnforge.translation_eval import evaluate_translation

            return await evaluate_translation(settings, store, args.project, args.dataset, args.compare_translation, args.k)

        if args.mode == "all":
            return evaluate_ablation(store, args.project, args.dataset, args.k)
        return evaluate_retrieval(store, args.project, args.dataset, args.mode, args.k)
    if args.command == "embed-index":
        from learnforge.documents import EMBEDDING_BATCH_SIZE, Documents
        from learnforge.models import ModelRouter

        if not settings.embed.configured or args.max_calls < 1:
            raise ValueError("Configure LF_EMBED_* and provide a positive --max-calls")
        store.project(args.project)
        router = ModelRouter(replace(settings, max_model_calls=args.max_calls))
        documents = Documents(settings, store, router)
        pending = documents.missing_embeddings(args.project)
        batch = pending[: args.max_calls * EMBEDDING_BATCH_SIZE]
        await documents.embed_chunks(batch)
        return {
            "project": args.project,
            "model": settings.embed.model,
            "indexed": len(batch),
            "remaining": len(documents.missing_embeddings(args.project)),
            "calls": router.budget.calls,
        }
    if args.command == "feishu":
        from learnforge.gateway import serve_feishu

        return await serve_feishu(settings, store)


def main():
    args = parser().parse_args()
    try:
        result = asyncio.run(execute(args))
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
