from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session, sessionmaker

from app.core.dependencies import get_current_user
from app.core.config import settings
from app.core.security import hash_password
from app.database.base import Base
from app.database.session import get_db
from app.main import app
from app.models import ASHAWorker, Patient, PatientAssignment, User, UserRole
from app.models.location import (
    LocationDistrict,
    LocationState,
    LocationSubdistrict,
    LocationVillage,
)


@pytest.fixture(autouse=True)
def enable_explicit_test_token_delivery(monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow test-only token assertions without changing production defaults."""
    monkeypatch.setattr(settings, "APP_ENV", "test")
    monkeypatch.setattr(settings, "TOKEN_DELIVERY_MODE", "development")
    monkeypatch.setattr(settings, "ENABLE_DEV_TOKEN_EXPOSURE", True)


@pytest.fixture()
def db_session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def api_client(db_session: Session) -> Iterator[TestClient]:
    def override_db() -> Iterator[Session]:
        yield db_session

    app.dependency_overrides[get_db] = override_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


@pytest.fixture()
def asha_users(db_session: Session) -> tuple[User, User]:
    first_user = User(
        full_name="First ASHA",
        phone="9000000001",
        password_hash=hash_password("TestPassword123!"),
        role=UserRole.ASHA,
        is_active=True,
        preferred_language="en",
    )
    second_user = User(
        full_name="Second ASHA",
        phone="9000000002",
        password_hash="not-used",
        role=UserRole.ASHA,
        is_active=True,
        preferred_language="en",
    )
    db_session.add_all([first_user, second_user])
    db_session.flush()
    db_session.add_all([
        ASHAWorker(
            user_id=first_user.id,
            worker_code="ASHA-ONE",
            village="Village One",
            district="District One",
            state="State One",
        ),
        ASHAWorker(
            user_id=second_user.id,
            worker_code="ASHA-TWO",
            village="Village Two",
            district="District Two",
            state="State Two",
        ),
    ])
    db_session.commit()
    return first_user, second_user


@pytest.fixture()
def lgd_location_codes(db_session: Session) -> dict[str, str]:
    state = LocationState(lgd_code="TEST-STATE", name="Synthetic State")
    district = LocationDistrict(
        lgd_code="TEST-DISTRICT",
        state_code=state.lgd_code,
        name="Synthetic District",
    )
    subdistrict = LocationSubdistrict(
        lgd_code="TEST-SUBDISTRICT",
        district_code=district.lgd_code,
        name="Synthetic Sub-district",
    )
    village = LocationVillage(
        lgd_code="TEST-VILLAGE",
        subdistrict_code=subdistrict.lgd_code,
        name="Synthetic Village",
    )
    db_session.add_all([state, district, subdistrict, village])
    db_session.commit()
    return {
        "state_lgd_code": state.lgd_code,
        "district_lgd_code": district.lgd_code,
        "subdistrict_lgd_code": subdistrict.lgd_code,
        "village_lgd_code": village.lgd_code,
    }


def make_patient(
    db_session: Session,
    *,
    asha_user: User,
    patient_code: str,
    full_name: str,
    phone: str,
) -> Patient:
    asha = db_session.query(ASHAWorker).filter(
        ASHAWorker.user_id == asha_user.id
    ).one()
    patient_user = User(
        full_name=full_name,
        phone=phone,
        password_hash="not-used",
        role=UserRole.PATIENT,
        is_active=False,
        preferred_language="en",
    )
    db_session.add(patient_user)
    db_session.flush()
    patient = Patient(
        user_id=patient_user.id,
        patient_code=patient_code,
        registered_by_id=asha.id,
        address="1 Main Street",
        village="Village",
        district="District",
        state="State",
        account_status="PENDING_ACTIVATION",
    )
    db_session.add(patient)
    db_session.flush()
    db_session.add(
        PatientAssignment(
            patient_id=patient.id,
            asha_worker_id=asha.id,
            is_current=True,
        )
    )
    db_session.commit()
    return patient
