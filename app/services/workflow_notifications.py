from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Notification, NotificationPreference


def create_notification_once(
    db: Session,
    *,
    user_id: UUID,
    notification_type: str,
    title: str,
    body: str,
    source_id: str,
) -> Notification | None:
    preference = db.scalar(
        select(NotificationPreference).where(
            NotificationPreference.user_id == user_id
        )
    )
    if preference is not None and not preference.in_app_enabled:
        return None

    existing = db.scalar(
        select(Notification.id).where(
            Notification.user_id == user_id,
            Notification.notification_type == notification_type,
            Notification.source_id == source_id,
        )
    )
    if existing is not None:
        return None

    notification = Notification(
        user_id=user_id,
        notification_type=notification_type,
        source_id=source_id,
        title=title,
        body=body,
    )
    try:
        with db.begin_nested():
            db.add(notification)
            db.flush()
    except IntegrityError:
        return None
    return notification
