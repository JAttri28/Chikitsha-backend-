
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai_agent.config import agent_settings
from app.ai_agent.graph import AgentUnavailable, health_agent_graph
from app.ai_agent.tools import patient_context
from app.api.v1.endpoints.clinical import (
    assert_asha_patient,
    assert_doctor_patient,
)
from app.models import (
    AIConversation,
    AIMessage,
    Patient,
    PatientConsent,
    User,
    UserRole,
)


SUPPORTED_LANGUAGES = {"en", "hi", "ta"}
AI_HEALTH_DATA_CONSENT = "AI_HEALTH_DATA_PROCESSING"


def _authorized_patient(
    db: Session,
    user: User,
    patient_id: uuid.UUID | None,
) -> Patient | None:
    if user.role == UserRole.PATIENT:
        patient = db.scalar(
            select(Patient).where(Patient.user_id == user.id)
        )

        if patient is None:
            return None

        if patient_id is not None and patient.id != patient_id:
            raise HTTPException(
                status_code=403,
                detail="Patients may only access their own record",
            )

        return patient

    if patient_id is None:
        return None

    if user.role == UserRole.ASHA:
        return assert_asha_patient(db, user, patient_id)

    if user.role == UserRole.DOCTOR:
        return assert_doctor_patient(db, user, patient_id)

    return None


def _has_ai_health_data_consent(
    db: Session,
    patient_id: uuid.UUID,
) -> bool:
    consent = db.scalar(
        select(PatientConsent)
        .where(
            PatientConsent.patient_id == patient_id,
            PatientConsent.consent_type == AI_HEALTH_DATA_CONSENT,
        )
        .order_by(
            PatientConsent.recorded_at.desc(),
            PatientConsent.id.desc(),
        )
    )

    return consent is not None and consent.status == "GRANTED"


def _conversation(
    db: Session,
    user: User,
    request,
    patient: Patient | None,
) -> AIConversation:
    conversation = None

    if request.conversation_id:
        conversation = db.scalar(
            select(AIConversation).where(
                AIConversation.id == request.conversation_id,
                AIConversation.user_id == user.id,
            )
        )

        if conversation is None:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found",
            )

        expected_patient_id = patient.id if patient else None

        if conversation.patient_id != expected_patient_id:
            raise HTTPException(
                status_code=403,
                detail="Conversation is scoped to another patient",
            )

    if conversation is None:
        conversation = AIConversation(
            user_id=user.id,
            patient_id=patient.id if patient else None,
            role=user.role.value,
            language=request.language,
            mode=request.mode,
            title=request.message[:160],
        )

        db.add(conversation)
        db.flush()

    return conversation


class HealthAgentService:

    def chat(self, db: Session, user: User, request):

        if not agent_settings.ai_agent_enabled:
            raise HTTPException(
                status_code=503,
                detail="Health Agent is disabled",
            )

        if user.role not in {
            UserRole.PATIENT,
            UserRole.ASHA,
            UserRole.DOCTOR,
        }:
            raise HTTPException(
                status_code=403,
                detail="This role cannot use the Health Agent",
            )

        preferred_language = getattr(
            user,
            "preferred_language",
            None,
        )

        language = (
            request.language
            if request.language in SUPPORTED_LANGUAGES
            else preferred_language
            if preferred_language in SUPPORTED_LANGUAGES
            else "en"
        )

        target_patient_id = request.patient_id

        if request.conversation_id and target_patient_id is None:
            existing = db.scalar(
                select(AIConversation).where(
                    AIConversation.id == request.conversation_id,
                    AIConversation.user_id == user.id,
                )
            )

            if existing is None:
                raise HTTPException(
                    status_code=404,
                    detail="Conversation not found",
                )

            target_patient_id = existing.patient_id

        patient = _authorized_patient(
            db,
            user,
            target_patient_id,
        )

        if user.role == UserRole.PATIENT and patient is None:
            raise HTTPException(
                status_code=404,
                detail="Patient profile not found",
            )

        if (
            user.role != UserRole.PATIENT
            and request.mode == "analyze"
            and patient is None
        ):
            raise HTTPException(
                status_code=400,
                detail="Select an authorized patient to analyze",
            )

        if (
            patient is not None
            and not _has_ai_health_data_consent(db, patient.id)
        ):
            raise HTTPException(
                status_code=403,
                detail="Explicit patient AI health-data consent is required",
            )

        conversation = _conversation(
            db,
            user,
            request,
            patient,
        )

        prior = list(
            db.scalars(
                select(AIMessage)
                .where(
                    AIMessage.conversation_id == conversation.id
                )
                .order_by(AIMessage.created_at.desc())
                .limit(agent_settings.ai_agent_max_history)
            )
        )

        history = [
            {
                "role": (
                    "user"
                    if item.sender == "user"
                    else "assistant"
                ),
                "content": item.content,
            }
            for item in reversed(prior)
        ]

        if patient is not None:
            context = patient_context(db, patient)
        else:
            context = {
                "scope": (
                    "No patient record selected. "
                    "Do not infer or access any patient record."
                )
            }

        try:
            result = health_agent_graph.invoke(
                {
                    "user_id": str(user.id),
                    "role": user.role.value,
                    "patient_id": (
                        str(patient.id) if patient else None
                    ),
                    "language": language,
                    "mode": request.mode,
                    "user_message": request.message,
                    "history": history,
                    "patient_context": context,
                }
            )

        except AgentUnavailable as error:
            db.rollback()

            raise HTTPException(
                status_code=503,
                detail=(
                    "The Health Agent provider is temporarily unavailable."
                ),
            ) from error

        user_message = AIMessage(
            conversation_id=conversation.id,
            sender="user",
            content=request.message,
            metadata_json={
                "language": language,
                "patient_id": (
                    str(patient.id) if patient else None
                ),
            },
        )

        assistant_message = AIMessage(
            conversation_id=conversation.id,
            sender="agent",
            content=result["response"],
            metadata_json={
                "safety_flags": result.get("safety_flags", []),
                "model": agent_settings.groq_model,
            },
        )

        db.add_all(
            [
                user_message,
                assistant_message,
            ]
        )

        conversation.language = language
        conversation.updated_at = datetime.now(timezone.utc)

        db.commit()

        return {
            "conversation_id": conversation.id,
            "message_id": assistant_message.id,
            "response": result["response"],
            "language": language,
            "patient_id": patient.id if patient else None,
            "emergency": bool(result.get("safety_flags")),
        }

    def conversations(self, db: Session, user: User):

        records = list(
            db.scalars(
                select(AIConversation)
                .where(AIConversation.user_id == user.id)
                .order_by(AIConversation.updated_at.desc())
                .limit(50)
            )
        )

        visible = []

        for conversation in records:

            # Generic conversations have no selected patient.
            if conversation.patient_id is None:
                visible.append(conversation)
                continue

            try:
                patient = _authorized_patient(
                    db,
                    user,
                    conversation.patient_id,
                )

            except HTTPException:
                # Hide conversations if patient access is no longer valid.
                continue

            if (
                patient is not None
                and _has_ai_health_data_consent(
                    db,
                    patient.id,
                )
            ):
                visible.append(conversation)

        return visible

    def messages(
        self,
        db: Session,
        user: User,
        conversation_id: uuid.UUID,
    ):

        conversation = db.scalar(
            select(AIConversation).where(
                AIConversation.id == conversation_id,
                AIConversation.user_id == user.id,
            )
        )

        if conversation is None:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found",
            )

        # Re-check patient authorization and consent before
        # returning previously stored patient-linked messages.
        if conversation.patient_id is not None:

            try:
                patient = _authorized_patient(
                    db,
                    user,
                    conversation.patient_id,
                )

            except HTTPException as error:
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "You no longer have access to this patient conversation"
                    ),
                ) from error

            if (
                patient is None
                or not _has_ai_health_data_consent(
                    db,
                    patient.id,
                )
            ):
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Current patient AI health-data consent is required"
                    ),
                )

        return list(
            db.scalars(
                select(AIMessage)
                .where(
                    AIMessage.conversation_id == conversation_id
                )
                .order_by(AIMessage.created_at.asc())
            )
        )


health_agent_service = HealthAgentService()
