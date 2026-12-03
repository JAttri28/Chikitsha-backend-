"""Shared account activation token issuance and status helpers."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_one_time_token, hash_token
from app.models.platform import AccountActivationToken
from app.models.user import User


class ActivationNotAvailableError(Exception):
    """Raised when an account has already completed password activation."""


class ActivationRateLimitError(Exception):
    """Raised when too many activation tokens have been issued recently."""


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def issue_activation_token(
    db: Session,
    user: User,
    *,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    now = now or datetime.now(timezone.utc)
    if user.password_set_at is not None:
        raise ActivationNotAvailableError

    window_start = now - timedelta(
        seconds=settings.ACTIVATION_TOKEN_RATE_WINDOW_SECONDS
    )
    recent_count = db.scalar(
        select(func.count())
        .select_from(AccountActivationToken)
        .where(
            AccountActivationToken.user_id == user.id,
            AccountActivationToken.created_at >= window_start,
        )
    ) or 0
    if recent_count >= settings.ACTIVATION_TOKEN_RATE_LIMIT:
        raise ActivationRateLimitError

    db.execute(
        update(AccountActivationToken)
        .where(
            AccountActivationToken.user_id == user.id,
            AccountActivationToken.used_at.is_(None),
            AccountActivationToken.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    token = create_one_time_token()
    expires_at = now + timedelta(hours=settings.ACTIVATION_TOKEN_EXPIRE_HOURS)
    db.add(
        AccountActivationToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=expires_at,
            created_at=now,
        )
    )
    return token, expires_at


def activation_status(
    db: Session,
    user: User,
    *,
    now: datetime | None = None,
) -> tuple[str, datetime | None]:
    if not user.is_active:
        return "DISABLED", None
    if user.password_set_at is not None:
        return "ACTIVE", None

    activation = db.scalar(
        select(AccountActivationToken)
        .where(
            AccountActivationToken.user_id == user.id,
            AccountActivationToken.used_at.is_(None),
            AccountActivationToken.revoked_at.is_(None),
        )
        .order_by(AccountActivationToken.created_at.desc())
        .limit(1)
    )
    if activation is None:
        return "ACTIVATION_EXPIRED", None
    expires_at = _utc(activation.expires_at)
    if expires_at <= (now or datetime.now(timezone.utc)):
        return "ACTIVATION_EXPIRED", expires_at
    return "PENDING_ACTIVATION", expires_at
