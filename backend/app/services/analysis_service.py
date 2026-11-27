"""Run ai/ analysis and save results on feedback rows."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ai.categorization import categorize_feedback
from ai.priority import calculate_priority, calculate_severity_score
from ai.sentiment import analyze_sentiment
from app.models import BusinessSettings, Feedback, SimilarGroup
from app.services.problem_grouping_service import assign_ai_problem_memberships


def _hours_since(submitted_at: datetime | None) -> float:
    if submitted_at is None:
        return 0.0
    moment = submitted_at
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - moment
    return max(0.0, delta.total_seconds() / 3600.0)


def _group_title(message: str, category: str) -> str:
    snippet = " ".join(message.split())[:80]
    if not snippet:
        return category
    return f"{category}: {snippet}"


def _customer_impact(occurrence_count: int, has_email: bool) -> float:
    impact = min(5.0, 1.0 + max(occurrence_count, 1) * 0.4)
    if has_email:
        impact += 0.5
    return impact


def _refresh_group_priorities(db: Session, group: SimilarGroup) -> None:
    settings = db.query(BusinessSettings).filter(BusinessSettings.business_id == group.business_id).first()
    members = db.query(Feedback).filter(
        Feedback.similar_group_id == group.id,
        Feedback.business_id == group.business_id,
    ).all()
    for member in members:
        # Do not backfill or reclassify historic rows during a group refresh.
        if member.severity_score is None:
            continue
        member.priority_score = calculate_priority(
            sentiment_score=member.sentiment_score or 0.0,
            occurrence_count=group.occurrence_count,
            category=member.category or "Other",
            recency_hours=_hours_since(member.submitted_at),
            customer_impact=_customer_impact(
                group.occurrence_count,
                bool(member.customer_email),
            ),
            use_similar_complaints=settings.priority_similar_complaints if settings else True,
            use_negative_sentiment=settings.priority_negative_sentiment if settings else True,
            use_recency=settings.priority_recency if settings else True,
            use_customer_impact=settings.priority_customer_impact if settings else True,
            issue_text=member.message,
            sentiment_label=member.sentiment,
            severity_score=member.severity_score,
        )


def _sync_group_members(db: Session, group: SimilarGroup) -> None:
    """Keep the group count and representative aligned with its actual members."""
    members = db.query(Feedback).filter(
        Feedback.similar_group_id == group.id,
        Feedback.business_id == group.business_id,
    ).order_by(Feedback.id.asc()).all()
    if not members:
        # Keep the historical group row (and any Action references) intact.
        # Empty groups are hidden from candidate retrieval and the Duplicate
        # Detection list, but deleting one here could null an Action's FK.
        group.occurrence_count = 0
        return
    group.occurrence_count = len(members)
    member_texts = {member.message for member in members}
    if group.representative_text not in member_texts:
        representative = members[0]
        group.representative_text = representative.message
        group.category = representative.category or "Other"
        group.title = _group_title(representative.message, group.category)


def analyze_and_store(
    db: Session,
    item: Feedback,
    commit: bool = True,
    previous_message: str | None = None,
    run_ai_duplicate_detection: bool = True,
) -> Feedback:
    sentiment = analyze_sentiment(item.message)
    category = categorize_feedback(item.message)
    settings = db.query(BusinessSettings).filter(BusinessSettings.business_id == item.business_id).first()

    previous_group_id = item.similar_group_id
    if run_ai_duplicate_detection:
        matching_decision, primary_group_id = assign_ai_problem_memberships(db, item)
        item.similar_group_id = primary_group_id
        item.matching_decision = matching_decision
    group = db.query(SimilarGroup).filter(
        SimilarGroup.id == item.similar_group_id,
        SimilarGroup.business_id == item.business_id,
    ).first() if item.similar_group_id is not None else None

    item.sentiment = sentiment["label"]
    item.sentiment_score = sentiment["score"]
    item.category = category
    if not run_ai_duplicate_detection:
        # Editing a historical feedback row may refresh its other analysis
        # fields, but never silently remaps its historical Duplicate Detection
        # memberships or its single legacy Action Tracking relation.
        item.similar_group_id = previous_group_id
    db.flush()
    # Group occurrence_count is a legacy Action Tracking field. Duplicate
    # Detection reads the junction table and computes distinct member counts.
    occurrence_count = group.occurrence_count if group is not None else 1
    impact = _customer_impact(occurrence_count, bool(item.customer_email))
    item.severity_score = calculate_severity_score(
        sentiment_label=sentiment["label"],
        sentiment_score=sentiment["score"],
        issue_text=item.message,
        category=category,
        occurrence_count=occurrence_count,
        customer_impact=impact,
        use_similar_complaints=settings.priority_similar_complaints if settings else True,
        use_customer_impact=settings.priority_customer_impact if settings else True,
    )
    item.priority_score = calculate_priority(
        sentiment_score=sentiment["score"],
        occurrence_count=occurrence_count,
        category=category,
        recency_hours=_hours_since(item.submitted_at),
        customer_impact=impact,
        use_similar_complaints=settings.priority_similar_complaints if settings else True,
        use_negative_sentiment=settings.priority_negative_sentiment if settings else True,
        use_recency=settings.priority_recency if settings else True,
        use_customer_impact=settings.priority_customer_impact if settings else True,
        issue_text=item.message,
        sentiment_label=sentiment["label"],
        severity_score=item.severity_score,
    )
    if commit:
        db.commit()
        db.refresh(item)
    else:
        db.flush()
    return item
