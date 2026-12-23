from __future__ import annotations

import ast
import asyncio
import fnmatch
import hashlib
import os
import signal
import subprocess
from pathlib import Path

from learnforge.codegraph import attach_graph, definitions, is_test_path
from learnforge.config import Settings
from learnforge.store import identity

SOURCE_SUFFIXES = frozenset({".py", ".md", ".toml", ".js", ".ts", ".tsx"})


def git(repo: Path, *args: str, trim: bool = True, ok_codes: tuple[int, ...] = (0,)) -> str:
    process = subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(repo),
            *args,
        ],
        text=True,
        capture_output=True,
        timeout=30,
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "LANG": "C.UTF-8",
            "HOME": "/tmp",
            "GIT_CONFIG_NOSYSTEM": "1",
        },
    )
    if process.returncode not in ok_codes:
        raise RuntimeError(f"git {args[0]} failed: {process.stderr.strip()[:600]}")
    return process.stdout.strip() if trim else process.stdout


def resolve_file(root: Path, relative: str) -> Path:
    if not relative or Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError("Use a repository-relative path without ..")
    path = root / relative
    if any(part in {".git", ".env", ".venv", "node_modules"} for part in Path(relative).parts):
        raise ValueError("Protected repository path")
    if path.resolve().is_relative_to(root.resolve()) is False:
        raise ValueError("Path leaves repository")
    current = path
    while current != root:
        if current.is_symlink():
            raise ValueError("Symlink traversal is not allowed")
        current = current.parent
    return path


def index_repository(repo: Path, project: str, require_clean: bool = True) -> tuple[str, list[dict]]:
    revision = git(repo, "rev-parse", "HEAD")
    dirty = bool(git(repo, "status", "--porcelain", "--untracked-files=normal"))
    if require_clean and dirty:
        raise ValueError(
            "Improvement requires a clean committed repository; commit changes in your target first"
        )
    chunks, trees = [], {}
    files = git(repo, "ls-files", "-z").split("\0")
    for relative in filter(None, files):
        if "_vendor" in Path(relative).parts or any(p.startswith(".") for p in Path(relative).parts):
            continue
        if Path(relative).suffix not in SOURCE_SUFFIXES:
            continue
        try:
            path = resolve_file(repo, relative)
        except ValueError:
            continue
        if not path.is_file() or path.stat().st_size > 180000:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        symbols = []
        if path.suffix == ".py":
            try:
                tree = ast.parse(text)
                trees[relative] = tree
                for qualified, node in definitions(tree):
                    start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                    end = node.end_lineno or node.lineno
                    symbols.append(
                        (node.name, start, end, ast.get_docstring(node) or "", qualified, node.lineno)
                    )
            except SyntaxError:
                pass
        if not symbols:
            symbols = [
                (relative, start + 1, min(start + 80, len(lines)), "", None, None)
                for start in range(0, len(lines), 65)
            ]
        for symbol, start, end, docstring, qualified, definition_line in symbols:
            body = "\n".join(lines[start - 1 : end])
            digest = hashlib.sha256(body.encode()).hexdigest()
            chunks.append(
                {
                    "id": identity(project, relative, str(start), revision, digest),
                    "project": project,
                    "source": relative,
                    "kind": "code",
                    "location": f"lines:{start}-{end}",
                    "text": f"{relative} :: {symbol}\n{docstring}\n{body}"[:14000],
                    "version": revision if not dirty else f"working:{revision}:{digest[:12]}",
                    "metadata": {
                        "symbol": symbol,
                        "start_line": start,
                        "end_line": end,
                        "sha256": digest,
                        **(
                            {"qualified_name": qualified, "definition_line": definition_line}
                            if qualified
                            else {}
                        ),
                    },
                }
            )
    attach_graph(chunks, trees)
    for chunk in chunks:
        meta = chunk["metadata"]
        # Immutable content/location identity survives unrelated commits. The stored version
        # remains the first commit where this exact evidence was observed.
        chunk["id"] = identity(
            project, chunk["source"], chunk["location"], meta["sha256"], meta.get("semantic_hash", "")
        )
    return revision, chunks


class Worktree:
    def __init__(self, repo: Path, home: Path, task: str):
        self.repo, self.path = repo, home / "worktrees" / task
        self.branch = f"learnforge/{task}"
        self.base = None

    def prepare(self) -> str:
        base = git(self.repo, "rev-parse", "HEAD")
        self.base = base
        if self.path.exists():
            # Durable task retry continues its own worktree, never recreates it over user files.
            if git(self.path, "branch", "--show-current") != self.branch:
                raise ValueError("Worktree belongs to a different task")
            return base
        git(self.repo, "worktree", "add", "-b", self.branch, str(self.path), base)
        return base

    def write(self, relative: str, content: str, expected_sha256: str, editable: list[str]) -> dict:
        if not any(fnmatch.fnmatch(relative, pattern) for pattern in editable):
            raise ValueError("File is outside configured editable globs")
        path = resolve_file(self.path, relative)
        if is_test_path(relative) and git(
            self.path, "ls-tree", "--name-only", self.base or "HEAD", "--", relative
        ):
            raise ValueError("Existing tests and test configuration are immutable; add a new regression file")
        if len(content.encode()) > 180000:
            raise ValueError("File exceeds edit budget")
        previous = path.read_bytes() if path.exists() else b""
        actual = hashlib.sha256(previous).hexdigest()
        if actual != expected_sha256:
            raise ValueError("File changed since it was read; read it again before replacing")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return {"path": relative, "sha256": hashlib.sha256(content.encode()).hexdigest()}

    def diff(self, base: str) -> str:
        git(self.path, "add", "--intent-to-add", "--", ".")
        return git(self.path, "diff", "--no-ext-diff", "--no-textconv", "--binary", base, "--", trim=False)

    def changed_files(self, base: str) -> list[str]:
        output = git(self.path, "diff", "--name-only", "--no-renames", "-z", base, "--", trim=False)
        return [path for path in output.split("\0") if path]

    def require_snapshot(self, base: str, head: str, patch: str) -> None:
        if git(self.path, "rev-parse", "HEAD") != head or self.diff(base) != patch:
            raise ValueError(
                "Verification commands changed candidate files or HEAD; configure non-mutating checks"
            )

    def commit(self, task: str) -> str:
        git(self.path, "add", "--", ".")
        if git(self.path, "diff", "--cached", "--stat"):
            git(
                self.path,
                "-c",
                "user.name=LearnForge",
                "-c",
                "user.email=learnforge@localhost",
                "commit",
                "-m",
                f"LearnForge: verified candidate for task {task}",
            )
        return git(self.path, "rev-parse", "HEAD")


async def run_check(workspace: Path, argv: list[str], settings: Settings) -> dict:
    """Only operator-configured argv enters this function; the agent cannot choose shell commands."""
    command = list(argv)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "HOME": "/tmp",
    }
    container_name = "learnforge-check-" + identity(str(workspace), str(os.getpid()), str(id(argv)))
    if settings.execution == "docker":
        command = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=128",
            "--memory=1g",
            "--cpus=1",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=128m",
            "--user",
            f"{os.getuid()}:{os.getgid()}",
            "-v",
            f"{workspace}:/workspace:rw",
            "-w",
            "/workspace",
            settings.runner_image,
            *argv,
        ]
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=workspace,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    output = bytearray()

    async def consume():
        while block := await process.stdout.read(8192):
            output.extend(block)
            if len(output) > 32000:
                del output[16000 : len(output) - 16000]

    reader = asyncio.create_task(consume())
    timed_out = False
    try:
        async with asyncio.timeout(settings.command_timeout):
            await process.wait()
            await asyncio.shield(reader)
    except TimeoutError:
        timed_out = True
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await process.wait()
    except BaseException:
        if process.returncode is None:
            os.killpg(process.pid, signal.SIGKILL)
            await process.wait()
        raise
    finally:
        if settings.execution == "docker" and (
            timed_out or process.returncode is None or process.returncode < 0
        ):
            cleanup = await asyncio.create_subprocess_exec(
                "docker",
                "rm",
                "-f",
                container_name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await cleanup.wait()
        try:
            await asyncio.wait_for(reader, 3)
        except TimeoutError:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
    return {
        "argv": argv,
        "exit_code": -9 if timed_out else process.returncode,
        "timed_out": timed_out,
        "output": output.decode(errors="replace"),
    }
