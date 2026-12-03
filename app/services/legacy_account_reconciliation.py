"""Explicit reconciliation for legacy accounts with verified passwords."""

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import verify_password
from app.models.platform import AuditLog
from app.models.user import User, UserRole


def reconcile_verified_legacy_passwords(
    db: Session,
    *,
    operator: User,
    credentials_by_phone: dict[str, str],
) -> list[str]:
    if operator.role != UserRole.ADMIN or not operator.is_active:
        raise ValueError("The reconciliation operator must be an active Admin.")
    if not credentials_by_phone:
        raise ValueError("At least one explicit account phone number is required.")

    users = list(
        db.scalars(
            select(User)
            .where(User.phone.in_(credentials_by_phone))
            .order_by(User.phone)
            .with_for_update()
        )
    )
    users_by_phone = {user.phone: user for user in users}
    missing_phones = credentials_by_phone.keys() - users_by_phone.keys()
    if missing_phones:
        raise ValueError("One or more explicitly requested accounts were not found.")

    now = datetime.now(timezone.utc)
    reconciled: list[str] = []
    try:
        for phone, password in credentials_by_phone.items():
            user = users_by_phone[phone]
            if user.password_set_at is not None:
                raise ValueError(
                    "One or more requested accounts are already reconciled; no changes were committed."
                )
            if not verify_password(password, user.password_hash):
                raise ValueError(
                    "An existing password could not be verified; no changes were committed."
                )

        for phone in credentials_by_phone:
            user = users_by_phone[phone]
            user.password_set_at = now
            db.add(
                AuditLog(
                    actor_id=operator.id,
                    action="RECONCILE_LEGACY_PASSWORD",
                    resource_type="user",
                    resource_id=str(user.id),
                    metadata_json={
                        "method": "verified_existing_password",
                        "operator_verified": True,
                    },
                )
            )
            reconciled.append(user.phone)
        db.commit()
        return reconciled
    except Exception:
        db.rollback()
        raise


def require_active_admin_operator(
    db: Session,
    *,
    phone: str,
    password: str,
) -> User:
    operator = db.scalar(
        select(User).where(User.phone == phone).with_for_update()
    )
    if (
        operator is None
        or operator.role != UserRole.ADMIN
        or not operator.is_active
        or not verify_password(password, operator.password_hash)
    ):
        raise ValueError("Unable to verify an active Admin operator.")
    return operator
