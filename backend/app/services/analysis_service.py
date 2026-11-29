"""Run sentiment, category, severity, and priority analysis for one feedback row."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ai.categorization import categorize_feedback
from ai.priority import calculate_priority, calculate_severity_score
from ai.sentiment import analyze_sentiment
from app.models import BusinessSettings, Feedback


def _hours_since(submitted_at: datetime | None) -> float:
    if submitted_at is None:
        return 0.0
    moment = submitted_at
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - moment
    return max(0.0, delta.total_seconds() / 3600.0)


def _customer_impact(has_email: bool) -> float:
    # Each feedback record is evaluated independently.
    return 1.4 + (0.5 if has_email else 0.0)


def refresh_feedback_priority(db: Session, item: Feedback, settings: BusinessSettings | None = None) -> None:
    """Refresh one already-analyzed record using individual-feedback inputs."""
    if item.severity_score is None:
        return
    if settings is None:
        settings = db.query(BusinessSettings).filter(
            BusinessSettings.business_id == item.business_id,
        ).first()
    item.priority_score = calculate_priority(
        sentiment_score=item.sentiment_score or 0.0,
        category=item.category or "Other",
        recency_hours=_hours_since(item.submitted_at),
        customer_impact=_customer_impact(bool(item.customer_email)),
        use_negative_sentiment=settings.priority_negative_sentiment if settings else True,
        use_recency=settings.priority_recency if settings else True,
        use_customer_impact=settings.priority_customer_impact if settings else True,
        issue_text=item.message,
        sentiment_label=item.sentiment,
        severity_score=item.severity_score,
    )


def refresh_business_feedback_priorities(
    db: Session,
    business_id: int,
    *,
    recalculate_severity: bool = False,
) -> None:
    """Apply current priority preferences to analyzed feedback for a business."""
    settings = db.query(BusinessSettings).filter(BusinessSettings.business_id == business_id).first()
    items = db.query(Feedback).filter(
        Feedback.business_id == business_id,
        Feedback.severity_score.isnot(None),
    ).all()
    for item in items:
        if recalculate_severity:
            item.severity_score = calculate_severity_score(
                sentiment_label=item.sentiment or "Neutral",
                sentiment_score=item.sentiment_score or 0.0,
                issue_text=item.message,
                category=item.category,
                customer_impact=_customer_impact(bool(item.customer_email)),
                use_customer_impact=settings.priority_customer_impact if settings else True,
            )
        refresh_feedback_priority(db, item, settings)


def analyze_and_store(
    db: Session,
    item: Feedback,
    commit: bool = True,
    previous_message: str | None = None,
) -> Feedback:
    del previous_message  # Retained as a compatible argument for existing callers.
    sentiment = analyze_sentiment(item.message)
    settings = db.query(BusinessSettings).filter(BusinessSettings.business_id == item.business_id).first()
    category = categorize_feedback(
        item.message,
        settings.feedback_categories if settings else None,
    )

    item.sentiment = sentiment["label"]
    item.sentiment_score = sentiment["score"]
    item.category = category
    item.severity_score = calculate_severity_score(
        sentiment_label=sentiment["label"],
        sentiment_score=sentiment["score"],
        issue_text=item.message,
        category=category,
        customer_impact=_customer_impact(bool(item.customer_email)),
        use_customer_impact=settings.priority_customer_impact if settings else True,
    )
    refresh_feedback_priority(db, item, settings)
    if commit:
        db.commit()
        db.refresh(item)
    else:
        db.flush()
    return item
