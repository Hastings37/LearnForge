from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path, PurePosixPath

from learnforge.codegraph import definitions, module_name
from learnforge.repository import SOURCE_SUFFIXES, git

VIEW_SUFFIXES = SOURCE_SUFFIXES | {".pyi"}
FILE_BYTES = 180_000
REPLY_LINES = 60
REPLY_BYTES = 8_000
USAGE = "用法 /code 函数或类名，或 /code 仓库相对路径:起始行-结束行。"


def _source_blobs(repo: Path, revision: str) -> dict[str, str]:
    blobs = {}
    tree = git(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", revision, trim=False)
    for record in filter(None, tree.split("\0")):
        metadata, path = record.split("\t", 1)
        mode, kind, oid, size = metadata.split()
        if kind != "blob" or mode not in {"100644", "100755"} or int(size) > FILE_BYTES:
            continue
        parts = PurePosixPath(path).parts
        if (
            PurePosixPath(path).suffix in VIEW_SUFFIXES
            and not any(part.startswith(".") or part in {"_vendor", "node_modules"} for part in parts)
            and not re.search(r"[\r\n\t:]", path)
        ):
            blobs[path] = oid
    return blobs


def _blob_text(repo: Path, oid: str) -> str:
    text = git(repo, "cat-file", "blob", oid, trim=False)
    if "\0" in text:
        raise ValueError("该提交中的文件不是可显示的源文本。")
    return text


def _format_excerpt(path: str, revision: str, text: str, start: int, end: int, symbol: str = "") -> str:
    lines = text.splitlines()
    if start < 1 or end < start or end > len(lines):
        raise ValueError(f"{path} 共 {len(lines)} 行，请使用有效的行范围。")
    selected, size = [], 0
    for line in lines[start - 1 : min(end, start + REPLY_LINES - 1)]:
        size += len(line.encode("utf-8")) + 1
        if size > REPLY_BYTES:
            break
        selected.append(line)
    if not selected:
        raise ValueError("请求的首行超过源码回执大小限制。")
    stop = start + len(selected) - 1
    body = "\n".join(selected)
    fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", body)), default=0))
    language = {".py": "python", ".pyi": "python", ".ts": "typescript", ".tsx": "tsx", ".js": "javascript"}
    heading = f"{path} · 第 {start}–{stop} 行" + (f" · {symbol}" if symbol else "")
    reply = (
        f"{heading}\n提交 {revision}\n{fence}{language.get(PurePosixPath(path).suffix, '')}\n{body}\n{fence}"
    )
    if stop < end:
        reply += f"\n继续查看 /code {path}:{stop + 1}-{min(end, stop + REPLY_LINES)}"
    return reply


def committed_code(repo: Path, argument: str) -> str:
    """Read a bounded excerpt from one immutable Git snapshot."""
    if not argument or len(argument) > 350 or any(c in argument for c in "\0\r\n"):
        raise ValueError(USAGE)
    try:
        return _committed_code(repo, argument)
    except (RuntimeError, UnicodeError, subprocess.TimeoutExpired) as exc:
        raise ValueError("无法从仓库的当前提交读取源码，请检查仓库状态和文件编码。") from exc


def _committed_code(repo: Path, argument: str) -> str:
    revision = git(repo, "rev-parse", "--verify", "HEAD")
    blobs = _source_blobs(repo, revision)
    path, sep, bounds = argument.partition(":")
    if sep or path in blobs or "/" in path or PurePosixPath(path).suffix in VIEW_SUFFIXES:
        if path not in blobs:
            raise ValueError("当前提交中找不到可查看的源文件，请使用仓库相对路径。")
        text = _blob_text(repo, blobs[path])
        if not sep:
            return _format_excerpt(path, revision, text, 1, len(text.splitlines()))
        if not (match := re.fullmatch(r"([1-9][0-9]{0,7})(?:-([1-9][0-9]{0,7}))?", bounds)):
            raise ValueError(USAGE)
        start, end = int(match[1]), int(match[2] or match[1])
        if end - start >= REPLY_LINES:
            raise ValueError(f"一次最多查看 {REPLY_LINES} 行。")
        return _format_excerpt(path, revision, text, start, end)

    names = argument.split(".")
    if not all(name.isidentifier() for name in names):
        raise ValueError(USAGE)
    grep = git(
        repo,
        "grep",
        "--no-textconv",
        "-I",
        "-l",
        "-z",
        "-F",
        "-e",
        names[-1],
        revision,
        "--",
        "*.py",
        trim=False,
        ok_codes=(0, 1),
    )
    matches = []
    for entry in filter(None, grep.split("\0")):
        _, _, path = entry.partition(":")
        if path not in blobs:
            continue
        try:
            text = _blob_text(repo, blobs[path])
            tree = ast.parse(text)
        except (SyntaxError, UnicodeError, ValueError):
            continue
        for qualified, node in definitions(tree):
            full_name = f"{module_name(path)}.{qualified}".lstrip(".")
            if argument in {node.name, qualified, full_name}:
                start = min([node.lineno] + [item.lineno for item in node.decorator_list])
                matches.append((path, full_name, start, node.end_lineno or node.lineno, text))
    if not matches:
        raise ValueError(f"当前提交中找不到 Python 函数或类 {argument}。")
    if len(matches) > 1:
        options = "\n".join(
            f"{name} · /code {path}:{start}-{min(end, start + REPLY_LINES - 1)}"
            for path, name, start, end, _ in matches[:10]
        )
        return f"匹配到 {len(matches)} 个定义 · 提交 {revision}\n{options}"
    path, symbol, start, end, text = matches[0]
    return _format_excerpt(path, revision, text, start, end, symbol)
