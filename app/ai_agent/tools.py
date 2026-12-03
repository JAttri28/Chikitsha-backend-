from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Appointment, Consultation, FollowUp, MedicalHistoryRecord, Patient,
    PatientAllergy, PatientConditionStatement, PatientMedication, PatientMessage,
    User, VitalRecord,
)


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def patient_context(db: Session, patient: Patient, max_items: int = 10) -> dict[str, Any]:
    user = db.get(User, patient.user_id)
    vitals = list(db.scalars(select(VitalRecord).where(VitalRecord.patient_id == patient.id).order_by(VitalRecord.recorded_at.desc()).limit(max_items)))
    statements = list(db.scalars(select(PatientConditionStatement).where(PatientConditionStatement.patient_id == patient.id).order_by(PatientConditionStatement.recorded_at.desc()).limit(max_items)))
    history = list(db.scalars(select(MedicalHistoryRecord).where(MedicalHistoryRecord.patient_id == patient.id).order_by(MedicalHistoryRecord.created_at.desc()).limit(max_items)))
    allergies = list(db.scalars(select(PatientAllergy).where(PatientAllergy.patient_id == patient.id).order_by(PatientAllergy.noted_at.desc()).limit(max_items)))
    medications = list(db.scalars(select(PatientMedication).where(PatientMedication.patient_id == patient.id).order_by(PatientMedication.created_at.desc()).limit(max_items)))
    appointments = list(db.scalars(select(Appointment).where(Appointment.patient_id == patient.id).order_by(Appointment.scheduled_at.desc()).limit(max_items)))
    followups = list(db.scalars(select(FollowUp).where(FollowUp.patient_id == patient.id).order_by(FollowUp.due_at.desc()).limit(max_items)))
    consultations = list(db.scalars(select(Consultation).where(Consultation.patient_id == patient.id).order_by(Consultation.created_at.desc()).limit(max_items)))
    messages = list(db.scalars(select(PatientMessage).where(PatientMessage.patient_id == patient.id).order_by(PatientMessage.sent_at.desc()).limit(max_items)))
    return {
        "patient": {"name": user.full_name if user else None, "patient_code": patient.patient_code, "age": None, "gender": patient.gender, "district": patient.district},
        "condition_statements": [{"text": x.text, "source_language": x.source_language, "translations": x.translations, "recorded_at": _iso(x.recorded_at)} for x in statements],
        "vitals": [{"temperature_c": x.temperature_c, "pulse_rate": x.pulse_rate, "systolic_bp": x.systolic_bp, "diastolic_bp": x.diastolic_bp, "oxygen_saturation": x.oxygen_saturation, "recorded_at": _iso(x.recorded_at), "notes": x.notes} for x in vitals],
        "medical_history": [{"title": x.title, "details": x.details, "occurred_on": _iso(x.occurred_on), "created_at": _iso(x.created_at)} for x in history],
        "allergies": [{"allergen": x.allergen, "reaction": x.reaction, "severity": x.severity, "status": x.status} for x in allergies],
        "medications": [{"name": x.medication_name, "dosage": x.dosage, "frequency": x.frequency, "active": x.is_active, "notes": x.notes} for x in medications],
        "appointments": [{"scheduled_at": _iso(x.scheduled_at), "status": x.status, "reason": x.reason, "notes": x.notes} for x in appointments],
        "follow_ups": [{"due_at": _iso(x.due_at), "status": x.status, "coordination_status": x.coordination_status, "reason": x.reason, "instructions": x.instructions} for x in followups],
        "consultations": [{"diagnosis": x.diagnosis, "treatment_plan": x.treatment_plan, "notes": x.notes, "created_at": _iso(x.created_at), "finalized_at": _iso(x.finalized_at)} for x in consultations],
        "recent_messages": [{"body": x.body, "sent_at": _iso(x.sent_at)} for x in messages],
    }
