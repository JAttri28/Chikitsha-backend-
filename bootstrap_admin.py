"""Create the first administrator and print its one-time activation token."""

import os
from datetime import datetime

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.core.security import create_one_time_token, hash_password
from app.database.session import SessionLocal
from app.models import AccountActivationToken, AuditLog, User, UserRole
from app.schemas.admin import StaffCreate
from app.services.account_activation import issue_activation_token


def _required_value(environment_name: str, prompt: str) -> str:
    value = os.getenv(environment_name)
    if value is None:
        value = input(prompt)
    return value.strip()


def create_first_admin(
    db: Session,
    account_data: StaffCreate,
) -> tuple[User, str, datetime]:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(675475128302)"))
    if db.scalar(
        select(func.count()).select_from(User).where(User.role == UserRole.ADMIN)
    ):
        raise RuntimeError(
            "An administrator already exists; bootstrap is only for the first Admin."
        )
    identity_filters = [User.phone == account_data.phone]
    if account_data.email is not None:
        identity_filters.append(func.lower(User.email) == account_data.email.lower())
    existing_identity = db.scalar(select(User).where(or_(*identity_filters)))
    if existing_identity is not None:
        raise RuntimeError("The supplied phone number or email is already registered.")

    user = User(
        full_name=account_data.full_name,
        phone=account_data.phone,
        email=account_data.email,
        password_hash=hash_password(create_one_time_token()),
        role=UserRole.ADMIN,
        is_active=True,
        password_set_at=None,
    )
    db.add(user)
    db.flush()
    token, expires_at = issue_activation_token(db, user)
    db.add(
        AuditLog(
            actor_id=None,
            action="BOOTSTRAP_ADMIN",
            resource_type="user",
            resource_id=str(user.id),
        )
    )
    db.commit()
    return user, token, expires_at


def main() -> None:
    account_data = StaffCreate(
        full_name=_required_value("BOOTSTRAP_ADMIN_NAME", "Initial Admin full name: "),
        phone=_required_value("BOOTSTRAP_ADMIN_PHONE", "Initial Admin phone: "),
        email=os.getenv("BOOTSTRAP_ADMIN_EMAIL") or None,
    )
    db = SessionLocal()
    try:
        user, token, expires_at = create_first_admin(db, account_data)
        print(f"Initial Admin account created for {user.full_name} ({user.phone}).")
        print(f"Activation token (shown once): {token}")
        print(f"Token expires at: {expires_at.isoformat()}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
