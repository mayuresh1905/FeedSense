from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Action, Feedback, User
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


@router.get("/calendar/month", response_model=list[ActionResponse])
def calendar_for_month(
    year: int = Query(ge=1, le=9998),
    month: int = Query(ge=1, le=12),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1)
    else:
        end = datetime(year, month + 1, 1)
    return action_service.calendar_events(db, current_user.business_id, start, end)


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
    item = action_service.get_calendar_event(db, action_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Calendar event not found")
    try:
        action_service.delete_calendar_event(db, item)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/insight")
def feed_sense_insight(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    business_id = current_user.business_id
    feedback = db.query(Feedback).filter(Feedback.business_id == business_id).order_by(
        Feedback.priority_score.desc(), Feedback.submitted_at.desc(),
    ).first()
    if feedback:
        return {
            "type": "priority_feedback",
            "title": "Feedback to review",
            "description": feedback.message[:240],
            "feedback_id": feedback.id,
        }
    return {"type": "empty", "title": None, "description": None, "feedback_id": None}


@router.get("/insight/feedback", response_model=list[FeedbackResponse])
def insight_related_feedback(
    feedback_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(Feedback).filter(Feedback.business_id == current_user.business_id)
    if feedback_id is not None:
        query = query.filter(Feedback.id == feedback_id)
    else:
        raise HTTPException(status_code=400, detail="Provide feedback_id")
    return query.order_by(Feedback.priority_score.desc(), Feedback.submitted_at.desc()).limit(50).all()
