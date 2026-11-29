from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import exists, func, or_, text
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import engine
from app.models import Action, ActionProgress, Business, BusinessSettings, Feedback, User
from app.schemas.action import ActionCreate, ActionTrackingResponse, ActionUpdate, CalendarEventCreate
from app.services.analytics_service import priority_classification_for_feedback


def _ensure_related_records(
    db: Session,
    business_id: int,
    feedback_id: int | None,
    assigned_to: int | None,
) -> None:
    if feedback_id is not None:
        feedback = db.query(Feedback).filter(
            Feedback.id == feedback_id,
            Feedback.business_id == business_id,
        ).with_for_update().first()
        if feedback is None:
            raise ValueError("Feedback not found")
        if db.query(Action.id).filter(
            Action.business_id == business_id,
            Action.feedback_id == feedback_id,
        ).first() is not None:
            raise ValueError("This feedback already has an individual Action")
    if assigned_to is not None and db.query(User).filter(User.id == assigned_to, User.business_id == business_id).first() is None:
        raise ValueError("Assigned user not found")


def _mark_linked_feedback_resolved(db: Session, item: Action) -> None:
    if item.feedback_id is not None:
        feedback = db.query(Feedback).filter(
            Feedback.id == item.feedback_id,
            Feedback.business_id == item.business_id,
        ).first()
        if feedback is not None:
            feedback.status = "resolved"


def create_action(db: Session, data: ActionCreate, business_id: int) -> Action:
    _ensure_related_records(db, business_id, data.feedback_id, data.assigned_to)
    item = Action(
        business_id=business_id,
        title=data.title.strip(),
        description=data.description.strip() if data.description else None,
        feedback_id=data.feedback_id,
        assigned_to=data.assigned_to,
        assignee_text=data.assignee_text.strip() if data.assignee_text else None,
        priority_override=data.priority_override,
        status="open",
        deadline=data.deadline,
        expected_resolution_date=data.expected_resolution_date,
        scheduled_time=data.scheduled_time,
        is_calendar_event=data.is_calendar_event,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def ensure_individual_feedback_action(db: Session, feedback: Feedback) -> Action:
    """Ensure one default Action exists for a feedback row in the current transaction."""
    existing = db.query(Action).filter(
        Action.business_id == feedback.business_id,
        Action.feedback_id == feedback.id,
    ).with_for_update().first()
    if existing is not None:
        return existing

    issue = f"{feedback.category}: {feedback.message}" if feedback.category else feedback.message
    item = Action(
        business_id=feedback.business_id,
        feedback_id=feedback.id,
        title=issue[:200],
        description=feedback.message,
        status="open",
        is_calendar_event=False,
    )
    db.add(item)
    db.flush()
    return item


def ensure_feedback_actions(
    db: Session,
    business_id: int,
    *,
    optimize_tracking: bool = False,
) -> None:
    """Create one default individual Action for each feedback lacking one.

    Legacy Actions without a direct feedback link are left untouched. The per-business lock and feedback
    row locks make repeated and concurrent Action-page loads idempotent.
    """
    # Most list/summary requests find that every feedback already has its
    # individual Action. Detect that unchanged state with one non-locking
    # query, and take the existing locking path only when reconciliation is
    # actually needed. The locked path rechecks state before creating rows.
    missing_feedback_action = db.query(Feedback.id).filter(
        Feedback.business_id == business_id,
        ~db.query(Action.id).filter(
            Action.business_id == business_id,
            Action.feedback_id == Feedback.id,
        ).exists(),
    ).exists()
    duplicate_direct_actions = db.query(Action.feedback_id).filter(
        Action.business_id == business_id,
        Action.feedback_id.isnot(None),
    ).group_by(Action.feedback_id).having(func.count(Action.id) > 1).exists()
    reconciliation_needed = db.query(Business.id).filter(
        Business.id == business_id,
        or_(missing_feedback_action, duplicate_direct_actions),
    ).first()
    if reconciliation_needed is None:
        return

    if db.bind is not None and db.bind.dialect.name == "mysql":
        lock_name = f"feedsense:ensure_feedback_actions:{business_id}"
        with engine.connect() as lock_connection:
            acquired = lock_connection.execute(
                text("SELECT GET_LOCK(:lock_name, 30)"), {"lock_name": lock_name},
            ).scalar()
            if acquired != 1:
                raise TimeoutError(f"Could not acquire individual Action lock for business {business_id}")
            try:
                _ensure_feedback_actions_locked(db, business_id, optimize_tracking=optimize_tracking)
            finally:
                lock_connection.execute(
                    text("SELECT RELEASE_LOCK(:lock_name)"), {"lock_name": lock_name},
                )
                lock_connection.commit()
        return
    _ensure_feedback_actions_locked(db, business_id, optimize_tracking=optimize_tracking)


def _ensure_feedback_actions_locked(
    db: Session,
    business_id: int,
    *,
    optimize_tracking: bool = False,
) -> None:
    if optimize_tracking:
        # One locking read preserves the Business and Feedback row locks while
        # avoiding a separate SELECT for the business and feedback rows.
        business_feedback_rows = db.query(Business.id, Feedback).outerjoin(
            Feedback,
            Feedback.business_id == Business.id,
        ).filter(
            Business.id == business_id,
        ).order_by(Feedback.id.asc()).with_for_update().all()
        if not business_feedback_rows:
            return
        feedback_items = [feedback for _, feedback in business_feedback_rows if feedback is not None]
    else:
        business = db.query(Business).filter(
            Business.id == business_id,
        ).with_for_update().first()
        if business is None:
            return

        feedback_items = db.query(Feedback).filter(
            Feedback.business_id == business_id,
        ).order_by(Feedback.id.asc()).with_for_update().all()

    existing_action_links = db.query(Action.feedback_id).filter(
        Action.business_id == business_id,
        Action.feedback_id.isnot(None),
    ).with_for_update().all()
    direct_counts: dict[int, int] = {}
    for (feedback_id,) in existing_action_links:
        direct_counts[feedback_id] = direct_counts.get(feedback_id, 0) + 1
    duplicate_feedback_ids = [feedback_id for feedback_id, count in direct_counts.items() if count > 1]
    if duplicate_feedback_ids:
        raise ValueError(f"Feedback already has multiple individual Actions: {duplicate_feedback_ids}")
    existing_feedback_ids = set(direct_counts)
    missing = [item for item in feedback_items if item.id not in existing_feedback_ids]
    if not missing:
        return

    try:
        for feedback in missing:
            issue = f"{feedback.category}: {feedback.message}" if feedback.category else feedback.message
            db.add(Action(
                business_id=business_id,
                feedback_id=feedback.id,
                title=issue[:200],
                description=feedback.message,
                status="open",
                is_calendar_event=False,
            ))
        db.flush()
        db.commit()
    except Exception:
        db.rollback()
        raise


def list_actions(db: Session, business_id: int, tracked_only: bool = False) -> list[Action]:
    ensure_feedback_actions(db, business_id, optimize_tracking=True)
    query = db.query(Action).filter(
        Action.business_id == business_id,
        or_(
            Action.feedback_id.isnot(None),
            (
                Action.feedback_id.is_(None)
                & Action.similar_group_id.is_(None)
                & Action.is_calendar_event.is_(False)
            ),
        ),
    )
    query = query.options(
        joinedload(Action.feedback),
        joinedload(Action.assignee),
        selectinload(Action.progress_updates),
    )
    if tracked_only:
        query = query.filter(Action.is_calendar_event.is_(False))
    return query.order_by(Action.created_at.desc()).all()


def serialize_action_response(
    db: Session,
    item: Action,
    *,
    feedback_relationship_loaded: bool = False,
) -> dict:
    """Serialize a tracked Action, using linked feedback priority when available."""
    payload = ActionTrackingResponse.model_validate(item).model_dump()
    payload["feedback_count"] = 1 if item.feedback_id is not None else 0
    related_feedback = item.feedback if feedback_relationship_loaded else None
    priority_feedback = None
    if feedback_relationship_loaded:
        if (
            related_feedback is not None
            and related_feedback.business_id == item.business_id
            and related_feedback.priority_score is not None
        ):
            priority_feedback = related_feedback
    elif item.feedback_id is not None:
        priority_feedback = db.query(Feedback).filter(
            Feedback.id == item.feedback_id,
            Feedback.business_id == item.business_id,
            Feedback.priority_score.isnot(None),
        ).first()
    if priority_feedback is not None:
        payload["priority_score"] = priority_feedback.priority_score
        payload["priority_label"] = priority_classification_for_feedback(priority_feedback.message)["priority"]
        return payload
    if payload["priority_score"] is not None:
        return payload
    if item.feedback_id is not None:
        if feedback_relationship_loaded:
            feedback_score = (
                related_feedback.priority_score
                if related_feedback is not None and related_feedback.business_id == item.business_id
                else None
            )
        else:
            feedback_score = db.query(Feedback.priority_score).filter(
                Feedback.id == item.feedback_id,
                Feedback.business_id == item.business_id,
            ).scalar()
        if feedback_score is not None:
            payload["priority_score"] = feedback_score
            if item.priority_override is None:
                payload["priority_label"] = "High" if feedback_score >= 7 else "Medium" if feedback_score >= 4 else "Low"
            return payload
    return payload


def serialize_action_tracking_responses(db: Session, items: list[Action]) -> list[dict]:
    """Serialize the Action Tracking list using its eager-loaded relationships."""
    return [
        serialize_action_response(db, item, feedback_relationship_loaded=True)
        for item in items
    ]


def action_summary(
    db: Session,
    business_id: int,
    *,
    optimize_tracking: bool = False,
    include_standalone: bool = False,
) -> dict:
    ensure_feedback_actions(db, business_id, optimize_tracking=optimize_tracking)
    rows = db.query(Feedback.id, Action.status).join(
        Action,
        (Action.feedback_id == Feedback.id) & (Action.business_id == Feedback.business_id),
    ).filter(
        Feedback.business_id == business_id,
        Action.feedback_id.isnot(None),
        Action.is_calendar_event.is_(False),
    ).all()
    status_by_feedback: dict[int, str] = {}
    for feedback_id, action_status in rows:
        normalized_status = (action_status or "").lower().replace(" ", "_")
        existing_status = status_by_feedback.get(feedback_id)
        if existing_status is not None and existing_status != normalized_status:
            raise ValueError(f"Feedback {feedback_id} has multiple individual Action statuses")
        status_by_feedback[feedback_id] = normalized_status
    action_statuses = list(status_by_feedback.values())
    if include_standalone:
        standalone_rows = db.query(Action.id, Action.status).filter(
            Action.business_id == business_id,
            Action.feedback_id.is_(None),
            Action.similar_group_id.is_(None),
            Action.is_calendar_event.is_(False),
        ).all()
        action_statuses.extend(
            (action_status or "").lower().replace(" ", "_")
            for _, action_status in standalone_rows
        )
    return {
        "total_actions": len(action_statuses),
        "pending": sum(status in {"open", "pending"} for status in action_statuses),
        "in_progress": sum(status == "in_progress" for status in action_statuses),
        "resolved": sum(status in {"resolved", "completed"} for status in action_statuses),
    }


def deadline_notifications(db: Session, business_id: int) -> list[dict]:
    due_date = date.today() + timedelta(days=1)
    start = datetime.combine(due_date, time.min)
    end = start + timedelta(days=1)
    notifications_enabled = exists().where(
        BusinessSettings.business_id == business_id,
        BusinessSettings.notify_action_deadline.is_(True),
    )
    actions = db.query(Action).filter(
        Action.business_id == business_id,
        Action.is_calendar_event.is_(False),
        Action.deadline >= start,
        Action.deadline < end,
        notifications_enabled,
    ).order_by(Action.deadline.asc(), Action.id.asc()).all()
    return [{
        "action_id": item.id,
        "title": item.title,
        "deadline": item.deadline,
    } for item in actions]


def get_action(db: Session, action_id: int, business_id: int) -> Action | None:
    return db.query(Action).filter(
        Action.id == action_id,
        Action.business_id == business_id,
        or_(
            Action.feedback_id.isnot(None),
            (Action.feedback_id.is_(None) & Action.similar_group_id.is_(None)),
        ),
        Action.is_calendar_event.is_(False),
    ).first()


def get_calendar_event(db: Session, action_id: int, business_id: int) -> Action | None:
    return db.query(Action).filter(
        Action.id == action_id,
        Action.business_id == business_id,
        Action.is_calendar_event.is_(True),
    ).first()


def update_action(db: Session, item: Action, data: ActionUpdate, business_id: int) -> Action:
    updates = data.model_dump(exclude_unset=True)
    status_value = updates.get("status")
    if status_value is None:
        updates.pop("status", None)
    else:
        status_value = status_value.strip().lower().replace(" ", "_")
        updates["status"] = status_value
    next_feedback_id = updates.get("feedback_id", item.feedback_id)
    if next_feedback_id is not None:
        feedback = db.query(Feedback).filter(
            Feedback.id == next_feedback_id,
            Feedback.business_id == business_id,
        ).with_for_update().first()
        if feedback is None:
            raise ValueError("Feedback not found")
        duplicate = db.query(Action.id).filter(
            Action.business_id == business_id,
            Action.feedback_id == next_feedback_id,
            Action.id != item.id,
        ).first()
        if duplicate is not None:
            raise ValueError("This feedback already has an individual Action")
    next_assignee = updates.get("assigned_to", item.assigned_to)
    if next_assignee is not None and db.query(User).filter(
        User.id == next_assignee,
        User.business_id == business_id,
    ).first() is None:
        raise ValueError("Assigned user not found")
    if status_value in {"completed", "resolved"} and item.completed_at is None:
        item.completed_at = datetime.now(timezone.utc)
    if status_value in {"completed", "resolved"}:
        _mark_linked_feedback_resolved(db, item)
    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
            if field == "status":
                value = value.lower().replace(" ", "_")
        setattr(item, field, value)
    db.commit()
    db.refresh(item)
    return item


def complete_action(db: Session, item: Action) -> Action:
    item.status = "resolved"
    if item.completed_at is None:
        item.completed_at = datetime.now(timezone.utc)
    _mark_linked_feedback_resolved(db, item)
    db.commit()
    db.refresh(item)
    return item


def add_progress(db: Session, item: Action, user_id: int, data) -> ActionProgress:
    progress = ActionProgress(
        action_id=item.id,
        user_id=user_id,
        note=data.note.strip(),
        status=data.status,
        expected_resolution_date=data.expected_resolution_date,
    )
    if data.status:
        normalized_status = data.status.strip().lower().replace(" ", "_")
        item.status = normalized_status
        if normalized_status in {"resolved", "completed"} and item.completed_at is None:
            item.completed_at = datetime.now(timezone.utc)
        if normalized_status in {"resolved", "completed"}:
            _mark_linked_feedback_resolved(db, item)
    if data.expected_resolution_date:
        item.expected_resolution_date = data.expected_resolution_date
    db.add(progress)
    db.commit()
    db.refresh(progress)
    return progress


def create_calendar_event(db: Session, business_id: int, data: CalendarEventCreate) -> Action:
    from datetime import datetime

    item = Action(
        business_id=business_id,
        title=data.title.strip(),
        description=data.description.strip() if data.description else None,
        deadline=datetime.combine(data.date, data.time or time.min),
        scheduled_time=data.time,
        is_calendar_event=True,
        status="open",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def calendar_events(db: Session, business_id: int, start, end) -> list[Action]:
    query = db.query(Action).filter(
        Action.business_id == business_id,
        Action.is_calendar_event.is_(True),
        Action.deadline >= start,
        Action.deadline < end,
    ).options(
        joinedload(Action.feedback),
        joinedload(Action.assignee),
        selectinload(Action.progress_updates),
    )
    return query.order_by(Action.deadline.asc()).all()


def delete_calendar_event(db: Session, item: Action) -> None:
    if not item.is_calendar_event:
        raise ValueError("Only calendar events can be deleted through this endpoint")
    db.delete(item)
    db.commit()
