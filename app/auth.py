from datetime import datetime

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.credentials import hash_session_token, utcnow
from app.db import get_db
from app.models import AuthSession, User

bearer = HTTPBearer(auto_error=False)


def require_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    token_hash = hash_session_token(credentials.credentials)
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
    now = utcnow()
    if (
        session is None
        or session.revoked_at is not None
        or session.expires_at <= now
        or session.user is None
        or session.user.status != "active"
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    return session.user


def require_admin(user: User = Depends(require_user)) -> User:
    if user.role not in {"admin", "operator"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Operator access required")
    return user


def require_publisher(user: User = Depends(require_user)) -> User:
    if user.role != "publisher" or not user.affiliate_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Publisher access required")
    return user


def require_admin_role(user: User = Depends(require_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return user


def current_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> AuthSession:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    token_hash = hash_session_token(credentials.credentials)
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
    now = utcnow()
    if session is None or session.revoked_at is not None or session.expires_at <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    return session


def is_locked(user: User, now: datetime | None = None) -> bool:
    stamp = now or utcnow()
    return user.locked_until is not None and user.locked_until > stamp
