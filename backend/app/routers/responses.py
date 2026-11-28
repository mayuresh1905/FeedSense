from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.response import ResponseContext, ResponseDraftResponse, ResponseDraftUpdate, ResponseGenerateRequest
from app.security import get_current_user
from app.services import feedback_service, gmail_service, response_service

router = APIRouter(prefix="/api/feedback/{feedback_id}/responses", tags=["response assistant"])


def _feedback(db: Session, feedback_id: int, current_user: User):
    item = feedback_service.get_feedback(db, feedback_id, current_user.business_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    return item


@router.get("/context", response_model=ResponseContext)
def context(feedback_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return response_service.get_context(db, _feedback(db, feedback_id, current_user))


@router.post("/generate", response_model=ResponseDraftResponse)
def generate(
    feedback_id: int,
    data: ResponseGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return response_service.create_draft(
        db, current_user.business_id, current_user.id,
        _feedback(db, feedback_id, current_user), data.tone,
    )


@router.get("/", response_model=list[ResponseDraftResponse])
def list_responses(feedback_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    drafts = response_service.list_drafts_for_feedback(db, current_user.business_id, feedback_id)
    if drafts is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    return drafts


@router.post("/regenerate", response_model=ResponseDraftResponse)
def regenerate(
    feedback_id: int,
    data: ResponseGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return response_service.create_draft(
        db, current_user.business_id, current_user.id,
        _feedback(db, feedback_id, current_user), data.tone,
    )


@router.put("/{draft_id}", response_model=ResponseDraftResponse)
def edit_draft(
    feedback_id: int,
    draft_id: int,
    data: ResponseDraftUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _feedback(db, feedback_id, current_user)
    draft = response_service.get_draft(db, current_user.business_id, draft_id)
    if draft is None or draft.feedback_id != feedback_id:
        raise HTTPException(status_code=404, detail="Response draft not found")
    if draft.status in {"approved", "sent"}:
        raise HTTPException(status_code=409, detail="Approved or sent drafts cannot be edited")
    draft.content = data.content.strip()
    draft.tone = data.tone
    db.commit()
    db.refresh(draft)
    return draft


@router.post("/{draft_id}/approve", response_model=ResponseDraftResponse)
def approve_draft(
    feedback_id: int,
    draft_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    item = _feedback(db, feedback_id, current_user)
    draft = response_service.get_draft(db, current_user.business_id, draft_id)
    if draft is None or draft.feedback_id != feedback_id:
        raise HTTPException(status_code=404, detail="Response draft not found")
    try:
        return gmail_service.send_response_email(db, current_user.business_id, item, draft)
    except gmail_service.GmailAuthorizationRequired as exc:
        raise HTTPException(status_code=409, detail="GMAIL_AUTHORIZATION_REQUIRED") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except gmail_service.GmailServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
