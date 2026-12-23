from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from learnforge.config import Settings
from learnforge.evaluation import benchmark_embeddings, evaluate_retrieval, labels, load_cases, ranked_units
from learnforge.retrieval import Retriever
from learnforge.store import Store


def fuse_query_hits(original: list[dict], translated: list[dict], unit: str) -> list[dict]:
    branches = {
        "original": ranked_units(original, unit),
        "translated": ranked_units(translated, unit),
    }
    hits, ranks = {}, {}
    for name, branch in branches.items():
        for rank, (key, chunk) in enumerate(branch.items(), 1):
            hits.setdefault(key, chunk)
            ranks.setdefault(key, {})[name] = rank

    def order(key: tuple) -> tuple:
        score = sum(1 / (60 + rank) for rank in ranks[key].values())
        return -score, ranks[key].get("original", float("inf")), key

    return [
        {**hits[key], "retrieval": {**hits[key].get("retrieval", {}), "query_ranks": ranks[key]}}
        for key in sorted(hits, key=order)
    ]


async def evaluate_translation(
    settings: Settings, store: Store, project: str, dataset: Path, snapshot: Path, k: int
) -> dict:
    cases, _ = load_cases(dataset)
    if k < 1:
        raise ValueError("k>=1 is required")
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    if data["dataset_sha256"] != hashlib.sha256(dataset.read_bytes()).hexdigest():
        raise ValueError("Translation snapshot does not match the evaluation dataset")
    translations = data["queries"]
    expected = {case["id"] for case in cases if case["language"] in {"zh", "mixed"}}
    if set(translations) != expected or len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Translation snapshot must cover each uniquely identified Chinese or mixed case")
    units = {case["id"]: labels(case)[0] for case in cases}
    if any(case["language"] not in {"zh", "mixed", "en"} for case in cases):
        raise ValueError("Use zh, mixed or en as the language of each case")
    if any(not isinstance(row["text"], str) or not row["text"].strip() for row in translations.values()):
        raise ValueError("Each translated query must be nonempty text")

    chunks = store.chunks(project)
    all_queries = list(
        dict.fromkeys([case["query"] for case in cases] + [q["text"] for q in translations.values()])
    )
    start = time.perf_counter()
    key, dimension, vectors = await benchmark_embeddings(settings, chunks, all_queries)
    embedding_batch_ms = (time.perf_counter() - start) * 1000
    retriever = Retriever(store, corpus=chunks)

    def search(case: dict, limit: int, variant: str) -> list[dict]:
        original = case["query"]
        translated = translations.get(case["id"], {}).get("text", original)

        def retrieve(query: str) -> list[dict]:
            return retriever.search(
                project, query, case.get("kind"), limit, "structural", vectors[query], key
            )

        if variant == "translated":
            return retrieve(translated)
        raw = retrieve(original)
        if variant == "fusion" and translated != original:
            return fuse_query_hits(raw, retrieve(translated), units[case["id"]])
        return raw

    results = {
        variant: evaluate_retrieval(
            store,
            project,
            dataset,
            "structural",
            k,
            search=lambda case, limit: search(case, limit, variant),
        )
        for variant in ("original", "translated", "fusion")
    }
    if len({r["corpus_sha256"] for r in results.values()}) != 1:
        raise ValueError("Corpus changed during the comparison")
    groups = {}
    for language in ("zh", "mixed", "en"):
        indexes = [i for i, case in enumerate(cases) if case["language"] == language]
        if indexes:
            groups[language] = {"cases": len(indexes), "results": {}}
            for variant, result in results.items():
                groups[language]["results"][variant] = {
                    metric: sum(result["rows"][i][metric] for i in indexes) / len(indexes)
                    for metric in ("recall", "reciprocal_rank", "ndcg")
                }
    losses = {
        variant: [
            before["id"]
            for before, after in zip(results["original"]["rows"], results[variant]["rows"], strict=True)
            if before["critical"] and after["recall"] < before["recall"]
        ]
        for variant in ("translated", "fusion")
    }
    return {
        "embedding_model": settings.embed.model,
        "dimensions": dimension,
        "indexed_chunks": len(chunks),
        "translation_model": data["model"],
        "translation_snapshot_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "unique_embedded_queries": len(all_queries),
        "embedding_batch_ms": round(embedding_batch_ms, 3),
        "critical_recall_losses": losses,
        "language_groups": groups,
        "results": results,
        "limits": "Single-project evaluation. Retrieval timing excludes translation and query embeddings.",
    }
