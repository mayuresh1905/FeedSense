from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Action, Feedback, SimilarGroup, User
from app.schemas.dashboard import DashboardSummary
from app.security import get_current_user
from app.schemas.action import ActionResponse, CalendarEventCreate
from app.schemas.feedback import FeedbackResponse
from app.services import action_service, dashboard_service

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/", response_model=DashboardSummary)
def dashboard_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return dashboard_service.get_dashboard_summary(db, current_user.business_id)


@router.get("/calendar", response_model=list[ActionResponse])
def calendar_for_date(
    selected_date: date,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    start = datetime.combine(selected_date, time.min)
    return action_service.calendar_events(db, current_user.business_id, start, start + timedelta(days=1))


@router.get("/calendar/today", response_model=list[ActionResponse])
def today_actions(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    today = date.today()
    start = datetime.combine(today, time.min)
    return action_service.calendar_events(db, current_user.business_id, start, start + timedelta(days=1))


@router.post("/calendar", response_model=ActionResponse, status_code=201)
def add_calendar_event(
    data: CalendarEventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return action_service.create_calendar_event(db, current_user.business_id, data)


@router.delete("/calendar/{action_id}", status_code=204)
def delete_calendar_event(
    action_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = action_service.get_action(db, action_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Calendar event not found")
    try:
        action_service.delete_calendar_event(db, item)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/insight")
def feed_sense_insight(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    business_id = current_user.business_id
    group = db.query(SimilarGroup).filter(SimilarGroup.business_id == business_id).order_by(
        SimilarGroup.occurrence_count.desc(), SimilarGroup.updated_at.desc(),
    ).first()
    feedback = db.query(Feedback).filter(Feedback.business_id == business_id).order_by(
        Feedback.priority_score.desc(), Feedback.submitted_at.desc(),
    ).first()
    if group and (feedback is None or (group.occurrence_count or 0) > 1):
        return {
            "type": "recurring_issue",
            "title": group.title,
            "description": f"{group.occurrence_count} related feedback items are grouped under this issue.",
            "similar_group_id": group.id,
            "feedback_id": None,
        }
    if feedback:
        return {
            "type": "priority_feedback",
            "title": "Feedback to review",
            "description": feedback.message[:240],
            "similar_group_id": feedback.similar_group_id,
            "feedback_id": feedback.id,
        }
    return {"type": "empty", "title": None, "description": None, "similar_group_id": None, "feedback_id": None}


@router.get("/insight/feedback", response_model=list[FeedbackResponse])
def insight_related_feedback(
    similar_group_id: int | None = None,
    feedback_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Feedback).filter(Feedback.business_id == current_user.business_id)
    if similar_group_id is not None:
        query = query.filter(Feedback.similar_group_id == similar_group_id)
    elif feedback_id is not None:
        query = query.filter(Feedback.id == feedback_id)
    else:
        raise HTTPException(status_code=400, detail="Provide similar_group_id or feedback_id")
    return query.order_by(Feedback.priority_score.desc(), Feedback.submitted_at.desc()).limit(50).all()
