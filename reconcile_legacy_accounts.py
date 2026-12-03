"""Reconcile explicitly named legacy accounts after live password verification."""

import argparse
import getpass

from sqlalchemy import select

from app.database.session import SessionLocal
from app.models.user import User
from app.services.legacy_account_reconciliation import (
    reconcile_verified_legacy_passwords,
    require_active_admin_operator,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Mark only explicitly listed accounts as password-configured, "
            "after verifying their existing passwords."
        )
    )
    parser.add_argument(
        "--phone",
        action="append",
        required=True,
        help="Target account phone number; repeat once for each account.",
    )
    parser.add_argument(
        "--operator-phone",
        required=True,
        help="Phone number of the active Admin authorizing reconciliation.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    phones = [phone.strip() for phone in args.phone]
    if any(not phone for phone in phones) or len(set(phones)) != len(phones):
        raise SystemExit("Target phone numbers must be non-empty and unique.")

    db = SessionLocal()
    try:
        targets = list(
            db.scalars(select(User).where(User.phone.in_(phones)))
        )
        target_by_phone = {user.phone: user for user in targets}
        if target_by_phone.keys() != set(phones):
            raise SystemExit("One or more requested accounts were not found.")
        if any(user.password_set_at is not None for user in targets):
            raise SystemExit("One or more requested accounts are already reconciled.")

        print("Accounts selected for legacy password verification:")
        for user in targets:
            print(f"- {user.full_name} | {user.role.value} | {user.phone}")

        operator_password = getpass.getpass("Active Admin operator password: ")
        operator = require_active_admin_operator(
            db,
            phone=args.operator_phone.strip(),
            password=operator_password,
        )

        credentials: dict[str, str] = {}
        for phone in phones:
            if phone == operator.phone:
                credentials[phone] = operator_password
            else:
                credentials[phone] = getpass.getpass(
                    f"Verify existing password for {phone}: "
                )

        confirmation = input(
            f"Type RECONCILE {len(phones)} LEGACY ACCOUNTS to continue: "
        )
        if confirmation != f"RECONCILE {len(phones)} LEGACY ACCOUNTS":
            raise SystemExit("Confirmation did not match; no accounts were changed.")

        updated = reconcile_verified_legacy_passwords(
            db,
            operator=operator,
            credentials_by_phone=credentials,
        )
        print(f"Reconciled {len(updated)} account(s) after password verification.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
