from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import (
    get_current_user,
    require_role
)

from app.models.user import User, UserRole
from app.models.platform import NotificationDelivery, NotificationPreference
from app.database.session import get_db
from app.schemas.platform import NotificationPreferenceResponse, NotificationPreferenceUpdate


router = APIRouter(
    prefix="/users",
    tags=["Users"]
)


@router.get("/me")
def get_my_profile(
    current_user: User = Depends(get_current_user)
):

    return {
        "user_id": str(current_user.id),
        "full_name": current_user.full_name,
        "phone": current_user.phone,
        "role": current_user.role.value,
        "preferred_language": current_user.preferred_language
    }


@router.get("/asha-only")
def asha_only(
    current_user: User = Depends(
        require_role(UserRole.ASHA)
    )
):

    return {
        "message": "Welcome ASHA Worker",
        "name": current_user.full_name
    }


@router.get("/me/notification-preferences", response_model=NotificationPreferenceResponse)
def get_notification_preferences(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    preference = db.scalar(
        select(NotificationPreference).where(NotificationPreference.user_id == current_user.id)
    )
    if preference is None:
        preference = NotificationPreference(user_id=current_user.id)
        db.add(preference)
        db.commit()
        db.refresh(preference)
    return preference


@router.put("/me/notification-preferences", response_model=NotificationPreferenceResponse)
def update_notification_preferences(
    data: NotificationPreferenceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    preference = db.scalar(
        select(NotificationPreference).where(NotificationPreference.user_id == current_user.id)
    )
    if preference is None:
        preference = NotificationPreference(user_id=current_user.id)
        db.add(preference)
    for field, value in data.model_dump().items():
        setattr(preference, field, value)
    db.commit()
    db.refresh(preference)
    return preference


@router.get("/me/notification-deliveries")
def list_notification_deliveries(
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return list(
        db.scalars(
            select(NotificationDelivery)
            .where(NotificationDelivery.user_id == current_user.id)
            .order_by(NotificationDelivery.created_at.desc())
            .limit(min(limit, 100))
        )
    )
