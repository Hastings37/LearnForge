from __future__ import annotations

import hashlib
import json
from pathlib import Path

from learnforge._vendor.nanobot.agent.tools.base import Tool
from learnforge._vendor.nanobot.agent.tools.registry import ToolRegistry
from learnforge.repository import Worktree, resolve_file, run_check
from learnforge.retrieval import Retriever


class FunctionTool(Tool):
    def __init__(self, name, description, parameters, function):
        self._name, self._description, self._parameters = name, description, parameters
        self.function = function

    @property
    def name(self):
        return self._name

    @property
    def description(self):
        return self._description

    @property
    def parameters(self):
        return self._parameters

    async def execute(self, **kwargs):
        value = await self.function(**kwargs)
        return json.dumps(value, ensure_ascii=False)


def object_schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def coding_tools(worktree: Worktree, project: dict, store, settings) -> ToolRegistry:
    registry = ToolRegistry()
    string = {"type": "string"}

    def read_bytes(path):
        file = resolve_file(worktree.path, path)
        if file.stat().st_size > 180000:
            raise ValueError("File too large")
        return file.read_bytes()

    async def read_file(path, start_line=None, end_line=None):
        data = read_bytes(path)
        content = data.decode("utf-8")
        result = {"path": path, "sha256": hashlib.sha256(data).hexdigest(), "content": content}
        if start_line is None and end_line is None:
            return result
        lines = content.splitlines(keepends=True)
        start = 1 if start_line is None else start_line
        end = start + 199 if end_line is None else end_line
        if start < 1 or end < start or end - start >= 200 or start > len(lines):
            raise ValueError("Request up to 200 lines using a valid one-based range")
        excerpt = "".join(lines[start - 1 : end])
        if len(excerpt.encode("utf-8")) > 16000:
            raise ValueError("Line range exceeds 16 KB; request fewer lines")
        return {
            **result,
            "content": excerpt,
            "start_line": start,
            "end_line": min(end, len(lines)),
            "total_lines": len(lines),
        }

    async def replace_file(path, content, expected_sha256):
        return worktree.write(path, content, expected_sha256, project["editable"])

    async def replace_text(path, old_text, new_text, expected_sha256):
        if not old_text or len(old_text.encode("utf-8")) > 16000 or len(new_text.encode("utf-8")) > 16000:
            raise ValueError("Supply a nonempty exact anchor and fragments of at most 16 KB")
        data = read_bytes(path)
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ValueError("File changed since it was read; read it again before replacing")
        content = data.decode("utf-8")
        offset = content.find(old_text)
        if offset < 0 or content.find(old_text, offset + 1) >= 0:
            raise ValueError(
                "Expected text must appear exactly once; read the current file and include context"
            )
        updated = content[:offset] + new_text + content[offset + len(old_text) :]
        return worktree.write(path, updated, expected_sha256, project["editable"])

    async def list_files():
        from learnforge.repository import git

        return git(worktree.path, "ls-files").splitlines()[:500]

    async def search(query, kind="code"):
        return [
            {k: c[k] for k in ("id", "source", "location", "text", "version")}
            for c in Retriever(store).search(project["id"], query, kind, limit=6, mode="structural")
        ]

    async def checks():
        return [await run_check(worktree.path, command, settings) for command in project["commands"]]

    registry.register(
        FunctionTool(
            "read_file",
            "Read a file or a one-based inclusive line range (up to 200 lines). SHA-256 covers the full file.",
            object_schema(
                {
                    "path": string,
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                },
                ["path"],
            ),
            read_file,
        )
    )
    registry.register(
        FunctionTool(
            "replace_text",
            "Replace one exact, unique fragment of an existing file using the current full-file SHA-256.",
            object_schema(
                {"path": string, "old_text": string, "new_text": string, "expected_sha256": string},
                ["path", "old_text", "new_text", "expected_sha256"],
            ),
            replace_text,
        )
    )
    registry.register(
        FunctionTool(
            "replace_file",
            "Replace a file with optimistic hash validation. For a new file use SHA-256 of empty bytes.",
            object_schema(
                {"path": string, "content": string, "expected_sha256": string},
                ["path", "content", "expected_sha256"],
            ),
            replace_file,
        )
    )
    registry.register(
        FunctionTool("list_files", "List tracked repository paths.", object_schema({}, []), list_files)
    )
    registry.register(
        FunctionTool(
            "search_evidence",
            "Search versioned code or document evidence.",
            object_schema(
                {"query": string, "kind": {"type": "string", "enum": ["code", "document"]}}, ["query"]
            ),
            search,
        )
    )
    registry.register(
        FunctionTool(
            "run_checks",
            "Run operator-configured tests; argv cannot be supplied by the model.",
            object_schema({}, []),
            checks,
        )
    )
    return registry


def artifact_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
