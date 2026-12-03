from tests.conftest import make_patient

from app.core.dependencies import get_current_user


def authenticate_as(client, user):
    client.app.dependency_overrides[get_current_user] = lambda: user


def test_asha_patient_registration_update_and_vitals(api_client, db_session, asha_users):
    asha_user, _ = asha_users
    authenticate_as(api_client, asha_user)

    registration = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Workflow Patient",
            "phone": "9444444444",
            "address": "1 Workflow Street",
            "village": "Village",
            "district": "District",
            "state": "State",
            "consent_granted": True,
        },
    )
    assert registration.status_code == 201
    patient_id = registration.json()["id"]

    listing = api_client.get("/api/v1/asha/patients?page=1&page_size=20")
    assert listing.status_code == 200
    assert any(str(item["id"]) == patient_id for item in listing.json()["items"])

    update = api_client.patch(
        f"/api/v1/asha/patients/{patient_id}",
        json={"address": "2 Updated Workflow Street"},
    )
    assert update.status_code == 200
    assert update.json()["address"] == "2 Updated Workflow Street"

    vitals = api_client.post(
        f"/api/v1/asha/patients/{patient_id}/vitals",
        json={"temperature_c": 36.7, "pulse_rate": 72},
    )
    assert vitals.status_code == 201
    assert len(api_client.get(f"/api/v1/patients/{patient_id}/vitals").json()) == 1


def test_asha_cannot_read_another_workers_patient(api_client, db_session, asha_users):
    first_user, second_user = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-ASHA-ISOLATION",
        full_name="Assigned Patient",
        phone="9555555555",
    )
    authenticate_as(api_client, second_user)
    assert api_client.get(f"/api/v1/asha/patients/{patient.id}").status_code == 404
    assert api_client.get(f"/api/v1/patients/{patient.id}/vitals").status_code == 404
