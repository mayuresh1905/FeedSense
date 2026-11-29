"""Keyword-based categories for a small startup feedback system."""

import re
from collections.abc import Iterable

CATEGORIES = (
    "Bug",
    "Feature",
    "UX",
    "Pricing",
    "Support",
    "Performance",
    "Other",
)

_KEYWORDS = {
    "Bug": (
        "bug",
        "crash",
        "error",
        "broken",
        "not working",
        "doesn't work",
        "does not work",
        "failed",
        "fail",
        "failure",
        "glitch",
        "defect",
        "issue with",
        "can't login",
        "cannot login",
    ),
    "Feature": (
        "feature",
        "add",
        "please add",
        "would be nice",
        "it would be great",
        "request",
        "wishlist",
        "missing",
        "should have",
        "need an option",
        "can you add",
    ),
    "UX": (
        "confusing",
        "hard to use",
        "difficult to",
        "unintuitive",
        "ui",
        "ux",
        "design",
        "layout",
        "button",
        "navigation",
        "look and feel",
        "user interface",
    ),
    "Pricing": (
        "price",
        "pricing",
        "expensive",
        "cheap",
        "billing",
        "subscription",
        "refund",
        "cost",
        "plan",
        "payment",
        "invoice",
        "too much money",
    ),
    "Support": (
        "support",
        "customer service",
        "no response",
        "didn't reply",
        "help desk",
        "ticket",
        "wait time",
        "on hold",
        "agent",
    ),
    "Performance": (
        "slow",
        "lag",
        "laggy",
        "performance",
        "loading",
        "timeout",
        "freeze",
        "freezes",
        "hangs",
        "takes forever",
    ),
}


def categorize_feedback(
    text: str,
    allowed_categories: Iterable[str] | None = None,
) -> str | None:
    """Assign a category from feedback text, limited to enabled categories."""
    enabled_categories = set(allowed_categories) if allowed_categories is not None else set(CATEGORIES)
    categories = tuple(category for category in CATEGORIES if category in enabled_categories)
    if not categories:
        return None

    lowered = (text or "").lower()
    if not lowered.strip():
        return "Other" if "Other" in categories else None

    best_category = None
    best_hits = 0
    for category in categories:
        keywords = _KEYWORDS.get(category, ())
        hits = sum(
            1
            for word in keywords
            if (re.search(r"\b" + re.escape(word) + r"\b", lowered)
                if word in {"ui", "ux"} else word in lowered)
        )
        if hits > best_hits:
            best_hits = hits
            best_category = category
    if best_category is not None:
        return best_category
    return "Other" if "Other" in categories else None
