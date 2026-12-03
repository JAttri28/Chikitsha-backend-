"""Reissue an activation token for one existing Admin account."""

import sys
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models import AuditLog, User, UserRole
from app.services.account_activation import (
    ActivationNotAvailableError,
    ActivationRateLimitError,
    issue_activation_token,
)


class AdminAccountLookupError(RuntimeError):
    """Raised when the supplied phone does not identify exactly one Admin."""


def _matching_admins(
    db: Session,
    phone: str,
    *,
    lock: bool = False,
) -> list[User]:
    statement = select(User).where(
        User.phone == phone,
        User.role == UserRole.ADMIN,
    )
    if lock:
        statement = statement.with_for_update()
    return list(db.scalars(statement).all())


def reissue_admin_activation(
    db: Session,
    phone: str,
    *,
    expected_admin_id: UUID,
    confirmed: bool,
) -> tuple[str, datetime]:
    if not confirmed:
        raise ValueError("Explicit confirmation is required.")

    try:
        admins = _matching_admins(db, phone, lock=True)
        if len(admins) != 1 or admins[0].id != expected_admin_id:
            raise AdminAccountLookupError(
                "The phone must identify the same single Admin confirmed before issuance."
            )

        admin = admins[0]
        token, expires_at = issue_activation_token(db, admin)
        db.add(
            AuditLog(
                actor_id=None,
                action="REISSUE_ADMIN_ACTIVATION_TOKEN",
                resource_type="user",
                resource_id=str(admin.id),
            )
        )
        db.commit()
        return token, expires_at
    except Exception:
        db.rollback()
        raise


def main() -> int:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print(
            "Run this command interactively in Railway Shell; no token was issued.",
            file=sys.stderr,
        )
        return 2

    phone = input("Existing Admin phone number: ").strip()
    if not phone:
        print("A phone number is required; no token was issued.", file=sys.stderr)
        return 2

    db = SessionLocal()
    try:
        admins = _matching_admins(db, phone)
        if len(admins) != 1:
            db.rollback()
            print(
                "Expected exactly one existing Admin for that phone; no token was issued.",
                file=sys.stderr,
            )
            return 2
        expected_admin_id = admins[0].id
        db.rollback()

        print(
            "This will revoke the Admin's unused activation tokens and issue a replacement."
        )
        confirmation = input("Type REISSUE to continue: ")
        if confirmation != "REISSUE":
            print("Cancelled; no changes were made.")
            return 0

        try:
            token, expires_at = reissue_admin_activation(
                db,
                phone,
                expected_admin_id=expected_admin_id,
                confirmed=True,
            )
        except AdminAccountLookupError as error:
            print(f"{error} No token was issued.", file=sys.stderr)
            return 2
        except ActivationNotAvailableError:
            print(
                "This Admin has already completed activation; no token was issued.",
                file=sys.stderr,
            )
            return 2
        except ActivationRateLimitError:
            print(
                "The activation-token rate limit was reached; no token was issued.",
                file=sys.stderr,
            )
            return 2
        except Exception as error:
            print(
                "Reissue failed "
                f"({type(error).__name__}); the transaction was rolled back.",
                file=sys.stderr,
            )
            return 1

        print(f"Token expires at: {expires_at.isoformat()}")
        print(f"New activation token (shown once): {token}", flush=True)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
