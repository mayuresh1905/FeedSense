from datetime import date, datetime, time, timedelta
from functools import lru_cache

from sqlalchemy import func
from sqlalchemy.orm import Session

from ai.sentiment import analyze_sentiment
from app.models import Action, Feedback


_SENTIMENT_ANALYZER = analyze_sentiment


@lru_cache(maxsize=8192)
def _cached_priority_sentiment(message: str) -> str:
    return _SENTIMENT_ANALYZER(message)["label"]


def priority_classification_for_feedback(message: str) -> dict[str, str]:
    """Return the read-time sentiment and priority used by the Priority Score page."""
    normalized = message or ""
    # Keep patched analyzers (for deterministic tests/integrations) uncached;
    # production classifications are deterministic for an exact text value.
    sentiment = (
        _cached_priority_sentiment(normalized)
        if analyze_sentiment is _SENTIMENT_ANALYZER
        else analyze_sentiment(normalized)["label"]
    )
    priority = {"Negative": "High", "Neutral": "Medium", "Positive": "Low"}[sentiment]
    return {"sentiment": sentiment, "priority": priority}


def _bounds(start_date: date | None, end_date: date | None) -> tuple[date, date]:
    end = end_date or date.today()
    start = start_date or (end - timedelta(days=6))
    if start > end:
        raise ValueError("start_date must be on or before end_date")
    return start, end


def _all_feedback_bounds(db: Session, business_id: int) -> tuple[date, date]:
    first, last = db.query(func.min(Feedback.submitted_at), func.max(Feedback.submitted_at)).filter(
        Feedback.business_id == business_id,
    ).one()
    if first is None or last is None:
        today = date.today()
        return today, today
    return first.date(), last.date()


def analysis_dashboard(db: Session, business_id: int, start_date: date | None, end_date: date | None,
                       all_records: bool = False) -> dict:
    start, end = _all_feedback_bounds(db, business_id) if all_records else _bounds(start_date, end_date)
    business_total = db.query(Feedback).filter(Feedback.business_id == business_id).count()
    base = db.query(Feedback).filter(Feedback.business_id == business_id)
    if not all_records:
        base = base.filter(
            Feedback.submitted_at >= datetime.combine(start, time.min),
            Feedback.submitted_at < datetime.combine(end + timedelta(days=1), time.min),
        )
    total = base.count()
    priority_results = priority_dashboard(
        db, business_id, start, end, page=1, page_size=5, all_records=all_records,
    )
    # Keep the Analysis summary aligned with the Priority Score page's current
    # read-time classification and analyzed-record scope.
    negative = priority_results["high_priority_count"]
    high_priority = negative
    low_priority = priority_results["low_priority_count"]
    open_actions = db.query(Action).filter(
        Action.business_id == business_id,
        Action.feedback_id.isnot(None),
        Action.status.notin_(("completed", "resolved")),
    ).count()

    sentiment_rows = base.with_entities(Feedback.id, Feedback.message).all()
    category_rows = base.with_entities(Feedback.category, func.count(Feedback.id)).group_by(Feedback.category).all()
    sentiment_counts: dict[str, int] = {}
    for _, message in sentiment_rows:
        label = priority_classification_for_feedback(message or "")["sentiment"]
        sentiment_counts[label] = sentiment_counts.get(label, 0) + 1
    category_counts = {label or "Uncategorized": int(count) for label, count in category_rows}

    trend_end = date.today() if all_records else end
    trend_start = trend_end - timedelta(days=6)
    trend_query = db.query(Feedback).filter(
        Feedback.business_id == business_id,
        Feedback.submitted_at >= datetime.combine(trend_start, time.min),
        Feedback.submitted_at < datetime.combine(trend_end + timedelta(days=1), time.min),
    )
    feedback_rows = trend_query.order_by(Feedback.submitted_at.asc()).all()
    trend_sentiments = {
        row.id: priority_classification_for_feedback(row.message or "")["sentiment"]
        for row in feedback_rows
    }
    trend = []
    for offset in range(7):
        day = trend_start + timedelta(days=offset)
        daily = [row for row in feedback_rows if row.submitted_at and row.submitted_at.date() == day]
        trend.append({
            "date": day,
            "positive": sum(trend_sentiments[row.id] == "Positive" for row in daily),
            "neutral": sum(trend_sentiments[row.id] == "Neutral" for row in daily),
            "negative": sum(trend_sentiments[row.id] == "Negative" for row in daily),
        })

    top_priority_issues = priority_results["items"]

    insights = []
    if total:
        insights.append(f"{negative} of {total} feedback items in this period are negative.")
    if open_actions:
        insights.append(f"{open_actions} actions remain open.")

    return {
        "start_date": start,
        "end_date": end,
        "total_feedback": total,
        "business_total_feedback": business_total,
        "negative_feedback": negative,
        "high_priority_issues": high_priority,
        "low_priority_issues": low_priority,
        "open_actions": open_actions,
        "by_sentiment": [{"label": key, "count": value} for key, value in sentiment_counts.items()],
        "by_category": [{"label": key, "count": value} for key, value in category_counts.items()],
        "sentiment_trend": trend,
        # Retain the response field for existing clients; no groups are analyzed.
        "top_recurring_issues": [],
        "top_priority_issues": top_priority_issues,
        "key_insights": insights,
    }


def priority_dashboard(db: Session, business_id: int, start_date: date | None, end_date: date | None,
                       page: int = 1, page_size: int = 20, all_records: bool = False,
                       group_by_sentiment: bool = False) -> dict:
    start, end = _all_feedback_bounds(db, business_id) if all_records else _bounds(start_date, end_date)
    query = db.query(Feedback).filter(
        Feedback.business_id == business_id,
        Feedback.priority_score.isnot(None),
    )
    if not all_records:
        query = query.filter(
            Feedback.submitted_at >= datetime.combine(start, time.min),
            Feedback.submitted_at < datetime.combine(end + timedelta(days=1), time.min),
        )
    classifications = {
        feedback_id: priority_classification_for_feedback(message or "")
        for feedback_id, message in query.with_entities(Feedback.id, Feedback.message).all()
    }
    high = sum(result["sentiment"] == "Negative" for result in classifications.values())
    medium = sum(result["sentiment"] == "Neutral" for result in classifications.values())
    low = sum(result["sentiment"] == "Positive" for result in classifications.values())
    total = len(classifications)
    sentiment_order = {"Negative": 0, "Neutral": 1, "Positive": 2}

    if group_by_sentiment:
        ordered_items = query.order_by(Feedback.created_at.asc(), Feedback.id.asc()).all()
        ordered_items.sort(key=lambda item: sentiment_order[classifications[item.id]["sentiment"]])
        offset = (page - 1) * page_size
        items = ordered_items[offset:offset + page_size]
    else:
        items = query.order_by(Feedback.priority_score.desc(), Feedback.submitted_at.desc()).offset(
            (page - 1) * page_size
        ).limit(page_size).all()
    table_items = []
    for item in items:
        classification = classifications[item.id]
        table_items.append({
            "id": item.id,
            "customer_name": item.customer_name,
            "summary": item.message[:180],
            "category": item.category,
            "sentiment": classification["sentiment"],
            "score": item.priority_score,
            "severity_score": item.severity_score,
            "priority": classification["priority"].lower(),
        })
    return {
        "start_date": start,
        "end_date": end,
        "high_priority_count": high,
        "medium_priority_count": medium,
        "low_priority_count": low,
        "total_feedback_analyzed": total,
        "items": table_items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "suggestion": {"kind": "rule_based", "text": _priority_suggestion(items)} if items else None,
    }


def _priority_suggestion(items: list[Feedback]) -> str | None:
    if not items:
        return None
    return "Review this high-scoring feedback and decide whether it needs an action."
