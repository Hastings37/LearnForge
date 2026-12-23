from __future__ import annotations

import json

import pytest

from learnforge.acceptance import (
    check_test_integrity,
    compare_probes,
    run_probes,
    validate_acceptance,
    validate_baseline,
)
from learnforge.acceptance import (
    test_snapshot as snapshot_tests,
)
from learnforge.demo import ScriptedDemoProvider
from learnforge.planning import validate_plan
from learnforge.repository import Worktree, git
from learnforge.workflows import Worker


def probe(script, kind="improvement"):
    return {"version": 1, "cases": [{"id": "goal", "kind": kind, "argv": ["python3", "-c", script]}]}


async def test_probe_infrastructure_errors_and_false_baseline_are_not_improvements(settings, repo):
    with pytest.raises(ValueError, match="infrastructure failed"):
        await run_probes(repo, probe("import nonexistent_module"), settings)
    for script in [
        "print('not JSON')",
        "print('{\"passed\":1}')",
        'print(\'{"passed":true,"metrics":{"x":NaN}}\')',
    ]:
        with pytest.raises(ValueError, match="invalid JSON protocol"):
            await run_probes(repo, probe(script), settings)
    rows = await run_probes(repo, probe("print('{\"passed\":true}')"), settings)
    with pytest.raises(ValueError, match="must be failing"):
        validate_baseline(rows)
    before = [{"id": "goal", "kind": "improvement", "passed": False, "metrics": {"margin": -3}}]
    after = [{"id": "goal", "kind": "improvement", "passed": True, "metrics": {"margin": 1}}]
    assert compare_probes(before, after)["cases"][0]["metric_delta"] == {"margin": 4}
    after[0]["passed"] = False
    assert compare_probes(before, after)["status"] == "failed"
    with pytest.raises(ValueError, match="unique"):
        validate_acceptance({"cases": [probe("pass")["cases"][0]] * 2})


def test_existing_tests_cannot_be_replaced_or_deleted(settings, repo):
    (repo / "test_contract.py").write_text("assert 1 == 1\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-m", "test")
    worktree = Worktree(repo, settings.home, "protected")
    base = worktree.prepare()
    protected = snapshot_tests(worktree.path, base)
    with pytest.raises(ValueError, match="immutable"):
        worktree.write("test_contract.py", "pass", "irrelevant", ["*.py"])
    (worktree.path / "test_contract.py").unlink()
    with pytest.raises(ValueError, match="deleted"):
        check_test_integrity(worktree.path, protected)
    import hashlib

    first = worktree.write("test_new.py", "assert True\n", hashlib.sha256(b"").hexdigest(), ["*.py"])
    worktree.write("test_new.py", "assert 2 == 2\n", first["sha256"], ["*.py"])


def test_method_contract_rejects_fabricated_quotes_and_wrong_evidence():
    doc = {
        "id": "d",
        "kind": "document",
        "source": "paper.pdf",
        "location": "page:2",
        "version": "v1",
        "text": "A method requires bounded token budgets and exact evidence.",
    }
    code = {"id": "c", "kind": "code"}
    method = ScriptedDemoProvider.method(doc)
    plan = {
        "summary": "adaptation",
        "acceptance": ["probe passes"],
        "mappings": [{"document_id": "d", "code_id": "c", "rationale": "budget mechanism", "method": method}],
    }
    _, provenance = validate_plan(plan, [doc, code])
    assert provenance[0]["span"] == [0, len(doc["text"])]
    method["quote"] = "This quotation does not exist in the paper."
    with pytest.raises(ValueError, match="exact span"):
        validate_plan(plan, [doc, code])
    method["quote"] = doc["text"]
    plan["mappings"][0]["code_id"] = "d"
    with pytest.raises(ValueError, match="unknown"):
        validate_plan(plan, [doc, code])


async def test_operator_failure_blocks_candidate_even_when_ordinary_checks_pass(
    settings, store, repo, tmp_path
):
    from learnforge.documents import archive_file

    # Probe demands a behavior the scripted editor never implements.
    oracle = probe("import json,pathlib; print(json.dumps({'passed':pathlib.Path('required.txt').exists()}))")
    with store.connect() as db:
        db.execute("INSERT INTO project_acceptance VALUES(?,?)", ("test", json.dumps(oracle)))
    paper = tmp_path / "paper.md"
    paper.write_text("Graph retrieval can improve query coverage under explicit assumptions.")

    class WrongAdaptation(ScriptedDemoProvider):
        def plan(self, evidence):
            doc = next(c for c in evidence if c["kind"] == "document")
            code = next(c for c in evidence if c["kind"] == "code")
            return {
                "summary": "Wrong implementation",
                "acceptance": ["required behavior"],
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
            from learnforge._vendor.nanobot.providers.base import LLMResponse

            worktree = settings.home / "worktrees" / task
            (worktree / "search.py").write_text("def graph_retrieval(query):\n    return query + 'wrong'\n")
            return LLMResponse(content="Wrong implementation still passes ordinary configured checks")

    original = git(repo, "rev-parse", "HEAD")
    task = store.enqueue(
        "test",
        "alice",
        "improve",
        {"goal": "graph retrieval", "attachments": [archive_file(paper, settings.home)]},
    )
    await Worker(settings, store, provider_override=WrongAdaptation()).once()
    result = store.get_task(task)
    assert result["status"] == "failed" and "Operator acceptance failed" in result["error"]
    assert git(repo, "rev-parse", "HEAD") == original
    report = json.loads((settings.home / "artifacts" / task / "verification.json").read_text())
    assert report["status"] == "failed"
