from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import BusinessSettings, User
from app.schemas.settings import BusinessProfileUpdate, SettingsResponse, SettingsUpdate
from app.security import get_current_user
from app.services.analysis_service import refresh_business_feedback_priorities

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _settings(db: Session, business_id: int) -> BusinessSettings:
    item = db.query(BusinessSettings).filter(BusinessSettings.business_id == business_id).first()
    if item is None:
        item = BusinessSettings(
            business_id=business_id,
            feedback_sources=["Website Form", "Google Reviews", "Instagram", "Email", "Files"],
            feedback_categories=["Bug", "Feature", "UX", "Pricing", "Support", "Performance", "Other"],
        )
        db.add(item)
        db.commit()
        db.refresh(item)
    return item


def _response(user: User, item: BusinessSettings) -> dict:
    business = user.business
    return {
        "username": user.username,
        "business_name": business.name,
        "business_type": business.business_type,
        "business_email": business.email,
        "feedback_sources": item.feedback_sources or [],
        "feedback_categories": item.feedback_categories or [],
        "priority_negative_sentiment": item.priority_negative_sentiment,
        "priority_recency": item.priority_recency,
        "priority_customer_impact": item.priority_customer_impact,
        "notify_high_priority": item.notify_high_priority,
        "notify_recurring_issue": item.notify_recurring_issue,
        "notify_action_deadline": item.notify_action_deadline,
        "updated_at": item.updated_at,
    }


@router.get("/", response_model=SettingsResponse)
def get_settings(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return _response(current_user, _settings(db, current_user.business_id))


@router.patch("/", response_model=SettingsResponse)
def update_settings(
    data: SettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = _settings(db, current_user.business_id)
    updates = data.model_dump(exclude_unset=True)
    priority_fields = {
        "priority_negative_sentiment",
        "priority_recency",
        "priority_customer_impact",
    }
    changed_priority_fields = {
        key for key in priority_fields
        if key in updates and getattr(item, key) != updates[key]
    }
    for key, value in updates.items():
        setattr(item, key, value)
    if changed_priority_fields:
        refresh_business_feedback_priorities(
            db,
            current_user.business_id,
            recalculate_severity="priority_customer_impact" in changed_priority_fields,
        )
    db.commit()
    db.refresh(item)
    return _response(current_user, item)


@router.put("/business-profile", response_model=SettingsResponse)
def update_business_profile(
    data: BusinessProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    business = current_user.business
    if business is None:
        raise HTTPException(status_code=409, detail="Business profile is not configured")
    login_email = data.email.strip().lower()
    email_changed = (business.email or "").strip().lower() != login_email
    if email_changed:
        duplicate = db.query(User.id).filter(
            func.lower(User.email) == login_email,
            User.id != current_user.id,
        ).first()
        if duplicate:
            raise HTTPException(status_code=409, detail="Email already registered")

    current_user.username = data.username.strip()
    if email_changed:
        current_user.email = login_email
    business.name = data.name.strip()
    business.business_type = data.business_type.strip() if data.business_type else None
    business.email = login_email
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered") from exc
    db.refresh(current_user)
    db.refresh(business)
    return _response(current_user, _settings(db, current_user.business_id))
