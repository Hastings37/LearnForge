from __future__ import annotations

from learnforge.codegraph import CodeGraph
from learnforge.repository import git, index_repository
from learnforge.retrieval import Retriever


def commit(repo, message="fixture"):
    git(repo, "add", ".")
    return git(repo, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-m", message)


def graph_fixture(repo):
    package = repo / "src" / "engine"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "maths.py").write_text("def value(x):\n    return x * 2\n")
    (package / "api.py").write_text(
        "from .maths import value as calc\n"
        "def execute(x):\n    return calc(x)\n"
        "def shadow(calc):\n    return calc(2)\n"
        "def outer(x):\n    def inner(v):\n        return calc(v)\n    return inner(x)\n"
        "class One:\n    def run(self):\n        return self.work()\n    def work(self):\n        return 1\n"
        "class Two:\n    def run(self):\n        return self.work()\n    def work(self):\n        return 2\n"
        "def dynamic(obj):\n    return obj.work()\n"
        "def unbound():\n    return work()\n"
    )
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "test_api.py").write_text(
        "from engine.api import execute\ndef test_value():\n    assert execute(2)==4\n"
    )
    commit(repo)
    return index_repository(repo, "test")[1]


def test_qualified_relative_nested_and_dynamic_resolution(repo):
    chunks = graph_fixture(repo)
    nodes = {c["metadata"].get("qualified_name"): c for c in chunks}
    graph = CodeGraph(chunks)

    def targets(name):
        return [
            graph.nodes[e["target"]]["metadata"]["qualified_name"] for e in nodes[name]["metadata"]["edges"]
        ]

    assert targets("execute") == ["value"]
    assert targets("outer") == ["outer.inner"]
    assert targets("outer.inner") == ["value"]
    assert targets("One.run") == ["One.work"]
    assert targets("Two.run") == ["Two.work"]
    assert targets("shadow") == targets("dynamic") == targets("unbound") == []
    assert nodes["dynamic"]["metadata"]["unresolved_calls"] == ["obj.work"]


def test_transitive_impact_and_deleted_callee_use_old_edges(repo):
    before = graph_fixture(repo)
    maths = repo / "src/engine/maths.py"
    maths.write_text("def value(x):\n    return x * 3\n")
    commit(repo, "change leaf")
    after = index_repository(repo, "test")[1]
    impact = CodeGraph(after).impact(before)
    assert [x["symbol"] for x in impact["modified"]] == ["value"]
    affected = {x["symbol"]: x for x in impact["affected"]}
    assert affected["test_value"]["is_test"]
    assert [x["symbol"] for x in affected["test_value"]["dependency_path"]] == [
        "value",
        "execute",
        "test_value",
    ]
    maths.write_text("# value removed\n")
    commit(repo, "remove leaf")
    deleted = CodeGraph(index_repository(repo, "test")[1]).impact(after)
    assert deleted["removed"][0]["symbol"] == "value"
    assert "execute" in {x["symbol"] for x in deleted["affected"]}


def test_unrelated_commit_preserves_evidence_and_links(store, repo):
    _, before = index_repository(repo, "test")
    store.put_chunks(before, retire_code_project="test")
    task = store.enqueue("test", "alice", "maintain", {})
    store.link("test", task, "doc", before[0]["id"], "grounded")
    (repo / "unrelated.md").write_text("Unrelated documentation change.\n")
    commit(repo)
    _, after = index_repository(repo, "test")
    store.put_chunks(after, retire_code_project="test")
    assert store.links("test")[0]["status"] == "proposed"
    saved = next(c for c in store.chunks("test", "code") if c["id"] == before[0]["id"])
    assert saved["version"] == before[0]["version"]  # Original immutable provenance.
    assert CodeGraph(after).impact(before)["modified"] == []


def test_graph_expansion_retrieves_lexically_missing_callee_with_trace(store, repo):
    (repo / "maths.py").write_text("def value(x):\n    return x*2\n")
    (repo / "api.py").write_text(
        'from maths import value\ndef execute(x):\n    """Calibrate entropy."""\n    return value(x)\n'
    )
    commit(repo)
    store.put_chunks(index_repository(repo, "test")[1], retire_code_project="test")
    retriever = Retriever(store)
    assert "maths.py" not in {c["source"] for c in retriever.search("test", "entropy", "code", mode="hybrid")}
    hits = retriever.search("test", "entropy", "code", mode="structural")
    expanded = next(c for c in hits if c["source"] == "maths.py")
    assert expanded["retrieval"]["graph_paths"][0]["via"] == "value"
    assert retriever.search("test", "unfindabletoken", "code", mode="structural") == []


def test_shared_utility_cannot_displace_primary_text_anchors(store, repo):
    (repo / "pipeline.py").write_text(
        "def utility(x):\n    return x*2\n"
        + "".join(
            f'def {name}(x):\n    """Entropy calibration stage."""\n    return utility(x)\n'
            for name in ("alpha", "bravo", "charlie", "delta")
        )
    )
    commit(repo)
    store.put_chunks(index_repository(repo, "test")[1], retire_code_project="test")
    retriever = Retriever(store)
    lexical = retriever.search("test", "entropy", "code", limit=5, mode="lexical")
    structural = retriever.search("test", "entropy", "code", limit=5, mode="structural")
    assert [c["id"] for c in structural[:3]] == [c["id"] for c in lexical[:3]]
    assert all(c["retrieval"]["anchor"] for c in structural[:3])


def test_duplicate_definitions_stay_ambiguous_and_dirty_provenance_is_explicit(repo):
    (repo / "duplicate.py").write_text(
        "def repeated():\n    return 1\ndef repeated():\n    return 2\ndef caller():\n    return repeated()\n"
    )
    commit(repo)
    chunks = index_repository(repo, "test")[1]
    duplicate = [c for c in chunks if c["metadata"].get("qualified_name") == "repeated"]
    assert len({c["metadata"]["symbol_id"] for c in duplicate}) == 2
    caller = next(c for c in chunks if c["metadata"].get("qualified_name") == "caller")
    assert caller["metadata"]["edges"] == []
    (repo / "search.py").write_text("def changed():\n    return 0\n")
    dirty = index_repository(repo, "test", require_clean=False)[1]
    assert all(c["version"].startswith("working:") for c in dirty)


def test_global_constant_and_import_rebinding_invalidate_fingerprint(repo):
    (repo / "constants.py").write_text("SCALE=2\ndef compute(x):\n    return x*SCALE\n")
    commit(repo)
    before = index_repository(repo, "test")[1]
    (repo / "constants.py").write_text("SCALE=3\ndef compute(x):\n    return x*SCALE\n")
    commit(repo, "change module context")
    after = index_repository(repo, "test")[1]
    impact = CodeGraph(after).impact(before)
    assert [c["symbol"] for c in impact["modified"]] == ["compute"]


async def test_maintenance_marks_unchanged_caller_links_for_dependency_review(settings, store, repo):
    from learnforge.workflows import Worker

    before = graph_fixture(repo)
    store.put_chunks(before, retire_code_project="test")
    caller = next(c for c in before if c["metadata"].get("qualified_name") == "execute")
    previous_task = store.enqueue("test", "alice", "maintain", {})
    store.link("test", previous_task, "doc", caller["id"], "original association")
    # Complete the setup task without invoking the maintenance workflow.
    owned = store.claim("setup")
    store.finish(owned["id"], "setup", "completed", {"summary": "setup"})
    (repo / "src/engine/maths.py").write_text("def value(x):\n    return x*9\n")
    commit(repo, "dependency changed")
    task = store.enqueue("test", "alice", "maintain", {})
    await Worker(settings, store).once()
    result = store.get_task(task)
    assert result["status"] == "completed", result["error"]
    assert store.links("test")[0]["status"] == "needs_review"
    assert result["result"]["affected_links"][0]["code_chunk"] == caller["id"]
