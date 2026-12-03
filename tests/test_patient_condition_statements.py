from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.security import hash_password
from app.models import (
    Doctor,
    PatientAccessGrant,
    User,
    UserRole,
)
from tests.conftest import make_patient


def authenticate_as(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def test_patient_description_and_care_team_translation_access(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    asha_user, other_asha = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-SPEECH",
        full_name="Speech Patient",
        phone="9444444445",
    )
    patient_user = db_session.get(User, patient.user_id)
    assert patient_user is not None

    authenticate_as(api_client, patient_user)
    created = api_client.post(
        "/api/v1/patients/me/condition-statements",
        json={
            "text": "  எனக்கு தலைவலி உள்ளது  ",
            "source_language": "ta",
            "english_fallback": "I have a headache.",
        },
    )
    assert created.status_code == 201
    statement = created.json()
    assert statement["text"] == "எனக்கு தலைவலி உள்ளது"
    assert statement["translations"] == {"en": "I have a headache."}
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/condition-statements"
    ).json()[0]["id"] == statement["id"]
    assert api_client.patch(
        f"/api/v1/patients/{patient.id}/condition-statements/{statement['id']}/translations",
        json={"translations": {"hi": "मुझे सिरदर्द है"}},
    ).status_code == 403

    authenticate_as(api_client, other_asha)
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/condition-statements"
    ).status_code == 404

    authenticate_as(api_client, asha_user)
    translated = api_client.patch(
        f"/api/v1/patients/{patient.id}/condition-statements/{statement['id']}/translations",
        json={"translations": {"hi": "मुझे सिरदर्द है", "ta": "எனக்கு தலைவலி உள்ளது"}},
    )
    assert translated.status_code == 200
    assert translated.json()["translations"] == {
        "en": "I have a headache.",
        "hi": "मुझे सिरदर्द है",
        "ta": "எனக்கு தலைவலி உள்ளது",
    }

    doctor_user = User(
        full_name="Condition Doctor",
        phone="9000000087",
        password_hash=hash_password("TestPassword123!"),
        role=UserRole.DOCTOR,
        is_active=True,
        password_set_at=datetime.now(timezone.utc),
        preferred_language="en",
    )
    db_session.add(doctor_user)
    db_session.flush()
    doctor = Doctor(
        user_id=doctor_user.id,
        doctor_code="DOC-SPEECH",
        qualification="MBBS",
        specialization="General Medicine",
        registration_number="REG-SPEECH",
        is_verified=True,
    )
    db_session.add(doctor)
    db_session.flush()
    db_session.add(
        PatientAccessGrant(
            patient_id=patient.id,
            doctor_id=doctor.id,
            granted_by=asha_user.id,
        )
    )
    db_session.commit()

    authenticate_as(api_client, doctor_user)
    doctor_records = api_client.get(
        f"/api/v1/patients/{patient.id}/condition-statements"
    )
    assert doctor_records.status_code == 200
    assert doctor_records.json()[0]["translations"]["hi"] == "मुझे सिरदर्द है"

    invalid_translation = api_client.patch(
        f"/api/v1/patients/{patient.id}/condition-statements/{statement['id']}/translations",
        json={"translations": {"fr": "Je suis malade"}},
    )
    assert invalid_translation.status_code == 422
