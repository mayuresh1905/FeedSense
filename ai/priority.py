"""Issue severity and priority scoring, using the existing numeric API fields."""

import math
import re

from ai.sentiment import has_unfulfilled_paid_transaction, is_feature_request


_HIGH_IMPACT_PATTERN = re.compile(
    r"\b(?:cannot|can't|am unable to|unable to|not able to)\s+"
    r"(?:log\s+in|sign\s+in|complete|finish|place\s+(?:an?\s+)?order|"
    r"make\s+(?:a\s+)?payment)\b|"
    r"\b(?:cannot|can't|am unable to|unable to|not able to)\s+access\b"
    r".{0,70}\b(?:account|information|data|at all|essential|any)\b|"
    r"\b(?:completely|totally)\s+(?:unusable|unavailable|broken)\b|"
    r"\b(?:payment|checkout)\s+(?:system|process|service)\b.{0,50}"
    r"\b(?:not\s+working|unavailable|down|keeps?\s+failing)\b|"
    r"\b(?:cannot|can't|unable to)\s+(?:access|use)\s+"
    r"(?:the\s+)?(?:essential|critical|entire|whole)\b",
    re.IGNORECASE,
)

_LOW_IMPACT_PATTERN = re.compile(
    r"\b(?:slightly|minor|small|occasional|once)\b|"
    r"\b(?:difficult|hard)\s+to\s+find\b|"
    r"\b(?:can|could)\s+still\s+(?:use|complete|finish|access)\b|"
    r"\bworkaround\b|\bminor\s+inconvenience\b",
    re.IGNORECASE,
)


def _number_or(value, fallback):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return fallback
    return value if math.isfinite(value) else fallback


def calculate_severity_score(
    sentiment_label: str,
    sentiment_score: float,
    issue_text: str | None = None,
    category: str | None = None,
    occurrence_count: int = 1,
    customer_impact: float = 1.0,
    use_similar_complaints: bool = True,
    use_customer_impact: bool = True,
) -> float:
    """Estimate issue impact independently from sentiment and priority.

    Scores use low (0–3.9), medium (4–6.9), and high (7–10) anchors. Explicit
    task blockage wins over sentiment; minor issues with a stated workaround
    stay low. Feature requests and compliments normally have low severity.
    """
    del category  # Kept in the signature for callers/API compatibility.
    sentiment_score = _number_or(sentiment_score, 0.0)
    occurrence_count = max(1, int(_number_or(occurrence_count, 1)))
    customer_impact = max(0.0, _number_or(customer_impact, 1.0))
    text = issue_text or ""

    if text and (_HIGH_IMPACT_PATTERN.search(text) or has_unfulfilled_paid_transaction(text)):
        base = 8.0
    elif text and _LOW_IMPACT_PATTERN.search(text):
        base = 3.0
    elif sentiment_label == "Positive":
        base = 1.0
    elif sentiment_label == "Neutral":
        base = 2.0 if is_feature_request(text) else 1.0
    else:
        # An ordinary complaint is noticeable; it is not automatically a
        # high-severity incident.
        base = 5.0

    recurrence_points = (
        min(0.75, max(0, occurrence_count - 1) * 0.15)
        if use_similar_complaints else 0.0
    )
    impact_points = (
        min(0.75, max(0.0, customer_impact - 1.0) * 0.2)
        if use_customer_impact else 0.0
    )
    score = base + recurrence_points + impact_points

    # Requests and praise stay low-severity even when repeated. Repetition can
    # raise complaint severity, but never erases a clearly stated workaround.
    if sentiment_label == "Positive" or (sentiment_label == "Neutral" and is_feature_request(text)):
        score = min(3.9, score)
    elif text and _LOW_IMPACT_PATTERN.search(text) and not _HIGH_IMPACT_PATTERN.search(text):
        score = min(3.9, score)
    elif base >= 7.0:
        score = max(7.0, score)
    else:
        score = min(6.9, score)

    return round(min(10.0, max(0.0, score)), 2)


def calculate_priority(
    sentiment_score: float,
    occurrence_count: int,
    category: str,
    recency_hours: float = 0.0,
    customer_impact: float = 1.0,
    use_similar_complaints: bool = True,
    use_negative_sentiment: bool = True,
    use_recency: bool = True,
    use_customer_impact: bool = True,
    issue_text: str | None = None,
    sentiment_label: str | None = None,
    severity_score: float | None = None,
) -> float:
    """Return the existing 0–10 priority-ranking score.

    For negative feedback its band always follows severity: below 4 is Low,
    4–6.9 is Medium, and 7+ is High. All neutral feedback receives Medium
    priority independently of its low severity; positive feedback remains Low.
    Recency and sentiment only make small within-band ranking adjustments.
    """
    sentiment_score = _number_or(sentiment_score, 0.0)
    severity = _number_or(severity_score, -1.0)
    if severity < 0.0:
        inferred_label = sentiment_label or (
            "Negative" if sentiment_score <= -0.05 else
            "Positive" if sentiment_score >= 0.05 else "Neutral"
        )
        severity = calculate_severity_score(
            inferred_label,
            sentiment_score,
            issue_text=issue_text,
            category=category,
            occurrence_count=occurrence_count,
            customer_impact=customer_impact,
            use_similar_complaints=use_similar_complaints,
            use_customer_impact=use_customer_impact,
        )

    label = sentiment_label or (
        "Negative" if sentiment_score <= -0.05 else
        "Positive" if sentiment_score >= 0.05 else "Neutral"
    )
    neutral_feedback = label == "Neutral"
    if label == "Positive":
        score = min(3.9, severity)
    elif neutral_feedback:
        score = 5.0
    else:
        score = severity

    # Preserve priority settings without allowing these small modifiers to
    # move a negative issue into a band that contradicts its severity.
    sentiment_points = min(0.1, abs(sentiment_score) * 0.1) if use_negative_sentiment and label == "Negative" else 0.0
    recency_hours = max(0.0, _number_or(recency_hours, 0.0))
    recency_points = 0.0
    if use_recency and not neutral_feedback:
        recency_points = 0.1 * (1.0 - min(recency_hours / 24.0, 30.0) / 30.0)
    score += sentiment_points + recency_points

    if label == "Negative":
        if severity < 4.0:
            score = min(3.9, score)
        elif severity < 7.0:
            score = min(6.9, max(4.0, score))
        else:
            score = max(7.0, score)
    elif label == "Positive":
        score = min(3.9, score)
    elif neutral_feedback:
        score = 5.0
    else:
        score = min(6.9, max(0.0, score))

    return round(min(10.0, max(0.0, score)), 2)
