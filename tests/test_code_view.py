import pytest

from learnforge.code_view import committed_code
from learnforge.repository import git


def commit(repo):
    git(repo, "add", "--", ".")
    git(repo, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-m", "fixture")


def test_lookup_distinguishes_same_named_symbols_and_includes_decorators(repo):
    (repo / "handlers.py").write_text(
        "class First:\n    @staticmethod\n    def handle():\n        return 'first'\n\n"
        "class Second:\n    async def handle(self):\n        return 'second'\n",
        encoding="utf-8",
    )
    commit(repo)

    ambiguous = committed_code(repo, "handle")
    assert "匹配到 2 个定义" in ambiguous
    assert "/code handlers.py:2-4" in ambiguous and "/code handlers.py:7-8" in ambiguous

    result = committed_code(repo, "handlers.First.handle")
    assert "第 2–4 行" in result
    assert "```python\n    @staticmethod\n    def handle():\n        return 'first'\n```" in result
    with pytest.raises(ValueError, match="找不到 Python 函数或类"):
        committed_code(repo, "unknown_symbol")


def test_lookup_bounds_output_and_limits_reads_to_regular_tracked_sources(repo):
    (repo / "large.py").write_text("x = 1\n" * 62, encoding="utf-8")
    (repo / ".private.py").write_text("hidden = True\n", encoding="utf-8")
    (repo / "link.py").symlink_to("search.py")
    commit(repo)
    (repo / "untracked.py").touch()

    result = committed_code(repo, "large.py")
    assert "第 1–60 行" in result and "继续查看 /code large.py:61-62" in result
    with pytest.raises(ValueError, match="一次最多查看 60 行"):
        committed_code(repo, "large.py:1-61")
    for path in ("../search.py", "link.py", ".private.py", "untracked.py"):
        with pytest.raises(ValueError, match="找不到可查看的源文件"):
            committed_code(repo, path)
