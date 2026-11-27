import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Business, BusinessSettings, PasswordResetToken, User
from app.schemas.user import UserCreate
from app.security import hash_password, verify_password


def register_user(db: Session, data: UserCreate) -> User:
    business = Business(
        name=data.business_name.strip(),
        business_type=data.business_type.strip() if data.business_type else None,
        email=data.email.strip().lower(),
    )
    db.add(business)
    db.flush()
    user = User(
        business_id=business.id,
        username=data.username.strip(),
        email=data.email.strip().lower(),
        password_hash=hash_password(data.password),
        role=data.role.strip() or "staff",
    )
    db.add(user)
    db.add(BusinessSettings(
        business_id=business.id,
        feedback_sources=["Website Form", "Google Reviews", "Instagram", "Email", "Files"],
        feedback_categories=["Bug", "Feature", "UX", "Pricing", "Support", "Performance", "Other"],
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ValueError("Email already registered")
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    user = db.query(User).filter(User.email == email.strip().lower()).first()
    if user is None or not verify_password(password, user.password_hash):
        return None
    return user


def change_password(db: Session, user: User, current_password: str, new_password: str) -> None:
    if not verify_password(current_password, user.password_hash):
        raise ValueError("Current password is incorrect")
    user.password_hash = hash_password(new_password)
    db.commit()


def create_password_reset(db: Session, email: str) -> str | None:
    user = db.query(User).filter(User.email == email.strip().lower()).first()
    if user is None:
        return None
    return create_password_reset_for_user(db, user)


def create_password_reset_for_user(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    db.add(PasswordResetToken(
        user_id=user.id,
        token_hash=digest,
        expires_at=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=30),
    ))
    db.commit()
    # Callers may hand this value to a configured email sender; it must not be returned by the API.
    return token


def invalidate_password_reset(db: Session, token: str) -> None:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    db.query(PasswordResetToken).filter(
        PasswordResetToken.token_hash == digest,
        PasswordResetToken.used_at.is_(None),
    ).update({PasswordResetToken.used_at: datetime.utcnow()})
    db.commit()


def reset_password(db: Session, token: str, new_password: str) -> bool:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    reset = db.query(PasswordResetToken).filter(
        PasswordResetToken.token_hash == digest,
        PasswordResetToken.used_at.is_(None),
        PasswordResetToken.expires_at > datetime.utcnow(),
    ).with_for_update().first()
    if reset is None:
        return False
    user = db.query(User).filter(User.id == reset.user_id).first()
    if user is None:
        return False
    user.password_hash = hash_password(new_password)
    now = datetime.utcnow()
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used_at.is_(None),
    ).update({PasswordResetToken.used_at: now})
    db.commit()
    return True
