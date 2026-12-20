from sqlalchemy import func, select

from app.config import settings
from app.credentials import hash_password, normalize_email, normalize_username
from app.db import SessionLocal
from app.models import User


def seed_admin() -> None:
    db = SessionLocal()
    try:
        count = db.scalar(select(func.count(User.id))) or 0
        if count:
            return
        username = normalize_username(settings.admin_user)
        email = normalize_email(settings.admin_email)
        db.add(
            User(
                username=username,
                email=email,
                name="Millionsight admin",
                password_hash=hash_password(settings.admin_password),
                role="admin",
                status="active",
            )
        )
        db.commit()
    finally:
        db.close()
