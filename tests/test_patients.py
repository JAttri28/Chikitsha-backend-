from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.models import ASHAWorker, Patient, User

from tests.conftest import make_patient


def authenticate_as(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def test_list_patients_is_paginated_and_searchable(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, second_user = asha_users
    make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-001",
        full_name="Anita Sharma",
        phone="9111111111",
    )
    make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-002",
        full_name="Bharat Kumar",
        phone="9222222222",
    )
    make_patient(
        db_session,
        asha_user=second_user,
        patient_code="PAT-003",
        full_name="Chitra Singh",
        phone="9333333333",
    )
    authenticate_as(api_client, first_user)

    response = api_client.get(
        "/api/v1/asha/patients",
        params={"page": 1, "page_size": 1, "search": "Bharat"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["has_next"] is False
    assert body["items"][0]["patient_code"] == "PAT-002"


def test_patient_search_matches_phone_and_patient_code(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-SEARCH",
        full_name="Searchable Patient",
        phone="9888888888",
    )
    authenticate_as(api_client, first_user)

    for search in ("9888888888", "PAT-SEARCH"):
        response = api_client.get(
            "/api/v1/asha/patients",
            params={"search": search},
        )
        assert response.status_code == 200
        assert response.json()["total"] == 1


def test_asha_can_retrieve_and_update_an_assigned_patient(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-004",
        full_name="Dev Patel",
        phone="9444444444",
    )
    original_registered_by = patient.registered_by_id
    authenticate_as(api_client, first_user)

    response = api_client.patch(
        f"/api/v1/asha/patients/{patient.id}",
        json={"full_name": "Dev Kumar", "district": "New District"},
    )

    assert response.status_code == 200
    assert response.json()["full_name"] == "Dev Kumar"
    assert response.json()["district"] == "New District"

    db_session.expire_all()
    updated = db_session.query(Patient).filter(Patient.id == patient.id).one()
    assert updated.registered_by_id == original_registered_by
    assert updated.user.full_name == "Dev Kumar"


def test_asha_cannot_access_another_workers_patient(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, second_user = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-005",
        full_name="Esha Rao",
        phone="9555555555",
    )
    authenticate_as(api_client, second_user)

    detail = api_client.get(f"/api/v1/asha/patients/{patient.id}")
    update = api_client.patch(
        f"/api/v1/asha/patients/{patient.id}",
        json={"district": "Unauthorized Change"},
    )

    assert detail.status_code == 404
    assert update.status_code == 404


def test_invalid_patient_update_is_rejected(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-006",
        full_name="Farah Ali",
        phone="9666666666",
    )
    authenticate_as(api_client, first_user)

    response = api_client.patch(
        f"/api/v1/asha/patients/{patient.id}",
        json={"date_of_birth": "2099-01-01"},
    )

    assert response.status_code == 422


def test_empty_patient_update_is_rejected(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=first_user,
        patient_code="PAT-007",
        full_name="Gita Das",
        phone="9777777778",
    )
    authenticate_as(api_client, first_user)

    response = api_client.patch(
        f"/api/v1/asha/patients/{patient.id}",
        json={},
    )

    assert response.status_code == 422
