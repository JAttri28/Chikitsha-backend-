import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.dependencies import get_current_user
from app.models.location import (
    LocationDistrict,
    LocationState,
    LocationSubdistrict,
    LocationVillage,
    MissingLocationRequest,
)
from app.models.asha_worker import ASHAWorker
from app.models.patient import Patient
from app.models.user import User, UserRole


def _seed_location(db_session):
    state = LocationState(lgd_code="S1", name="Test State")
    district = LocationDistrict(
        lgd_code="D1", state_code="S1", name="Test District"
    )
    subdistrict = LocationSubdistrict(
        lgd_code="SD1", district_code="D1", name="Test Sub-district"
    )
    villages = [
        LocationVillage(
            lgd_code=f"V{index:03d}",
            subdistrict_code="SD1",
            name=f"Sample Village {index:03d}",
        )
        for index in range(25)
    ]
    db_session.add_all([state, district, subdistrict, *villages])
    db_session.commit()
    return state, district, subdistrict


def _authenticate(api_client, user):
    api_client.app.dependency_overrides[get_current_user] = lambda: user


def _user(db_session, role: UserRole, phone: str):
    user = User(
        full_name=f"Test {role.value}",
        phone=phone,
        password_hash="not-used",
        role=role,
        is_active=True,
        preferred_language="en",
    )
    db_session.add(user)
    db_session.commit()
    return user


def test_location_directory_requires_authentication(api_client):
    assert api_client.get("/api/v1/locations/states").status_code == 401


def test_location_lookups_filter_by_parent_and_paginate(
    api_client, db_session, asha_users
):
    _seed_location(db_session)
    _authenticate(api_client, asha_users[0])

    states = api_client.get("/api/v1/locations/states")
    districts = api_client.get(
        "/api/v1/locations/districts", params={"state_code": "S1"}
    )
    subdistricts = api_client.get(
        "/api/v1/locations/subdistricts", params={"district_code": "D1"}
    )
    villages = api_client.get(
        "/api/v1/locations/villages",
        params={
            "subdistrict_code": "SD1",
            "search": "sample",
            "page": 2,
            "page_size": 10,
        },
    )

    assert states.json() == [
        {"lgd_code": "S1", "name": "Test State", "parent_code": None}
    ]
    assert districts.json()[0]["parent_code"] == "S1"
    assert subdistricts.json()[0]["parent_code"] == "D1"
    assert len(villages.json()) == 10
    assert villages.json()[0]["name"] == "Sample Village 010"


def test_unknown_administrative_status_remains_selectable(
    api_client, db_session, asha_users
):
    state, district, subdistrict = _seed_location(db_session)
    state.is_active = None
    district.is_active = None
    subdistrict.is_active = None
    db_session.query(LocationVillage).update({"is_active": None})
    db_session.commit()
    _authenticate(api_client, asha_users[0])

    states = api_client.get("/api/v1/locations/states")
    districts = api_client.get(
        "/api/v1/locations/districts", params={"state_code": "S1"}
    )
    subdistricts = api_client.get(
        "/api/v1/locations/subdistricts", params={"district_code": "D1"}
    )
    villages = api_client.get(
        "/api/v1/locations/villages",
        params={"subdistrict_code": "SD1", "search": "sample"},
    )

    assert states.status_code == 200
    assert any(item["lgd_code"] == "S1" for item in states.json())
    assert districts.status_code == 200
    assert subdistricts.status_code == 200
    assert villages.status_code == 200
    assert len(villages.json()) == 20


def test_village_search_rejects_unknown_subdistrict(
    api_client, asha_users
):
    _authenticate(api_client, asha_users[0])
    response = api_client.get(
        "/api/v1/locations/villages",
        params={"subdistrict_code": "unknown", "search": "village"},
    )
    assert response.status_code == 404


def test_missing_location_requests_are_reviewed_only_by_admin(
    api_client, db_session, asha_users
):
    _seed_location(db_session)
    _authenticate(api_client, asha_users[0])
    created = api_client.post(
        "/api/v1/locations/missing-requests",
        json={
            "village_name": "Unlisted hamlet",
            "state_code": "S1",
            "district_code": "D1",
            "subdistrict_code": "SD1",
            "pin_code": "123456",
        },
    )
    assert created.status_code == 201
    request_id = created.json()["id"]
    assert created.json()["status"] == "PENDING"
    assert db_session.query(MissingLocationRequest).count() == 1

    assert api_client.get("/api/v1/locations/missing-requests").status_code == 403
    admin = _user(db_session, UserRole.ADMIN, "9000000099")
    _authenticate(api_client, admin)
    listed = api_client.get("/api/v1/locations/missing-requests")
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == request_id

    reviewed = api_client.patch(
        f"/api/v1/locations/missing-requests/{request_id}",
        json={"status": "APPROVED", "review_note": "Verified with LGD"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "APPROVED"
    assert db_session.query(MissingLocationRequest).one().reviewed_by == admin.id


def test_missing_location_request_rejects_mismatched_parent_codes(
    api_client, db_session, asha_users
):
    _seed_location(db_session)
    db_session.add(
        LocationState(lgd_code="S2", name="Other State")
    )
    db_session.commit()
    _authenticate(api_client, asha_users[0])

    response = api_client.post(
        "/api/v1/locations/missing-requests",
        json={
            "village_name": "Unlisted hamlet",
            "state_code": "S2",
            "district_code": "D1",
            "subdistrict_code": "SD1",
        },
    )
    assert response.status_code == 422
    assert db_session.query(MissingLocationRequest).count() == 0


def test_duplicate_lgd_code_is_rejected(db_session):
    db_session.add(LocationState(lgd_code="S1", name="First"))
    db_session.commit()
    db_session.add(LocationState(lgd_code="S1", name="Duplicate"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_admin_asha_creation_persists_validated_lgd_codes(
    api_client, db_session
):
    _seed_location(db_session)
    admin = _user(db_session, UserRole.ADMIN, "9000000098")
    _authenticate(api_client, admin)

    created = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Location ASHA",
            "phone": "9000000088",
            "state": "untrusted state",
            "district": "untrusted district",
            "village": "untrusted village",
            "state_lgd_code": "S1",
            "district_lgd_code": "D1",
            "subdistrict_lgd_code": "SD1",
            "village_lgd_code": "V001",
        },
    )
    assert created.status_code == 201
    worker = db_session.query(ASHAWorker).filter_by(
        user_id=uuid.UUID(created.json()["account"]["id"])
    ).one()
    assert worker.state == "Test State"
    assert worker.district == "Test District"
    assert worker.village == "Sample Village 001"
    assert worker.village_lgd_code == "V001"


@pytest.mark.parametrize(
    ("phone", "location_fields"),
    [
        ("9000000081", {}),
        ("9000000082", {"state_lgd_code": "S1"}),
        (
            "9000000083",
            {
                "state_lgd_code": "S2",
                "district_lgd_code": "D1",
                "subdistrict_lgd_code": "SD1",
                "village_lgd_code": "V001",
            },
        ),
    ],
)
def test_admin_asha_creation_requires_complete_valid_lgd_hierarchy(
    api_client, db_session, phone, location_fields
):
    _seed_location(db_session)
    db_session.add(LocationState(lgd_code="S2", name="Other State"))
    db_session.commit()
    admin = _user(db_session, UserRole.ADMIN, "9000000084")
    _authenticate(api_client, admin)
    user_count = db_session.query(User).count()

    response = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Invalid Location ASHA",
            "phone": phone,
            "state": "Untrusted state",
            "district": "Untrusted district",
            "village": "Untrusted village",
            **location_fields,
        },
    )

    assert response.status_code == 422
    assert db_session.query(User).count() == user_count
    assert db_session.query(ASHAWorker).count() == 0


def test_admin_can_edit_existing_asha_service_area(
    api_client, db_session, asha_users
):
    _seed_location(db_session)
    admin = _user(db_session, UserRole.ADMIN, "9000000097")
    _authenticate(api_client, admin)
    target_user = asha_users[0]

    response = api_client.patch(
        f"/api/v1/admin/users/{target_user.id}",
        json={
            "state_lgd_code": "S1",
            "district_lgd_code": "D1",
            "subdistrict_lgd_code": "SD1",
            "village_lgd_code": "V001",
        },
    )

    assert response.status_code == 200
    worker = db_session.query(ASHAWorker).filter_by(user_id=target_user.id).one()
    assert worker.state == "Test State"
    assert worker.district == "Test District"
    assert worker.village == "Sample Village 001"
    assert worker.state_lgd_code == "S1"
    assert worker.village_lgd_code == "V001"


def test_patient_registration_keeps_legacy_route_and_stores_selected_codes(
    api_client, db_session, asha_users
):
    _seed_location(db_session)
    _authenticate(api_client, asha_users[0])

    created = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Location Patient",
            "phone": "9000000087",
            "address": "Local address",
            "village": "untrusted village",
            "district": "untrusted district",
            "state": "untrusted state",
            "state_lgd_code": "S1",
            "district_lgd_code": "D1",
            "subdistrict_lgd_code": "SD1",
            "village_lgd_code": "V001",
            "consent_granted": True,
        },
    )
    assert created.status_code == 201
    patient = db_session.query(Patient).filter_by(
        id=uuid.UUID(created.json()["id"])
    ).one()
    assert patient.state == "Test State"
    assert patient.district == "Test District"
    assert patient.village == "Sample Village 001"
    assert patient.village_lgd_code == "V001"
    assert patient.registered_by_id == db_session.query(ASHAWorker).filter_by(
        user_id=asha_users[0].id
    ).one().id

    legacy = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Legacy Patient",
            "phone": "9000000086",
            "address": "Legacy address",
            "village": "Legacy village",
            "district": "Legacy district",
            "state": "Legacy state",
            "consent_granted": True,
        },
    )
    assert legacy.status_code == 201
    legacy_patient = db_session.query(Patient).filter_by(
        id=uuid.UUID(legacy.json()["id"])
    ).one()
    assert legacy_patient.village_lgd_code is None
    assert legacy_patient.village == "Legacy village"


def test_patient_edit_updates_location_codes_and_preserves_address(
    api_client, db_session, asha_users
):
    _seed_location(db_session)
    _authenticate(api_client, asha_users[0])
    created = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Editable Location Patient",
            "phone": "9000000085",
            "address": "Keep this address",
            "village": "untrusted village",
            "district": "untrusted district",
            "state": "untrusted state",
            "state_lgd_code": "S1",
            "district_lgd_code": "D1",
            "subdistrict_lgd_code": "SD1",
            "village_lgd_code": "V001",
            "consent_granted": True,
        },
    )
    patient_id = created.json()["id"]

    updated = api_client.patch(
        f"/api/v1/asha/patients/{patient_id}",
        json={
            "state_lgd_code": "S1",
            "district_lgd_code": "D1",
            "subdistrict_lgd_code": "SD1",
            "village_lgd_code": "V002",
        },
    )

    assert created.status_code == 201
    assert updated.status_code == 200
    assert updated.json()["village"] == "Sample Village 002"
    assert updated.json()["village_lgd_code"] == "V002"
    assert updated.json()["address"] == "Keep this address"


def test_admin_can_create_asha_and_doctor_with_custom_location_names(
    api_client, db_session
):
    admin = _user(db_session, UserRole.ADMIN, "9000000097")
    _authenticate(api_client, admin)

    asha_resp = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Custom Location ASHA",
            "phone": "9000000086",
            "state": "Custom State",
            "district": "Custom District",
            "village": "Custom Village",
            "custom_location": True,
        },
    )
    assert asha_resp.status_code == 201, asha_resp.text
    worker = db_session.query(ASHAWorker).filter_by(
        user_id=uuid.UUID(asha_resp.json()["account"]["id"])
    ).one()
    assert worker.state == "Custom State"
    assert worker.district == "Custom District"
    assert worker.village == "Custom Village"
    assert worker.village_lgd_code is None

    doc_resp = api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Custom Location Doctor",
            "phone": "9000000087",
            "qualification": "MBBS",
            "specialization": "General Medicine",
            "registration_number": "REG-LOC-001",
            "state": "Custom State",
            "district": "Custom District",
            "village": "Custom Village",
            "custom_location": True,
        },
    )
    assert doc_resp.status_code == 201, doc_resp.text
