from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.services.login_rate_limiter import LoginRateLimiter
from app.services.legacy_account_reconciliation import (
    reconcile_verified_legacy_passwords,
)
from app.models import (
    AccountActivationToken,
    AuditLog,
    Patient,
    RefreshSession,
    User,
    UserRole,
)
from app.schemas.admin import StaffCreate
from bootstrap_admin import create_first_admin


def _authenticate(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def _admin(db: Session) -> User:
    user = User(
        full_name="Workflow Admin",
        phone="9100000001",
        password_hash=hash_password("WorkflowAdminPass123!"),
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
    )
    db.add(user)
    db.commit()
    return user


def _create_asha(
    client: TestClient,
    location_codes: dict[str, str],
    phone: str = "9100000002",
) -> dict:
    response = client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Workflow ASHA",
            "phone": phone,
            "village": "Village",
            "district": "District",
            "state": "State",
            **location_codes,
        },
    )
    assert response.status_code == 201
    return response.json()


def test_admin_creation_requires_admin_and_returns_one_time_token(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    admin = _admin(db_session)
    _authenticate(api_client, admin)

    created = api_client.post(
        "/api/v1/admin/admins",
        json={"full_name": "Additional Admin", "phone": "9100000003"},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["account"]["role"] == "ADMIN"
    assert body["activation"]["token"] == body["activation_token"]
    new_admin = db_session.scalar(
        select(User).where(User.phone == "9100000003")
    )
    assert new_admin is not None
    assert new_admin.password_set_at is None
    stored = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.user_id == new_admin.id
        )
    )
    assert stored.token_hash == hash_token(body["activation_token"])

    _authenticate(api_client, asha_users[0])
    assert api_client.post(
        "/api/v1/admin/admins",
        json={"full_name": "Unauthorized Admin", "phone": "9100000004"},
    ).status_code == 403
    assert api_client.post("/api/v1/auth/register").status_code == 404


def test_first_admin_bootstrap_is_one_time_and_requires_activation(
    db_session: Session,
):
    account_data = StaffCreate(
        full_name="Bootstrap Admin",
        phone="9100000006",
    )
    admin, token, expires_at = create_first_admin(db_session, account_data)

    assert admin.role == UserRole.ADMIN
    assert admin.password_set_at is None
    assert expires_at > admin.created_at
    stored = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.user_id == admin.id
        )
    )
    assert stored.token_hash == hash_token(token)
    try:
        create_first_admin(db_session, account_data)
    except RuntimeError as error:
        assert "only for the first Admin" in str(error)
    else:
        raise AssertionError("A duplicate bootstrap should be rejected.")


def test_enabled_account_cannot_log_in_until_activation_completes(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    lgd_location_codes: dict[str, str],
):
    admin = _admin(db_session)
    _authenticate(api_client, admin)
    created = _create_asha(api_client, lgd_location_codes)
    token = created["activation"]["token"]
    account = db_session.scalar(select(User).where(User.phone == "9100000002"))

    assert account.is_active is True
    assert account.password_set_at is None
    denied = api_client.post(
        "/api/v1/auth/login",
        json={"phone": account.phone, "password": "AnythingHere123!"},
    )
    assert denied.status_code == 403

    activated = api_client.post(
        "/api/v1/auth/activate",
        json={"token": token, "new_password": "WorkflowPassword123!"},
    )
    assert activated.status_code == 200
    db_session.refresh(account)
    assert account.password_set_at is not None
    assert verify_password("WorkflowPassword123!", account.password_hash)
    assert account.password_hash != "WorkflowPassword123!"
    assert api_client.post(
        "/api/v1/auth/activate",
        json={"token": token, "new_password": "WorkflowPassword123!"},
    ).status_code == 400
    assert api_client.post(
        "/api/v1/auth/login",
        json={"phone": account.phone, "password": "WorkflowPassword123!"},
    ).status_code == 200


def test_admin_regeneration_revokes_previous_token_and_is_rate_limited(
    api_client: TestClient,
    db_session: Session,
    monkeypatch,
    lgd_location_codes: dict[str, str],
):
    admin = _admin(db_session)
    _authenticate(api_client, admin)
    monkeypatch.setattr(settings, "ACTIVATION_TOKEN_RATE_LIMIT", 2)

    created = _create_asha(api_client, lgd_location_codes)
    account = db_session.scalar(select(User).where(User.phone == "9100000002"))
    old_token = created["activation"]["token"]
    regenerated = api_client.post(
        f"/api/v1/admin/users/{account.id}/activation"
    )
    assert regenerated.status_code == 200
    new_token = regenerated.json()["activation"]["token"]
    assert new_token != old_token
    previous = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash == hash_token(old_token)
        )
    )
    assert previous.revoked_at is not None
    assert api_client.post(
        "/api/v1/auth/activate",
        json={"token": old_token, "new_password": "WorkflowPassword123!"},
    ).status_code == 400
    assert api_client.post(
        f"/api/v1/admin/users/{account.id}/activation"
    ).status_code == 429
    assert api_client.post(
        "/api/v1/auth/activate",
        json={"token": new_token, "new_password": "WorkflowPassword123!"},
    ).status_code == 200
    assert api_client.post(
        f"/api/v1/admin/users/{account.id}/activation"
    ).status_code == 409


def test_public_resend_does_not_expose_tokens_or_account_existence(
    api_client: TestClient,
    db_session: Session,
    lgd_location_codes: dict[str, str],
):
    admin = _admin(db_session)
    _authenticate(api_client, admin)
    created = _create_asha(api_client, lgd_location_codes)
    account = db_session.scalar(select(User).where(User.phone == "9100000002"))

    resend = api_client.post(
        "/api/v1/auth/activation/resend",
        json={"phone": account.phone},
    )
    unknown = api_client.post(
        "/api/v1/auth/activation/resend",
        json={"phone": "9199999999"},
    )
    assert resend.status_code == unknown.status_code == 200
    assert resend.json() == unknown.json()
    assert "activation_token" not in resend.json()
    previous = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash
            == hash_token(created["activation_token"])
        )
    )
    assert previous.revoked_at is not None


def test_account_status_distinguishes_pending_expired_and_disabled(
    api_client: TestClient,
    db_session: Session,
    lgd_location_codes: dict[str, str],
):
    admin = _admin(db_session)
    _authenticate(api_client, admin)
    created = _create_asha(api_client, lgd_location_codes)
    account = db_session.scalar(select(User).where(User.phone == "9100000002"))
    assert api_client.get(f"/api/v1/admin/users/{account.id}").json()[
        "activation_status"
    ] == "PENDING_ACTIVATION"

    activation = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.user_id == account.id
        )
    )
    activation.expires_at = datetime.now(timezone.utc)
    db_session.commit()
    assert api_client.get(f"/api/v1/admin/users/{account.id}").json()[
        "activation_status"
    ] == "ACTIVATION_EXPIRED"

    account.is_active = False
    db_session.commit()
    assert api_client.get(f"/api/v1/admin/users/{account.id}").json()[
        "activation_status"
    ] == "DISABLED"


def test_in_memory_rate_limit_expires_after_window(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_LOGIN_LIMIT", 2)
    monkeypatch.setattr(settings, "REDIS_LOGIN_WINDOW_SECONDS", 10)
    limiter = LoginRateLimiter()
    limiter._redis_unavailable = True
    start = datetime.now(timezone.utc)

    limiter.record_failure("rate-limit-test", start)
    limiter.record_failure("rate-limit-test", start)
    assert limiter.is_blocked("rate-limit-test", start)
    later = start + timedelta(seconds=11)
    assert not limiter.is_blocked("rate-limit-test", later)
    limiter.record_failure("rate-limit-test", later)
    assert not limiter.is_blocked("rate-limit-test", later)


def test_patient_activation_regeneration_is_limited_to_registering_asha(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    _authenticate(api_client, asha_users[0])
    registration = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Workflow Patient",
            "phone": "9100000005",
            "address": "1 Main Street",
            "village": "Village",
            "district": "District",
            "state": "State",
            "consent_granted": True,
        },
    )
    assert registration.status_code == 201
    body = registration.json()
    assert body["activation"]["token"] == body["activation_token"]
    patient = db_session.scalar(
        select(Patient).where(Patient.patient_code == body["patient_code"])
    )
    _authenticate(api_client, asha_users[1])
    assert api_client.post(
        f"/api/v1/asha/patients/{patient.id}/activation"
    ).status_code == 404

    _authenticate(api_client, asha_users[0])
    regenerated = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/activation"
    )
    assert regenerated.status_code == 200
    assert regenerated.json()["account"]["patient_id"] == str(patient.id)
    assert db_session.scalar(
        select(User).where(User.id == patient.user_id)
    ).password_set_at is None


def test_activation_does_not_reenable_an_admin_disabled_account(
    api_client: TestClient,
    db_session: Session,
    lgd_location_codes: dict[str, str],
):
    admin = _admin(db_session)
    _authenticate(api_client, admin)
    created = _create_asha(api_client, lgd_location_codes)
    account = db_session.scalar(select(User).where(User.phone == "9100000002"))
    account.is_active = False
    db_session.commit()

    activated = api_client.post(
        "/api/v1/auth/activate",
        json={
            "token": created["activation"]["token"],
            "new_password": "WorkflowPassword123!",
        },
    )
    assert activated.status_code == 200
    db_session.refresh(account)
    assert account.password_set_at is not None
    assert account.is_active is False
    assert api_client.post(
        "/api/v1/auth/login",
        json={"phone": account.phone, "password": "WorkflowPassword123!"},
    ).status_code == 403


def test_legacy_reconciliation_requires_verified_password_and_preserves_hash(
    api_client: TestClient,
    db_session: Session,
):
    admin = User(
        full_name="Legacy Admin",
        phone="9100000091",
        password_hash=hash_password("ExistingAdminPassword123!"),
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
        password_set_at=None,
    )
    db_session.add(admin)
    db_session.commit()
    existing_hash = admin.password_hash

    denied_login = api_client.post(
        "/api/v1/auth/login",
        json={
            "phone": admin.phone,
            "password": "ExistingAdminPassword123!",
        },
    )
    assert denied_login.status_code == 403

    wrong_password = False
    try:
        reconcile_verified_legacy_passwords(
            db_session,
            operator=admin,
            credentials_by_phone={admin.phone: "NotTheExistingPassword123!"},
        )
    except ValueError as error:
        wrong_password = "could not be verified" in str(error)
    assert wrong_password
    db_session.refresh(admin)
    assert admin.password_set_at is None
    assert admin.password_hash == existing_hash

    reconciled = reconcile_verified_legacy_passwords(
        db_session,
        operator=admin,
        credentials_by_phone={admin.phone: "ExistingAdminPassword123!"},
    )
    assert reconciled == [admin.phone]
    db_session.refresh(admin)
    assert admin.password_set_at is not None
    assert admin.password_hash == existing_hash
    audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "RECONCILE_LEGACY_PASSWORD",
            AuditLog.resource_id == str(admin.id),
        )
    )
    assert audit is not None
    assert audit.actor_id == admin.id
    assert audit.metadata_json == {
        "method": "verified_existing_password",
        "operator_verified": True,
    }

    login = api_client.post(
        "/api/v1/auth/login",
        json={
            "phone": admin.phone,
            "password": "ExistingAdminPassword123!",
        },
    )
    assert login.status_code == 200
    assert "access_token" in login.json()


def test_active_flag_and_valid_jwt_do_not_bypass_missing_password_marker(
    api_client: TestClient,
    db_session: Session,
):
    legacy_admin = User(
        full_name="Unreconciled Admin",
        phone="9100000092",
        password_hash=hash_password("ExistingAdminPassword123!"),
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
        password_set_at=None,
    )
    db_session.add(legacy_admin)
    db_session.commit()
    token = create_access_token(str(legacy_admin.id), UserRole.ADMIN.value)
    profile = api_client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert profile.status_code == 401
    refresh = "legacy-refresh-token-for-test"
    db_session.add(
        RefreshSession(
            user_id=legacy_admin.id,
            token_hash=hash_token(refresh),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
    )
    db_session.commit()
    assert api_client.post(
        "/api/v1/auth/refresh",
        json={"token": refresh},
    ).status_code == 401

    admin_operator = _admin(db_session)
    _authenticate(api_client, admin_operator)
    changed = api_client.patch(
        f"/api/v1/admin/users/{legacy_admin.id}/status",
        params={"is_active": "true"},
    )
    assert changed.status_code == 200
    assert changed.json()["is_active"] is True
    assert changed.json()["activation_complete"] is False
    assert legacy_admin.password_set_at is None
    assert api_client.post(
        "/api/v1/auth/login",
        json={
            "phone": legacy_admin.phone,
            "password": "ExistingAdminPassword123!",
        },
    ).status_code == 403


def test_legacy_account_can_complete_approved_password_recovery(
    api_client: TestClient,
    db_session: Session,
):
    account = User(
        full_name="Legacy Recovery Admin",
        phone="9100000093",
        password_hash=hash_password("UnknownOldPassword123!"),
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
        password_set_at=None,
    )
    db_session.add(account)
    db_session.commit()

    requested = api_client.post(
        "/api/v1/auth/password-reset/request",
        json={"phone": account.phone},
    )
    assert requested.status_code == 200
    recovery_token = requested.json()["reset_token"]
    recovered = api_client.post(
        "/api/v1/auth/password-reset/confirm",
        json={
            "token": recovery_token,
            "new_password": "ApprovedRecoveryPassword123!",
        },
    )
    assert recovered.status_code == 200
    db_session.refresh(account)
    assert account.password_set_at is not None
    assert verify_password(
        "ApprovedRecoveryPassword123!", account.password_hash
    )
    audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "COMPLETE_PASSWORD_RECOVERY",
            AuditLog.resource_id == str(account.id),
        )
    )
    assert audit is not None
    assert audit.metadata_json == {"legacy_account": True}
