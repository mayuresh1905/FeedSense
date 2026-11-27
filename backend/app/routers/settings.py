from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import BusinessSettings, SimilarGroup, User
from app.schemas.settings import BusinessProfileUpdate, SettingsResponse, SettingsUpdate
from app.security import get_current_user
from app.services.analysis_service import _refresh_group_priorities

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
        "priority_similar_complaints": item.priority_similar_complaints,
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
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(item, key, value)
    groups = db.query(SimilarGroup).filter(SimilarGroup.business_id == current_user.business_id).all()
    for group in groups:
        _refresh_group_priorities(db, group)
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
    current_user.username = data.username.strip()
    business.name = data.name.strip()
    business.business_type = data.business_type.strip() if data.business_type else None
    business.email = data.email.strip().lower() if data.email else None
    db.commit()
    db.refresh(business)
    return _response(current_user, _settings(db, current_user.business_id))
