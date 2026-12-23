import json
import math

import pytest

from learnforge.evaluation import evaluate_ablation, evaluate_retrieval
from learnforge.retrieval import Retriever
from learnforge.translation_eval import fuse_query_hits


def test_metrics_deduplicate_sources_before_rank_and_grade_symbols(store, tmp_path, monkeypatch):
    hits = [
        {"source": source, "metadata": {"qualified_name": symbol}}
        for source, symbol in [("a.py", "foo"), ("a.py", "bar"), ("b.py", "baz")]
    ]
    monkeypatch.setattr(Retriever, "search", lambda *args, **kwargs: hits[: kwargs["limit"]])
    dataset = tmp_path / "qrels.json"
    dataset.write_text(
        json.dumps(
            {
                "split": "test",
                "cases": [
                    {"query": "source", "relevant_sources": ["b.py"]},
                    {
                        "query": "symbol",
                        "relevant_symbols": [
                            {"source": "a.py", "symbol": "foo", "grade": 1},
                            {"source": "b.py", "symbol": "baz", "grade": 3},
                        ],
                    },
                ],
            }
        )
    )
    result = evaluate_retrieval(store, "test", dataset, "hybrid", 2)
    source, symbol = result["rows"]
    assert source["recall"] == 1 and source["reciprocal_rank"] == 0.5
    assert symbol["recall"] == 0.5 and symbol["reciprocal_rank"] == 1
    assert symbol["ndcg"] == pytest.approx(1 / (7 + 1 / math.log2(3)))
    comparison = evaluate_ablation(store, "test", dataset, 2)
    paired = comparison["comparisons"]["structural_minus_hybrid"]["recall"]
    assert paired["wins"] == paired["losses"] == 0 and paired["ties"] == 2
    assert paired["paired_bootstrap_95_interval"] == [0, 0]


def test_invalid_relevance_cannot_silently_change_metrics(store, tmp_path):
    dataset = tmp_path / "qrels.json"
    dataset.write_text(
        json.dumps([{"query": "q", "relevant_symbols": [{"source": "a.py", "symbol": "foo", "grade": True}]}])
    )
    with pytest.raises(ValueError, match="grades"):
        evaluate_retrieval(store, "test", dataset, "hybrid", 5)


def test_translation_fusion_counts_evidence_once_per_branch():
    a, b, alternate_a, c = [
        {"source": source, "metadata": {"symbol": symbol}}
        for source, symbol in [("a.py", "first"), ("b.py", "second"), ("a.py", "other"), ("c.py", "third")]
    ]
    fused = fuse_query_hits([b, a, alternate_a], [c, alternate_a], "source")
    assert [chunk["source"] for chunk in fused] == ["a.py", "b.py", "c.py"]
    assert fused[0]["metadata"] == a["metadata"]
    assert fused[0]["retrieval"]["query_ranks"] == {"original": 2, "translated": 2}
