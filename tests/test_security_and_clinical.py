from datetime import datetime, time, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.security import hash_password
from app.models import Doctor, Notification, User, UserRole
from tests.conftest import make_patient


def authenticate_as(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def make_user(db: Session, name: str, phone: str, role: UserRole, active: bool = True) -> User:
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


def test_activation_and_refresh_rotation(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    authenticate_as(api_client, first_user)
    registration = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Activation Patient",
            "phone": "9112345678",
            "address": "1 Main Street",
            "village": "Village",
            "district": "District",
            "state": "State",
            "consent_granted": True,
        },
    )
    assert registration.status_code == 201
    activation_token = registration.json()["activation_token"]

    activation = api_client.post(
        "/api/v1/auth/activate",
        json={"token": activation_token, "new_password": "NewPassword123!"},
    )
    assert activation.status_code == 200
    assert api_client.post(
        "/api/v1/auth/activate",
        json={"token": activation_token, "new_password": "NewPassword123!"},
    ).status_code == 400

    login = api_client.post(
        "/api/v1/auth/login",
        json={"phone": "9112345678", "password": "NewPassword123!"},
    )
    assert login.status_code == 200
    old_refresh = login.json()["refresh_token"]
    rotated = api_client.post("/api/v1/auth/refresh", json={"token": old_refresh})
    assert rotated.status_code == 200
    assert api_client.post("/api/v1/auth/refresh", json={"token": old_refresh}).status_code == 401


def test_cross_role_and_patient_isolation(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, second_user = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-ISO",
        full_name="Isolated Patient",
        phone="9222222223",
    )
    authenticate_as(api_client, second_user)
    assert api_client.get(f"/api/v1/asha/patients/{patient.id}").status_code == 404
    assert api_client.get("/api/v1/admin/statistics").status_code == 403

    patient_user = db_session.query(User).filter(User.id == patient.user_id).one()
    authenticate_as(api_client, patient_user)
    assert api_client.get("/api/v1/asha/patients").status_code == 403
    assert api_client.get(f"/api/v1/patients/{patient.id}/vitals").status_code == 200


def test_doctor_grant_appointment_and_prescription_restrictions(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-CLINICAL",
        full_name="Clinical Patient",
        phone="9333333334",
    )
    admin = make_user(db_session, "Admin", "9000000099", UserRole.ADMIN)
    doctor_user = make_user(db_session, "Doctor", "9000000088", UserRole.DOCTOR)
    doctor = Doctor(
        user_id=doctor_user.id,
        doctor_code="DOC-TEST",
        qualification="MBBS",
        specialization="General Medicine",
        registration_number="REG-TEST",
        is_verified=True,
    )
    db_session.add(doctor)
    db_session.commit()

    authenticate_as(api_client, doctor_user)
    assert api_client.get(f"/api/v1/doctors/patients").status_code == 200
    assert api_client.get(f"/api/v1/doctors/patients/{patient.id}").status_code == 404
    assert api_client.get(f"/api/v1/patients/{patient.id}/vitals").status_code == 404

    authenticate_as(api_client, admin)
    grant = api_client.post(
        f"/api/v1/admin/patients/{patient.id}/doctor-access",
        json={"doctor_id": str(doctor.id)},
    )
    assert grant.status_code == 201

    authenticate_as(api_client, doctor_user)
    profile = api_client.get(f"/api/v1/doctors/patients/{patient.id}")
    assert profile.status_code == 200
    assert profile.json()["full_name"] == "Clinical Patient"

    authenticate_as(api_client, first_user)
    appointment = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/appointments",
        json={
            "doctor_id": str(doctor.id),
            "scheduled_at": datetime.combine(
                datetime.now(timezone.utc).date() + timedelta(days=1),
                time(hour=10),
                tzinfo=timezone.utc,
            ).isoformat(),
            "reason": "Clinical appointment",
        },
    )
    assert appointment.status_code == 201
    appointment_id = appointment.json()["id"]

    authenticate_as(api_client, doctor_user)
    status_update = api_client.patch(
        f"/api/v1/doctors/appointments/{appointment_id}/status",
        json={"status": "CONFIRMED"},
    )
    assert status_update.status_code == 200
    assert status_update.json()["status"] == "CONFIRMED"
    assert api_client.patch(
        f"/api/v1/doctors/appointments/{appointment_id}/status",
        json={"status": "NOT_A_STATUS"},
    ).status_code == 422

    consultation = api_client.post(
        f"/api/v1/doctors/appointments/{appointment_id}/consultation",
        json={"diagnosis": "Stable", "treatment_plan": "Continue monitoring"},
    )
    assert consultation.status_code == 201
    prescription = api_client.post(
        f"/api/v1/doctors/consultations/{consultation.json()['id']}/prescription",
        json={"items": [{"medicine_name": "Medicine", "dosage": "10 mg", "frequency": "Once daily", "duration": "7 days"}]},
    )
    assert prescription.status_code == 201
    finalize = api_client.post(f"/api/v1/doctors/prescriptions/{prescription.json()['id']}/finalize")
    assert finalize.status_code == 200
    assert api_client.post(f"/api/v1/doctors/prescriptions/{prescription.json()['id']}/finalize").status_code == 409


def test_patient_dashboard_is_self_scoped_and_exposes_only_finalized_records(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-SELF",
        full_name="Self Scoped Patient",
        phone="9444444444",
    )
    other_patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-OTHER",
        full_name="Other Patient",
        phone="9555555555",
    )
    patient_user = db_session.query(User).filter(User.id == patient.user_id).one()
    db_session.add(Notification(
        user_id=patient_user.id,
        notification_type="TEST",
        title="Test notification",
        body="Synthetic notification",
    ))
    db_session.commit()

    authenticate_as(api_client, patient_user)
    profile = api_client.get("/api/v1/patients/me/profile")
    assert profile.status_code == 200
    assert profile.json()["id"] == str(patient.id)
    assert api_client.get("/api/v1/patients/me/dashboard").status_code == 200
    assert api_client.get("/api/v1/patients/me/appointments").status_code == 200
    assert api_client.get("/api/v1/patients/me/prescriptions").json() == []
    assert api_client.get(f"/api/v1/patients/{patient.id}/vitals").status_code == 200
    assert api_client.get(f"/api/v1/patients/{other_patient.id}/vitals").status_code == 404

    notifications = api_client.get("/api/v1/patients/me/notifications")
    assert notifications.status_code == 200
    notification_id = notifications.json()[0]["id"]
    marked = api_client.patch(
        f"/api/v1/patients/me/notifications/{notification_id}/read"
    )
    assert marked.status_code == 200
    assert marked.json()["is_read"] is True
