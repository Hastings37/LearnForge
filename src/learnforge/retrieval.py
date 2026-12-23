from __future__ import annotations

import json
import math
import re
from collections import Counter

from learnforge.codegraph import CodeGraph
from learnforge.store import Store


def tokenize(text: str) -> list[str]:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    words = re.findall(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]+", text.lower())
    output = []
    for word in words:
        if "\u4e00" <= word[0] <= "\u9fff":
            output.extend([word] if len(word) == 1 else [word[i : i + 2] for i in range(len(word) - 1)])
        else:
            output.append(word)
    return output


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        raise ValueError("Embedding dimensions changed; rebuild embeddings")
    norm = math.sqrt(sum(x * x for x in a) * sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / norm if norm else 0.0


def cached_embedding(raw: str | None, key: str | None) -> list[float] | None:
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(value, dict) or (key and value.get("key") != key):
        return None
    vector = value.get("vector")
    return vector if isinstance(vector, list) and vector else None


class Retriever:
    """FTS5 BM25 + symbol matching + optional real dense retrieval, fused by RRF."""

    def __init__(self, store: Store, *, corpus: list[dict] | None = None):
        self.store = store
        self.corpus = corpus

    def search(
        self,
        project: str,
        query: str,
        kind: str | None = None,
        limit: int = 8,
        mode: str = "hybrid",
        query_vector: list[float] | None = None,
        embedding_key: str | None = None,
    ) -> list[dict]:
        if mode not in {"lexical", "hybrid", "structural"} or limit < 1:
            raise ValueError("Use lexical, hybrid or structural retrieval with limit>=1")
        tokens = list(dict.fromkeys(tokenize(query)))[:64]
        if not tokens:
            return []
        match = " OR ".join('"' + token + '"' for token in tokens)
        where = "c.project=? AND c.active=1"
        params: list = [match, project]
        if kind:
            where += " AND c.kind=?"
            params.append(kind)
        with self.store.connect() as db:
            lexical = db.execute(
                f"SELECT c.*,bm25(chunk_fts) AS lexical_score FROM chunk_fts "
                f"JOIN chunks c ON c.id=chunk_fts.id WHERE chunk_fts MATCH ? AND {where} "
                "ORDER BY lexical_score,c.id LIMIT 60",
                params,
            ).fetchall()
        items = {r["id"]: {**dict(r), "metadata": json.loads(r["metadata"])} for r in lexical}
        if mode == "lexical":
            return [
                {**c, "retrieval": {"mode": mode, "channels": {"lexical": rank}}}
                for rank, c in enumerate(list(items.values())[:limit], 1)
            ]
        lexical_ids = list(items)
        rankings = [("lexical", lexical_ids)]
        all_chunks = (
            self.store.chunks(project, kind)
            if self.corpus is None
            else [c for c in self.corpus if c["project"] == project and (kind is None or c["kind"] == kind)]
        )
        symbols = []
        coverage = {}
        q = set(tokens)
        for c in all_chunks:
            if c["kind"] == "code":
                terms = set(
                    tokenize(
                        c["source"]
                        + " "
                        + c["metadata"].get("qualified_name", c["metadata"].get("symbol", ""))
                    )
                )
                score = len(q & terms) / max(len(q), 1)
                if score:
                    symbols.append((score, c["id"]))
                    coverage[c["id"]] = score
                    items[c["id"]] = c
        rankings.append(("symbol", [i for _, i in sorted(symbols, reverse=True)[:60]]))
        if query_vector is not None:
            dense = []
            for c in all_chunks:
                saved = cached_embedding(c["embedding"], embedding_key)
                if saved is None or len(saved) != len(query_vector):
                    continue
                try:
                    score = cosine(query_vector, saved)
                except (TypeError, ValueError, OverflowError):
                    continue
                if score > 0 and math.isfinite(score):
                    dense.append((score, c["id"]))
                    items[c["id"]] = c
            rankings.append(("dense", [i for _, i in sorted(dense, reverse=True)[:60]]))
        scores: Counter = Counter()
        reasons: dict[str, dict] = {}
        for name, ranking in rankings:
            for rank, chunk_id in enumerate(ranking, 1):
                # A single path/name token must not get a full vote equal to a strong
                # text match. Coverage calibrates the symbol channel, not just its rank.
                weight = 0.35 * coverage[chunk_id] if name == "symbol" else 1.0
                scores[chunk_id] += weight / (60 + rank)
                reason = reasons.setdefault(chunk_id, {"mode": mode, "channels": {}, "graph_paths": []})
                reason["channels"][name] = rank
                reason.setdefault("channel_weights", {})[name] = round(weight, 6)
        if mode == "structural" and kind != "document":
            # Keep the strongest text evidence ahead of graph context. Expansion fills
            # remaining slots instead of turning shared utilities into primary evidence.
            anchor_count = min(3, max(1, limit - 2))
            anchors = (lexical_ids or [i for i, _ in scores.most_common(anchor_count)])[:anchor_count]
            support_cap = max(scores.values(), default=0) * 0.15
            graph = CodeGraph([c for c in all_chunks if c["kind"] == "code"])
            support: Counter = Counter()
            # Bounded, degree-normalized two-hop diffusion; scores express ranking support,
            # never a probability that the paper applies to this symbol.
            for seed, weight in scores.most_common(8):
                symbol = items[seed]["metadata"].get("symbol_id")
                if symbol not in graph.nodes:
                    continue
                frontier = [(symbol, weight, [symbol])]
                for _ in range(2):
                    following = []
                    for current, mass, path in frontier:
                        neighbors = sorted(graph.neighbors(current), key=lambda n: (n[0], n[1]))
                        for target, direction, edge in neighbors:
                            if target in path:
                                continue
                            value = mass * 0.2 / max(len(neighbors), 1)
                            c = graph.nodes[target]
                            items[c["id"]] = c
                            support[c["id"]] += value
                            reason = reasons.setdefault(
                                c["id"], {"mode": mode, "channels": {}, "graph_paths": []}
                            )
                            if len(reason["graph_paths"]) < 6:
                                reason["graph_paths"].append(
                                    {
                                        "seed": seed,
                                        "symbols": path + [target],
                                        "direction": direction,
                                        "via": edge["via"],
                                        "support": round(value, 8),
                                    }
                                )
                            following.append((target, value, path + [target]))
                    frontier = following[:128]
            scores.update({i: min(value, support_cap) for i, value in support.items()})
            for i, value in support.items():
                reasons[i]["graph_support_after_cap"] = round(min(value, support_cap), 8)
        ordered = sorted(scores, key=lambda i: (-scores[i], i))[:limit]
        if mode == "structural" and kind != "document":
            ordered = (anchors + [i for i in ordered if i not in anchors])[:limit]
            for i in ordered:
                reasons[i]["anchor"] = i in anchors
        return [{**items[i], "score": round(scores[i], 8), "retrieval": reasons[i]} for i in ordered]


def evidence_text(chunks: list[dict], budget: int = 24000) -> str:
    from itertools import zip_longest

    groups: dict[str, list] = {}
    for chunk in chunks:
        groups.setdefault(chunk["kind"], []).append(chunk)
    # Alternate modalities so a long paper cannot consume all room before code evidence appears.
    ordered = [c for row in zip_longest(*groups.values()) for c in row if c is not None]
    per_chunk = min(5000, max(400, budget // max(2 * len(groups), 1)))
    parts = []
    remaining = budget
    for c in ordered:
        context = ""
        if c["kind"] == "code":
            meta = c.get("metadata", {})
            context = (
                json.dumps(
                    {
                        "symbol": meta.get("qualified_name", meta.get("symbol")),
                        "calls": meta.get("edges", [])[:8],
                        "retrieval": c.get("retrieval", {}),
                    },
                    ensure_ascii=False,
                )[:1800]
                + "\n"
            )
        value = f"[{c['id']}] {c['kind']} {c['source']} {c['location']} version={c['version']}\n{context}{c['text'][:per_chunk]}\n"
        if len(value) > remaining:
            break
        parts.append(value)
        remaining -= len(value)
    return "\n".join(parts)
