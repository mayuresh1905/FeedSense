"""Business-scoped Gmail OAuth and message delivery for Response Assistant."""

import base64
import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sqlalchemy.orm import Session

from app.config import (
    GOOGLE_CLIENT_ID,
    GOOGLE_CLIENT_SECRET,
    GOOGLE_REDIRECT_URI,
    GOOGLE_TOKEN_ENCRYPTION_KEY,
)
from app.models import Feedback, GmailAuthorization, GmailOAuthState, ResponseDraft

SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
CUSTOMER_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class GmailAuthorizationRequired(Exception):
    pass


class GmailServiceError(Exception):
    pass


def _require_oauth_configuration() -> None:
    if not all((GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REDIRECT_URI, GOOGLE_TOKEN_ENCRYPTION_KEY)):
        raise GmailServiceError(
            "Gmail sending is not configured. Set the Google OAuth client, redirect URI, and token-encryption key in the backend environment."
        )
    _encryption_key()


def _encryption_key() -> bytes:
    try:
        key = base64.urlsafe_b64decode(GOOGLE_TOKEN_ENCRYPTION_KEY.encode("ascii"))
    except (ValueError, UnicodeError) as exc:
        raise GmailServiceError("GOOGLE_TOKEN_ENCRYPTION_KEY must be a URL-safe base64 key generated for 32 bytes.") from exc
    if len(key) != 32:
        raise GmailServiceError("GOOGLE_TOKEN_ENCRYPTION_KEY must be a URL-safe base64 key generated for 32 bytes.")
    return key


def _aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise GmailServiceError("The backend cryptography dependency is not installed.") from exc
    return AESGCM


def _encrypt_refresh_token(token: str) -> str:
    AESGCM = _aesgcm()
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(_encryption_key()).encrypt(nonce, token.encode("utf-8"), b"feedsense-gmail-refresh-token-v1")
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def _decrypt_refresh_token(ciphertext: str) -> str:
    AESGCM = _aesgcm()
    try:
        payload = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
        return AESGCM(_encryption_key()).decrypt(payload[:12], payload[12:], b"feedsense-gmail-refresh-token-v1").decode("utf-8")
    except Exception as exc:
        raise GmailServiceError("The stored Gmail authorization cannot be decrypted. Check the configured token-encryption key.") from exc


def _google_json_request(request: Request) -> dict:
    try:
        with urlopen(request, timeout=25) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        payload = {}
        try:
            payload = json.loads(exc.read().decode("utf-8"))
            detail = payload.get("error_description") or payload.get("error", {}).get("message") or payload.get("error")
        except Exception:
            detail = None
        google_error = payload.get("error") if isinstance(payload, dict) else None
        if exc.code == 401 or google_error in {"invalid_grant", "unauthorized_client"}:
            raise GmailAuthorizationRequired("GMAIL_AUTHORIZATION_REQUIRED") from exc
        message = str(detail)[:300] if detail else f"Google returned HTTP {exc.code}."
        raise GmailServiceError(f"Gmail request failed: {message}") from exc
    except (URLError, TimeoutError) as exc:
        raise GmailServiceError("Could not reach Google. Check the backend network connection and try again.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GmailServiceError("Google returned an unreadable response.") from exc


def create_authorization_url(
    db: Session,
    business_id: int,
    user_id: int,
    feedback: Feedback,
    draft: ResponseDraft,
) -> str:
    _require_oauth_configuration()
    if feedback.business_id != business_id or draft.business_id != business_id or draft.feedback_id != feedback.id:
        raise ValueError("Response draft not found")
    if draft.status == "sent":
        raise ValueError("This response has already been sent")

    state = secrets.token_urlsafe(36)
    state_record = GmailOAuthState(
        state_hash=hashlib.sha256(state.encode("ascii")).hexdigest(),
        business_id=business_id,
        user_id=user_id,
        feedback_id=feedback.id,
        response_draft_id=draft.id,
        expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=10),
    )
    db.add(state_record)
    db.commit()
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": SEND_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


def _take_oauth_state(db: Session, raw_state: str) -> dict:
    state_hash = hashlib.sha256(raw_state.encode("utf-8")).hexdigest()
    record = db.query(GmailOAuthState).filter(GmailOAuthState.state_hash == state_hash).with_for_update().first()
    if record is None:
        raise GmailServiceError("The Gmail authorization session is invalid or has already been used.")
    if record.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        db.delete(record)
        db.commit()
        raise GmailServiceError("The Gmail authorization session expired. Try sending again.")
    result = {
        "business_id": record.business_id,
        "user_id": record.user_id,
        "feedback_id": record.feedback_id,
        "response_draft_id": record.response_draft_id,
    }
    db.delete(record)
    db.commit()
    return result


def reject_oauth_state(db: Session, raw_state: str) -> dict:
    """Consume a state after Google returns a user-denial callback."""
    return _take_oauth_state(db, raw_state)


def complete_authorization(db: Session, raw_state: str, code: str) -> dict:
    _require_oauth_configuration()
    state = _take_oauth_state(db, raw_state)
    body = urlencode({
        "code": code,
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "grant_type": "authorization_code",
    }).encode("ascii")
    tokens = _google_json_request(Request(GOOGLE_TOKEN_URL, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST"))
    granted_scope = tokens.get("scope", "")
    if granted_scope and SEND_SCOPE not in granted_scope.split():
        raise GmailServiceError("Google did not grant the Gmail send permission.")
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        raise GmailServiceError("Google did not return an offline refresh token. Retry Gmail authorization and approve the requested permission.")

    authorization = db.query(GmailAuthorization).filter(GmailAuthorization.business_id == state["business_id"]).first()
    if authorization is None:
        authorization = GmailAuthorization(business_id=state["business_id"])
        db.add(authorization)
    authorization.authorized_by = state["user_id"]
    authorization.encrypted_refresh_token = _encrypt_refresh_token(refresh_token)
    db.commit()
    return state


def send_password_reset_email(db: Session, business_id: int, recipient: str, reset_url: str) -> None:
    _require_oauth_configuration()
    authorization = db.query(GmailAuthorization).filter(GmailAuthorization.business_id == business_id).first()
    if authorization is None:
        raise GmailAuthorizationRequired("GMAIL_AUTHORIZATION_REQUIRED")

    refresh_token = _decrypt_refresh_token(authorization.encrypted_refresh_token)
    refresh_body = urlencode({
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode("ascii")
    tokens = _google_json_request(Request(
        GOOGLE_TOKEN_URL, data=refresh_body,
        headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST",
    ))
    access_token = tokens.get("access_token")
    if not access_token:
        raise GmailAuthorizationRequired("GMAIL_AUTHORIZATION_REQUIRED")

    message = EmailMessage()
    message["To"] = recipient
    message["Subject"] = "Reset your FeedSense password"
    message.set_content(
        "Use the following link to reset your FeedSense password:\n\n"
        f"{reset_url}\n\n"
        "This link expires in 30 minutes. If you did not request a password reset, you can ignore this email."
    )
    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("=")
    payload = json.dumps({"raw": raw_message}).encode("utf-8")
    request = Request(
        GMAIL_SEND_URL,
        data=payload,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        method="POST",
    )
    _google_json_request(request)


def send_response_email(db: Session, business_id: int, feedback: Feedback, draft: ResponseDraft) -> ResponseDraft:
    if feedback.business_id != business_id or draft.business_id != business_id or draft.feedback_id != feedback.id:
        raise ValueError("Response draft not found")
    recipient = (feedback.customer_email or "").strip()
    if not CUSTOMER_EMAIL_PATTERN.fullmatch(recipient):
        raise ValueError("A valid Customer Email is required before sending this response.")
    if draft.status == "sent":
        raise ValueError("This response has already been sent.")

    _require_oauth_configuration()
    authorization = db.query(GmailAuthorization).filter(GmailAuthorization.business_id == business_id).first()
    if authorization is None:
        raise GmailAuthorizationRequired("GMAIL_AUTHORIZATION_REQUIRED")

    refresh_token = _decrypt_refresh_token(authorization.encrypted_refresh_token)
    refresh_body = urlencode({
        "client_id": GOOGLE_CLIENT_ID,
        "client_secret": GOOGLE_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }).encode("ascii")
    tokens = _google_json_request(Request(GOOGLE_TOKEN_URL, data=refresh_body, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST"))
    access_token = tokens.get("access_token")
    if not access_token:
        raise GmailAuthorizationRequired("GMAIL_AUTHORIZATION_REQUIRED")

    message = EmailMessage()
    message["To"] = recipient
    message["Subject"] = "Response to your feedback"
    message.set_content(draft.content)
    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii").rstrip("=")
    payload = json.dumps({"raw": raw_message}).encode("utf-8")
    request = Request(
        GMAIL_SEND_URL,
        data=payload,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        method="POST",
    )
    _google_json_request(request)
    draft.status = "sent"
    db.commit()
    db.refresh(draft)
    return draft
