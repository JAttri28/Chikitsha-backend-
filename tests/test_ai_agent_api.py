from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

import pytest
from openai import OpenAIError
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_agent.config import agent_settings
from app.core.dependencies import get_current_user
from app.models import (
    AIConversation,
    ASHAWorker,
    Patient,
    PatientAssignment,
    PatientConsent,
    User,
    UserRole,
)


def _patient(
    db: Session,
    asha_user: User,
    *,
    phone: str = "9100000071",
) -> Patient:
    asha = db.scalar(select(ASHAWorker).where(ASHAWorker.user_id == asha_user.id))
    patient_user = User(
        full_name="AI Test Patient",
        phone=phone,
        password_hash="not-used",
        role=UserRole.PATIENT,
        is_active=True,
        password_set_at=datetime.now(timezone.utc),
        preferred_language="en",
    )
    db.add(patient_user)
    db.flush()
    patient = Patient(
        user_id=patient_user.id,
        patient_code=f"PAT-{phone}",
        registered_by_id=asha.id,
        address="Test address",
        village="Test village",
        district="Test district",
        state="Test state",
    )
    db.add(patient)
    db.flush()
    db.add(
        PatientAssignment(
            patient_id=patient.id,
            asha_worker_id=asha.id,
            is_current=True,
        )
    )
    db.commit()
    return patient


def _grant_ai_consent(db: Session, patient: Patient, recorded_by: User) -> None:
    db.add(
        PatientConsent(
            patient_id=patient.id,
            consent_type="AI_HEALTH_DATA_PROCESSING",
            status="GRANTED",
            recorded_by=recorded_by.id,
            evidence_reference="AI_HEALTH_DATA_DISCLOSURE_V1",
        )
    )
    db.commit()


def _authenticate(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def test_chat_stores_and_returns_conversation_history(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    patient = _patient(db_session, asha_users[0])
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    monkeypatch.setattr(
        "app.ai_agent.service.health_agent_graph.invoke",
        lambda state: {
            "response": "Please contact your care team for guidance.",
            "safety_flags": [],
        },
    )

    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "I have a mild headache", "language": "en"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["patient_id"] == str(patient.id)
    conversations = api_client.get("/api/v1/ai-agent/conversations")
    assert conversations.status_code == 200
    assert len(conversations.json()) == 1
    assert conversations.json()[0]["id"] == body["conversation_id"]

    messages = api_client.get(
        f"/api/v1/ai-agent/conversations/{body['conversation_id']}/messages"
    )
    assert messages.status_code == 200
    assert [message["sender"] for message in messages.json()] == [
        "user",
        "agent",
    ]
    assert messages.json()[1]["content"] == body["response"]


@pytest.mark.parametrize("language", ["en", "hi", "ta"])
def test_chat_preserves_requested_language_in_conversation_history(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
    language: str,
):
    patient = _patient(db_session, asha_users[0], phone="9100000081")
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    captured_state = {}

    def fake_agent(state):
        captured_state.update(state)
        return {"response": "localized reply", "safety_flags": []}

    monkeypatch.setattr(
        "app.ai_agent.service.health_agent_graph.invoke",
        fake_agent,
    )

    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "A general health question", "language": language},
    )

    assert response.status_code == 200
    assert response.json()["language"] == language
    assert captured_state["language"] == language

    conversation = db_session.get(
        AIConversation,
        uuid.UUID(response.json()["conversation_id"]),
    )
    assert conversation.language == language
    saved_conversations = api_client.get("/api/v1/ai-agent/conversations")
    assert saved_conversations.status_code == 200
    assert saved_conversations.json()[0]["language"] == language


def test_patient_context_requires_current_consent_and_own_record(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    patient = _patient(db_session, asha_users[0], phone="9100000072")
    other_patient = _patient(db_session, asha_users[0], phone="9100000073")
    patient_user = db_session.get(User, patient.user_id)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    monkeypatch.setattr(
        "app.ai_agent.service.health_agent_graph.invoke",
        lambda state: {"response": "ok", "safety_flags": []},
    )

    missing_consent = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "What does my record say?"},
    )
    cross_patient = api_client.post(
        "/api/v1/ai-agent/chat",
        json={
            "message": "Read this record",
            "patient_id": str(other_patient.id),
        },
    )
    assert missing_consent.status_code == 403
    assert cross_patient.status_code == 403

    disclosure_rejected = api_client.post(
        "/api/v1/patients/me/consents",
        json={
            "consent_type": "AI_HEALTH_DATA_PROCESSING",
            "evidence_reference": "outdated_disclosure",
        },
    )
    assert disclosure_rejected.status_code == 422
    consent = api_client.post(
        "/api/v1/patients/me/consents",
        json={
            "consent_type": "AI_HEALTH_DATA_PROCESSING",
            "evidence_reference": "AI_HEALTH_DATA_DISCLOSURE_V1",
        },
    )
    assert consent.status_code == 201
    chat = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "What does my record say?"},
    )
    assert chat.status_code == 200

    withdrawal = api_client.post(
        "/api/v1/patients/me/consents/AI_HEALTH_DATA_PROCESSING/withdraw"
    )
    assert withdrawal.status_code == 200
    conversations = api_client.get("/api/v1/ai-agent/conversations")
    assert conversations.status_code == 200
    assert conversations.json() == []
    messages = api_client.get(
        f"/api/v1/ai-agent/conversations/"
        f"{chat.json()['conversation_id']}/messages"
    )
    assert messages.status_code == 403


def test_asha_cannot_use_an_unassigned_patient_context(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    patient = _patient(db_session, asha_users[0], phone="9100000074")
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, asha_users[1])
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)

    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={
            "message": "Summarize this patient",
            "patient_id": str(patient.id),
        },
    )

    assert response.status_code == 404


def test_ai_disabled_and_admin_role_are_rejected(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    _authenticate(api_client, asha_users[0])
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", False)
    disabled = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "Hello"},
    )
    assert disabled.status_code == 503

    admin = User(
        full_name="AI Test Admin",
        phone="9100000075",
        password_hash="not-used",
        role=UserRole.ADMIN,
        is_active=True,
        preferred_language="en",
    )
    db_session.add(admin)
    db_session.commit()
    _authenticate(api_client, admin)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    forbidden = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "Hello"},
    )
    assert forbidden.status_code == 403


def test_patient_without_profile_cannot_start_an_agent_conversation(
    api_client: TestClient,
    db_session: Session,
    monkeypatch,
):
    patient_user = User(
        full_name="Patient Without Profile",
        phone="9100000080",
        password_hash="not-used",
        role=UserRole.PATIENT,
        is_active=True,
        preferred_language="en",
    )
    db_session.add(patient_user)
    db_session.commit()
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    invoked = False

    def fake_agent(_state):
        nonlocal invoked
        invoked = True
        return {"response": "unexpected", "safety_flags": []}

    monkeypatch.setattr(
        "app.ai_agent.service.health_agent_graph.invoke",
        fake_agent,
    )
    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "What does my record say?"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Patient profile not found"
    assert invoked is False
    assert db_session.query(AIConversation).count() == 0


@pytest.mark.parametrize(
    ("language", "localized_marker"),
    [("en", "emergency"), ("hi", "आपात"), ("ta", "அவசர")],
)
def test_emergency_response_does_not_require_groq(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
    language: str,
    localized_marker: str,
):
    patient = _patient(db_session, asha_users[0], phone="9100000076")
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    monkeypatch.setattr(agent_settings, "groq_api_key", None)

    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "I have severe chest pain", "language": language},
    )

    assert response.status_code == 200
    assert response.json()["emergency"] is True
    assert localized_marker in response.json()["response"].lower()


def test_conversation_messages_are_private_to_the_owner(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    conversation = AIConversation(
        user_id=asha_users[0].id,
        patient_id=None,
        role=UserRole.ASHA.value,
        language="en",
        mode="chat",
        title="Private conversation",
    )
    db_session.add(conversation)
    db_session.commit()
    _authenticate(api_client, asha_users[1])

    response = api_client.get(
        f"/api/v1/ai-agent/conversations/{conversation.id}/messages"
    )

    assert response.status_code == 404


@pytest.mark.parametrize("groq_api_key", [None, ""])
def test_chat_fails_safely_when_groq_configuration_is_missing(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
    groq_api_key: str | None,
):
    patient = _patient(db_session, asha_users[0], phone="9100000077")
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    monkeypatch.setattr(agent_settings, "groq_api_key", groq_api_key)

    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "What are some common causes of a headache?"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "The Health Agent provider is temporarily unavailable."
    )


def test_chat_rejects_insecure_groq_provider_configuration(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    patient = _patient(db_session, asha_users[0], phone="9100000082")
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    monkeypatch.setattr(agent_settings, "groq_api_key", "test-key")
    monkeypatch.setattr(
        agent_settings,
        "groq_base_url",
        "http://api.groq.com/openai/v1",
    )
    client_constructed = False

    class _UnexpectedClient:
        def __init__(self, **kwargs):
            nonlocal client_constructed
            client_constructed = True

    monkeypatch.setattr("app.ai_agent.graph.OpenAI", _UnexpectedClient)
    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "What are some common causes of a headache?"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "The Health Agent provider is temporarily unavailable."
    )
    assert client_constructed is False
    assert db_session.query(AIConversation).count() == 0


def test_chat_fails_safely_when_provider_returns_no_response(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    patient = _patient(db_session, asha_users[0], phone="9100000083")
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    monkeypatch.setattr(agent_settings, "groq_api_key", "test-key")
    monkeypatch.setattr(
        agent_settings,
        "groq_base_url",
        "https://api.groq.com/openai/v1",
    )

    class _EmptyCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(choices=[])

    class _EmptyClient:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=_EmptyCompletions())

    monkeypatch.setattr("app.ai_agent.graph.OpenAI", _EmptyClient)
    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "What are some common causes of a headache?"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "The Health Agent provider is temporarily unavailable."
    )
    assert db_session.query(AIConversation).count() == 0


def test_chat_handles_groq_connection_failure_safely(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
):
    patient = _patient(db_session, asha_users[0], phone="9100000078")
    patient_user = db_session.get(User, patient.user_id)
    _grant_ai_consent(db_session, patient, patient_user)
    _authenticate(api_client, patient_user)
    monkeypatch.setattr(agent_settings, "ai_agent_enabled", True)
    monkeypatch.setattr(agent_settings, "groq_api_key", "test-key")
    monkeypatch.setattr(
        agent_settings,
        "groq_base_url",
        "https://api.groq.com/openai/v1",
    )

    class _FailedCompletions:
        def create(self, **kwargs):
            raise OpenAIError("simulated provider connection failure")

    class _FailingClient:
        def __init__(self, **kwargs):
            self.chat = SimpleNamespace(completions=_FailedCompletions())

    monkeypatch.setattr("app.ai_agent.graph.OpenAI", _FailingClient)

    response = api_client.post(
        "/api/v1/ai-agent/chat",
        json={"message": "What are some common causes of a headache?"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "The Health Agent provider is temporarily unavailable."
    )
