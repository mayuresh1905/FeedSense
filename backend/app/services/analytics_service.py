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


def _priority_counts_from_messages(messages) -> tuple[int, int, int]:
    high = medium = low = 0
    for (message,) in messages:
        sentiment = priority_classification_for_feedback(message or "")["sentiment"]
        if sentiment == "Negative":
            high += 1
        elif sentiment == "Neutral":
            medium += 1
        else:
            low += 1
    return high, medium, low


def priority_counts_for_business(db: Session, business_id: int) -> tuple[int, int, int]:
    """Return current priority counts without loading a priority table page."""
    messages = db.query(Feedback.message).filter(
        Feedback.business_id == business_id,
        Feedback.priority_score.isnot(None),
    ).all()
    return _priority_counts_from_messages(messages)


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
    base = db.query(Feedback).filter(Feedback.business_id == business_id)
    if not all_records:
        base = base.filter(
            Feedback.submitted_at >= datetime.combine(start, time.min),
            Feedback.submitted_at < datetime.combine(end + timedelta(days=1), time.min),
        )
    # Read the period's feedback once for sentiment totals and the matching
    # analyzed-record priority counts instead of issuing separate count and
    # classification scans.
    sentiment_rows = base.with_entities(
        Feedback.id, Feedback.message, Feedback.priority_score, Feedback.submitted_at,
    ).all()
    total = len(sentiment_rows)
    business_total = total if all_records else db.query(func.count(Feedback.id)).filter(
        Feedback.business_id == business_id,
    ).scalar()

    sentiment_counts: dict[str, int] = {}
    high_priority = low_priority = 0
    for _, message, score, _ in sentiment_rows:
        result = priority_classification_for_feedback(message or "")
        label = result["sentiment"]
        sentiment_counts[label] = sentiment_counts.get(label, 0) + 1
        if score is not None:
            if label == "Negative":
                high_priority += 1
            elif label == "Positive":
                low_priority += 1
    # Analysis' Negative count intentionally mirrors the analyzed High count.
    negative = high_priority
    open_actions = db.query(Action).filter(
        Action.business_id == business_id,
        Action.feedback_id.isnot(None),
        Action.status.notin_(("completed", "resolved")),
    ).count()

    category_rows = base.with_entities(Feedback.category, func.count(Feedback.id)).group_by(Feedback.category).all()
    category_counts = {label or "Uncategorized": int(count) for label, count in category_rows}

    trend_end = date.today() if all_records else end
    trend_start = trend_end - timedelta(days=6)
    if start <= trend_start and end >= trend_end:
        trend_rows = [(feedback_id, message, submitted_at) for feedback_id, message, _, submitted_at in sentiment_rows]
    else:
        trend_rows = db.query(Feedback.id, Feedback.message, Feedback.submitted_at).filter(
            Feedback.business_id == business_id,
            Feedback.submitted_at >= datetime.combine(trend_start, time.min),
            Feedback.submitted_at < datetime.combine(trend_end + timedelta(days=1), time.min),
        ).order_by(Feedback.submitted_at.asc()).all()
    trend_counts = {
        trend_start + timedelta(days=offset): {"positive": 0, "neutral": 0, "negative": 0}
        for offset in range(7)
    }
    for _, message, submitted_at in trend_rows:
        if submitted_at is None:
            continue
        day = submitted_at.date()
        if day not in trend_counts:
            continue
        sentiment = priority_classification_for_feedback(message or "")["sentiment"].lower()
        trend_counts[day][sentiment] += 1
    trend = []
    for offset in range(7):
        day = trend_start + timedelta(days=offset)
        trend.append({"date": day, **trend_counts[day]})

    priority_items = base.filter(Feedback.priority_score.isnot(None)).order_by(
        Feedback.priority_score.desc(), Feedback.submitted_at.desc(),
    ).limit(5).all()
    top_priority_issues = [{
        "id": item.id,
        "customer_name": item.customer_name,
        "summary": item.message[:180],
        "category": item.category,
        "sentiment": (classification := priority_classification_for_feedback(item.message or ""))["sentiment"],
        "score": item.priority_score,
        "severity_score": item.severity_score,
        "priority": classification["priority"].lower(),
    } for item in priority_items]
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
                       group_by_sentiment: bool = False, search: str | None = None) -> dict:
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
    if group_by_sentiment:
        # The grouped Priority page needs all rows to preserve sentiment order,
        # but only these display fields. Reuse this projection for both
        # classification and page construction instead of fetching messages
        # once for counts and then loading every full Feedback row again.
        classification_rows = query.with_entities(
            Feedback.id,
            Feedback.message,
            Feedback.created_at,
            Feedback.customer_name,
            Feedback.category,
            Feedback.priority_score,
            Feedback.severity_score,
        ).order_by(Feedback.created_at.asc(), Feedback.id.asc()).all()
    else:
        classification_rows = query.with_entities(Feedback.id, Feedback.message).all()
    classifications = {
        row.id: priority_classification_for_feedback(row.message or "")
        for row in classification_rows
    }
    high = sum(result["sentiment"] == "Negative" for result in classifications.values())
    medium = sum(result["sentiment"] == "Neutral" for result in classifications.values())
    low = sum(result["sentiment"] == "Positive" for result in classifications.values())
    total = len(classifications)
    sentiment_order = {"Negative": 0, "Neutral": 1, "Positive": 2}

    if group_by_sentiment:
        ordered_items = classification_rows
        ordered_items.sort(key=lambda item: sentiment_order[classifications[item.id]["sentiment"]])
        search_term = (search or "").strip().casefold()
        if search_term:
            def matches_search(item) -> bool:
                classification = classifications[item.id]
                score = float(item.priority_score or 0)
                searchable_values = (
                    item.message[:180],
                    item.category,
                    classification["sentiment"],
                    classification["priority"],
                    item.customer_name,
                    f"{score:.2f} / 10",
                    str(item.priority_score) if item.priority_score is not None else "",
                )
                return any(search_term in str(value or "").casefold() for value in searchable_values)

            ordered_items = [item for item in ordered_items if matches_search(item)]
        filtered_total = len(ordered_items)
        offset = (page - 1) * page_size
        items = ordered_items[offset:offset + page_size]
    else:
        items = query.order_by(Feedback.priority_score.desc(), Feedback.submitted_at.desc()).offset(
            (page - 1) * page_size
        ).limit(page_size).all()
        filtered_total = total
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
        "total": filtered_total,
        "suggestion": {"kind": "rule_based", "text": _priority_suggestion(items)} if items else None,
    }


def _priority_suggestion(items: list[Feedback]) -> str | None:
    if not items:
        return None
    return "Review this high-scoring feedback and decide whether it needs an action."
