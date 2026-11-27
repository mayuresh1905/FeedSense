from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import FRONTEND_URL
from app.database import get_db
from app.models import User
from app.security import get_current_user
from app.services import feedback_service, gmail_service, response_service

router = APIRouter(prefix="/api/integrations/gmail", tags=["gmail integration"])


class GmailAuthorizationRequest(BaseModel):
    draft_id: int = Field(gt=0)


@router.post("/oauth/authorize")
def authorize_gmail(
    data: GmailAuthorizationRequest,
    feedback_id: int = Query(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    feedback = feedback_service.get_feedback(db, feedback_id, current_user.business_id)
    draft = response_service.get_draft(db, current_user.business_id, data.draft_id)
    if feedback is None or draft is None or draft.feedback_id != feedback_id:
        raise HTTPException(status_code=404, detail="Response draft not found")
    if not feedback.customer_email:
        raise HTTPException(status_code=422, detail="A valid Customer Email is required before sending this response.")
    try:
        return {"authorization_url": gmail_service.create_authorization_url(
            db, current_user.business_id, current_user.id, feedback, draft,
        )}
    except gmail_service.GmailServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _frontend_response_url(query: dict[str, str]) -> str:
    parts = urlsplit(FRONTEND_URL)
    current = dict(parse_qsl(parts.query, keep_blank_values=True))
    current.update(query)
    return urlunsplit((parts.scheme, parts.netloc, "/response", urlencode(current), ""))


@router.get("/oauth/callback")
def gmail_oauth_callback(
    state: str = Query(min_length=20),
    code: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    try:
        if error:
            pending = gmail_service.reject_oauth_state(db, state)
            return RedirectResponse(_frontend_response_url({
                "gmail_send_feedback_id": str(pending["feedback_id"]),
                "gmail_send_draft_id": str(pending["response_draft_id"]),
                "gmail_error": "authorization_cancelled",
            }), status_code=303)
        if not code:
            raise gmail_service.GmailServiceError("Google did not return an authorization code.")
        pending = gmail_service.complete_authorization(db, state, code)
        return RedirectResponse(_frontend_response_url({
            "gmail_send_feedback_id": str(pending["feedback_id"]),
            "gmail_send_draft_id": str(pending["response_draft_id"]),
        }), status_code=303)
    except gmail_service.GmailServiceError:
        return RedirectResponse(_frontend_response_url({"gmail_error": "authorization_failed"}), status_code=303)
