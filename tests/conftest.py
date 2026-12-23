import pytest

from learnforge.config import Settings
from learnforge.repository import git
from learnforge.store import Store


@pytest.fixture
def settings(tmp_path):
    value = Settings(home=tmp_path / "state", execution="local", allow_from=("alice",))
    value.prepare()
    return value


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    (path / "search.py").write_text(
        'def graph_retrieval(query):\n    """Retrieve graph entities."""\n    return query\n'
    )
    git(path, "init", "-b", "main")
    git(path, "add", ".")
    git(path, "-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-m", "initial")
    return path


@pytest.fixture
def store(settings, repo):
    value = Store(settings.home / "learnforge.sqlite3")
    value.add_project("test", repo, [["python3", "-c", "print('ok')"]], ["*.py"])
    return value
