"""
Urgency scoring: model probabilities -> 0-100 score + level.

Score = weighted sum of class probabilities, plus a bump when the model
is unsure (low top-class confidence), so uncertain cases get human eyes sooner.
"""

CLASS_WEIGHTS = {
    "glioma": 100.0,
    "meningioma": 60.0,
    "pituitary": 50.0,
    "notumor": 5.0,
}

LOW_CONFIDENCE_THRESHOLD = 0.6
LOW_CONFIDENCE_BUMP = 15.0


def score(probabilities: dict[str, float]) -> tuple[float, str]:
    base = sum(CLASS_WEIGHTS.get(cls, 0.0) * p for cls, p in probabilities.items())

    top = max(probabilities.values()) if probabilities else 0.0
    if top < LOW_CONFIDENCE_THRESHOLD:
        base += LOW_CONFIDENCE_BUMP

    value = round(min(base, 100.0), 1)
    return value, level(value)


def level(value: float) -> str:
    if value >= 75:
        return "critical"
    if value >= 50:
        return "high"
    if value >= 25:
        return "medium"
    return "low"
