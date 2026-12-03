import hashlib
import uuid

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_current_user, require_role
from app.database.session import get_db
from app.models import (
    Appointment,
    AppointmentReminder,
    AppointmentStatusHistory,
    ASHAWorker,
    AuditLog,
    Consultation,
    Doctor,
    FollowUp,
    MedicalReport,
    Notification,
    NotificationDelivery,
    Patient,
    PatientAssignment,
    PatientAccessGrant,
    PatientMessage,
    Prescription,
    PrescriptionItem,
    User,
    UserRole,
    VitalRecord,
    MedicalHistoryRecord,
    PatientAllergy,
    PatientConsent,
    PatientMedication,
    PatientConditionStatement,
)
from app.schemas.clinical import (
    AccessGrantCreate,
    AppointmentCreate,
    AppointmentReschedule,
    AppointmentStatusUpdate,
    ConsultationCreate,
    PatientMessageCreate,
    PrescriptionCreate,
    FollowUpCreate,
    FollowUpCoordinationUpdate,
    FollowUpStatusUpdate,
    VitalCreate,
    AllergyCreate,
    MedicalHistoryCreate,
    MedicationCreate,
    MedicationStatusUpdate,
    AttendanceConfirmUpdate,
    PatientAttendanceReport,
    PatientConditionStatementCreate,
    PatientConditionTranslationsUpdate,
)
from app.schemas.platform import ConsentCreate
from app.schemas.patient import PatientProfileResponse
from app.services.patient_service import patient_response_data
from app.services.storage import StorageError, medical_report_storage
from app.services.workflow_notifications import create_notification_once


router = APIRouter(tags=["Clinical Care"])


def audit(db: Session, actor: User, action: str, resource_type: str, resource_id: str | None = None) -> None:
    db.add(AuditLog(actor_id=actor.id, action=action, resource_type=resource_type, resource_id=resource_id))


def patient_for_user(db: Session, user: User) -> Patient | None:
    return db.scalar(select(Patient).where(Patient.user_id == user.id))


def user_name(db: Session, user_id: uuid.UUID | None) -> str | None:
    user = db.get(User, user_id) if user_id is not None else None
    return user.full_name if user is not None else None


def doctor_name(db: Session, doctor_id: uuid.UUID | None) -> str | None:
    doctor = db.get(Doctor, doctor_id) if doctor_id is not None else None
    return user_name(db, doctor.user_id) if doctor is not None else None


def current_asha_user_for_patient(db: Session, patient_id: uuid.UUID) -> User | None:
    return db.scalar(
        select(User)
        .join(ASHAWorker, ASHAWorker.user_id == User.id)
        .join(PatientAssignment, PatientAssignment.asha_worker_id == ASHAWorker.id)
        .where(
            PatientAssignment.patient_id == patient_id,
            PatientAssignment.is_current.is_(True),
        )
    )


def notify_patient_and_asha(
    db: Session,
    patient: Patient,
    *,
    notification_type: str,
    title: str,
    body: str,
    source_id: str,
) -> None:
    create_notification_once(
        db,
        user_id=patient.user_id,
        notification_type=notification_type,
        title=title,
        body=body,
        source_id=source_id,
    )
    asha_user = current_asha_user_for_patient(db, patient.id)
    if asha_user is not None:
        create_notification_once(
            db,
            user_id=asha_user.id,
            notification_type=notification_type,
            title=title,
            body=body,
            source_id=source_id,
        )


def notify_appointment_participants(
    db: Session,
    appointment: Appointment,
    *,
    notification_type: str,
    title: str,
    body: str,
    source_id: str,
    exclude_user_id: uuid.UUID | None = None,
) -> None:
    patient = db.get(Patient, appointment.patient_id)
    if patient is not None and patient.user_id != exclude_user_id:
        create_notification_once(
            db,
            user_id=patient.user_id,
            notification_type=notification_type,
            title=title,
            body=body,
            source_id=source_id,
        )
    if appointment.scheduled_by != exclude_user_id:
        create_notification_once(
            db,
            user_id=appointment.scheduled_by,
            notification_type=notification_type,
            title=title,
            body=body,
            source_id=source_id,
        )
    if appointment.doctor_id is not None:
        doctor = db.get(Doctor, appointment.doctor_id)
        if doctor is not None and doctor.user_id != exclude_user_id:
            create_notification_once(
                db,
                user_id=doctor.user_id,
                notification_type=notification_type,
                title=title,
                body=body,
                source_id=source_id,
            )


def patient_appointment_response(
    db: Session,
    appointment: Appointment,
    *,
    include_patient_details: bool = False,
) -> dict:
    doctor_data = None
    if appointment.doctor_id is not None:
        doctor_row = db.execute(
            select(Doctor, User)
            .join(User, User.id == Doctor.user_id)
            .where(Doctor.id == appointment.doctor_id)
        ).first()
        if doctor_row is not None:
            doctor, doctor_user = doctor_row
            doctor_data = {
                "id": doctor.id,
                "full_name": doctor_user.full_name,
                "qualification": doctor.qualification,
                "specialization": doctor.specialization,
                "facility_name": doctor.facility_name,
                "facility_address": doctor.facility_address,
            }
    patient = db.get(Patient, appointment.patient_id)
    patient_data = None
    if patient is not None:
        patient_data = {
            "id": patient.id,
            "patient_code": patient.patient_code,
            "full_name": patient.user.full_name,
            "date_of_birth": patient.date_of_birth,
            "gender": patient.gender,
            "age": (
                date.today().year
                - patient.date_of_birth.year
                - (
                    (date.today().month, date.today().day)
                    < (patient.date_of_birth.month, patient.date_of_birth.day)
                )
                if patient.date_of_birth is not None
                else None
            ),
        }
        if include_patient_details:
            patient_data["phone"] = patient.user.phone
    scheduled_by = db.get(User, appointment.scheduled_by)
    asha_data = None if scheduled_by is None else {
        "id": scheduled_by.id,
        "full_name": scheduled_by.full_name,
        "role": scheduled_by.role.value,
    }
    history = list(db.scalars(
        select(AppointmentStatusHistory)
        .where(AppointmentStatusHistory.appointment_id == appointment.id)
        .order_by(AppointmentStatusHistory.changed_at.desc())
    ))
    patient_report = next(
        (
            event for event in history
            if event.status in {
                "PATIENT_REPORTED_ATTENDED",
                "PATIENT_REPORTED_MISSED",
            }
        ),
        None,
    )
    facility_event = next(
        (
            event for event in history
            if event.status in {"ATTENDED", "MISSED"}
        ),
        None,
    )
    return {
        "id": appointment.id,
        "patient_id": appointment.patient_id,
        "doctor_id": appointment.doctor_id,
        "scheduled_by": appointment.scheduled_by,
        "scheduled_at": appointment.scheduled_at,
        "scheduled_end_at": appointment.scheduled_end_at,
        "status": appointment.status,
        "reason": appointment.reason,
        "notes": appointment.notes,
        "created_at": appointment.created_at,
        "doctor": doctor_data,
        "patient": patient_data,
        "asha_worker": asha_data,
        "patient_reported_attendance": None if patient_report is None else {
            "attended": patient_report.status == "PATIENT_REPORTED_ATTENDED",
            "note": patient_report.note,
            "reported_at": patient_report.changed_at,
        },
        "facility_attendance": None if facility_event is None else {
            "status": facility_event.status,
            "note": facility_event.note,
            "confirmed_at": facility_event.changed_at,
        },
    }


def follow_up_response(follow_up: FollowUp, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    due_at = follow_up.due_at
    if due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)
    display_status = (
        "OVERDUE"
        if follow_up.status == "OPEN" and due_at < now
        else "PENDING" if follow_up.status == "OPEN" else follow_up.status
    )
    return {
        "id": follow_up.id,
        "patient_id": follow_up.patient_id,
        "doctor_id": follow_up.doctor_id,
        "appointment_id": follow_up.appointment_id,
        "consultation_id": follow_up.consultation_id,
        "prescription_id": follow_up.prescription_id,
        "due_at": follow_up.due_at,
        "reason": follow_up.reason,
        "instructions": follow_up.instructions,
        "notes": follow_up.notes,
        "status": follow_up.status,
        "display_status": display_status,
        "coordination_status": follow_up.coordination_status,
        "coordination_note": follow_up.coordination_note,
        "created_at": follow_up.created_at,
    }


def report_metadata_response(report: MedicalReport) -> dict:
    report_type = {
        "application/pdf": "PDF",
        "image/jpeg": "JPEG",
        "image/png": "PNG",
    }.get(report.content_type, "Other")
    return {
        "id": report.id,
        "patient_id": report.patient_id,
        "uploaded_by": report.uploaded_by,
        "file_name": report.file_name,
        "report_type": report_type,
        "content_type": report.content_type,
        "size_bytes": report.size_bytes,
        "created_at": report.created_at,
    }


def prescription_response(db: Session, prescription: Prescription) -> dict:
    items = list(db.scalars(
        select(PrescriptionItem)
        .where(PrescriptionItem.prescription_id == prescription.id)
        .order_by(PrescriptionItem.id)
    ))
    doctor_row = db.execute(
        select(Doctor, User)
        .join(User, User.id == Doctor.user_id)
        .where(Doctor.id == prescription.doctor_id)
    ).first()
    doctor_data = None
    if doctor_row is not None:
        doctor, doctor_user = doctor_row
        doctor_data = {
            "id": doctor.id,
            "full_name": doctor_user.full_name,
            "qualification": doctor.qualification,
            "specialization": doctor.specialization,
            "facility_name": doctor.facility_name,
            "facility_address": doctor.facility_address,
        }
    return {
        "id": prescription.id,
        "consultation_id": prescription.consultation_id,
        "patient_id": prescription.patient_id,
        "doctor_id": prescription.doctor_id,
        "status": prescription.status,
        "issued_at": prescription.issued_at,
        "finalized_at": prescription.finalized_at,
        "doctor": doctor_data,
        "items": items,
    }


def doctor_for_user(db: Session, user: User) -> Doctor | None:
    return db.scalar(select(Doctor).where(Doctor.user_id == user.id))


def active_doctor_for_user(db: Session, user: User) -> Doctor:
    doctor = doctor_for_user(db, user)
    if (
        user.is_active is not True
        or user.password_set_at is None
        or doctor is None
    ):
        raise HTTPException(status_code=403, detail="An active, activated doctor profile is required")
    return doctor


def assert_asha_patient(db: Session, user: User, patient_id: uuid.UUID) -> Patient:
    # Assignment is checked explicitly to avoid using the original registering ASHA as authorization.
    from app.models import ASHAWorker, PatientAssignment
    asha = db.scalar(select(ASHAWorker).where(ASHAWorker.user_id == user.id))
    patient = db.scalar(
        select(Patient)
        .join(PatientAssignment, PatientAssignment.patient_id == Patient.id)
        .where(
            Patient.id == patient_id,
            PatientAssignment.asha_worker_id == (asha.id if asha else None),
            PatientAssignment.is_current.is_(True),
        )
    ) if asha else None
    if patient is not None and not has_active_registration_consent(db, patient.id):
        raise HTTPException(status_code=403, detail="Patient clinical consent is not active")
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


def assert_doctor_patient(db: Session, user: User, patient_id: uuid.UUID) -> Patient:
    doctor = active_doctor_for_user(db, user)
    patient = db.scalar(
        select(Patient)
        .where(
            Patient.id == patient_id,
            or_(
                select(PatientAccessGrant.id)
                .where(
                    PatientAccessGrant.patient_id == Patient.id,
                    PatientAccessGrant.doctor_id == doctor.id,
                    PatientAccessGrant.revoked_at.is_(None),
                    or_(
                        PatientAccessGrant.expires_at.is_(None),
                        PatientAccessGrant.expires_at > datetime.now(timezone.utc),
                    ),
                )
                .exists(),
                select(Appointment.id)
                .where(
                    Appointment.patient_id == Patient.id,
                    Appointment.doctor_id == doctor.id,
                    Appointment.status != "CANCELLED",
                )
                .exists(),
            ),
        )
    )
    if patient is not None and not has_active_registration_consent(db, patient.id):
        raise HTTPException(status_code=403, detail="Patient clinical consent is not active")
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


def has_active_registration_consent(db: Session, patient_id: uuid.UUID) -> bool:
    consent = db.scalar(
        select(PatientConsent)
        .where(
            PatientConsent.patient_id == patient_id,
            PatientConsent.consent_type == "PATIENT_REGISTRATION",
        )
        .order_by(PatientConsent.recorded_at.desc())
    )
    return consent is None or consent.status == "GRANTED"


def has_explicit_registration_consent(db: Session, patient_id: uuid.UUID) -> bool:
    consent = db.scalar(
        select(PatientConsent)
        .where(
            PatientConsent.patient_id == patient_id,
            PatientConsent.consent_type == "PATIENT_REGISTRATION",
        )
        .order_by(PatientConsent.recorded_at.desc())
    )
    return consent is not None and consent.status == "GRANTED"


def assert_record_access(db: Session, user: User, patient_id: uuid.UUID) -> Patient:
    if user.role == UserRole.ASHA:
        return assert_asha_patient(db, user, patient_id)
    if user.role == UserRole.DOCTOR:
        return assert_doctor_patient(db, user, patient_id)
    if user.role == UserRole.PATIENT:
        return assert_self_patient(db, user, patient_id)
    raise HTTPException(status_code=403, detail="Clinical access is not granted to administrators")


def assert_record_writer(db: Session, user: User, patient_id: uuid.UUID) -> Patient:
    if user.role not in {UserRole.ASHA, UserRole.DOCTOR, UserRole.PATIENT}:
        raise HTTPException(status_code=403, detail="Clinical access is not granted to administrators")
    return assert_record_access(db, user, patient_id)


def ensure_appointment_slot_available(
    db: Session,
    doctor_id: uuid.UUID,
    scheduled_at: datetime,
    scheduled_end_at: datetime,
    excluded_appointment_id: uuid.UUID | None = None,
) -> None:
    doctor = db.scalar(
        select(Doctor).where(Doctor.id == doctor_id).with_for_update()
    )
    if doctor is None:
        raise HTTPException(status_code=404, detail="Doctor not found")
    query = select(Appointment).where(
        Appointment.doctor_id == doctor_id,
        Appointment.status.in_(["SCHEDULED", "CONFIRMED", "RESCHEDULED"]),
        Appointment.scheduled_at < scheduled_end_at,
        Appointment.scheduled_end_at > scheduled_at,
    )
    if excluded_appointment_id is not None:
        query = query.where(Appointment.id != excluded_appointment_id)
    if db.scalar(query) is not None:
        raise HTTPException(status_code=409, detail="Doctor is already booked for this time slot")


def appointment_window(start_at: datetime) -> tuple[datetime, datetime]:
    if start_at.tzinfo is None or start_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=422,
            detail="Appointment time must be in the future and include a timezone",
        )
    duration = timedelta(minutes=settings.APPOINTMENT_DURATION_MINUTES)
    local_minute = start_at.hour * 60 + start_at.minute
    if (
        start_at.second != 0
        or start_at.microsecond != 0
        or local_minute < 9 * 60
        or local_minute + settings.APPOINTMENT_DURATION_MINUTES > 17 * 60
        or (local_minute - 9 * 60) % settings.APPOINTMENT_DURATION_MINUTES != 0
    ):
        raise HTTPException(
            status_code=422,
            detail="Appointment must use an available 9:00 AM to 5:00 PM time slot",
        )
    return start_at.astimezone(timezone.utc), (start_at + duration).astimezone(timezone.utc)


def audit_patient_record_access(
    db: Session,
    user: User,
    patient_id: uuid.UUID,
    endpoint: str,
) -> None:
    db.add(
        AuditLog(
            actor_id=user.id,
            action="ACCESS_PATIENT_MEDICAL_RECORD",
            resource_type="patient",
            resource_id=str(patient_id),
            metadata_json={"endpoint": endpoint},
        )
    )
    db.commit()


def condition_statement_response(record: PatientConditionStatement) -> dict:
    return {
        "id": record.id,
        "patient_id": record.patient_id,
        "recorded_by": record.recorded_by,
        "text": record.text,
        "source_language": record.source_language,
        "translations": record.translations,
        "recorded_at": record.recorded_at,
    }


@router.get("/patients/{patient_id}/condition-statements")
def list_patient_condition_statements(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_record_access(db, current_user, patient_id)
    if current_user.role == UserRole.DOCTOR:
        audit_patient_record_access(db, current_user, patient_id, "condition_statements")
    records = db.scalars(
        select(PatientConditionStatement)
        .where(PatientConditionStatement.patient_id == patient_id)
        .order_by(PatientConditionStatement.recorded_at.desc())
    )
    return [condition_statement_response(record) for record in records]


@router.post(
    "/patients/me/condition-statements",
    status_code=status.HTTP_201_CREATED,
)
def create_patient_condition_statement(
    data: PatientConditionStatementCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    record = PatientConditionStatement(
        patient_id=patient.id,
        recorded_by=current_user.id,
        text=data.text,
        source_language=data.source_language,
        translations={"en": data.english_fallback} if data.english_fallback else {},
    )
    db.add(record)
    audit(db, current_user, "CREATE_PATIENT_CONDITION_STATEMENT", "patient_condition_statement", str(record.id))
    db.commit()
    db.refresh(record)
    return condition_statement_response(record)


@router.patch("/patients/{patient_id}/condition-statements/{statement_id}/translations")
def update_patient_condition_translations(
    patient_id: uuid.UUID,
    statement_id: uuid.UUID,
    data: PatientConditionTranslationsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role not in {UserRole.ASHA, UserRole.DOCTOR}:
        raise HTTPException(status_code=403, detail="Only care team members can add translations")
    assert_record_access(db, current_user, patient_id)
    record = db.scalar(
        select(PatientConditionStatement).where(
            PatientConditionStatement.id == statement_id,
            PatientConditionStatement.patient_id == patient_id,
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Patient condition statement not found")
    if current_user.role == UserRole.DOCTOR:
        audit_patient_record_access(db, current_user, patient_id, "condition_statement_translation")
    record.translations = {**(record.translations or {}), **data.translations}
    audit(
        db,
        current_user,
        "TRANSLATE_PATIENT_CONDITION_STATEMENT",
        "patient_condition_statement",
        str(record.id),
    )
    db.commit()
    db.refresh(record)
    return condition_statement_response(record)


@router.get("/patients/{patient_id}/medical-history")
def list_medical_history(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_record_access(db, current_user, patient_id)
    if current_user.role == UserRole.DOCTOR:
        audit_patient_record_access(db, current_user, patient_id, "medical_history")
    records = list(db.scalars(
        select(MedicalHistoryRecord)
        .where(MedicalHistoryRecord.patient_id == patient_id)
        .order_by(MedicalHistoryRecord.occurred_on.desc(), MedicalHistoryRecord.created_at.desc())
    ))
    return [
        {
            "id": record.id,
            "patient_id": record.patient_id,
            "recorded_by": record.recorded_by,
            "recorded_by_name": user_name(db, record.recorded_by),
            "title": record.title,
            "details": record.details,
            "occurred_on": record.occurred_on,
            "created_at": record.created_at,
        }
        for record in records
    ]


@router.post("/patients/{patient_id}/medical-history", status_code=status.HTTP_201_CREATED)
def add_medical_history(
    patient_id: uuid.UUID,
    data: MedicalHistoryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    patient = assert_record_writer(db, current_user, patient_id)
    record = MedicalHistoryRecord(patient_id=patient.id, recorded_by=current_user.id, **data.model_dump())
    db.add(record)
    audit(db, current_user, "CREATE_MEDICAL_HISTORY", "medical_history_record", str(record.id))
    db.commit()
    db.refresh(record)
    return record


@router.get("/patients/{patient_id}/allergies")
def list_patient_allergies(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_record_access(db, current_user, patient_id)
    if current_user.role == UserRole.DOCTOR:
        audit_patient_record_access(db, current_user, patient_id, "allergies")
    records = list(db.scalars(
        select(PatientAllergy)
        .where(PatientAllergy.patient_id == patient_id)
        .order_by(PatientAllergy.noted_at.desc())
    ))
    return [
        {
            "id": record.id,
            "patient_id": record.patient_id,
            "recorded_by": record.recorded_by,
            "recorded_by_name": user_name(db, record.recorded_by),
            "allergen": record.allergen,
            "reaction": record.reaction,
            "severity": record.severity,
            "status": record.status,
            "noted_at": record.noted_at,
        }
        for record in records
    ]


@router.post("/patients/{patient_id}/allergies", status_code=status.HTTP_201_CREATED)
def add_patient_allergy(
    patient_id: uuid.UUID,
    data: AllergyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    patient = assert_record_writer(db, current_user, patient_id)
    allergy = PatientAllergy(patient_id=patient.id, recorded_by=current_user.id, **data.model_dump())
    db.add(allergy)
    audit(db, current_user, "CREATE_PATIENT_ALLERGY", "patient_allergy", str(allergy.id))
    db.commit()
    db.refresh(allergy)
    return allergy


@router.get("/patients/{patient_id}/medications")
def list_patient_medications(
    patient_id: uuid.UUID,
    active_only: bool = True,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_record_access(db, current_user, patient_id)
    if current_user.role == UserRole.DOCTOR:
        audit_patient_record_access(db, current_user, patient_id, "medications")
    query = select(PatientMedication).where(PatientMedication.patient_id == patient_id)
    if active_only:
        query = query.where(PatientMedication.is_active.is_(True))
    records = list(db.scalars(query.order_by(PatientMedication.start_date.desc())))
    return [
        {
            "id": record.id,
            "patient_id": record.patient_id,
            "prescribed_by": record.prescribed_by,
            "prescribed_by_name": user_name(db, record.prescribed_by),
            "medication_name": record.medication_name,
            "dosage": record.dosage,
            "frequency": record.frequency,
            "start_date": record.start_date,
            "end_date": record.end_date,
            "is_active": record.is_active,
            "notes": record.notes,
            "created_at": record.created_at,
        }
        for record in records
    ]


@router.post("/patients/{patient_id}/medications", status_code=status.HTTP_201_CREATED)
def add_patient_medication(
    patient_id: uuid.UUID,
    data: MedicationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    patient = assert_record_writer(db, current_user, patient_id)
    if data.end_date is not None and data.end_date < data.start_date:
        raise HTTPException(status_code=422, detail="Medication end date cannot precede start date")
    medication = PatientMedication(
        patient_id=patient.id,
        prescribed_by=current_user.id if current_user.role == UserRole.DOCTOR else None,
        **data.model_dump(),
    )
    db.add(medication)
    audit(db, current_user, "CREATE_PATIENT_MEDICATION", "patient_medication", str(medication.id))
    db.commit()
    db.refresh(medication)
    return medication


@router.patch("/patients/{patient_id}/medications/{medication_id}")
def update_patient_medication(
    patient_id: uuid.UUID,
    medication_id: uuid.UUID,
    data: MedicationStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_record_writer(db, current_user, patient_id)
    medication = db.scalar(select(PatientMedication).where(
        PatientMedication.id == medication_id,
        PatientMedication.patient_id == patient_id,
    ))
    if medication is None:
        raise HTTPException(status_code=404, detail="Medication not found")
    if data.end_date is not None and data.end_date < medication.start_date:
        raise HTTPException(status_code=422, detail="Medication end date cannot precede start date")
    medication.is_active = data.is_active
    if data.end_date is not None:
        medication.end_date = data.end_date
    db.commit()
    db.refresh(medication)
    return medication


@router.get("/patients/me/consents")
def list_my_consents(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")

    return list(db.scalars(
        select(PatientConsent)
        .where(PatientConsent.patient_id == patient.id)
        .order_by(
            PatientConsent.recorded_at.desc(),
            PatientConsent.id.desc(),
        )
    ))


@router.post("/patients/me/consents", status_code=status.HTTP_201_CREATED)
def grant_my_consent(
    data: ConsentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    allowed_consent_types = {
        "PATIENT_REGISTRATION",
        "AI_HEALTH_DATA_PROCESSING",
    }

    if data.consent_type not in allowed_consent_types:
        raise HTTPException(
            status_code=422,
            detail="Unsupported consent type",
        )

    if (
        data.consent_type == "AI_HEALTH_DATA_PROCESSING"
        and data.evidence_reference != "AI_HEALTH_DATA_DISCLOSURE_V1"
    ):
        raise HTTPException(
            status_code=422,
            detail="The current AI health-data disclosure must be acknowledged first",
        )

    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")

    consent = PatientConsent(
        patient_id=patient.id,
        consent_type=data.consent_type,
        status="GRANTED",
        recorded_by=current_user.id,
        evidence_reference=data.evidence_reference,
    )

    db.add(consent)
    db.flush()

    audit(
        db,
        current_user,
        "GRANT_PATIENT_CONSENT",
        "patient_consent",
        str(consent.id),
    )

    db.commit()
    db.refresh(consent)
    return consent


@router.post("/patients/me/consents/{consent_type}/withdraw")
def withdraw_my_consent(
    consent_type: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    allowed_consent_types = {
        "PATIENT_REGISTRATION",
        "AI_HEALTH_DATA_PROCESSING",
    }

    if consent_type not in allowed_consent_types:
        raise HTTPException(
            status_code=422,
            detail="Unsupported consent type",
        )

    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")

    now = datetime.now(timezone.utc)

    consent = PatientConsent(
        patient_id=patient.id,
        consent_type=consent_type,
        status="WITHDRAWN",
        recorded_by=current_user.id,
        evidence_reference="patient_requested_withdrawal",
    )

    db.add(consent)
    db.flush()

    if consent_type == "PATIENT_REGISTRATION":
        grants = list(db.scalars(
            select(PatientAccessGrant).where(
                PatientAccessGrant.patient_id == patient.id,
                PatientAccessGrant.revoked_at.is_(None),
            )
        ))

        for grant in grants:
            grant.revoked_at = now
            audit(
                db,
                current_user,
                "REVOKE_ACCESS_AFTER_CONSENT_WITHDRAWAL",
                "patient_access_grant",
                str(grant.id),
            )

    audit(
        db,
        current_user,
        "WITHDRAW_PATIENT_CONSENT",
        "patient_consent",
        str(consent.id),
    )

    db.commit()
    db.refresh(consent)
    return consent


@router.get("/patients/{patient_id}/consents")
def list_patient_consents(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    assert_record_access(db, current_user, patient_id)

    return list(db.scalars(
        select(PatientConsent)
        .where(PatientConsent.patient_id == patient_id)
        .order_by(
            PatientConsent.recorded_at.desc(),
            PatientConsent.id.desc(),
        )
    ))

def assert_self_patient(db: Session, user: User, patient_id: uuid.UUID) -> Patient:
    patient = patient_for_user(db, user)
    if patient is None or patient.id != patient_id:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


@router.post("/asha/patients/{patient_id}/vitals", status_code=status.HTTP_201_CREATED)
def record_vitals(
    patient_id: uuid.UUID,
    data: VitalCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    patient = assert_asha_patient(db, current_user, patient_id)
    record = VitalRecord(patient_id=patient.id, recorded_by=current_user.id, **data.model_dump())
    db.add(record)
    audit(db, current_user, "CREATE_VITAL_RECORD", "vital_record", str(record.id))
    db.commit()
    db.refresh(record)
    return record


@router.get("/patients/{patient_id}/vitals")
def list_vitals(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role == UserRole.ASHA:
        assert_asha_patient(db, current_user, patient_id)
    elif current_user.role == UserRole.DOCTOR:
        assert_doctor_patient(db, current_user, patient_id)
        audit_patient_record_access(db, current_user, patient_id, "vitals")
    elif current_user.role == UserRole.PATIENT:
        assert_self_patient(db, current_user, patient_id)
    else:
        raise HTTPException(status_code=403, detail="Clinical access is not granted to administrators")
    records = list(db.scalars(select(VitalRecord).where(VitalRecord.patient_id == patient_id).order_by(VitalRecord.recorded_at.desc())))
    return [
        {
            "id": record.id,
            "patient_id": record.patient_id,
            "recorded_by": record.recorded_by,
            "recorded_by_name": user_name(db, record.recorded_by),
            "temperature_c": record.temperature_c,
            "pulse_rate": record.pulse_rate,
            "systolic_bp": record.systolic_bp,
            "diastolic_bp": record.diastolic_bp,
            "respiratory_rate": record.respiratory_rate,
            "oxygen_saturation": record.oxygen_saturation,
            "blood_sugar_mg_dl": record.blood_sugar_mg_dl,
            "weight_kg": record.weight_kg,
            "notes": record.notes,
            "recorded_at": record.recorded_at,
        }
        for record in records
    ]


@router.post("/asha/patients/{patient_id}/reports", status_code=status.HTTP_201_CREATED)
async def upload_report(
    patient_id: uuid.UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    patient = assert_asha_patient(db, current_user, patient_id)
    allowed_types = {"application/pdf", "image/jpeg", "image/png"}
    if file.content_type not in allowed_types:
        raise HTTPException(status_code=415, detail="Only PDF, JPEG, and PNG reports are supported")
    payload = await file.read()
    if not payload or len(payload) > settings.MAX_REPORT_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Report file is empty or too large")
    suffix = Path(file.filename or "report").suffix.lower()
    if suffix not in {".pdf", ".jpg", ".jpeg", ".png"}:
        raise HTTPException(status_code=415, detail="Unsupported report extension")
    storage_key = f"{uuid.uuid4().hex}{suffix}"
    try:
        medical_report_storage.upload(
            storage_key=storage_key,
            payload=payload,
            content_type=file.content_type,
        )
    except StorageError as exc:
        raise HTTPException(status_code=503, detail="Report storage is unavailable") from exc
    report = MedicalReport(
        patient_id=patient.id,
        uploaded_by=current_user.id,
        file_name=Path(file.filename or "report").name[:255],
        storage_key=storage_key,
        content_type=file.content_type,
        size_bytes=len(payload),
        checksum=hashlib.sha256(payload).hexdigest(),
    )
    db.add(report)
    audit(db, current_user, "UPLOAD_MEDICAL_REPORT", "medical_report", str(report.id))
    db.flush()
    report_type = report_metadata_response(report)["report_type"]
    create_notification_once(
        db,
        user_id=patient.user_id,
        notification_type="REPORT_UPLOADED",
        title="New medical report",
        body=f"A new {report_type} report is available in your health records.",
        source_id=f"medical-report:{report.id}:uploaded",
    )
    db.commit()
    db.refresh(report)
    return report_metadata_response(report)


@router.get("/patients/{patient_id}/reports")
def list_reports(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role == UserRole.ASHA:
        assert_asha_patient(db, current_user, patient_id)
    elif current_user.role == UserRole.DOCTOR:
        assert_doctor_patient(db, current_user, patient_id)
        audit_patient_record_access(db, current_user, patient_id, "medical_reports")
    elif current_user.role == UserRole.PATIENT:
        assert_self_patient(db, current_user, patient_id)
    else:
        raise HTTPException(status_code=403, detail="Clinical access is not granted to administrators")
    reports = db.scalars(
        select(MedicalReport)
        .where(MedicalReport.patient_id == patient_id)
        .order_by(MedicalReport.created_at.desc())
    )
    return [
        {
            **report_metadata_response(report),
            "uploaded_by_name": user_name(db, report.uploaded_by),
        }
        for report in reports
    ]


@router.get("/patients/{patient_id}/reports/{report_id}")
def download_report(
    patient_id: uuid.UUID,
    report_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role == UserRole.ASHA:
        assert_asha_patient(db, current_user, patient_id)
    elif current_user.role == UserRole.DOCTOR:
        assert_doctor_patient(db, current_user, patient_id)
    elif current_user.role == UserRole.PATIENT:
        assert_self_patient(db, current_user, patient_id)
    else:
        raise HTTPException(status_code=403, detail="Clinical access is not granted to administrators")
    report = db.scalar(select(MedicalReport).where(MedicalReport.id == report_id, MedicalReport.patient_id == patient_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    if current_user.role == UserRole.DOCTOR:
        audit_patient_record_access(
            db, current_user, patient_id, f"medical_report:{report.id}"
        )
    if medical_report_storage.is_cloud:
        try:
            return RedirectResponse(medical_report_storage.signed_download_url(report.storage_key))
        except StorageError as exc:
            raise HTTPException(status_code=503, detail="Report storage is unavailable") from exc
    try:
        path = medical_report_storage.local_path(report.storage_key)
    except StorageError as exc:
        raise HTTPException(status_code=404, detail="Report file not found") from exc
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Report file not found")
    return FileResponse(path, media_type=report.content_type, filename=report.file_name)


@router.post("/asha/patients/{patient_id}/appointments", status_code=status.HTTP_201_CREATED)
def schedule_appointment(
    patient_id: uuid.UUID,
    data: AppointmentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    patient = assert_asha_patient(db, current_user, patient_id)
    doctor = db.get(Doctor, data.doctor_id)
    if doctor is None:
        raise HTTPException(status_code=404, detail="Doctor not found")
    doctor_user = db.get(User, doctor.user_id)
    if (
        doctor_user is None
        or doctor_user.is_active is not True
        or doctor_user.password_set_at is None
    ):
        raise HTTPException(status_code=403, detail="An active, activated doctor profile is required")
    scheduled_at, scheduled_end_at = appointment_window(data.scheduled_at)
    ensure_appointment_slot_available(
        db, doctor.id, scheduled_at, scheduled_end_at
    )
    appointment = Appointment(
        patient_id=patient.id,
        doctor_id=doctor.id,
        scheduled_by=current_user.id,
        scheduled_at=scheduled_at,
        scheduled_end_at=scheduled_end_at,
        reason=data.reason.strip(),
    )
    db.add(appointment)
    db.flush()
    db.add(AppointmentStatusHistory(appointment_id=appointment.id, status="SCHEDULED", changed_by=current_user.id))
    audit(db, current_user, "CREATE_APPOINTMENT", "appointment", str(appointment.id))
    notify_appointment_participants(
        db,
        appointment,
        notification_type="APPOINTMENT_SCHEDULED",
        title="Appointment scheduled",
        body=f"An appointment has been scheduled for {appointment.scheduled_at.isoformat()} with Dr. {doctor_user.full_name}.",
        source_id=f"appointment:{appointment.id}:scheduled",
    )
    db.commit()
    db.refresh(appointment)
    return patient_appointment_response(db, appointment)


@router.get("/doctors/{doctor_id}/availability")
def doctor_availability(
    doctor_id: uuid.UUID,
    day: date = Query(...),
    timezone_offset_minutes: int = Query(default=0, ge=-720, le=840),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA, UserRole.ADMIN, UserRole.DOCTOR)),
):
    doctor = db.get(Doctor, doctor_id)
    if doctor is None:
        raise HTTPException(status_code=404, detail="Doctor not found")
    doctor_user = db.get(User, doctor.user_id)
    if (
        doctor_user is None
        or doctor_user.is_active is not True
        or doctor_user.password_set_at is None
    ):
        raise HTTPException(status_code=403, detail="An active, activated doctor profile is required")
    if current_user.role == UserRole.DOCTOR:
        current_doctor = doctor_for_user(db, current_user)
        if current_doctor is None or current_doctor.id != doctor.id:
            raise HTTPException(status_code=403, detail="Doctors can only view their own availability")
    local_timezone = timezone(timedelta(minutes=timezone_offset_minutes))
    start = datetime.combine(day, time.min, tzinfo=local_timezone).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=local_timezone).astimezone(timezone.utc)
    appointments = list(db.scalars(
        select(Appointment)
        .where(
            Appointment.doctor_id == doctor.id,
            Appointment.status.in_(["SCHEDULED", "CONFIRMED", "RESCHEDULED"]),
            Appointment.scheduled_at < end,
            Appointment.scheduled_end_at > start,
        )
        .order_by(Appointment.scheduled_at)
    ))
    busy_slots = [
        {
            "appointment_id": appointment.id,
            "scheduled_at": appointment.scheduled_at,
            "scheduled_end_at": appointment.scheduled_end_at,
            "status": appointment.status,
        }
        for appointment in appointments
    ]
    duration = timedelta(minutes=settings.APPOINTMENT_DURATION_MINUTES)
    local_start = datetime.combine(day, time(hour=9), tzinfo=local_timezone)
    local_end = datetime.combine(day, time(hour=17), tzinfo=local_timezone)
    available_slots = []
    slot = local_start
    while slot + duration <= local_end:
        utc_slot = slot.astimezone(timezone.utc)
        if not any(
            appointment.scheduled_at < utc_slot + duration
            and appointment.scheduled_end_at > utc_slot
            for appointment in appointments
        ):
            available_slots.append({
                "start_at": utc_slot,
                "end_at": (slot + duration).astimezone(timezone.utc),
            })
        slot += duration
    return {
        "doctor_id": doctor.id,
        "date": day,
        "duration_minutes": settings.APPOINTMENT_DURATION_MINUTES,
        "timezone_offset_minutes": timezone_offset_minutes,
        "busy_slots": busy_slots,
        "available_slots": available_slots,
    }


@router.get("/asha/doctors")
def eligible_asha_doctors(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    """List active, activated doctors for an assigned patient's appointment."""
    assert_asha_patient(db, current_user, patient_id)
    doctors = db.scalars(
        select(Doctor)
        .join(User, User.id == Doctor.user_id)
        .where(
            User.is_active.is_(True),
            User.password_set_at.is_not(None),
        )
        .order_by(User.full_name)
    )
    return [
        {
            "id": doctor.id,
            "doctor_code": doctor.doctor_code,
            "full_name": doctor.user.full_name,
            "qualification": doctor.qualification,
            "specialization": doctor.specialization,
            "facility_name": doctor.facility_name,
            "facility_address": doctor.facility_address,
        }
        for doctor in doctors
    ]


@router.patch("/doctors/appointments/{appointment_id}/reschedule")
def reschedule_appointment(
    appointment_id: uuid.UUID,
    data: AppointmentReschedule,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    appointment = db.scalar(
        select(Appointment).where(
            Appointment.id == appointment_id,
            Appointment.doctor_id == doctor.id,
        ).with_for_update()
    )
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    assert_doctor_patient(db, current_user, appointment.patient_id)
    if appointment.status not in {"SCHEDULED", "CONFIRMED", "RESCHEDULED"}:
        raise HTTPException(status_code=409, detail="Only scheduled appointments can be rescheduled")
    if data.scheduled_at == appointment.scheduled_at:
        raise HTTPException(status_code=409, detail="Appointment already has this scheduled time")
    scheduled_at, scheduled_end_at = appointment_window(data.scheduled_at)
    ensure_appointment_slot_available(
        db, doctor.id, scheduled_at, scheduled_end_at, appointment.id
    )
    appointment.scheduled_at = scheduled_at
    appointment.scheduled_end_at = scheduled_end_at
    appointment.status = "RESCHEDULED"
    history = AppointmentStatusHistory(
        appointment_id=appointment.id,
        status="RESCHEDULED",
        changed_by=current_user.id,
        note="Appointment time changed",
    )
    db.add(history)
    audit(db, current_user, "RESCHEDULE_APPOINTMENT", "appointment", str(appointment.id))
    notify_appointment_participants(
        db,
        appointment,
        notification_type="APPOINTMENT_RESCHEDULED",
        title="Appointment rescheduled",
        body=f"Your appointment has been rescheduled to {appointment.scheduled_at.isoformat()}.",
        source_id=f"appointment:{appointment.id}:rescheduled:{history.id}",
    )
    db.commit()
    db.refresh(appointment)
    return patient_appointment_response(db, appointment)


@router.get("/patients/me/appointments")
def patient_appointments(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    appointments = list(db.scalars(
        select(Appointment)
        .where(Appointment.patient_id == patient.id)
        .order_by(Appointment.scheduled_at.desc())
    ))
    return [patient_appointment_response(db, appointment) for appointment in appointments]


@router.get("/doctors/appointments")
def doctor_appointments(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    appointments = list(db.scalars(
        select(Appointment)
        .join(Patient, Patient.id == Appointment.patient_id)
        .where(
            Appointment.doctor_id == doctor.id,
            Patient.user_id.is_not(None),
        )
        .order_by(Appointment.scheduled_at.desc())
    ).unique())
    visible_appointments = []
    for appointment in appointments:
        if not has_active_registration_consent(db, appointment.patient_id):
            continue
        try:
            assert_doctor_patient(db, current_user, appointment.patient_id)
        except HTTPException as error:
            if error.status_code == status.HTTP_404_NOT_FOUND:
                continue
            raise
        audit_patient_record_access(
            db, current_user, appointment.patient_id, f"appointment:{appointment.id}"
        )
        visible_appointments.append(
            patient_appointment_response(
                db, appointment, include_patient_details=True
            )
        )
    return visible_appointments


@router.get("/doctors/patients")
def doctor_patients(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    active_grant = select(PatientAccessGrant.id).where(
        PatientAccessGrant.patient_id == Patient.id,
        PatientAccessGrant.doctor_id == doctor.id,
        PatientAccessGrant.revoked_at.is_(None),
        or_(
            PatientAccessGrant.expires_at.is_(None),
            PatientAccessGrant.expires_at > datetime.now(timezone.utc),
        ),
    ).exists()
    appointment_access = select(Appointment.id).where(
        Appointment.patient_id == Patient.id,
        Appointment.doctor_id == doctor.id,
        Appointment.status != "CANCELLED",
    ).exists()
    patients = list(db.scalars(
        select(Patient).where(
            or_(active_grant, appointment_access)
        )
    ).unique())
    return [
        patient_response_data(patient)
        for patient in patients
        if has_active_registration_consent(db, patient.id)
    ]


@router.get("/doctors/patients/{patient_id}", response_model=PatientProfileResponse)
def doctor_patient_profile(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    """Return a patient profile accessible through a grant or appointment."""
    patient = assert_doctor_patient(db, current_user, patient_id)
    audit_patient_record_access(db, current_user, patient.id, "doctor_patient_profile")
    return patient_response_data(patient)


@router.get("/doctors/patients/{patient_id}/treatment-history")
def doctor_patient_treatment_history(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    patient = assert_doctor_patient(db, current_user, patient_id)
    audit_patient_record_access(db, current_user, patient.id, "treatment_history")
    consultations = list(db.scalars(
        select(Consultation)
        .where(Consultation.patient_id == patient.id)
        .order_by(Consultation.created_at.desc())
    ))
    prescriptions = list(db.scalars(
        select(Prescription)
        .where(Prescription.patient_id == patient.id)
        .order_by(Prescription.issued_at.desc(), Prescription.id)
    ))
    follow_ups = list(db.scalars(
        select(FollowUp)
        .where(FollowUp.patient_id == patient.id)
        .order_by(FollowUp.due_at.desc())
    ))
    return {
        "consultations": [
            {
                "id": consultation.id,
                "appointment_id": consultation.appointment_id,
                "patient_id": consultation.patient_id,
                "doctor_id": consultation.doctor_id,
                "doctor_name": doctor_name(db, consultation.doctor_id),
                "diagnosis": consultation.diagnosis,
                "treatment_plan": consultation.treatment_plan,
                "notes": consultation.notes,
                "finalized_at": consultation.finalized_at,
                "created_at": consultation.created_at,
            }
            for consultation in consultations
        ],
        "prescriptions": [
            prescription_response(db, prescription)
            for prescription in prescriptions
        ],
        "follow_ups": [
            {
                **follow_up_response(follow_up),
                "doctor_name": doctor_name(db, follow_up.doctor_id),
            }
            for follow_up in follow_ups
        ],
    }


@router.get("/doctors/appointments/{appointment_id}")
def doctor_appointment_details(
    appointment_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    appointment = db.scalar(
        select(Appointment).where(
            Appointment.id == appointment_id,
            Appointment.doctor_id == doctor.id,
        )
    )
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    assert_doctor_patient(db, current_user, appointment.patient_id)
    audit_patient_record_access(
        db, current_user, appointment.patient_id, f"appointment:{appointment.id}"
    )
    return patient_appointment_response(
        db, appointment, include_patient_details=True
    )


@router.get("/asha/appointments")
def asha_appointments(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    from app.models import ASHAWorker, PatientAssignment
    asha = db.scalar(select(ASHAWorker).where(ASHAWorker.user_id == current_user.id))
    if asha is None:
        raise HTTPException(status_code=400, detail="Complete your ASHA profile first")
    appointments = list(db.scalars(
        select(Appointment)
        .join(PatientAssignment, PatientAssignment.patient_id == Appointment.patient_id)
        .where(PatientAssignment.asha_worker_id == asha.id, PatientAssignment.is_current.is_(True))
        .order_by(Appointment.scheduled_at.desc())
    ))
    return [
        patient_appointment_response(db, appointment)
        for appointment in appointments
        if has_active_registration_consent(db, appointment.patient_id)
    ]


@router.patch("/doctors/appointments/{appointment_id}/status")
def update_appointment_status(
    appointment_id: uuid.UUID,
    data: AppointmentStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    appointment = db.scalar(
        select(Appointment)
        .where(
            Appointment.id == appointment_id,
            Appointment.doctor_id == (doctor.id if doctor else None),
        )
        .with_for_update()
    )
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    assert_doctor_patient(db, current_user, appointment.patient_id)
    valid_transitions = {
        "SCHEDULED": {"CONFIRMED", "ATTENDED", "MISSED", "CANCELLED", "COMPLETED"},
        "CONFIRMED": {"ATTENDED", "MISSED", "CANCELLED", "COMPLETED"},
        "RESCHEDULED": {"CONFIRMED", "ATTENDED", "MISSED", "CANCELLED", "COMPLETED"},
    }
    if data.status not in valid_transitions.get(appointment.status, set()):
        raise HTTPException(status_code=409, detail="Conflicting appointment status transition")
    appointment.status = data.status
    history = AppointmentStatusHistory(
        appointment_id=appointment.id,
        status=data.status,
        changed_by=current_user.id,
        note=data.note,
    )
    db.add(history)
    db.flush()
    audit(db, current_user, "UPDATE_APPOINTMENT_STATUS", "appointment", str(appointment.id))
    notify_appointment_participants(
        db,
        appointment,
        notification_type=f"APPOINTMENT_{data.status}",
        title=f"Appointment {data.status.lower()}",
        body=f"The appointment status was updated to {data.status.lower()}.",
        source_id=f"appointment:{appointment.id}:status:{history.id}",
        exclude_user_id=current_user.id,
    )
    db.commit()
    return patient_appointment_response(db, appointment)


@router.post("/patients/me/appointments/{appointment_id}/attendance")
def report_appointment_attendance(
    appointment_id: uuid.UUID,
    data: PatientAttendanceReport,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    appointment = db.scalar(
        select(Appointment).where(
            Appointment.id == appointment_id,
            Appointment.patient_id == patient.id,
        ).with_for_update()
    )
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    if appointment.status == "CANCELLED":
        raise HTTPException(status_code=409, detail="Appointment cannot receive an attendance report")
    existing_report = db.scalar(
        select(AppointmentStatusHistory).where(
            AppointmentStatusHistory.appointment_id == appointment.id,
            AppointmentStatusHistory.status.in_([
                "PATIENT_REPORTED_ATTENDED",
                "PATIENT_REPORTED_MISSED",
            ]),
        )
    )
    if existing_report is not None:
        raise HTTPException(status_code=409, detail="Patient attendance was already reported")
    reported_status = (
        "PATIENT_REPORTED_ATTENDED" if data.attended else "PATIENT_REPORTED_MISSED"
    )
    history = AppointmentStatusHistory(
        appointment_id=appointment.id,
        status=reported_status,
        changed_by=current_user.id,
        note=data.note,
    )
    db.add(history)
    if not data.attended:
        source_id = f"appointment:{appointment.id}:patient-reported-missed:{history.id}"
        create_notification_once(
            db,
            user_id=current_user.id,
            notification_type="PATIENT_REPORTED_MISSED_APPOINTMENT",
            title="Missed appointment report saved",
            body="Your report was sent to your ASHA worker for follow-up.",
            source_id=source_id,
        )
        asha_user = current_asha_user_for_patient(db, patient.id)
        if asha_user is not None:
            create_notification_once(
                db,
                user_id=asha_user.id,
                notification_type="PATIENT_REPORTED_MISSED_APPOINTMENT",
                title="Patient reported a missed appointment",
                body=f"{patient.patient_code} reported missing an appointment and may need help rescheduling.",
                source_id=source_id,
            )
    audit(
        db,
        current_user,
        "REPORT_APPOINTMENT_ATTENDANCE",
        "appointment",
        str(appointment.id),
    )
    db.commit()
    db.refresh(appointment)
    return patient_appointment_response(db, appointment)


@router.patch("/doctors/appointments/{appointment_id}/attendance")
def confirm_appointment_attendance(
    appointment_id: uuid.UUID,
    data: AttendanceConfirmUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    appointment = db.scalar(
        select(Appointment).where(
            Appointment.id == appointment_id,
            Appointment.doctor_id == doctor.id,
        ).with_for_update()
    )
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    patient = assert_doctor_patient(db, current_user, appointment.patient_id)
    if appointment.status not in {"SCHEDULED", "CONFIRMED", "RESCHEDULED", "COMPLETED"}:
        raise HTTPException(status_code=409, detail="Facility attendance is already confirmed")
    appointment.status = data.status
    history = AppointmentStatusHistory(
        appointment_id=appointment.id,
        status=data.status,
        changed_by=current_user.id,
        note=data.note,
    )
    db.add(history)
    db.flush()
    audit(
        db,
        current_user,
        "CONFIRM_APPOINTMENT_ATTENDANCE",
        "appointment",
        str(appointment.id),
    )
    notify_appointment_participants(
        db,
        appointment,
        notification_type=f"APPOINTMENT_{data.status}",
        title=f"Appointment marked {data.status.lower()}",
        body=(
            "Your appointment was marked as missed. Contact your ASHA worker if you need help."
            if data.status == "MISSED"
            else "Your appointment was marked as attended."
        ),
        source_id=f"appointment:{appointment.id}:attendance:{history.id}",
        exclude_user_id=current_user.id,
    )
    db.commit()
    db.refresh(appointment)
    return patient_appointment_response(db, appointment)


@router.post("/doctors/appointments/{appointment_id}/consultation", status_code=status.HTTP_201_CREATED)
def create_consultation(
    appointment_id: uuid.UUID,
    data: ConsultationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    appointment = db.scalar(select(Appointment).where(Appointment.id == appointment_id, Appointment.doctor_id == (doctor.id if doctor else None)))
    if appointment is None or doctor is None:
        raise HTTPException(status_code=404, detail="Appointment not found")
    assert_doctor_patient(db, current_user, appointment.patient_id)
    if db.scalar(select(Consultation).where(Consultation.appointment_id == appointment.id)):
        raise HTTPException(status_code=409, detail="Consultation already exists")
    consultation = Consultation(appointment_id=appointment.id, patient_id=appointment.patient_id, doctor_id=doctor.id, **data.model_dump())
    db.add(consultation)
    audit(db, current_user, "CREATE_CONSULTATION", "consultation", str(consultation.id))
    db.commit()
    db.refresh(consultation)
    return consultation


@router.post("/doctors/consultations/{consultation_id}/prescription", status_code=status.HTTP_201_CREATED)
def create_prescription(
    consultation_id: uuid.UUID,
    data: PrescriptionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    consultation = db.scalar(select(Consultation).where(Consultation.id == consultation_id, Consultation.doctor_id == (doctor.id if doctor else None)))
    if consultation is None or doctor is None:
        raise HTTPException(status_code=404, detail="Consultation not found")
    assert_doctor_patient(db, current_user, consultation.patient_id)
    prescription = Prescription(consultation_id=consultation.id, patient_id=consultation.patient_id, doctor_id=doctor.id)
    db.add(prescription)
    db.flush()
    for item in data.items:
        db.add(PrescriptionItem(prescription_id=prescription.id, **item.model_dump()))
    audit(db, current_user, "CREATE_PRESCRIPTION", "prescription", str(prescription.id))
    db.commit()
    db.refresh(prescription)
    return prescription


@router.get("/patients/me/prescriptions")
def patient_prescriptions(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    prescriptions = list(db.scalars(
        select(Prescription)
        .where(
            Prescription.patient_id == patient.id,
            Prescription.status == "FINALIZED",
        )
        .order_by(Prescription.finalized_at.desc())
    ))
    return [prescription_response(db, prescription) for prescription in prescriptions]


@router.post("/doctors/prescriptions/{prescription_id}/finalize")
def finalize_prescription(
    prescription_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    prescription = db.scalar(select(Prescription).where(Prescription.id == prescription_id, Prescription.doctor_id == (doctor.id if doctor else None)))
    if prescription is None:
        raise HTTPException(status_code=404, detail="Prescription not found")
    assert_doctor_patient(db, current_user, prescription.patient_id)
    if prescription.status != "DRAFT":
        raise HTTPException(status_code=409, detail="Prescription is already finalized")
    now = datetime.now(timezone.utc)
    prescription.status = "FINALIZED"
    prescription.issued_at = now
    prescription.finalized_at = now
    audit(db, current_user, "FINALIZE_PRESCRIPTION", "prescription", str(prescription.id))
    db.commit()
    return prescription


@router.post("/doctors/patients/{patient_id}/follow-ups", status_code=status.HTTP_201_CREATED)
def create_follow_up(
    patient_id: uuid.UUID,
    data: FollowUpCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    patient = assert_doctor_patient(db, current_user, patient_id)
    doctor = doctor_for_user(db, current_user)
    if data.due_at.tzinfo is None or data.due_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Follow-up date must be in the future and include a timezone")

    appointment = None
    consultation = None
    prescription = None
    if data.appointment_id is not None:
        appointment = db.scalar(
            select(Appointment).where(
                Appointment.id == data.appointment_id,
                Appointment.patient_id == patient.id,
                Appointment.doctor_id == doctor.id,
            )
        )
        if appointment is None:
            raise HTTPException(status_code=404, detail="Related appointment not found")
    if data.consultation_id is not None:
        consultation = db.scalar(
            select(Consultation).where(
                Consultation.id == data.consultation_id,
                Consultation.patient_id == patient.id,
                Consultation.doctor_id == doctor.id,
            )
        )
        if consultation is None:
            raise HTTPException(status_code=404, detail="Related consultation not found")
        if appointment is not None and consultation.appointment_id != appointment.id:
            raise HTTPException(status_code=422, detail="Consultation does not belong to the selected appointment")
        appointment = appointment or db.get(Appointment, consultation.appointment_id)
    if data.prescription_id is not None:
        prescription = db.scalar(
            select(Prescription).where(
                Prescription.id == data.prescription_id,
                Prescription.patient_id == patient.id,
                Prescription.doctor_id == doctor.id,
            )
        )
        if prescription is None:
            raise HTTPException(status_code=404, detail="Related prescription not found")
        if consultation is not None and prescription.consultation_id != consultation.id:
            raise HTTPException(status_code=422, detail="Prescription does not belong to the selected consultation")
        consultation = consultation or db.get(Consultation, prescription.consultation_id)
        if appointment is None and consultation is not None:
            appointment = db.get(Appointment, consultation.appointment_id)

    follow_up = FollowUp(
        patient_id=patient.id,
        doctor_id=doctor.id,
        appointment_id=appointment.id if appointment is not None else None,
        consultation_id=consultation.id if consultation is not None else None,
        prescription_id=prescription.id if prescription is not None else None,
        due_at=data.due_at,
        reason=data.reason or "Clinical follow-up",
        instructions=data.instructions if data.instructions is not None else data.notes or "",
        notes=data.notes,
    )
    db.add(follow_up)
    audit(db, current_user, "CREATE_FOLLOW_UP", "follow_up", str(follow_up.id))
    db.flush()
    notify_patient_and_asha(
        db,
        patient,
        notification_type="FOLLOW_UP_CREATED",
        title="Follow-up scheduled",
        body=f"A follow-up is scheduled for {follow_up.due_at.isoformat()}: {follow_up.reason}",
        source_id=f"follow-up:{follow_up.id}:created",
    )
    db.commit()
    db.refresh(follow_up)
    return follow_up_response(follow_up)


@router.get("/doctors/follow-ups")
def doctor_follow_ups(
    status_filter: str = Query(
        default="ALL",
        alias="status",
        pattern="^(ALL|PENDING|COMPLETED|OVERDUE|CANCELLED)$",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    now = datetime.now(timezone.utc)
    query = (
        select(FollowUp)
        .where(FollowUp.doctor_id == doctor.id)
        .order_by(FollowUp.due_at)
    )
    follow_ups = list(db.scalars(query).unique())
    results = []
    for follow_up in follow_ups:
        if not has_active_registration_consent(db, follow_up.patient_id):
            continue
        due_at = follow_up.due_at
        if due_at.tzinfo is None:
            due_at = due_at.replace(tzinfo=timezone.utc)
        display_status = (
            "OVERDUE"
            if follow_up.status == "OPEN" and due_at < now
            else "PENDING" if follow_up.status == "OPEN" else follow_up.status
        )
        if status_filter != "ALL" and display_status != status_filter:
            continue
        record = follow_up_response(follow_up, now)
        patient = db.get(Patient, follow_up.patient_id)
        if patient is not None:
            patient_user = db.get(User, patient.user_id)
            record["patient_name"] = patient_user.full_name if patient_user else None
            record["patient_code"] = patient.patient_code
        results.append(record)
    return results


@router.get("/asha/follow-ups")
def asha_follow_ups(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha = db.scalar(select(ASHAWorker).where(ASHAWorker.user_id == current_user.id))
    if asha is None:
        raise HTTPException(status_code=400, detail="Complete your ASHA profile first")
    follow_ups = db.scalars(
        select(FollowUp)
        .join(PatientAssignment, PatientAssignment.patient_id == FollowUp.patient_id)
        .where(
            PatientAssignment.asha_worker_id == asha.id,
            PatientAssignment.is_current.is_(True),
        )
        .order_by(FollowUp.due_at)
    )
    results = []
    for follow_up in follow_ups:
        if not has_active_registration_consent(db, follow_up.patient_id):
            continue
        patient = db.get(Patient, follow_up.patient_id)
        record = follow_up_response(follow_up)
        if patient is not None:
            patient_user = db.get(User, patient.user_id)
            record["patient_name"] = patient_user.full_name if patient_user else None
            record["patient_code"] = patient.patient_code
        results.append(record)
    return results


@router.patch("/asha/follow-ups/{follow_up_id}/coordination")
def update_follow_up_coordination(
    follow_up_id: uuid.UUID,
    data: FollowUpCoordinationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha = db.scalar(select(ASHAWorker).where(ASHAWorker.user_id == current_user.id))
    if asha is None:
        raise HTTPException(status_code=400, detail="Complete your ASHA profile first")
    follow_up = db.scalar(
        select(FollowUp)
        .join(PatientAssignment, PatientAssignment.patient_id == FollowUp.patient_id)
        .where(
            FollowUp.id == follow_up_id,
            PatientAssignment.asha_worker_id == asha.id,
            PatientAssignment.is_current.is_(True),
        )
    )
    if follow_up is None:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    assert_asha_patient(db, current_user, follow_up.patient_id)
    if follow_up.status == "CANCELLED":
        raise HTTPException(status_code=409, detail="Cancelled follow-ups cannot be coordinated")
    follow_up.coordination_status = data.status
    follow_up.coordination_note = data.note
    audit(db, current_user, "UPDATE_FOLLOW_UP_COORDINATION", "follow_up", str(follow_up.id))
    db.commit()
    db.refresh(follow_up)
    return follow_up_response(follow_up)


@router.patch("/doctors/follow-ups/{follow_up_id}/status")
def update_follow_up_status(
    follow_up_id: uuid.UUID,
    data: FollowUpStatusUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.DOCTOR)),
):
    doctor = active_doctor_for_user(db, current_user)
    follow_up = db.scalar(
        select(FollowUp).where(
            FollowUp.id == follow_up_id,
            FollowUp.doctor_id == doctor.id,
        )
    )
    if follow_up is None:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    assert_doctor_patient(db, current_user, follow_up.patient_id)
    if follow_up.status != "OPEN" or data.status == "OPEN":
        raise HTTPException(status_code=409, detail="Conflicting follow-up status transition")
    follow_up.status = data.status
    audit(db, current_user, "UPDATE_FOLLOW_UP_STATUS", "follow_up", str(follow_up.id))
    db.commit()
    db.refresh(follow_up)
    return follow_up_response(follow_up)


@router.get("/patients/me/follow-ups")
def patient_follow_ups(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    now = datetime.now(timezone.utc)
    follow_ups = db.scalars(
        select(FollowUp)
        .where(
            FollowUp.patient_id == patient.id,
            FollowUp.status == "OPEN",
            FollowUp.due_at >= now,
        )
        .order_by(FollowUp.due_at)
    )
    return [follow_up_response(follow_up, now) for follow_up in follow_ups]


@router.get("/patients/me/treatment-history")
def treatment_history(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    consultations = list(db.scalars(select(Consultation).where(Consultation.patient_id == patient.id).order_by(Consultation.created_at.desc())))
    prescriptions = list(db.scalars(
        select(Prescription)
        .where(
            Prescription.patient_id == patient.id,
            Prescription.status == "FINALIZED",
        )
        .order_by(Prescription.finalized_at.desc())
    ))
    follow_ups = list(db.scalars(select(FollowUp).where(FollowUp.patient_id == patient.id).order_by(FollowUp.due_at.desc())))
    return {
        "consultations": consultations,
        "prescriptions": [prescription_response(db, prescription) for prescription in prescriptions],
        "follow_ups": [follow_up_response(follow_up) for follow_up in follow_ups],
    }


@router.get("/patients/me/profile")
def patient_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    profile = patient_response_data(patient)
    asha = db.scalar(
        select(ASHAWorker)
        .join(PatientAssignment, PatientAssignment.asha_worker_id == ASHAWorker.id)
        .where(
            PatientAssignment.patient_id == patient.id,
            PatientAssignment.is_current.is_(True),
        )
    )
    profile["asha_worker"] = None if asha is None else {
        "worker_code": asha.worker_code,
        "full_name": asha.user.full_name,
        "village": asha.village,
        "district": asha.district,
        "state": asha.state,
    }
    return profile


@router.get("/patients/me/dashboard")
def patient_dashboard(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    latest_vital = db.scalar(select(VitalRecord).where(VitalRecord.patient_id == patient.id).order_by(VitalRecord.recorded_at.desc()).limit(1))
    upcoming = list(db.scalars(
        select(Appointment)
        .where(
            Appointment.patient_id == patient.id,
            Appointment.scheduled_at >= datetime.now(timezone.utc),
            Appointment.status.in_(["SCHEDULED", "CONFIRMED", "RESCHEDULED"]),
        )
        .order_by(Appointment.scheduled_at)
        .limit(10)
    ))
    return {
        "patient_id": patient.id,
        "patient_code": patient.patient_code,
        "account_status": patient.account_status,
        "latest_vitals": latest_vital,
        "upcoming_appointments": [
            patient_appointment_response(db, appointment)
            for appointment in upcoming
        ],
    }


@router.post("/asha/patients/{patient_id}/messages", status_code=status.HTTP_201_CREATED)
def send_patient_message(
    patient_id: uuid.UUID,
    data: PatientMessageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    patient = assert_asha_patient(db, current_user, patient_id)
    if not has_explicit_registration_consent(db, patient.id):
        raise HTTPException(status_code=403, detail="Patient messaging consent is not active")
    message = PatientMessage(patient_id=patient.id, sender_id=current_user.id, recipient_id=patient.user_id, body=data.body)
    db.add(message)
    db.flush()
    create_notification_once(
        db,
        user_id=patient.user_id,
        notification_type="PATIENT_MESSAGE",
        title="New message",
        body="You have a new message from your ASHA worker.",
        source_id=f"patient-message:{message.id}:new",
    )
    audit(db, current_user, "SEND_PATIENT_MESSAGE", "patient_message", str(message.id))
    db.commit()
    db.refresh(message)
    return message


@router.get("/asha/patients/{patient_id}/messages")
def asha_patient_messages(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    patient = assert_asha_patient(db, current_user, patient_id)
    if not has_explicit_registration_consent(db, patient.id):
        raise HTTPException(status_code=403, detail="Patient messaging consent is not active")
    messages = db.scalars(
        select(PatientMessage)
        .where(
            PatientMessage.patient_id == patient.id,
            or_(
                and_(
                    PatientMessage.sender_id == current_user.id,
                    PatientMessage.recipient_id == patient.user_id,
                ),
                and_(
                    PatientMessage.sender_id == patient.user_id,
                    PatientMessage.recipient_id == current_user.id,
                ),
            ),
        )
        .order_by(PatientMessage.sent_at)
    )
    return list(messages)


@router.get("/asha/messages")
def asha_messages(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha = db.scalar(select(ASHAWorker).where(ASHAWorker.user_id == current_user.id))
    if asha is None:
        raise HTTPException(status_code=400, detail="Complete your ASHA profile first")
    rows = db.execute(
        select(PatientMessage, Patient, User)
        .join(Patient, Patient.id == PatientMessage.patient_id)
        .join(User, User.id == Patient.user_id)
        .join(PatientAssignment, PatientAssignment.patient_id == Patient.id)
        .where(
            PatientAssignment.asha_worker_id == asha.id,
            PatientAssignment.is_current.is_(True),
            or_(
                PatientMessage.sender_id == current_user.id,
                PatientMessage.recipient_id == current_user.id,
            ),
        )
        .order_by(PatientMessage.sent_at.desc())
    ).all()
    return [
        {
            "id": message.id,
            "patient_id": patient.id,
            "patient_name": patient_user.full_name,
            "patient_code": patient.patient_code,
            "sender_id": message.sender_id,
            "recipient_id": message.recipient_id,
            "body": message.body,
            "sent_at": message.sent_at,
            "read_at": message.read_at,
        }
        for message, patient, patient_user in rows
        if has_explicit_registration_consent(db, patient.id)
    ]


@router.get("/patients/me/messages")
def patient_messages(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    if not has_explicit_registration_consent(db, patient.id):
        raise HTTPException(status_code=403, detail="Patient communication consent is not active")
    asha_user = current_asha_user_for_patient(db, patient.id)
    if asha_user is None:
        return []
    return list(db.scalars(
        select(PatientMessage)
        .where(
            PatientMessage.patient_id == patient.id,
            or_(
                and_(
                    PatientMessage.sender_id == asha_user.id,
                    PatientMessage.recipient_id == current_user.id,
                ),
                and_(
                    PatientMessage.sender_id == current_user.id,
                    PatientMessage.recipient_id == asha_user.id,
                ),
            ),
        )
        .order_by(PatientMessage.sent_at)
    ))


@router.post("/patients/me/messages", status_code=status.HTTP_201_CREATED)
def reply_to_asha(
    data: PatientMessageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    if not has_explicit_registration_consent(db, patient.id):
        raise HTTPException(status_code=403, detail="Patient communication consent is not active")
    asha_user = current_asha_user_for_patient(db, patient.id)
    if asha_user is None:
        raise HTTPException(status_code=403, detail="An assigned ASHA worker is required to reply")
    message = PatientMessage(
        patient_id=patient.id,
        sender_id=current_user.id,
        recipient_id=asha_user.id,
        body=data.body,
    )
    db.add(message)
    db.flush()
    create_notification_once(
        db,
        user_id=asha_user.id,
        notification_type="PATIENT_MESSAGE_REPLY",
        title="Patient reply",
        body=f"{patient.patient_code} sent you a message.",
        source_id=f"patient-message:{message.id}:reply",
    )
    audit(db, current_user, "REPLY_TO_ASHA", "patient_message", str(message.id))
    db.commit()
    db.refresh(message)
    return message


@router.patch("/patients/me/messages/{message_id}/read")
def mark_patient_message_read(
    message_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    patient = patient_for_user(db, current_user)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient profile not found")
    message = db.scalar(
        select(PatientMessage).where(
            PatientMessage.id == message_id,
            PatientMessage.patient_id == patient.id,
            PatientMessage.recipient_id == current_user.id,
        )
    )
    if message is None:
        raise HTTPException(status_code=404, detail="Message not found")
    message.read_at = message.read_at or datetime.now(timezone.utc)
    db.commit()
    db.refresh(message)
    return message


@router.patch("/asha/messages/{message_id}/read")
def mark_asha_message_read(
    message_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha = db.scalar(select(ASHAWorker).where(ASHAWorker.user_id == current_user.id))
    if asha is None:
        raise HTTPException(status_code=400, detail="Complete your ASHA profile first")
    message = db.scalar(
        select(PatientMessage)
        .join(PatientAssignment, PatientAssignment.patient_id == PatientMessage.patient_id)
        .where(
            PatientMessage.id == message_id,
            PatientMessage.recipient_id == current_user.id,
            PatientAssignment.asha_worker_id == asha.id,
            PatientAssignment.is_current.is_(True),
        )
    )
    if message is None:
        raise HTTPException(status_code=404, detail="Message not found")
    patient = assert_asha_patient(db, current_user, message.patient_id)
    if not has_explicit_registration_consent(db, patient.id):
        raise HTTPException(status_code=403, detail="Patient messaging consent is not active")
    message.read_at = message.read_at or datetime.now(timezone.utc)
    db.commit()
    db.refresh(message)
    return message


@router.get("/asha/notifications")
def asha_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    return list(db.scalars(
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc())
    ))


@router.patch("/asha/notifications/{notification_id}/read")
def mark_asha_notification_read(
    notification_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    notification = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    notification.is_read = True
    db.commit()
    db.refresh(notification)
    return notification


@router.get("/patients/me/notifications")
def patient_notifications(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    return list(db.scalars(select(Notification).where(Notification.user_id == current_user.id).order_by(Notification.created_at.desc())))


@router.patch("/patients/me/notifications/{notification_id}/read")
def mark_patient_notification_read(
    notification_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.PATIENT)),
):
    notification = db.scalar(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    if notification is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    notification.is_read = True
    db.commit()
    db.refresh(notification)
    return notification
