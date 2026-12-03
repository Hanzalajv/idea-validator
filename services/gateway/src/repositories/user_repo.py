"""SQLAlchemy 2.0 queries for user accounts."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from libs.db.models import User


def get_by_email(db: Session, email: str) -> User | None:
    """Fetch a user by normalized email address."""
    stmt = select(User).where(User.email == email)
    return db.scalar(stmt)


def get_by_id(db: Session, user_id: uuid.UUID) -> User | None:
    """Fetch a user by UUID."""
    stmt = select(User).where(User.id == user_id)
    return db.scalar(stmt)


def create_user(db: Session, email: str, password_hash: str) -> User:
    """Insert and return a new User row."""
    user = User(email=email, password_hash=password_hash)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
