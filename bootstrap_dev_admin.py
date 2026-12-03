"""Create a pending development Admin using the standard activation workflow."""

import os

from app.core.config import settings
from app.database.session import SessionLocal
from app.schemas.admin import StaffCreate
from bootstrap_admin import create_first_admin


def main() -> None:
    if settings.APP_ENV not in {"development", "test"}:
        raise RuntimeError(
            "Development Admin bootstrap requires APP_ENV=development or APP_ENV=test"
        )

    account_data = StaffCreate(
        full_name=os.getenv("DEV_ADMIN_NAME") or input("Development Admin name: "),
        phone=os.getenv("DEV_ADMIN_PHONE") or input("Development Admin phone: "),
        email=os.getenv("DEV_ADMIN_EMAIL") or None,
    )
    db = SessionLocal()
    try:
        user, token, expires_at = create_first_admin(db, account_data)
        print(f"Development Admin account created for {user.full_name}.")
        print(f"Activation token (shown once): {token}")
        print(f"Token expires at: {expires_at.isoformat()}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
