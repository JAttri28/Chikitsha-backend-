from datetime import datetime, time, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.security import hash_password, hash_token
from app.models import (
    AccountActivationToken,
    Doctor,
    MedicalReport,
    PatientAccessGrant,
    PasswordResetToken,
    User,
    UserRole,
    VitalRecord,
)
from tests.conftest import make_patient


def authenticate_as(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def make_user(
    db: Session,
    name: str,
    phone: str,
    role: UserRole,
    *,
    active: bool = True,
) -> User:
    user = User(
        full_name=name,
        phone=phone,
        password_hash=hash_password("TestPassword123!"),
        role=role,
        is_active=active,
        preferred_language="en",
    )
    db.add(user)
    db.flush()
    return user


def make_doctor(
    db: Session,
    *,
    phone: str,
    active: bool = True,
    verified: bool = True,
) -> tuple[User, Doctor]:
    user = make_user(db, "Test Doctor", phone, UserRole.DOCTOR, active=active)
    doctor = Doctor(
        user_id=user.id,
        doctor_code=f"DOC-{phone}",
        qualification="MBBS",
        specialization="General Medicine",
        registration_number=f"REG-{phone}",
        is_verified=verified,
    )
    db.add(doctor)
    db.flush()
    return user, doctor


def grant_access(db: Session, patient_id, doctor_id, admin_id, **kwargs) -> PatientAccessGrant:
    grant = PatientAccessGrant(
        patient_id=patient_id,
        doctor_id=doctor_id,
        granted_by=admin_id,
        **kwargs,
    )
    db.add(grant)
    db.commit()
    db.refresh(grant)
    return grant


def test_password_reset_token_is_not_exposed_in_production(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "TOKEN_DELIVERY_MODE", "provider")
    monkeypatch.setattr(settings, "ENABLE_DEV_TOKEN_EXPOSURE", False)

    response = api_client.post(
        "/api/v1/auth/password-reset/request",
        json={"phone": asha_users[0].phone},
    )

    assert response.status_code == 200
    assert "reset_token" not in response.json()
    stored = db_session.scalar(
        select(PasswordResetToken).where(PasswordResetToken.user_id == asha_users[0].id)
    )
    assert stored is not None
    assert len(stored.token_hash) == 64


def test_authorized_creator_receives_hashed_activation_token_in_production(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "TOKEN_DELIVERY_MODE", "provider")
    monkeypatch.setattr(settings, "ENABLE_DEV_TOKEN_EXPOSURE", False)
    authenticate_as(api_client, asha_users[0])

    response = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Production Token Patient",
            "phone": "9111111122",
            "address": "1 Main Street",
            "village": "Village",
            "district": "District",
            "state": "State",
            "consent_granted": True,
        },
    )

    assert response.status_code == 201
    activation_token = response.json()["activation"]["token"]
    assert response.json()["activation_token"] == activation_token
    stored = db_session.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.user_id
            == db_session.scalar(select(User).where(User.phone == "9111111122")).id
        )
    )
    assert stored is not None
    assert stored.token_hash == hash_token(activation_token)
    assert activation_token != stored.token_hash


def test_expired_activation_token_is_rejected(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    user = make_user(db_session, "Expired Patient", "9111111133", UserRole.PATIENT, active=False)
    token = "expired-activation-token-value"
    db_session.add(
        AccountActivationToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    db_session.commit()

    response = api_client.post(
        "/api/v1/auth/activate",
        json={"token": token, "new_password": "NewPassword123!"},
    )
    assert response.status_code == 400


def test_doctor_verification_is_not_required_but_disabled_accounts_are_blocked(
    api_client: TestClient,
    db_session: Session,
):
    unverified_user, _ = make_doctor(db_session, phone="9111111144", verified=False)
    inactive_user, _ = make_doctor(db_session, phone="9111111155", active=False)
    db_session.commit()

    authenticate_as(api_client, unverified_user)
    assert api_client.get("/api/v1/doctors/appointments").status_code == 200
    assert api_client.get("/api/v1/doctors/patients").status_code == 200

    authenticate_as(api_client, inactive_user)
    assert api_client.get("/api/v1/doctors/appointments").status_code == 403


def test_active_grant_allows_access_and_expired_grant_denies_access(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    patient = make_patient(
        db_session,
        asha_user=asha_users[0],
        patient_code="PAT-GRANT",
        full_name="Grant Patient",
        phone="9111111166",
    )
    admin = make_user(db_session, "Admin", "9111111177", UserRole.ADMIN)
    doctor_user, doctor = make_doctor(db_session, phone="9111111188")
    db_session.commit()
    grant = grant_access(db_session, patient.id, doctor.id, admin.id)

    authenticate_as(api_client, doctor_user)
    assert api_client.get(f"/api/v1/patients/{patient.id}/vitals").status_code == 200

    grant.revoked_at = None
    grant.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    assert api_client.get(f"/api/v1/patients/{patient.id}/vitals").status_code == 404


def test_revoked_grant_denies_access_and_only_admin_can_revoke(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    patient = make_patient(
        db_session,
        asha_user=asha_users[0],
        patient_code="PAT-REVOKE",
        full_name="Revoke Patient",
        phone="9111111199",
    )
    admin = make_user(db_session, "Admin", "9111111200", UserRole.ADMIN)
    doctor_user, doctor = make_doctor(db_session, phone="9111111211")
    db_session.commit()
    grant = grant_access(db_session, patient.id, doctor.id, admin.id)

    authenticate_as(api_client, asha_users[0])
    assert api_client.delete(
        f"/api/v1/admin/patients/{patient.id}/doctor-access/{grant.id}"
    ).status_code == 403

    authenticate_as(api_client, admin)
    revoke = api_client.delete(
        f"/api/v1/admin/patients/{patient.id}/doctor-access/{grant.id}"
    )
    assert revoke.status_code == 200

    authenticate_as(api_client, doctor_user)
    assert api_client.get(f"/api/v1/patients/{patient.id}/vitals").status_code == 404


def test_appointment_grants_doctor_access_to_patient_records_with_expired_grant(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    asha_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-APPOINTMENT-ACCESS",
        full_name="Appointment Access Patient",
        phone="9111111244",
    )
    admin = make_user(db_session, "Admin", "9111111255", UserRole.ADMIN)
    doctor_user, doctor = make_doctor(db_session, phone="9111111266")
    db_session.add(
        PatientAccessGrant(
            patient_id=patient.id,
            doctor_id=doctor.id,
            granted_by=admin.id,
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
    )
    db_session.add_all(
        [
            VitalRecord(
                patient_id=patient.id,
                recorded_by=asha_user.id,
                pulse_rate=84,
            ),
            MedicalReport(
                patient_id=patient.id,
                uploaded_by=asha_user.id,
                file_name="lab-result.pdf",
                storage_key="appointment-access-report.pdf",
                content_type="application/pdf",
                size_bytes=128,
                checksum="synthetic-checksum",
            ),
        ]
    )
    db_session.commit()

    authenticate_as(api_client, asha_user)
    scheduled = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/appointments",
        json={
            "doctor_id": str(doctor.id),
            "scheduled_at": (
                datetime.combine(
                    datetime.now(timezone.utc).date() + timedelta(days=1),
                    time(hour=10),
                    tzinfo=timezone.utc,
                )
            ).isoformat(),
            "reason": "Patient check-up",
        },
    )
    assert scheduled.status_code == 201, scheduled.text
    appointment_id = scheduled.json()["id"]

    authenticate_as(api_client, doctor_user)
    assert str(patient.id) in [
        item["id"]
        for item in api_client.get("/api/v1/doctors/patients").json()
    ]
    assert api_client.get(
        f"/api/v1/doctors/patients/{patient.id}"
    ).json()["full_name"] == "Appointment Access Patient"
    for endpoint in (
        "vitals",
        "medical-history",
        "allergies",
        "medications",
        "reports",
    ):
        assert api_client.get(
            f"/api/v1/patients/{patient.id}/{endpoint}"
        ).status_code == 200
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/vitals"
    ).json()[0]["pulse_rate"] == 84
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/reports"
    ).json()[0]["file_name"] == "lab-result.pdf"
    assert api_client.get(
        f"/api/v1/doctors/patients/{patient.id}/treatment-history"
    ).status_code == 200
    assert api_client.get(
        f"/api/v1/doctors/appointments/{appointment_id}"
    ).status_code == 200


def test_patient_can_access_only_own_records(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    own_patient = make_patient(
        db_session,
        asha_user=asha_users[0],
        patient_code="PAT-OWN",
        full_name="Own Patient",
        phone="9111111222",
    )
    other_patient = make_patient(
        db_session,
        asha_user=asha_users[0],
        patient_code="PAT-OTHER",
        full_name="Other Patient",
        phone="9111111233",
    )
    patient_user = db_session.get(User, own_patient.user_id)
    authenticate_as(api_client, patient_user)

    assert api_client.get(f"/api/v1/patients/{own_patient.id}/vitals").status_code == 200
    assert api_client.get(f"/api/v1/patients/{other_patient.id}/vitals").status_code == 404
