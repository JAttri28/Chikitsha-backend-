from fastapi.testclient import TestClient

from app.core.dependencies import get_current_user
from app.models import User


def authenticate_as(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def test_existing_login_api_still_works(
    api_client: TestClient,
    asha_users: tuple[User, User],
):
    response = api_client.post(
        "/api/v1/auth/login",
        json={"phone": "9000000001", "password": "TestPassword123!"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "ASHA"


def test_existing_asha_profile_api_still_works(
    api_client: TestClient,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    authenticate_as(api_client, first_user)

    response = api_client.get("/api/v1/asha/profile")

    assert response.status_code == 200
    assert response.json()["worker_code"] == "ASHA-ONE"


def test_existing_patient_registration_api_still_works(
    api_client: TestClient,
    asha_users: tuple[User, User],
):
    first_user, _ = asha_users
    authenticate_as(api_client, first_user)

    response = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Existing Registration Patient",
            "phone": "9777777777",
            "address": "1 Main Street",
            "village": "Village",
            "district": "District",
            "state": "State",
            "consent_granted": True,
        },
    )

    assert response.status_code == 201
    assert response.json()["account_status"] == "PENDING_ACTIVATION"
