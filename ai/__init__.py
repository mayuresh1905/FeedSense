"""
FeedSense analysis package.

Used by FastAPI services. Not a separate server.
"""

from ai.categorization import categorize_feedback
from ai.priority import calculate_priority
from ai.sentiment import analyze_sentiment

__all__ = [
    "analyze_sentiment",
    "categorize_feedback",
    "calculate_priority",
]
