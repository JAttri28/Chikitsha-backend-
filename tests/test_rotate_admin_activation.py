from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token
from app.models import AccountActivationToken, AuditLog, User, UserRole
from app.services.account_activation import issue_activation_token
from rotate_admin_activation import (
    AdminAccountLookupError,
    reissue_admin_activation,
)


def _admin(db: Session) -> User:
    admin = User(
        full_name="Initial Admin",
        phone="9100000099",
        password_hash="existing-password-hash",
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
        password_set_at=None,
    )
    db.add(admin)
    db.commit()
    return admin


def test_reissue_revokes_prior_token_and_preserves_admin(
    db_session: Session,
):
    admin = _admin(db_session)
    original_id = admin.id
    original_password_hash = admin.password_hash
    old_token, _ = issue_activation_token(db_session, admin)
    db_session.commit()

    new_token, expires_at = reissue_admin_activation(
        db_session,
        admin.phone,
        expected_admin_id=admin.id,
        confirmed=True,
    )

    db_session.refresh(admin)
    old_record = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash == hash_token(old_token)
        )
    )
    new_record = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash == hash_token(new_token)
        )
    )
    audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "REISSUE_ADMIN_ACTIVATION_TOKEN",
            AuditLog.resource_id == str(admin.id),
        )
    )

    assert old_record is not None and old_record.revoked_at is not None
    assert new_record is not None
    assert new_record.token_hash != new_token
    assert new_record.revoked_at is None
    stored_expiration = new_record.expires_at
    if stored_expiration.tzinfo is None:
        stored_expiration = stored_expiration.replace(tzinfo=timezone.utc)
    assert stored_expiration == expires_at
    assert expires_at > datetime.now(timezone.utc)
    assert admin.id == original_id
    assert admin.phone == "9100000099"
    assert admin.role == UserRole.ADMIN
    assert admin.is_active is True
    assert admin.password_hash == original_password_hash
    assert admin.password_set_at is None
    assert audit is not None


def test_reissue_requires_confirmation_and_exact_admin_match(
    db_session: Session,
):
    admin = _admin(db_session)
    old_token, _ = issue_activation_token(db_session, admin)
    db_session.commit()

    with pytest.raises(ValueError, match="Explicit confirmation"):
        reissue_admin_activation(
            db_session,
            admin.phone,
            expected_admin_id=admin.id,
            confirmed=False,
        )

    with pytest.raises(AdminAccountLookupError):
        reissue_admin_activation(
            db_session,
            "9100000000",
            expected_admin_id=admin.id,
            confirmed=True,
        )

    db_session.refresh(admin)
    old_record = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash == hash_token(old_token)
        )
    )
    assert old_record is not None and old_record.revoked_at is None
    assert db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "REISSUE_ADMIN_ACTIVATION_TOKEN"
        )
    ) is None


def test_ambiguous_admin_lookup_stops_without_changes(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
):
    admin = _admin(db_session)
    old_token, _ = issue_activation_token(db_session, admin)
    db_session.commit()

    with monkeypatch.context() as patch:
        patch.setattr(
            "rotate_admin_activation._matching_admins",
            lambda db, phone, lock=False: [admin, admin],
        )
        with pytest.raises(AdminAccountLookupError):
            reissue_admin_activation(
                db_session,
                admin.phone,
                expected_admin_id=admin.id,
                confirmed=True,
            )

    old_record = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash == hash_token(old_token)
        )
    )
    assert old_record is not None and old_record.revoked_at is None
    assert db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "REISSUE_ADMIN_ACTIVATION_TOKEN"
        )
    ) is None


def test_commit_failure_rolls_back_old_token_revocation(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
):
    admin = _admin(db_session)
    old_token, _ = issue_activation_token(db_session, admin)
    db_session.commit()
    original_commit = db_session.commit

    def fail_commit() -> None:
        raise RuntimeError("commit failed")

    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="commit failed"):
            reissue_admin_activation(
                db_session,
                admin.phone,
                expected_admin_id=admin.id,
                confirmed=True,
            )

    assert db_session.commit == original_commit
    old_record = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash == hash_token(old_token)
        )
    )
    assert old_record is not None and old_record.revoked_at is None
    assert db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.user_id == admin.id,
            AccountActivationToken.revoked_at.is_(None),
        )
    ).token_hash == hash_token(old_token)
