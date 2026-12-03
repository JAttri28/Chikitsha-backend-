from app.core.config import settings
from app.core.dependencies import get_current_user
from tests.conftest import make_patient


def authenticate_as(client, user):
    client.app.dependency_overrides[get_current_user] = lambda: user


def test_private_report_round_trip_and_invalid_file_rejection(
    api_client, db_session, asha_users, monkeypatch, tmp_path
):
    asha_user, other_user = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-REPORT-TEST",
        full_name="Report Patient",
        phone="9666666666",
    )
    monkeypatch.setattr(settings, "STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    authenticate_as(api_client, asha_user)

    payload = b"%PDF-1.4\nprivate test report\n"
    upload = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/reports",
        files={"file": ("report.pdf", payload, "application/pdf")},
    )
    assert upload.status_code == 201
    report_id = upload.json()["id"]

    listing = api_client.get(f"/api/v1/patients/{patient.id}/reports")
    assert listing.status_code == 200
    assert listing.json()[0]["size_bytes"] == len(payload)

    download = api_client.get(
        f"/api/v1/patients/{patient.id}/reports/{report_id}"
    )
    assert download.status_code == 200
    assert download.content == payload

    invalid = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/reports",
        files={"file": ("report.txt", b"not a report", "text/plain")},
    )
    assert invalid.status_code == 415

    authenticate_as(api_client, other_user)
    assert api_client.get(f"/api/v1/patients/{patient.id}/reports").status_code == 404
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/reports/{report_id}"
    ).status_code == 404
