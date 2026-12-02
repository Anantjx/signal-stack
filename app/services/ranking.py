"""Deterministic executive ranking of six independently stored scores."""

WEIGHTS = {"relevance": 25, "impact": 25, "urgency": 15, "credibility": 15, "recency": 10, "novelty": 10}


def rank(components: dict[str, int]) -> tuple[float, str]:
    """Return the weighted 0–100 score and a traceable explanation."""
    if set(components) != set(WEIGHTS) or any(not 0 <= value <= 100 for value in components.values()):
        raise ValueError("Ranking needs all six scores on a 0–100 scale.")
    score = sum(components[key] * weight for key, weight in WEIGHTS.items()) / 100
    explanation = ", ".join(f"{key} {components[key]}/100 (weight {weight}%)" for key, weight in WEIGHTS.items())
    return score, f"Rank {score:.2f}/100: {explanation}."
