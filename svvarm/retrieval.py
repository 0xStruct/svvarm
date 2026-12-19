"""Shared lexical ranking for local review and synthetic experiments."""

import math
from collections import Counter

from .synthetic import terms


def rank(events, query, *, text, identity):
    query = set(query)
    docs = [Counter(terms(text(event))) for event in events]
    if not docs:
        return []
    counts = Counter(term for doc in docs for term in doc if term in query)
    avg = sum(doc.total() for doc in docs) / len(docs)
    weights = {
        t: math.log(1 + (len(docs) - n + 0.5) / (n + 0.5)) for t, n in counts.items()
    }
    scores = [
        sum(
            weight * doc[t] * 2.5 / (doc[t] + 1.5 * (0.25 + 0.75 * doc.total() / avg))
            for t, weight in weights.items()
            if doc[t]
        )
        for doc in docs
    ]
    return [
        events[i]
        for i in sorted(
            range(len(events)), key=lambda i: (-scores[i], -identity(events[i]))
        )
    ]
