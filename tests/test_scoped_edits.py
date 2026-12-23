import json

from learnforge.agent_tools import coding_tools
from learnforge.repository import Worktree, git


async def test_scoped_edit_in_large_file_checks_anchor_and_full_file_hash(repo, store, settings):
    tree = Worktree(repo, settings.home, "scoped-edit")
    base = tree.prepare()
    path = tree.path / "search.py"
    prefix = "# Padding for large file\r\n" * 4000
    path.write_bytes((prefix + "needle = 1\r\nneedle = 1\r\nend = 2\r\n").encode())
    tools = coding_tools(tree, store.project("test"), store, settings)
    part = json.loads(
        await tools.execute("read_file", {"path": "search.py", "start_line": 4001, "end_line": 4003})
    )
    assert part["content"] == "needle = 1\r\nneedle = 1\r\nend = 2\r\n"
    assert part["total_lines"] == 4003

    edit = {
        "path": "search.py",
        "old_text": "needle = 1",
        "new_text": "needle = 3",
        "expected_sha256": part["sha256"],
    }
    assert "exactly once" in await tools.execute("replace_text", edit)
    edit.update(old_text="needle = 1\r\nend = 2", new_text="needle = 3\r\nend = 2")
    result = json.loads(await tools.execute("replace_text", edit))
    assert path.read_bytes() == (prefix + "needle = 1\r\nneedle = 3\r\nend = 2\r\n").encode()
    assert result["sha256"] != part["sha256"]
    assert "File changed" in await tools.execute("replace_text", edit)
    assert git(repo, "rev-parse", "HEAD") == base
    assert (repo / "search.py").read_text().startswith("def graph_retrieval")
