# Query-term coverage in small lexical retrievers

This is a synthetic technical note written for LearnForge's deterministic demo,
not a published paper or a research benchmark.

## Problem

Summing occurrences can rank a document containing one query term repeatedly
above a document containing all the query's distinct terms. For example, for
"graph retrieval", "graph graph graph graph" should not outrank a document
that actually discusses both graph and retrieval.

## Proposed adaptation

Compute query-term coverage: the number of distinct query terms appearing in
the document divided by the number of distinct query terms. Count each term
at most once. Return zero for an empty query. Preserve the rank function's
public interface and deterministic tie ordering.

## Acceptance and limits

Add regression tests for repeated-term distractors and empty queries. Keep
existing contract tests. Compare Recall@1 and MRR on a separate tiny synthetic
fixture. This method is lexical and does not address semantic similarity,
document length normalization, tokenization quality, or general-domain RAG.
