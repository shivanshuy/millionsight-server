import re

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import current_session, is_locked, require_user
from app.config import settings
from app.credentials import (
    dummy_verify,
    hash_password,
    hash_session_token,
    lock_until,
    new_session_token,
    normalize_email,
    password_needs_rehash,
    reset_expiry,
    session_expiry,
    utcnow,
    validate_email,
    validate_new_password,
    verify_password,
)
from app.db import get_db
from app.mailer import send_reset_email, smtp_ready
from app.models import AuthSession, PasswordReset, User
from app.rate_limit import check_auth_rate
from app.schemas import (
    ForgotPasswordIn,
    LoginIn,
    MessageOut,
    PasswordChangeIn,
    RegisterIn,
    RegisterOut,
    ResetPasswordIn,
    TokenOut,
    UserOut,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

USERNAME_SAFE = re.compile(r"[^a-z0-9._-]+")


def _user_out(user: User) -> UserOut:
    return UserOut.model_validate(user)


def _issue_session(db: Session, user: User) -> str:
    token = new_session_token()
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_session_token(token),
            expires_at=session_expiry(),
        )
    )
    return token


def _unique_username(db: Session, email: str) -> str:
    local = email.split("@", 1)[0]
    base = USERNAME_SAFE.sub("", local.lower())[:40] or "user"
    candidate = base
    n = 2
    while db.scalar(select(User.id).where(User.username == candidate)):
        candidate = f"{base}{n}"
        n += 1
    return candidate


def _find_user(db: Session, identifier: str) -> User | None:
    key = identifier.strip().lower()
    return db.scalar(select(User).where(or_(User.username == key, User.email == key)))


@router.post("/register", response_model=RegisterOut)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)) -> RegisterOut:
    check_auth_rate(request, "register")
    name = body.name.strip()
    email = normalize_email(body.email)
    if len(name) < 2 or len(name) > 200:
        raise HTTPException(400, "Enter your name")
    if not validate_email(email):
        raise HTTPException(400, "Enter a valid email")
    username = _unique_username(db, email)
    policy = validate_new_password(body.password, username=username, email=email)
    if policy:
        raise HTTPException(400, policy)
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(
        username=username,
        email=email,
        name=name,
        password_hash=hash_password(body.password),
        role="operator",
        status="pending",
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists")
    db.refresh(user)
    return RegisterOut(
        ok=True,
        message="Account created. An admin must approve it before you can sign in.",
        user=_user_out(user),
    )


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    check_auth_rate(request, "login")
    identifier = body.identifier or ""
    password = body.password
    if not password or len(password) > 128:
        dummy_verify(password or "x")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")

    user = _find_user(db, identifier)
    now = utcnow()
    if user is None:
        dummy_verify(password)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")

    if is_locked(user, now):
        dummy_verify(password)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later.")

    if not verify_password(user.password_hash, password):
        user.failed_login_count += 1
        if user.failed_login_count >= settings.lockout_failures:
            user.locked_until = lock_until()
            user.failed_login_count = 0
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")

    if user.status == "pending":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is waiting for admin approval")
    if user.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is disabled")

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    token = _issue_session(db, user)
    db.commit()
    db.refresh(user)
    return TokenOut(access_token=token, user=_user_out(user))


@router.post("/logout")
def logout(
    db: Session = Depends(get_db),
    session: AuthSession = Depends(current_session),
) -> dict:
    session.revoked_at = utcnow()
    db.commit()
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(require_user)) -> UserOut:
    return _user_out(user)


@router.post("/password", response_model=TokenOut)
def change_password(
    body: PasswordChangeIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
    session: AuthSession = Depends(current_session),
) -> TokenOut:
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Current password is incorrect")
    policy = validate_new_password(body.new_password, username=user.username, email=user.email)
    if policy:
        raise HTTPException(400, policy)
    if body.new_password == body.current_password:
        raise HTTPException(400, "New password must be different")
    now = utcnow()
    user.password_hash = hash_password(body.new_password)
    for row in db.scalars(select(AuthSession).where(AuthSession.user_id == user.id)).all():
        if row.id != session.id and row.revoked_at is None:
            row.revoked_at = now
    session.revoked_at = now
    token = _issue_session(db, user)
    db.commit()
    db.refresh(user)
    return TokenOut(access_token=token, user=_user_out(user))


RESET_GENERIC = (
    "If that email belongs to an active account, check your inbox. "
    "If mail is not set up, ask an admin for a reset link."
)


def issue_reset_token(db: Session, user: User) -> str:
    now = utcnow()
    for row in db.scalars(
        select(PasswordReset).where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
    ).all():
        row.used_at = now
    token = new_session_token()
    db.add(
        PasswordReset(
            user_id=user.id,
            token_hash=hash_session_token(token),
            expires_at=reset_expiry(),
        )
    )
    return token


def reset_url(token: str) -> str:
    return f"{settings.app_origin.rstrip('/')}/#/reset/{token}"


@router.post("/forgot-password", response_model=MessageOut)
def forgot_password(body: ForgotPasswordIn, request: Request, db: Session = Depends(get_db)) -> MessageOut:
    check_auth_rate(request, "forgot")
    email = normalize_email(body.email)
    user = db.scalar(select(User).where(User.email == email)) if validate_email(email) else None
    if user is None or user.status != "active" or not smtp_ready():
        dummy_verify("reset-dummy-password")
        return MessageOut(ok=True, message=RESET_GENERIC)
    token = issue_reset_token(db, user)
    db.commit()
    try:
        send_reset_email(user.email, reset_url(token))
    except Exception:
        pass
    return MessageOut(ok=True, message=RESET_GENERIC)


@router.post("/reset-password", response_model=MessageOut)
def reset_password(body: ResetPasswordIn, request: Request, db: Session = Depends(get_db)) -> MessageOut:
    check_auth_rate(request, "reset")
    token = body.token.strip()
    if not token:
        raise HTTPException(400, "Reset link is invalid or expired")
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == hash_session_token(token)))
    now = utcnow()
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise HTTPException(400, "Reset link is invalid or expired")
    user = db.get(User, row.user_id)
    if user is None or user.status != "active":
        raise HTTPException(400, "Reset link is invalid or expired")
    policy = validate_new_password(body.new_password, username=user.username, email=user.email)
    if policy:
        raise HTTPException(400, policy)
    user.password_hash = hash_password(body.new_password)
    user.failed_login_count = 0
    user.locked_until = None
    row.used_at = now
    for session in db.scalars(
        select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
    ).all():
        session.revoked_at = now
    db.commit()
    return MessageOut(ok=True, message="Password updated. Sign in with the new password.")
