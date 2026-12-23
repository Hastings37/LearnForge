"""Conservative Python symbol graph. No repository modules are imported or executed."""

from __future__ import annotations

import ast
from collections import defaultdict, deque
from pathlib import PurePosixPath

from learnforge.store import identity


def module_name(path: str) -> str:
    parts = list(PurePosixPath(path).with_suffix("").parts)
    if parts and parts[0] == "src":
        parts.pop(0)
    if parts[-1:] == ["__init__"]:
        parts.pop()
    return ".".join(parts)


def definitions(tree: ast.AST) -> list[tuple[str, ast.AST]]:
    found = []

    class Visitor(ast.NodeVisitor):
        prefix = ""

        def visit_FunctionDef(self, node):
            parent = self.prefix
            self.prefix = f"{parent}.{node.name}".lstrip(".")
            found.append((self.prefix, node))
            self.generic_visit(node)
            self.prefix = parent

        visit_AsyncFunctionDef = visit_FunctionDef
        visit_ClassDef = visit_FunctionDef

    Visitor().visit(tree)
    return found


def own_nodes(node: ast.AST):
    """Exclude nested definitions: their calls belong to their own symbol."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        yield child
        yield from own_nodes(child)


def imports(nodes, module: str, package: bool) -> dict[str, str]:
    aliases = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name.split(".")[0]] = (
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
        elif isinstance(node, ast.ImportFrom):
            prefix = node.module or ""
            if node.level:
                parent = module.split(".") if package else module.split(".")[:-1]
                # An invalid beyond-root relative import stays unresolved.
                if node.level > len(parent):
                    continue
                prefix = ".".join(parent[: len(parent) - node.level + 1] + ([prefix] if prefix else []))
            for alias in node.names:
                if alias.name != "*":
                    aliases[alias.asname or alias.name] = f"{prefix}.{alias.name}".lstrip(".")
    return aliases


def attach_graph(chunks: list[dict], trees: dict[str, ast.Module]) -> None:
    """Attach only uniquely resolved calls. Dynamic/external calls remain explicitly unresolved."""
    by_name = defaultdict(list)
    names = defaultdict(int)
    for c in chunks:
        names[(c["source"], c["metadata"].get("qualified_name"))] += 1
    for chunk in chunks:
        meta = chunk["metadata"]
        if "qualified_name" not in meta:
            continue
        duplicate = names[(chunk["source"], meta["qualified_name"])] > 1
        meta["symbol_id"] = identity(
            chunk["project"],
            chunk["source"],
            meta["qualified_name"],
            str(meta["definition_line"]) if duplicate else "",
        )
        full = f"{module_name(chunk['source'])}.{meta['qualified_name']}".lstrip(".")
        by_name[full].append(chunk)

    for path, tree in trees.items():
        module = module_name(path)
        module_imports = imports(tree.body, module, path.endswith("/__init__.py"))
        context = [
            n
            for n in tree.body
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and not (
                isinstance(n, ast.Expr)
                and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str)
            )
        ]
        module_context = [ast.dump(n, include_attributes=False) for n in context]
        global_shadowed = {
            n.id
            for statement in context
            for n in ast.walk(statement)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        }
        records = definitions(tree)
        nodes = dict(records)
        by_line = {node.lineno: node for _, node in records}
        for chunk in [c for c in chunks if c["source"] == path and "qualified_name" in c["metadata"]]:
            meta = chunk["metadata"]
            qualified = meta["qualified_name"]
            node = by_line[meta["definition_line"]]
            owned = list(own_nodes(node))
            aliases = {**module_imports, **imports(owned, module, path.endswith("/__init__.py"))}
            # Parameters/local assignments shadow imported or module-level names.
            shadowed = {n.id for n in owned if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
            shadowed.update(global_shadowed)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                shadowed.update(a.arg for a in ast.walk(node.args) if isinstance(a, ast.arg))
            edges, unresolved = [], []
            for call in [n for n in owned if isinstance(n, ast.Call)]:
                raw = ast.unparse(call.func)[:160]
                parts = raw.split(".")
                candidates, resolution = [], "lexical"
                if parts[0] in aliases and parts[0] not in shadowed:
                    candidates = [".".join([aliases[parts[0]], *parts[1:]])]
                    resolution = "import_alias"
                elif parts[0] in {"self", "cls"} and len(parts) == 2:
                    owner = qualified.rsplit(".", 1)[0] if "." in qualified else ""
                    if isinstance(nodes.get(owner), ast.ClassDef):
                        candidates = [f"{module}.{owner}.{parts[1]}"]
                        resolution = "self_method"
                elif parts[0] not in shadowed and all(p.isidentifier() for p in parts):
                    # Search lexical scopes nearest first, never globally match bare method names.
                    scopes = qualified.split(".")
                    candidates = [
                        ".".join([module, *scopes[:i], raw])
                        for i in range(len(scopes), -1, -1)
                        if i == len(scopes) or not isinstance(nodes.get(".".join(scopes[:i])), ast.ClassDef)
                    ]
                target = None
                for candidate in candidates:
                    if candidate in by_name:
                        if len(by_name[candidate]) == 1:
                            target = by_name[candidate][0]
                        break
                if target:
                    edge = {
                        "target": target["metadata"]["symbol_id"],
                        "relation": "calls",
                        "via": raw,
                        "resolution": resolution,
                    }
                    if edge not in edges:
                        edges.append(edge)
                else:
                    unresolved.append(raw)
            meta["edges"] = edges
            meta["unresolved_calls"] = sorted(set(unresolved))
            meta["imports"] = aliases
            meta["is_test"] = is_test_path(path)
            # Imports are part of a symbol's meaning even when its body stays identical.
            meta["semantic_hash"] = identity(
                ast.dump(node, include_attributes=False), str(sorted(aliases.items())), str(module_context)
            )


def is_test_path(path: str) -> bool:
    p = PurePosixPath(path)
    return (
        "tests" in p.parts
        or p.name.startswith("test_")
        or p.name.endswith("_test.py")
        or p.name in {"conftest.py", "pytest.ini", "tox.ini", "pyproject.toml", "setup.cfg"}
    )


class CodeGraph:
    def __init__(self, chunks: list[dict]):
        self.nodes = {c["metadata"]["symbol_id"]: c for c in chunks if c["metadata"].get("symbol_id")}
        self.reverse = defaultdict(list)
        for source, chunk in self.nodes.items():
            for edge in chunk["metadata"].get("edges", []):
                if edge["target"] in self.nodes:
                    self.reverse[edge["target"]].append((source, edge))

    def neighbors(self, symbol: str):
        if symbol not in self.nodes:
            return
        for edge in self.nodes[symbol]["metadata"].get("edges", []):
            if edge["target"] in self.nodes:
                yield edge["target"], "callee", edge
        for source, edge in self.reverse[symbol]:
            yield source, "caller", edge

    def impact(self, previous: list[dict], max_depth: int = 3) -> dict:
        old = CodeGraph(previous)
        added = self.nodes.keys() - old.nodes.keys()
        removed = old.nodes.keys() - self.nodes.keys()
        modified = {
            s
            for s in self.nodes.keys() & old.nodes.keys()
            if self.nodes[s]["metadata"].get("semantic_hash") != old.nodes[s]["metadata"].get("semantic_hash")
        }
        changed = set(added) | set(removed) | modified
        paths = {s: [s] for s in sorted(changed)}
        queue = deque(sorted(changed))
        while queue:
            target = queue.popleft()
            if len(paths[target]) > max_depth:
                continue
            # Union of old and new edges includes callers of a deleted function.
            for source, _ in old.reverse[target] + self.reverse[target]:
                if source not in paths:
                    paths[source] = paths[target] + [source]
                    queue.append(source)

        def label(symbol):
            c = self.nodes.get(symbol) or old.nodes[symbol]
            return {"symbol_id": symbol, "source": c["source"], "symbol": c["metadata"]["qualified_name"]}

        return {
            "added": [label(s) for s in sorted(added)],
            "removed": [label(s) for s in sorted(removed)],
            "modified": [label(s) for s in sorted(modified)],
            "affected": [
                {
                    **label(s),
                    "dependency_path": [label(p) for p in path],
                    "is_test": (self.nodes.get(s) or old.nodes[s])["metadata"].get("is_test", False),
                }
                for s, path in sorted(paths.items())
                if s not in changed
            ],
            "max_depth": max_depth,
            "limits": "Static Python calls only; dynamic dispatch and external calls remain unresolved.",
        }

    def snapshot(self) -> dict:
        return {
            "nodes": len(self.nodes),
            "resolved_calls": sum(len(c["metadata"].get("edges", [])) for c in self.nodes.values()),
            "unresolved_calls": sum(
                len(c["metadata"].get("unresolved_calls", [])) for c in self.nodes.values()
            ),
            "symbols": [
                {"symbol_id": s, "source": c["source"], **c["metadata"]} for s, c in self.nodes.items()
            ],
        }
