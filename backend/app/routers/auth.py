from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.config import FRONTEND_URL
from app.schemas.user import (ChangePasswordRequest, ForgotPasswordRequest, ResetPasswordRequest,
                              TokenResponse, UserCreate, UserLogin, UserResponse)
from app.security import create_access_token, get_current_user
from app.services import gmail_service, user_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(data: UserCreate, db: Session = Depends(get_db)):
    try:
        user = user_service.register_user(db, data)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return user


@router.post("/login", response_model=TokenResponse)
def login(data: UserLogin, db: Session = Depends(get_db)):
    user = user_service.authenticate_user(db, data.email, data.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    return TokenResponse(
        access_token=create_access_token(user.id),
        user=UserResponse.model_validate(user),
    )


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/password")
def change_password(
    data: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        user_service.change_password(db, current_user, data.current_password, data.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "password_changed"}


@router.post("/logout")
def logout(current_user: User = Depends(get_current_user)):
    return {"status": "logged_out", "detail": "Discard the bearer token in the client."}


@router.post("/forgot-password")
def forgot_password(data: ForgotPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == data.email.strip().lower()).first()
    if user is not None:
        token = user_service.create_password_reset_for_user(db, user)
        frontend = urlsplit(FRONTEND_URL)
        reset_url = urlunsplit((
            frontend.scheme,
            frontend.netloc,
            "/reset-password",
            "",
            urlencode({"token": token}),
        ))
        try:
            gmail_service.send_password_reset_email(db, user.business_id, user.email, reset_url)
        except (gmail_service.GmailAuthorizationRequired, gmail_service.GmailServiceError):
            user_service.invalidate_password_reset(db, token)
    return {"status": "accepted", "detail": "If the account exists, reset instructions will be sent."}


@router.post("/reset-password")
def reset_password(data: ResetPasswordRequest, db: Session = Depends(get_db)):
    if not user_service.reset_password(db, data.token, data.new_password):
        raise HTTPException(status_code=400, detail="Reset token is invalid or expired")
    return {"status": "password_reset"}
