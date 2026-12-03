import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.security import hash_password
from app.models import (
    ASHAWorker,
    Doctor,
    Patient,
    PatientAssignment,
    PatientConsent,
    User,
    UserRole,
)


def authenticate_as(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def make_admin(db: Session, phone: str = "9000000077") -> User:
    admin = User(
        full_name="Platform Admin",
        phone=phone,
        password_hash=hash_password("TestPassword123!"),
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
    )
    db.add(admin)
    db.commit()
    return admin


def test_admin_staff_management_statistics_and_audit_log(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    lgd_location_codes: dict[str, str],
):
    admin = make_admin(db_session)
    authenticate_as(api_client, admin)

    login = api_client.post(
        "/api/v1/auth/login",
        json={"phone": admin.phone, "password": "TestPassword123!"},
    )
    assert login.status_code == 200
    assert login.json()["role"] == "ADMIN"

    doctor = api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Synthetic Doctor",
            "phone": "9000000066",
            "email": "synthetic.doctor@example.test",
            "qualification": "MBBS",
            "specialization": "General Medicine",
            "registration_number": "reg-synthetic-1",
        },
    )
    assert doctor.status_code == 201
    doctor_id = doctor.json()["doctor_id"]
    duplicate_registration = api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Duplicate Registration Doctor",
            "phone": "9000000067",
            "qualification": "MBBS",
            "specialization": "General Medicine",
            "registration_number": "REG-SYNTHETIC-1",
        },
    )
    assert duplicate_registration.status_code == 409

    duplicate_email = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Duplicate Email ASHA",
            "phone": "9000000065",
            "email": "synthetic.doctor@example.test",
            "village": "Village",
            "district": "District",
            "state": "State",
            **lgd_location_codes,
        },
    )
    assert duplicate_email.status_code == 409
    duplicate_email_case = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Duplicate Email Case ASHA",
            "phone": "9000000064",
            "email": "SYNTHETIC.DOCTOR@EXAMPLE.TEST",
            "village": "Village",
            "district": "District",
            "state": "State",
            **lgd_location_codes,
        },
    )
    assert duplicate_email_case.status_code == 409

    worker = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Synthetic ASHA",
            "phone": "9000000055",
            "email": "synthetic.asha@example.test",
            "village": "Village",
            "district": "District",
            "state": "State",
            **lgd_location_codes,
        },
    )
    assert worker.status_code == 201

    verified = api_client.patch(f"/api/v1/admin/doctors/{doctor_id}/verify")
    assert verified.status_code == 200
    assert verified.json()["is_verified"] is True

    users = api_client.get("/api/v1/admin/users", params={"role": "DOCTOR"})
    assert users.status_code == 200
    assert any(user["doctor_profile"]["id"] == doctor_id for user in users.json())
    doctor_user = db_session.query(User).filter(User.phone == "9000000066").one()
    doctor_profile = api_client.get(f"/api/v1/admin/users/{doctor_user.id}")
    assert doctor_profile.status_code == 200
    assert doctor_profile.json()["doctor_profile"]["id"] == doctor_id
    assert doctor_profile.json()["doctor_profile"]["qualification"] == "MBBS"
    assert (
        doctor_profile.json()["doctor_profile"]["specialization"]
        == "General Medicine"
    )
    assert (
        doctor_profile.json()["doctor_profile"]["registration_number"]
        == "reg-synthetic-1"
    )
    assert "password_hash" not in doctor_profile.json()
    assert "refresh_token" not in doctor_profile.json()

    search = api_client.get("/api/v1/admin/users", params={"search": "Synthetic ASHA"})
    assert search.status_code == 200
    assert len(search.json()) == 1
    assert search.json()[0]["asha_profile"]["assigned_patient_count"] == 0

    statistics = api_client.get("/api/v1/admin/statistics")
    assert statistics.status_code == 200
    assert statistics.json()["pending_doctors"] == 0
    assert statistics.json()["verified_doctors"] >= 1
    assert statistics.json()["recent_activity"]

    deactivated = api_client.patch(
        f"/api/v1/admin/users/{admin.id}/status",
        params={"is_active": "false"},
    )
    assert deactivated.status_code == 400

    logs = api_client.get("/api/v1/admin/audit-logs")
    assert logs.status_code == 200
    actions = {entry["action"] for entry in logs.json()}
    assert {"CREATE_DOCTOR", "CREATE_ASHA_WORKER", "VERIFY_DOCTOR"} <= actions

    authenticate_as(api_client, asha_users[0])
    assert api_client.get("/api/v1/admin/statistics").status_code == 403
    assert api_client.get("/api/v1/admin/users").status_code == 403
    assert api_client.patch(
        f"/api/v1/admin/doctors/{doctor_id}/verify"
    ).status_code == 403
    assert api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Unauthorized Doctor",
            "phone": "9000000044",
            "qualification": "MBBS",
            "specialization": "General Medicine",
            "registration_number": "REG-UNAUTHORIZED",
        },
    ).status_code == 403
    assert api_client.get(
        f"/api/v1/admin/users/{doctor_user.id}"
    ).status_code == 403
    assert api_client.patch(
        f"/api/v1/admin/users/{doctor_user.id}",
        json={"full_name": "Unauthorized Update"},
    ).status_code == 403
    assert api_client.get("/api/v1/admin/doctor-access").status_code == 403


def test_admin_profile_management_validation_and_doctor_access(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    lgd_location_codes: dict[str, str],
):
    admin = make_admin(db_session)
    authenticate_as(api_client, admin)

    created = api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Access Doctor",
            "phone": "9000000033",
            "email": "access.doctor@example.test",
            "qualification": "MBBS",
            "specialization": "Family Medicine",
            "registration_number": "REG-ACCESS-1",
        },
    )
    assert created.status_code == 201
    doctor = db_session.get(Doctor, uuid.UUID(created.json()["doctor_id"]))
    doctor_user = db_session.get(User, doctor.user_id)
    assert doctor.is_verified is True
    activation = api_client.post(
        "/api/v1/auth/activate",
        json={
            "token": created.json()["activation_token"],
            "new_password": "AccessDoctorPassword123!",
        },
    )
    assert activation.status_code == 200

    asha_profile = db_session.query(ASHAWorker).filter(
        ASHAWorker.user_id == asha_users[0].id
    ).one()
    patient_user = User(
        full_name="Synthetic Access Patient",
        phone="9000000034",
        password_hash="must-not-be-returned",
        role=UserRole.PATIENT,
        is_active=True,
        preferred_language="en",
    )
    db_session.add(patient_user)
    db_session.flush()
    patient = Patient(
        user_id=patient_user.id,
        patient_code="PAT-ACCESS-1",
        registered_by_id=asha_profile.id,
        address="Synthetic address",
        village="Synthetic village",
        district="Synthetic district",
        state="Synthetic state",
    )
    db_session.add(patient)
    db_session.flush()
    assignment = PatientAssignment(
        patient_id=patient.id,
        asha_worker_id=asha_profile.id,
        is_current=True,
    )
    db_session.add(assignment)
    db_session.commit()

    grant_path = f"/api/v1/admin/patients/{patient.id}/doctor-access"
    grant_body = {"doctor_id": str(doctor.id)}

    consent = PatientConsent(
        patient_id=patient.id,
        consent_type="PATIENT_REGISTRATION",
        status="REVOKED",
        recorded_by=admin.id,
    )
    db_session.add(consent)
    db_session.commit()
    assert api_client.post(grant_path, json=grant_body).status_code == 409

    consent.status = "GRANTED"
    db_session.commit()
    naive_expiry = api_client.post(
        grant_path,
        json={
            **grant_body,
            "expires_at": "2030-01-01T00:00:00",
        },
    )
    assert naive_expiry.status_code == 422
    expired = api_client.post(
        grant_path,
        json={
            **grant_body,
            "expires_at": "2020-01-01T00:00:00+00:00",
        },
    )
    assert expired.status_code == 422
    grant_response = api_client.post(grant_path, json=grant_body)
    assert grant_response.status_code == 201
    assert grant_response.json()["expires_at"] is None
    assert api_client.post(grant_path, json=grant_body).status_code == 409

    grants = api_client.get("/api/v1/admin/doctor-access")
    assert grants.status_code == 200
    assert grants.json()[0]["patient_code"] == "PAT-ACCESS-1"
    assert grants.json()[0]["doctor_name"] == "Access Doctor"
    assert "medical_history" not in grants.json()[0]

    revoked = api_client.delete(
        f"{grant_path}/{grant_response.json()['id']}"
    )
    assert revoked.status_code == 200
    assert api_client.get("/api/v1/admin/doctor-access").json()[0]["revoked_at"]

    update = api_client.patch(
        f"/api/v1/admin/users/{doctor_user.id}",
        json={
            "full_name": "Updated Access Doctor",
            "qualification": "MBBS, MD",
            "specialization": "Women's health & family care",
            "registration_number": "REG-ACCESS-UPDATED",
        },
    )
    assert update.status_code == 200
    assert update.json()["full_name"] == "Updated Access Doctor"
    assert update.json()["doctor_profile"]["qualification"] == "MBBS, MD"
    assert (
        update.json()["doctor_profile"]["specialization"]
        == "Women's health & family care"
    )
    assert (
        update.json()["doctor_profile"]["registration_number"]
        == "REG-ACCESS-UPDATED"
    )
    assert doctor.qualification == "MBBS, MD"
    assert doctor.specialization == "Women's health & family care"
    assert doctor.registration_number == "REG-ACCESS-UPDATED"
    assert api_client.patch(
        f"/api/v1/admin/users/{doctor_user.id}",
        json={"role": "ADMIN"},
    ).status_code == 422
    assert api_client.patch(
        f"/api/v1/admin/users/{doctor_user.id}",
        json={"phone": asha_users[0].phone},
    ).status_code == 409

    deactivated = api_client.patch(
        f"/api/v1/admin/users/{asha_users[0].id}/status",
        params={"is_active": "false"},
    )
    assert deactivated.status_code == 200
    assert deactivated.json()["is_active"] is False
    assert db_session.get(PatientAssignment, assignment.id) is not None

    duplicate_phone = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Duplicate Phone Worker",
            "phone": "9000000033",
            "village": "Village",
            "district": "District",
            "state": "State",
            **lgd_location_codes,
        },
    )
    assert duplicate_phone.status_code == 409
    invalid_phone = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Invalid Phone Worker",
            "phone": "not-a-phone",
            "village": "Village",
            "district": "District",
            "state": "State",
            **lgd_location_codes,
        },
    )
    assert invalid_phone.status_code == 422

    logs = api_client.get("/api/v1/admin/audit-logs")
    assert logs.status_code == 200
    update_log = next(
        log for log in logs.json() if log["action"] == "UPDATE_USER_PROFILE"
    )
    assert update_log["actor_name"] == "Platform Admin"
    assert "metadata_json" not in update_log
    assert "password_hash" not in logs.text
    assert "must-not-be-returned" not in logs.text


def test_doctor_creation_accepts_freeform_details_and_requires_ten_digit_phone(
    api_client: TestClient,
    db_session: Session,
):
    admin = make_admin(db_session)
    authenticate_as(api_client, admin)

    created = api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Dr. Free Form",
            "phone": "9000000301",
            "qualification": "Specialist / Diploma (community medicine)",
            "specialization": "Women's health & family care",
            "registration_number": "Clinic ID: South/Room 2",
            "facility_name": None,
            "facility_address": None,
        },
    )
    assert created.status_code == 201, created.text
    doctor = db_session.query(Doctor).filter(
        Doctor.registration_number == "Clinic ID: South/Room 2"
    ).one()
    doctor_user = db_session.get(User, doctor.user_id)
    profile = api_client.get(f"/api/v1/admin/users/{doctor_user.id}")
    assert profile.status_code == 200
    assert profile.json()["doctor_profile"]["qualification"] == (
        "Specialist / Diploma (community medicine)"
    )
    assert profile.json()["doctor_profile"]["specialization"] == (
        "Women's health & family care"
    )
    assert profile.json()["doctor_profile"]["registration_number"] == (
        "Clinic ID: South/Room 2"
    )
    assert profile.json()["doctor_profile"]["facility_name"] is None
    assert profile.json()["doctor_profile"]["facility_address"] is None

    invalid_phone = api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Doctor Long Phone",
            "phone": "90000003012",
            "qualification": "MBBS",
            "specialization": "General medicine",
            "registration_number": "REG-LONG-PHONE",
        },
    )
    assert invalid_phone.status_code == 422
