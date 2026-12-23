from __future__ import annotations

import hashlib
import json
import math
import random
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from learnforge.config import Settings
from learnforge.documents import EMBEDDING_BATCH_SIZE
from learnforge.models import ModelRouter
from learnforge.retrieval import Retriever, cached_embedding
from learnforge.store import Store


def load_cases(dataset: Path) -> tuple[list[dict], str]:
    value = json.loads(dataset.read_text(encoding="utf-8"))
    cases = value if isinstance(value, list) else value["cases"]
    split = "unspecified" if isinstance(value, list) else value.get("split", "unspecified")
    if not isinstance(cases, list) or not cases:
        raise ValueError("A nonempty evaluation set is required")
    return cases, split


def labels(case: dict) -> tuple[str, dict[tuple, int]]:
    if bool(case.get("relevant_sources")) == bool(case.get("relevant_symbols")):
        raise ValueError("Use exactly one of relevant_sources or relevant_symbols per case")
    if case.get("relevant_sources"):
        return "source", {(p,): 1 for p in case["relevant_sources"]}
    qrels = {}
    for label in case["relevant_symbols"]:
        grade = label.get("grade", 1)
        if type(grade) is not int or not 1 <= grade <= 3:
            raise ValueError("Relevance grades must be integers from 1 to 3")
        key = (label["source"], label["symbol"])
        if key in qrels:
            raise ValueError("Duplicate relevance label")
        qrels[key] = grade
    return "symbol", qrels


def dcg(grades) -> float:
    return sum((2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(grades, 1))


def ranked_units(hits: list[dict], unit: str) -> dict[tuple, dict]:
    ranked = {}
    for chunk in hits:
        symbol = chunk["metadata"].get("qualified_name", chunk["metadata"].get("symbol", ""))
        key = (chunk["source"],) if unit == "source" else (chunk["source"], symbol)
        ranked.setdefault(key, chunk)
    return ranked


def evaluate_retrieval(
    store: Store,
    project: str,
    dataset: Path,
    mode: str,
    k: int,
    *,
    query_vectors: dict[str, list[float]] | None = None,
    embedding_key: str | None = None,
    corpus: list[dict] | None = None,
    search: Callable[[dict, int], list[dict]] | None = None,
) -> dict:
    """Graded, stable symbol qrels and source qrels; deduplicate units BEFORE computing rank."""
    cases, split = load_cases(dataset)
    if k < 1:
        raise ValueError("k>=1 is required")
    retriever = Retriever(store, corpus=corpus)
    rows = []
    for case in cases:
        unit, relevant = labels(case)
        start = time.perf_counter()
        # Source evaluation oversamples to avoid wasting k positions on one file's symbols.
        limit = max(60, k) if unit == "source" else k
        hits = (
            search(case, limit)
            if search is not None
            else retriever.search(
                project,
                case["query"],
                case.get("kind"),
                limit=limit,
                mode=mode,
                **(
                    {"query_vector": query_vectors[case["query"]], "embedding_key": embedding_key}
                    if query_vectors is not None
                    else {}
                ),
            )
        )
        selected = list(ranked_units(hits, unit).items())[:k]
        grades = [relevant.get(key, 0) for key, _ in selected]
        first = next((rank for rank, grade in enumerate(grades, 1) if grade), None)
        rows.append(
            {
                "id": case.get("id", case["query"]),
                "query": case["query"],
                "critical": bool(case.get("critical")),
                "unit": unit,
                "recall": sum(grade > 0 for grade in grades) / len(relevant),
                "reciprocal_rank": 1 / first if first else 0,
                "ndcg": dcg(grades) / dcg(sorted(relevant.values(), reverse=True)[:k]),
                "sources": [c["source"] for _, c in selected],
                "hits": [
                    {
                        "source": key[0],
                        "symbol": key[1] if len(key) > 1 else None,
                        "grade": relevant.get(key, 0),
                        "retrieval": c.get("retrieval", {}),
                    }
                    for key, c in selected
                ],
                "latency_ms": round((time.perf_counter() - start) * 1000, 3),
            }
        )
    corpus = [{"id": c["id"], "version": c["version"]} for c in store.chunks(project)]
    return {
        "mode": mode,
        "k": k,
        "split": split,
        "cases": len(rows),
        "recall_at_k": sum(x["recall"] for x in rows) / len(rows),
        "mrr_at_k": sum(x["reciprocal_rank"] for x in rows) / len(rows),
        "ndcg_at_k": sum(x["ndcg"] for x in rows) / len(rows),
        "mean_latency_ms": sum(x["latency_ms"] for x in rows) / len(rows),
        "dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
        "corpus_sha256": hashlib.sha256(
            json.dumps(sorted(corpus, key=lambda c: c["id"]), sort_keys=True).encode()
        ).hexdigest(),
        "dense": (
            "used"
            if query_vectors is not None or search is not None
            else "not_used: offline lexical/symbol/graph ablation, no query embedding generated"
        ),
        "rows": rows,
    }


async def benchmark_embeddings(
    settings: Settings, chunks: list[dict], queries: list[str]
) -> tuple[str, int, dict[str, list[float]]]:
    if not settings.embed.configured:
        raise ValueError("Configure an embedding endpoint before comparing retrieval")
    router = ModelRouter(replace(settings, max_model_calls=math.ceil(len(queries) / EMBEDDING_BATCH_SIZE)))
    lookup = [cached_embedding(chunk["embedding"], router.embedding_key) for chunk in chunks]
    if not lookup or any(vector is None for vector in lookup):
        raise ValueError(
            "Vector coverage is incomplete for this endpoint. Run embed-index on the project first."
        )
    dimensions = {len(vector) for vector in lookup if vector is not None}
    if len(dimensions) != 1:
        raise ValueError("Indexed vector dimensions differ. Rebuild the vector index.")
    dimension = dimensions.pop()
    vectors = []
    for offset in range(0, len(queries), EMBEDDING_BATCH_SIZE):
        vectors.extend(await router.embeddings(queries[offset : offset + EMBEDDING_BATCH_SIZE]))
    if any(len(vector) != dimension for vector in vectors):
        raise ValueError("Query and corpus vector dimensions differ. Rebuild the vector index.")
    return router.embedding_key, dimension, dict(zip(queries, vectors, strict=True))


async def evaluate_embeddings(settings: Settings, store: Store, project: str, dataset: Path, k: int) -> dict:
    """Measure the marginal effect of adding one vector channel to structural retrieval."""
    cases, _ = load_cases(dataset)
    if k < 1:
        raise ValueError("k>=1 is required")
    for case in cases:
        labels(case)
    chunks = store.chunks(project)
    key, dimension, vectors = await benchmark_embeddings(
        settings, chunks, list(dict.fromkeys(case["query"] for case in cases))
    )
    baseline = evaluate_retrieval(store, project, dataset, "structural", k, corpus=chunks)
    candidate = evaluate_retrieval(
        store,
        project,
        dataset,
        "structural",
        k,
        query_vectors=vectors,
        embedding_key=key,
        corpus=chunks,
    )
    if baseline["corpus_sha256"] != candidate["corpus_sha256"]:
        raise ValueError("Corpus changed during the comparison")
    metrics = ("recall_at_k", "mrr_at_k", "ndcg_at_k")
    delta = {key: candidate[key] - baseline[key] for key in metrics}
    critical_losses = [
        before["id"]
        for before, after in zip(baseline["rows"], candidate["rows"], strict=True)
        if before["critical"] and after["recall"] < before["recall"]
    ]
    return {
        "model": settings.embed.model,
        "dimensions": dimension,
        "indexed_chunks": len(chunks),
        "baseline": baseline,
        "candidate": candidate,
        "delta": delta,
        "critical_recall_losses": critical_losses,
        "passed": not critical_losses and delta["recall_at_k"] >= -1e-12 and delta["ndcg_at_k"] >= -1e-12,
        "limits": "Development qrels only. Retrieval latency excludes external query embedding. Run the independent behavior probes separately.",
    }


def evaluate_ablation(store: Store, project: str, dataset: Path, k: int = 5) -> dict:
    results = {
        mode: evaluate_retrieval(store, project, dataset, mode, k)
        for mode in ("lexical", "hybrid", "structural")
    }
    if len({r["corpus_sha256"] for r in results.values()}) != 1:
        raise ValueError("Corpus changed during evaluation; rerun against a fixed snapshot")
    comparisons = {}
    for baseline in ("lexical", "hybrid"):
        metrics = {}
        for metric in ("recall", "reciprocal_rank", "ndcg"):
            delta = [
                a[metric] - b[metric]
                for a, b in zip(results["structural"]["rows"], results[baseline]["rows"])
            ]
            rng = random.Random(0)
            samples = sorted(sum(rng.choices(delta, k=len(delta))) / len(delta) for _ in range(1000))
            metrics[metric] = {
                "mean_delta": sum(delta) / len(delta),
                "wins": sum(d > 1e-12 for d in delta),
                "losses": sum(d < -1e-12 for d in delta),
                "ties": sum(abs(d) <= 1e-12 for d in delta),
                "paired_bootstrap_95_interval": [samples[24], samples[974]],
            }
        comparisons[f"structural_minus_{baseline}"] = metrics
    return {
        "results": results,
        "comparisons": comparisons,
        "limits": "Unjudged items count as irrelevant. Small curated sets and bootstrap intervals do not prove generalization. "
        "Latency is descriptive, sequential execution is not a controlled speed benchmark.",
    }
