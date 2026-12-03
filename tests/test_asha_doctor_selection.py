from datetime import date, timedelta

from app.core.dependencies import get_current_user
from app.models import Doctor, PatientAccessGrant, User, UserRole
from app.core.security import hash_password
from tests.conftest import make_patient


def authenticate_as(client, user):
    client.app.dependency_overrides[get_current_user] = lambda: user


def test_asha_lists_eligible_doctors_with_facility_details_and_prevents_conflicts(
    api_client, db_session, asha_users
):
    asha_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-DOCTOR-SELECTION",
        full_name="Appointment Patient",
        phone="9777777777",
    )
    admin = User(
        full_name="Granting Admin",
        phone="9888888888",
        password_hash=hash_password("TestPassword123!"),
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
    )
    doctor_user = User(
        full_name="Eligible Doctor",
        phone="9898989898",
        password_hash=hash_password("TestPassword123!"),
        role=UserRole.DOCTOR,
        is_active=True,
        preferred_language="en",
    )
    doctor = Doctor(
        user=doctor_user,
        doctor_code="DOC-SELECTION",
        qualification="MBBS",
        specialization="General Medicine",
        registration_number="REG-SELECTION",
        facility_name="Community Health Centre",
        facility_address="12 Main Road, Village",
        is_verified=True,
    )
    ungranted_user = User(
        full_name="Unassigned Doctor",
        phone="9876543210",
        password_hash=hash_password("TestPassword123!"),
        role=UserRole.DOCTOR,
        is_active=True,
        preferred_language="en",
    )
    ungranted_doctor = Doctor(
        user=ungranted_user,
        doctor_code="DOC-UNGRANTED",
        qualification="MD",
        specialization="Pediatrics",
        registration_number="REG-UNGRANTED",
        facility_name="District Hospital",
        facility_address="45 Hospital Lane, District",
        is_verified=True,
    )
    unverified_user = User(
        full_name="Unverified Doctor",
        phone="9876543211",
        password_hash=hash_password("TestPassword123!"),
        role=UserRole.DOCTOR,
        is_active=True,
        preferred_language="en",
    )
    unverified_doctor = Doctor(
        user=unverified_user,
        doctor_code="DOC-UNVERIFIED",
        qualification="MBBS",
        specialization="Dermatology",
        registration_number="REG-UNVERIFIED",
        is_verified=False,
    )
    db_session.add_all([
        admin,
        doctor_user,
        doctor,
        ungranted_user,
        ungranted_doctor,
        unverified_user,
        unverified_doctor,
    ])
    db_session.flush()
    db_session.add(
        PatientAccessGrant(
            patient_id=patient.id,
            doctor_id=doctor.id,
            granted_by=admin.id,
        )
    )
    db_session.commit()

    authenticate_as(api_client, asha_user)
    doctors = api_client.get(
        "/api/v1/asha/doctors", params={"patient_id": str(patient.id)}
    )
    assert doctors.status_code == 200
    doctor_list = {item["doctor_code"]: item for item in doctors.json()}
    assert set(doctor_list) == {
        "DOC-SELECTION",
        "DOC-UNGRANTED",
        "DOC-UNVERIFIED",
    }
    assert doctor_list["DOC-SELECTION"]["full_name"] == "Eligible Doctor"
    assert doctor_list["DOC-SELECTION"]["specialization"] == "General Medicine"
    assert doctor_list["DOC-SELECTION"]["facility_address"] == "12 Main Road, Village"
    assert doctor_list["DOC-UNGRANTED"]["specialization"] == "Pediatrics"
    assert doctor_list["DOC-UNGRANTED"]["facility_address"] == (
        "45 Hospital Lane, District"
    )
    assert doctor_list["DOC-UNVERIFIED"]["specialization"] == "Dermatology"

    availability = api_client.get(
        f"/api/v1/doctors/{doctor.id}/availability",
        params={"day": (date.today() + timedelta(days=2)).isoformat()},
    )
    assert availability.status_code == 200
    assert availability.json()["duration_minutes"] > 0
