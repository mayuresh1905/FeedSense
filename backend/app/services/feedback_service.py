from datetime import date, datetime, time, timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models import Action, Business, Feedback, SimilarGroup
from app.schemas.feedback import FeedbackCreate, FeedbackUpdate
from app.services import action_service
from app.services.analysis_service import analyze_and_store

def _new_feedback_record(db: Session, data: FeedbackCreate, business_id: int) -> Feedback:
    if db.query(Business.id).filter(Business.id == business_id).first() is None:
        raise ValueError("Business not found")
    return Feedback(
        business_id=business_id,
        customer_name=data.customer_name.strip(),
        customer_email=data.customer_email.strip() if data.customer_email else None,
        product_service=data.product_service.strip() if data.product_service else None,
        message=data.message.strip(),
        submitted_at=data.submitted_at,
        status="new",
    )


def create_feedback(db: Session, data: FeedbackCreate, business_id: int) -> Feedback:
    business = db.query(Business.id).filter(Business.id == business_id).with_for_update().first()
    if business is None:
        raise ValueError("Business not found")
    try:
        item = _new_feedback_record(db, data, business_id)
        db.add(item)
        db.flush()
        action_service.ensure_individual_feedback_action(db, item)
        analyze_and_store(db, item, commit=False)
        db.commit()
        db.refresh(item)
        return item
    except Exception:
        db.rollback()
        raise


def list_feedback(
    db: Session,
    business_id: int,
    search: str | None = None,
    customer_email: str | None = None,
    product_service: str | None = None,
    category: str | None = None,
    status: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    page: int = 1,
    page_size: int | None = 50,
) -> tuple[list[Feedback], int]:
    query = db.query(Feedback).filter(Feedback.business_id == business_id)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(
            Feedback.customer_name.ilike(pattern),
            Feedback.customer_email.ilike(pattern),
            Feedback.message.ilike(pattern),
            Feedback.product_service.ilike(pattern),
        ))
    if customer_email:
        query = query.filter(Feedback.customer_email == customer_email)
    if product_service:
        query = query.filter(Feedback.product_service == product_service)
    if category:
        query = query.filter(Feedback.category == category)
    if status:
        query = query.filter(Feedback.status == status)
    if start_date:
        query = query.filter(Feedback.submitted_at >= datetime.combine(start_date, time.min))
    if end_date:
        query = query.filter(Feedback.submitted_at < datetime.combine(end_date + timedelta(days=1), time.min))
    total = query.count()
    query = query.order_by(Feedback.submitted_at.desc(), Feedback.id.desc())
    if page_size is None:
        items = query.all()
    else:
        items = query.offset((page - 1) * page_size).limit(page_size).all()
    return items, total


def get_feedback(db: Session, feedback_id: int, business_id: int) -> Feedback | None:
    return db.query(Feedback).filter(Feedback.id == feedback_id, Feedback.business_id == business_id).first()


def update_feedback(db: Session, item: Feedback, data: FeedbackUpdate) -> Feedback:
    updates = data.model_dump(exclude_unset=True)
    previous_message = item.message
    message_changed = "message" in updates and updates["message"] != previous_message
    analysis_inputs_changed = any(
        field in updates and updates[field] != getattr(item, field)
        for field in ("message", "customer_email", "submitted_at")
    )
    manual_priority = updates.pop("priority_score", None)

    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
        setattr(item, field, value)
    if message_changed:
        item = analyze_and_store(
            db, item, commit=False, previous_message=previous_message,
            run_ai_duplicate_detection=False,
        )
    elif analysis_inputs_changed and item.similar_group_id is not None:
        group = db.query(SimilarGroup).filter(
            SimilarGroup.id == item.similar_group_id,
            SimilarGroup.business_id == item.business_id,
        ).first()
        if group is not None:
            from app.services.analysis_service import _refresh_group_priorities
            _refresh_group_priorities(db, group)
    db.commit()
    db.refresh(item)

    if manual_priority is not None:
        item.priority_score = manual_priority
        db.commit()
        db.refresh(item)

    return item


def _delete_feedback_items(db: Session, items: list[Feedback]) -> None:
    business_ids = {item.business_id for item in items}
    if len(business_ids) > 1:
        raise ValueError("Feedback records must belong to one business")
    business_id = next(iter(business_ids))
    group_ids = {item.similar_group_id for item in items if item.similar_group_id is not None}
    try:
        for item in items:
            # Actions directly tied to this feedback (and their impact/progress rows)
            # should not survive as misleading records. Group-level actions remain.
            related_actions = db.query(Action).filter(
                Action.business_id == business_id,
                Action.feedback_id == item.id,
            ).all()
            for action in related_actions:
                db.delete(action)
            db.delete(item)
        db.flush()
        for group_id in group_ids:
            group = db.query(SimilarGroup).filter(
                SimilarGroup.id == group_id,
                SimilarGroup.business_id == business_id,
            ).first()
            if group is not None:
                from app.services.analysis_service import _sync_group_members
                _sync_group_members(db, group)
    except Exception:
        db.rollback()
        raise


def delete_feedback(db: Session, item: Feedback) -> None:
    try:
        _delete_feedback_items(db, [item])
        db.commit()
    except Exception:
        db.rollback()
        raise


def delete_feedbacks(db: Session, items: list[Feedback]) -> None:
    try:
        _delete_feedback_items(db, items)
        db.commit()
    except Exception:
        db.rollback()
        raise
