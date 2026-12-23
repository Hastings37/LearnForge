"""A deliberately small retrieval baseline for LearnForge's reproducible demo."""


def score(query, document):
    """Baseline: repeated terms accumulate points, even if other query terms are missing."""
    return sum(document.lower().split().count(term) for term in query.lower().split())


def rank(query, documents):
    return sorted(range(len(documents)), key=lambda index: score(query, documents[index]), reverse=True)
