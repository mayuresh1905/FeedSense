from datetime import date, datetime, time, timedelta
from functools import lru_cache

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ai.sentiment import analyze_sentiment
from app.models import Action, Feedback, FeedbackGroupMembership, SimilarGroup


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

    sentiment_rows = base.with_entities(Feedback.sentiment, func.count(Feedback.id)).group_by(Feedback.sentiment).all()
    category_rows = base.with_entities(Feedback.category, func.count(Feedback.id)).group_by(Feedback.category).all()
    sentiment_counts = {label or "Unanalyzed": int(count) for label, count in sentiment_rows}
    category_counts = {label or "Uncategorized": int(count) for label, count in category_rows}

    trend_end = date.today() if all_records else end
    trend_start = trend_end - timedelta(days=6)
    trend_query = db.query(Feedback).filter(
        Feedback.business_id == business_id,
        Feedback.submitted_at >= datetime.combine(trend_start, time.min),
        Feedback.submitted_at < datetime.combine(trend_end + timedelta(days=1), time.min),
    )
    feedback_rows = trend_query.order_by(Feedback.submitted_at.asc()).all()
    trend = []
    for offset in range(7):
        day = trend_start + timedelta(days=offset)
        daily = [row for row in feedback_rows if row.submitted_at and row.submitted_at.date() == day]
        trend.append({
            "date": day,
            "positive": sum(row.sentiment == "Positive" for row in daily),
            "neutral": sum(row.sentiment == "Neutral" for row in daily),
            "negative": sum(row.sentiment == "Negative" for row in daily),
        })

    top_priority_issues = priority_results["items"]

    group_query = db.query(SimilarGroup, func.count(Feedback.id).label("period_count")).join(
        Feedback, Feedback.similar_group_id == SimilarGroup.id,
    ).filter(
        SimilarGroup.business_id == business_id,
        Feedback.business_id == business_id,
    )
    if not all_records:
        group_query = group_query.filter(
            Feedback.submitted_at >= datetime.combine(start, time.min),
            Feedback.submitted_at < datetime.combine(end + timedelta(days=1), time.min),
        )
    group_counts = group_query.group_by(SimilarGroup.id).having(func.count(Feedback.id) > 1).order_by(
        func.count(Feedback.id).desc()).limit(5).all()
    top_groups = [{
        "id": group.id,
        "title": group.title,
        "description": group.representative_text,
        "category": group.category,
        "occurrence_count": group.occurrence_count,
    } | {"occurrence_count": int(period_count)} for group, period_count in group_counts]
    insights = []
    if total:
        insights.append(f"{negative} of {total} feedback items in this period are negative.")
        if top_groups:
            insights.append(f"Most recurring issue: {top_groups[0]['title']} ({top_groups[0]['occurrence_count']} related items).")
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
        "top_recurring_issues": top_groups,
        "top_priority_issues": top_priority_issues,
        "key_insights": insights,
    }


def list_similar_groups(
    db: Session,
    business_id: int,
    search: str | None = None,
    category: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict], int]:
    member_counts = db.query(
        FeedbackGroupMembership.similar_group_id.label("group_id"),
        func.count(func.distinct(FeedbackGroupMembership.feedback_id)).label("member_count"),
    ).filter(
        FeedbackGroupMembership.business_id == business_id,
    ).group_by(FeedbackGroupMembership.similar_group_id).subquery()
    query = db.query(SimilarGroup, member_counts.c.member_count).join(
        member_counts, member_counts.c.group_id == SimilarGroup.id,
    ).filter(
        SimilarGroup.business_id == business_id,
        member_counts.c.member_count > 1,
    )
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(SimilarGroup.title.ilike(pattern), SimilarGroup.representative_text.ilike(pattern)))
    if category:
        query = query.filter(SimilarGroup.category == category)
    total = query.count()
    rows = query.order_by(
        member_counts.c.member_count.desc(), SimilarGroup.updated_at.desc(), SimilarGroup.id.asc(),
    ).offset((page - 1) * page_size).limit(page_size).all()
    items = []
    for group, member_count in rows:
        members = db.query(Feedback).join(
            FeedbackGroupMembership,
            FeedbackGroupMembership.feedback_id == Feedback.id,
        ).filter(
            Feedback.business_id == business_id,
            FeedbackGroupMembership.business_id == business_id,
            FeedbackGroupMembership.similar_group_id == group.id,
        ).order_by(Feedback.submitted_at.desc(), Feedback.id.desc()).all()
        priorities = [item.priority_score for item in members if item.priority_score is not None]
        items.append({
            "id": group.id,
            "title": group.title,
            "description": group.representative_text,
            "category": group.category,
            "occurrence_count": member_count,
            "related_feedback_count": member_count,
            "average_priority_score": round(sum(priorities) / len(priorities), 2) if priorities else None,
            "suggestion": {"kind": "rule_based", "text": "Review the recurring reports together and consider linking them to one action."},
        })
    return items, total


def priority_dashboard(db: Session, business_id: int, start_date: date | None, end_date: date | None,
                       page: int = 1, page_size: int = 20, all_records: bool = False) -> dict:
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
    items = query.order_by(Feedback.priority_score.desc(), Feedback.submitted_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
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
            "similar_group_id": item.similar_group_id,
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
    lead = items[0]
    if lead.similar_group_id:
        return "Review this high-scoring issue with its related feedback before prioritizing an action."
    return "Review this high-scoring feedback and decide whether it needs an action."
