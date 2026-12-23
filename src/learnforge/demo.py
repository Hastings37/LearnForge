from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import time
import uuid
from dataclasses import replace
from pathlib import Path

from learnforge._vendor.nanobot.providers.base import LLMProvider, LLMResponse, ToolCallRequest
from learnforge.agent_tools import artifact_json
from learnforge.config import Endpoint, Settings
from learnforge.documents import archive_file
from learnforge.repository import git
from learnforge.store import Store
from learnforge.workflows import Worker


class ScriptedDemoProvider(LLMProvider):
    """A transparent deterministic fixture. It is NOT an LLM or a general coding agent."""

    def __init__(self):
        super().__init__()
        self.step = 0

    def get_default_model(self):
        return "scripted-offline-demo"

    @staticmethod
    def method(document):
        quote = "Compute query-term coverage: the number of distinct query terms appearing in\nthe document divided by the number of distinct query terms."
        return {
            "name": "Distinct query-term coverage",
            "claim": "Count distinct query terms rather than their repeated occurrences.",
            "quote": quote if quote in document["text"] else document["text"][:160],
            "assumptions_to_check": ["Whitespace tokens are suitable for this tiny English-only fixture."],
            "adaptation": "Change score while retaining rank's interface and tie ordering.",
            "validation": "Independent repeated-term distractor probe must fail before and pass after; empty/tie contracts must hold.",
        }

    def plan(self, evidence):
        document = next(c for c in evidence if c["kind"] == "document")
        code = next(c for c in evidence if c["kind"] == "code" and c["metadata"].get("symbol") == "score")
        return {
            "summary": "把重复词频累加替换为不同查询词的覆盖率，保留 rank 接口。",
            "steps": ["读取 score 实现", "实现 coverage", "新增回归测试", "执行现有与新增测试"],
            "acceptance": ["完整覆盖优于单词重复", "空查询返回零", "原测试继续通过"],
            "mappings": [
                {
                    "document_id": document["id"],
                    "code_id": code["id"],
                    "rationale": "技术说明中的重复词干扰问题与 score 的词频累加逻辑直接对应。",
                    "method": self.method(document),
                }
            ],
        }

    async def chat(self, messages, tools=None, model=None, **kwargs):
        self.step += 1
        if self.step == 1:
            name, arguments = "read_file", {"path": "retrieval.py"}
        elif self.step == 2:
            original = json.loads(next(m["content"] for m in reversed(messages) if m["role"] == "tool"))
            old = "    return sum(document.lower().split().count(term) for term in query.lower().split())"
            new = (
                "    query_terms = set(query.lower().split())\n"
                "    if not query_terms:\n        return 0.0\n"
                "    return len(query_terms & set(document.lower().split())) / len(query_terms)"
            )
            if old not in original["content"]:
                raise ValueError("Demo fixture changed; refusing a scripted edit")
            name, arguments = (
                "replace_file",
                {
                    "path": "retrieval.py",
                    "expected_sha256": original["sha256"],
                    "content": original["content"]
                    .replace(old, new)
                    .replace(
                        "Baseline: repeated terms accumulate points, even if other query terms are missing.",
                        "Distinct query-term coverage, bounded to [0, 1].",
                    ),
                },
            )
        elif self.step == 3:
            content = (
                "import unittest\nfrom retrieval import score\n\n"
                "class CoverageRegression(unittest.TestCase):\n"
                "    def test_complete_coverage_beats_repetition(self):\n"
                '        self.assertGreater(score("graph retrieval", "graph retrieval"),\n'
                '                           score("graph retrieval", "graph graph graph graph"))\n'
                "    def test_empty_query(self):\n"
                '        self.assertEqual(score("", "graph"), 0.0)\n'
            )
            name, arguments = (
                "replace_file",
                {
                    "path": "tests/test_coverage.py",
                    "content": content,
                    "expected_sha256": hashlib.sha256(b"").hexdigest(),
                },
            )
        elif self.step == 4:
            name, arguments = "run_checks", {}
        else:
            return LLMResponse(content="已按演示技术说明实现查询词覆盖率，并新增重复词干扰和空查询回归测试。")
        return LLMResponse(
            content="执行离线演示工具调用。",
            tool_calls=[
                ToolCallRequest(id=f"demo-{self.step}", name=name, arguments=arguments),
            ],
        )


def evaluate_lab(repo: Path) -> dict:
    script = """import json,sys
sys.path.insert(0,sys.argv[1])
from retrieval import rank
pairs=[("graph retrieval","graph retrieval combines entities","graph "*8),
       ("image caption","image caption describes a figure","image "*8),
       ("token budget","token budget bounds generation","token "*8),
       ("table structure","table structure preserves rows","table "*8)]
ranks=[rank(q,[good,bad]).index(0)+1 for q,good,bad in pairs]
print(json.dumps({"cases":len(ranks),"recall_at_1":sum(r==1 for r in ranks)/len(ranks),
                  "mrr":sum(1/r for r in ranks)/len(ranks)}))
"""
    value = subprocess.run(
        ["python3", "-I", "-c", script, str(repo)], capture_output=True, text=True, check=True, timeout=15
    )
    return json.loads(value.stdout)


async def run_demo(settings: Settings, *, on_queued=None) -> dict:
    # No endpoints, secrets or external repositories are used by this fixture.
    settings = replace(
        settings,
        execution="local",
        document_backend="basic",
        chat=Endpoint(),
        coder=Endpoint(),
        vision=Endpoint(),
        embed=Endpoint(),
    )
    settings.prepare()
    store = Store(settings.database_path)
    fixture = Path(__file__).parent / "fixtures"
    project = "demo-" + uuid.uuid4().hex[:8]
    repo = settings.home / "demo" / project
    shutil.copytree(fixture / "retrieval_lab", repo)
    (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
    git(repo, "init", "-b", "main")
    git(repo, "add", ".")
    git(
        repo,
        "-c",
        "user.name=LearnForge",
        "-c",
        "user.email=learnforge@localhost",
        "commit",
        "-m",
        "Demo baseline",
    )
    acceptance = json.loads((fixture / "coverage_acceptance.json").read_text())
    store.add_project(
        project, repo, [["python3", "-m", "unittest", "discover", "-s", "tests"]], ["*.py"], acceptance
    )
    attachment = archive_file(fixture / "coverage_report.md", settings.home)
    task = store.enqueue(
        project,
        "cli:demo",
        "improve",
        {
            "goal": "Apply query-term coverage to score and rank; fix repeated graph retrieval terms.",
            "attachments": [attachment],
        },
    )
    if on_queued is not None:
        on_queued(task)
    before = evaluate_lab(repo)
    started = time.perf_counter()
    await Worker(settings, store, "demo-worker", ScriptedDemoProvider()).once(task_id=task)
    value = store.get_task(task)
    if value["status"] != "completed":
        raise RuntimeError(f"Demo failed: {value['error']}; inspect {settings.home / 'artifacts' / task}")
    after = evaluate_lab(Path(value["result"]["worktree"]))
    report = {
        "mode": "scripted-offline-demo",
        "synthetic_fixture": True,
        "task": task,
        "project": project,
        "before": before,
        "after": after,
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "base_unchanged": git(repo, "rev-parse", "HEAD") == value["result"]["base"],
        "result": value["result"],
        "limits": "Tiny synthetic dataset; not evidence of real-paper adaptation or general RAG quality.",
    }
    artifact_json(settings.home / "artifacts" / task / "experiment.json", report)
    return report
