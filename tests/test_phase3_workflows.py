from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.security import hash_password
from app.models import (
    Appointment,
    AppointmentStatusHistory,
    ASHAWorker,
    Consultation,
    Doctor,
    FollowUp,
    MedicalReport,
    Notification,
    NotificationPreference,
    Patient,
    PatientAccessGrant,
    PatientConsent,
    Prescription,
    User,
    UserRole,
)
from app.worker.tasks import create_follow_up_notifications
from tests.conftest import make_patient


def authenticate_as(client: TestClient, user: User) -> None:
    client.app.dependency_overrides[get_current_user] = lambda: user


def make_user(db: Session, name: str, phone: str, role: UserRole) -> User:
    user = User(
        full_name=name,
        phone=phone,
        password_hash=hash_password("SyntheticTestPassword123!"),
        role=role,
        is_active=True,
        preferred_language="en",
    )
    db.add(user)
    db.flush()
    return user


def make_doctor(
    db: Session,
    name: str = "Phase 3 Doctor",
    phone: str = "9000000081",
) -> tuple[User, Doctor]:
    user = make_user(db, name, phone, UserRole.DOCTOR)
    doctor = Doctor(
        user_id=user.id,
        doctor_code=f"DOC-{phone}",
        qualification="MBBS",
        specialization="General Medicine",
        registration_number=f"REG-{phone}",
        is_verified=True,
    )
    db.add(doctor)
    db.flush()
    return user, doctor


def authorize_doctor_for_patient(
    db: Session, patient: Patient, doctor: Doctor, admin: User
) -> None:
    db.add(PatientAccessGrant(
        patient_id=patient.id,
        doctor_id=doctor.id,
        granted_by=admin.id,
    ))
    db.flush()


def grant_registration_consent(db: Session, patient: Patient, actor: User) -> None:
    db.add(PatientConsent(
        patient_id=patient.id,
        consent_type="PATIENT_REGISTRATION",
        status="GRANTED",
        recorded_by=actor.id,
    ))
    db.flush()


def test_follow_up_lifecycle_and_role_boundaries(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    asha_user, other_asha = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-P3-FOLLOWUP",
        full_name="Synthetic Follow-up Patient",
        phone="9111111101",
    )
    patient_user = db_session.get(User, patient.user_id)
    admin = make_user(db_session, "Phase 3 Admin", "9000000082", UserRole.ADMIN)
    doctor_user, doctor = make_doctor(db_session)
    authorize_doctor_for_patient(db_session, patient, doctor, admin)
    grant_registration_consent(db_session, patient, asha_user)
    appointment = Appointment(
        patient_id=patient.id,
        doctor_id=doctor.id,
        scheduled_by=asha_user.id,
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
        status="CONFIRMED",
        reason="Routine review",
    )
    db_session.add(appointment)
    db_session.flush()
    consultation = Consultation(
        appointment_id=appointment.id,
        patient_id=patient.id,
        doctor_id=doctor.id,
        diagnosis="Stable",
        treatment_plan="Continue monitoring",
    )
    db_session.add(consultation)
    db_session.flush()
    prescription = Prescription(
        consultation_id=consultation.id,
        patient_id=patient.id,
        doctor_id=doctor.id,
        status="FINALIZED",
        issued_at=datetime.now(timezone.utc),
        finalized_at=datetime.now(timezone.utc),
    )
    db_session.add(prescription)
    overdue_follow_up = FollowUp(
        patient_id=patient.id,
        doctor_id=doctor.id,
        due_at=datetime.now(timezone.utc) - timedelta(days=1),
        reason="Overdue synthetic review",
        instructions="Contact the patient.",
    )
    db_session.add(overdue_follow_up)
    db_session.commit()

    authenticate_as(api_client, doctor_user)
    created = api_client.post(
        f"/api/v1/doctors/patients/{patient.id}/follow-ups",
        json={
            "due_at": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat(),
            "reason": "Review blood pressure",
            "instructions": "Bring the home blood pressure log.",
            "appointment_id": str(appointment.id),
            "consultation_id": str(consultation.id),
            "prescription_id": str(prescription.id),
        },
    )
    assert created.status_code == 201
    follow_up_id = created.json()["id"]
    assert created.json()["reason"] == "Review blood pressure"
    assert created.json()["instructions"] == "Bring the home blood pressure log."
    assert created.json()["consultation_id"] == str(consultation.id)
    assert created.json()["prescription_id"] == str(prescription.id)
    assert api_client.post(
        f"/api/v1/doctors/patients/{patient.id}/follow-ups",
        json={
            "due_at": (datetime.now(timezone.utc) + timedelta(days=4)).isoformat(),
            "reason": "Missing appointment link",
            "appointment_id": str(uuid4()),
        },
    ).status_code == 404
    assert api_client.post(
        f"/api/v1/doctors/patients/{patient.id}/follow-ups",
        json={
            "due_at": (datetime.now(timezone.utc) + timedelta(days=4)).isoformat(),
            "reason": " ",
        },
    ).status_code == 422

    pending = api_client.get("/api/v1/doctors/follow-ups?status=PENDING")
    assert pending.status_code == 200
    assert [item["id"] for item in pending.json()] == [follow_up_id]
    overdue = api_client.get("/api/v1/doctors/follow-ups?status=OVERDUE")
    assert overdue.status_code == 200
    assert overdue.json()[0]["display_status"] == "OVERDUE"
    assert overdue.json()[0]["id"] == str(overdue_follow_up.id)
    assert api_client.get("/api/v1/doctors/follow-ups?status=INVALID").status_code == 422

    authenticate_as(api_client, asha_user)
    asha_follow_ups = api_client.get("/api/v1/asha/follow-ups")
    assert asha_follow_ups.status_code == 200
    created_follow_up = next(
        item for item in asha_follow_ups.json() if item["id"] == follow_up_id
    )
    assert created_follow_up["instructions"] == "Bring the home blood pressure log."
    coordinated = api_client.patch(
        f"/api/v1/asha/follow-ups/{follow_up_id}/coordination",
        json={"status": "CONTACTED", "note": "Patient reached."},
    )
    assert coordinated.status_code == 200
    assert coordinated.json()["coordination_status"] == "CONTACTED"
    assert coordinated.json()["instructions"] == "Bring the home blood pressure log."
    assert api_client.patch(
        f"/api/v1/asha/follow-ups/{follow_up_id}/coordination",
        json={"status": "CONTACTED", "instructions": "Changed clinical instructions"},
    ).status_code == 422

    authenticate_as(api_client, other_asha)
    assert api_client.get("/api/v1/asha/follow-ups").json() == []
    assert api_client.patch(
        f"/api/v1/asha/follow-ups/{follow_up_id}/coordination",
        json={"status": "CONTACTED"},
    ).status_code == 404

    authenticate_as(api_client, patient_user)
    patient_follow_ups = api_client.get("/api/v1/patients/me/follow-ups")
    assert patient_follow_ups.status_code == 200
    assert [item["id"] for item in patient_follow_ups.json()] == [follow_up_id]
    assert api_client.patch(
        f"/api/v1/doctors/follow-ups/{follow_up_id}/status",
        json={"status": "COMPLETED"},
    ).status_code == 403

    authenticate_as(api_client, admin)
    assert api_client.get("/api/v1/doctors/follow-ups").status_code == 403
    unrelated_doctor_user, _ = make_doctor(
        db_session, "Unrelated Follow-up Doctor", "9000000091"
    )
    authenticate_as(api_client, unrelated_doctor_user)
    assert api_client.get("/api/v1/doctors/follow-ups").json() == []

    authenticate_as(api_client, doctor_user)
    completed = api_client.patch(
        f"/api/v1/doctors/follow-ups/{follow_up_id}/status",
        json={"status": "COMPLETED"},
    )
    assert completed.status_code == 200
    assert api_client.patch(
        f"/api/v1/doctors/follow-ups/{follow_up_id}/status",
        json={"status": "COMPLETED"},
    ).status_code == 409
    assert api_client.get("/api/v1/doctors/follow-ups?status=COMPLETED").json()[0]["id"] == follow_up_id
    assert db_session.scalar(
        select(Notification).where(
            Notification.user_id == patient_user.id,
            Notification.notification_type == "FOLLOW_UP_CREATED",
        )
    ) is not None

    authenticate_as(api_client, patient_user)
    assert api_client.get("/api/v1/patients/me/follow-ups").json() == []


def test_messages_are_bidirectional_private_and_consent_scoped(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    asha_user, other_asha = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-P3-MESSAGES",
        full_name="Synthetic Message Patient",
        phone="9111111102",
    )
    patient_user = db_session.get(User, patient.user_id)

    authenticate_as(api_client, asha_user)
    assert api_client.post(
        f"/api/v1/asha/patients/{patient.id}/messages",
        json={"body": "No consent yet"},
    ).status_code == 403
    grant_registration_consent(db_session, patient, asha_user)
    db_session.commit()
    sent = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/messages",
        json={"body": "Please bring your prescription."},
    )
    assert sent.status_code == 201
    message_id = sent.json()["id"]
    assert sent.json()["read_at"] is None

    authenticate_as(api_client, patient_user)
    received = api_client.get("/api/v1/patients/me/messages")
    assert received.status_code == 200
    assert received.json()[0]["body"] == "Please bring your prescription."
    assert received.json()[0]["read_at"] is None
    reply = api_client.post(
        "/api/v1/patients/me/messages",
        json={"body": "I will bring it."},
    )
    assert reply.status_code == 201
    reply_id = reply.json()["id"]
    patient_notifications = api_client.get("/api/v1/patients/me/notifications")
    unread_message_notification = next(
        item
        for item in patient_notifications.json()
        if item["notification_type"] == "PATIENT_MESSAGE"
    )
    assert unread_message_notification["is_read"] is False
    marked_notification = api_client.patch(
        f"/api/v1/patients/me/notifications/{unread_message_notification['id']}/read"
    )
    assert marked_notification.status_code == 200
    assert marked_notification.json()["is_read"] is True

    authenticate_as(api_client, asha_user)
    thread = api_client.get(f"/api/v1/asha/patients/{patient.id}/messages")
    assert thread.status_code == 200
    assert [message["body"] for message in thread.json()] == [
        "Please bring your prescription.",
        "I will bring it.",
    ]
    assert thread.json()[1]["read_at"] is None
    all_messages = api_client.get("/api/v1/asha/messages")
    assert all_messages.status_code == 200
    assert all_messages.json()[0]["patient_name"] == "Synthetic Message Patient"
    asha_notifications = api_client.get("/api/v1/asha/notifications")
    reply_notification = next(
        item
        for item in asha_notifications.json()
        if item["notification_type"] == "PATIENT_MESSAGE_REPLY"
    )
    assert reply_notification["is_read"] is False
    assert api_client.patch(
        f"/api/v1/asha/notifications/{reply_notification['id']}/read"
    ).json()["is_read"] is True
    assert api_client.patch(
        f"/api/v1/asha/messages/{reply_id}/read"
    ).status_code == 200

    authenticate_as(api_client, patient_user)
    marked_read = api_client.patch(f"/api/v1/patients/me/messages/{message_id}/read")
    assert marked_read.status_code == 200
    assert marked_read.json()["read_at"] is not None

    authenticate_as(api_client, other_asha)
    assert api_client.get("/api/v1/asha/messages").json() == []
    assert api_client.get(f"/api/v1/asha/patients/{patient.id}/messages").status_code == 404
    assert api_client.post(
        f"/api/v1/asha/patients/{patient.id}/messages",
        json={"body": "Unrelated worker"},
    ).status_code == 404

    admin = make_user(db_session, "Message Admin", "9000000083", UserRole.ADMIN)
    doctor_user, _ = make_doctor(db_session, "Message Doctor", "9000000084")
    authenticate_as(api_client, doctor_user)
    assert api_client.get("/api/v1/asha/messages").status_code == 403
    authenticate_as(api_client, admin)
    assert api_client.get("/api/v1/patients/me/messages").status_code == 403

    db_session.add(PatientConsent(
        patient_id=patient.id,
        consent_type="PATIENT_REGISTRATION",
        status="WITHDRAWN",
        recorded_by=patient_user.id,
    ))
    db_session.commit()
    authenticate_as(api_client, asha_user)
    assert api_client.post(
        f"/api/v1/asha/patients/{patient.id}/messages",
        json={"body": "Consent withdrawn"},
    ).status_code == 403
    authenticate_as(api_client, patient_user)
    assert api_client.post(
        "/api/v1/patients/me/messages",
        json={"body": "Consent withdrawn"},
    ).status_code == 403

    notifications = db_session.scalars(
        select(Notification).where(Notification.user_id == patient_user.id)
    ).all()
    assert [item.notification_type for item in notifications].count("PATIENT_MESSAGE") == 1
    asha_notifications = db_session.scalars(
        select(Notification).where(Notification.user_id == asha_user.id)
    ).all()
    assert [item.notification_type for item in asha_notifications].count("PATIENT_MESSAGE_REPLY") == 1


def test_appointment_attendance_is_separate_and_audited(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
):
    asha_user, other_asha = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-P3-ATTEND",
        full_name="Synthetic Attendance Patient",
        phone="9111111103",
    )
    patient_user = db_session.get(User, patient.user_id)
    admin = make_user(db_session, "Attendance Admin", "9000000085", UserRole.ADMIN)
    doctor_user, doctor = make_doctor(db_session, "Attendance Doctor", "9000000086")
    authorize_doctor_for_patient(db_session, patient, doctor, admin)
    grant_registration_consent(db_session, patient, asha_user)
    db_session.commit()

    authenticate_as(api_client, asha_user)
    scheduled = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/appointments",
        json={
            "doctor_id": str(doctor.id),
            "scheduled_at": datetime.combine(
                datetime.now(timezone.utc).date() + timedelta(days=1),
                time(hour=10),
                tzinfo=timezone.utc,
            ).isoformat(),
            "reason": "Synthetic appointment",
        },
    )
    assert scheduled.status_code == 201
    appointment_id = scheduled.json()["id"]
    assert scheduled.json()["status"] == "SCHEDULED"
    assert db_session.scalar(
        select(Notification).where(
            Notification.user_id == patient_user.id,
            Notification.notification_type == "APPOINTMENT_SCHEDULED",
        )
    ) is not None

    authenticate_as(api_client, doctor_user)
    confirmed = api_client.patch(
        f"/api/v1/doctors/appointments/{appointment_id}/status",
        json={"status": "CONFIRMED"},
    )
    assert confirmed.status_code == 200
    assert api_client.patch(
        f"/api/v1/doctors/appointments/{appointment_id}/status",
        json={"status": "CANCELLED"},
    ).status_code == 200
    assert api_client.patch(
        f"/api/v1/doctors/appointments/{appointment_id}/status",
        json={"status": "CONFIRMED"},
    ).status_code == 409

    rescheduled = Appointment(
        patient_id=patient.id,
        doctor_id=doctor.id,
        scheduled_by=asha_user.id,
        scheduled_at=datetime.combine(
            datetime.now(timezone.utc).date() + timedelta(days=3),
            time(hour=10),
            tzinfo=timezone.utc,
        ),
        status="CONFIRMED",
        reason="Reschedule notification check",
    )
    db_session.add(rescheduled)
    db_session.commit()
    moved = api_client.patch(
        f"/api/v1/doctors/appointments/{rescheduled.id}/reschedule",
        json={
            "scheduled_at": (
                datetime.combine(
                    datetime.now(timezone.utc).date() + timedelta(days=4),
                    time(hour=10),
                    tzinfo=timezone.utc,
                )
            ).isoformat()
        },
    )
    assert moved.status_code == 200
    assert moved.json()["status"] == "RESCHEDULED"
    assert db_session.scalar(
        select(Notification).where(
            Notification.user_id == patient_user.id,
            Notification.notification_type == "APPOINTMENT_RESCHEDULED",
        )
    ) is not None

    # A second appointment exercises the patient-report then facility-confirm path.
    appointment = Appointment(
        patient_id=patient.id,
        doctor_id=doctor.id,
        scheduled_by=asha_user.id,
        scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        status="CONFIRMED",
        reason="Attendance check",
    )
    db_session.add(appointment)
    db_session.commit()

    authenticate_as(api_client, patient_user)
    reported = api_client.post(
        f"/api/v1/patients/me/appointments/{appointment.id}/attendance",
        json={"attended": True, "note": "I checked in at reception."},
    )
    assert reported.status_code == 200
    assert reported.json()["status"] == "CONFIRMED"
    assert reported.json()["patient_reported_attendance"]["attended"] is True
    assert api_client.post(
        f"/api/v1/patients/me/appointments/{appointment.id}/attendance",
        json={"attended": False},
    ).status_code == 409
    assert api_client.patch(
        f"/api/v1/doctors/appointments/{appointment.id}/attendance",
        json={"status": "ATTENDED"},
    ).status_code == 403

    authenticate_as(api_client, doctor_user)
    facility = api_client.patch(
        f"/api/v1/doctors/appointments/{appointment.id}/attendance",
        json={"status": "ATTENDED", "note": "Confirmed at facility."},
    )
    assert facility.status_code == 200
    assert facility.json()["status"] == "ATTENDED"
    assert facility.json()["patient_reported_attendance"]["attended"] is True
    assert facility.json()["facility_attendance"]["status"] == "ATTENDED"
    assert api_client.patch(
        f"/api/v1/doctors/appointments/{appointment.id}/attendance",
        json={"status": "MISSED"},
    ).status_code == 409

    patient_missed = Appointment(
        patient_id=patient.id,
        doctor_id=doctor.id,
        scheduled_by=asha_user.id,
        scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        status="CONFIRMED",
        reason="Patient-reported missed appointment",
    )
    db_session.add(patient_missed)
    db_session.commit()
    authenticate_as(api_client, patient_user)
    reported_missed = api_client.post(
        f"/api/v1/patients/me/appointments/{patient_missed.id}/attendance",
        json={"attended": False, "note": "Could not travel to the clinic."},
    )
    assert reported_missed.status_code == 200
    assert reported_missed.json()["status"] == "CONFIRMED"
    assert reported_missed.json()["patient_reported_attendance"]["attended"] is False
    assert db_session.scalar(
        select(Notification).where(
            Notification.user_id == asha_user.id,
            Notification.notification_type == "PATIENT_REPORTED_MISSED_APPOINTMENT",
        )
    ) is not None

    missed = Appointment(
        patient_id=patient.id,
        doctor_id=doctor.id,
        scheduled_by=asha_user.id,
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=5),
        status="SCHEDULED",
        reason="Missed notification check",
    )
    db_session.add(missed)
    db_session.commit()
    authenticate_as(api_client, doctor_user)
    missed_response = api_client.patch(
        f"/api/v1/doctors/appointments/{missed.id}/attendance",
        json={"status": "MISSED", "note": "Patient did not arrive."},
    )
    assert missed_response.status_code == 200
    assert missed_response.json()["status"] == "MISSED"
    assert db_session.scalar(
        select(Notification).where(
            Notification.user_id == asha_user.id,
            Notification.notification_type == "APPOINTMENT_MISSED",
        )
    ) is not None

    authenticate_as(api_client, asha_user)
    asha_appointments = api_client.get("/api/v1/asha/appointments")
    matching = next(
        item for item in asha_appointments.json() if item["id"] == str(appointment.id)
    )
    assert matching["patient_reported_attendance"]["attended"] is True
    assert matching["facility_attendance"]["status"] == "ATTENDED"
    assert db_session.scalars(
        select(AppointmentStatusHistory).where(
            AppointmentStatusHistory.appointment_id == appointment.id
        )
    ).all()

    authenticate_as(api_client, other_asha)
    assert api_client.get("/api/v1/asha/appointments").json() == []
    authenticate_as(api_client, admin)
    assert api_client.patch(
        f"/api/v1/doctors/appointments/{appointment.id}/attendance",
        json={"status": "ATTENDED"},
    ).status_code == 403


def test_follow_up_notifications_are_idempotent(
    db_session: Session,
    asha_users: tuple[User, User],
):
    asha_user, _ = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-P3-NOTIFY",
        full_name="Synthetic Notification Patient",
        phone="9111111104",
    )
    patient_user = db_session.get(User, patient.user_id)
    admin = make_user(db_session, "Notification Admin", "9000000087", UserRole.ADMIN)
    _, doctor = make_doctor(db_session, "Notification Doctor", "9000000088")
    authorize_doctor_for_patient(db_session, patient, doctor, admin)
    now = datetime.now(timezone.utc)
    soon = FollowUp(
        patient_id=patient.id,
        doctor_id=doctor.id,
        due_at=now + timedelta(hours=12),
        reason="Upcoming synthetic follow-up",
        instructions="Bring the report.",
    )
    overdue = FollowUp(
        patient_id=patient.id,
        doctor_id=doctor.id,
        due_at=now - timedelta(hours=1),
        reason="Overdue synthetic follow-up",
        instructions="Contact the clinic.",
    )
    db_session.add_all([soon, overdue])
    db_session.commit()

    assert create_follow_up_notifications(db_session, now) == 4
    assert create_follow_up_notifications(db_session, now) == 0
    patient_notifications = db_session.scalars(
        select(Notification).where(Notification.user_id == patient_user.id)
    ).all()
    asha_notifications = db_session.scalars(
        select(Notification).where(Notification.user_id == asha_user.id)
    ).all()
    assert sorted(item.notification_type for item in patient_notifications) == [
        "FOLLOW_UP_APPROACHING",
        "FOLLOW_UP_OVERDUE",
    ]
    assert sorted(item.notification_type for item in asha_notifications) == [
        "FOLLOW_UP_APPROACHING",
        "FOLLOW_UP_OVERDUE",
    ]

    preference = NotificationPreference(
        user_id=patient_user.id,
        in_app_enabled=False,
        email_enabled=False,
        sms_enabled=False,
        appointment_reminders=False,
    )
    db_session.add(preference)
    later = FollowUp(
        patient_id=patient.id,
        doctor_id=doctor.id,
        due_at=now + timedelta(hours=10),
        reason="Preference check",
        instructions="",
    )
    db_session.add(later)
    db_session.commit()
    assert create_follow_up_notifications(db_session, now) == 1
    assert db_session.scalar(
        select(Notification).where(
            Notification.user_id == patient_user.id,
            Notification.notification_type == "FOLLOW_UP_APPROACHING",
            Notification.source_id == f"follow-up:{later.id}:approaching",
        )
    ) is None


def test_patient_reports_are_private_and_return_safe_metadata(
    api_client: TestClient,
    db_session: Session,
    asha_users: tuple[User, User],
    monkeypatch,
    tmp_path,
):
    from app.core.config import settings

    asha_user, other_asha = asha_users
    patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-P3-REPORT",
        full_name="Synthetic Report Patient",
        phone="9111111105",
    )
    patient_user = db_session.get(User, patient.user_id)
    monkeypatch.setattr(settings, "STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))

    authenticate_as(api_client, asha_user)
    uploaded = api_client.post(
        f"/api/v1/asha/patients/{patient.id}/reports",
        files={"file": ("blood-test.pdf", b"%PDF-1.4 synthetic", "application/pdf")},
    )
    assert uploaded.status_code == 201
    assert "storage_key" not in uploaded.json()
    report_id = uploaded.json()["id"]

    authenticate_as(api_client, patient_user)
    reports = api_client.get(f"/api/v1/patients/{patient.id}/reports")
    assert reports.status_code == 200
    report = reports.json()[0]
    assert report["file_name"] == "blood-test.pdf"
    assert report["report_type"] == "PDF"
    assert report["created_at"]
    assert "storage_key" not in report
    download = api_client.get(
        f"/api/v1/patients/{patient.id}/reports/{report_id}"
    )
    assert download.status_code == 200
    assert download.content == b"%PDF-1.4 synthetic"
    report_record = db_session.get(MedicalReport, UUID(report_id))
    (Path(tmp_path) / report_record.storage_key).unlink()
    unavailable = api_client.get(
        f"/api/v1/patients/{patient.id}/reports/{report_id}"
    )
    assert unavailable.status_code == 404
    assert unavailable.json()["detail"] == "Report file not found"
    assert db_session.scalar(
        select(Notification).where(
            Notification.user_id == patient_user.id,
            Notification.notification_type == "REPORT_UPLOADED",
        )
    ) is not None

    authenticate_as(api_client, other_asha)
    assert api_client.get(f"/api/v1/patients/{patient.id}/reports").status_code == 404
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/reports/{report_id}"
    ).status_code == 404

    other_patient = make_patient(
        db_session,
        asha_user=asha_user,
        patient_code="PAT-P3-REPORT-OTHER",
        full_name="Synthetic Unrelated Report Patient",
        phone="9111111106",
    )
    authenticate_as(api_client, db_session.get(User, other_patient.user_id))
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/reports"
    ).status_code == 404
    assert api_client.get(
        f"/api/v1/patients/{patient.id}/reports/{report_id}"
    ).status_code == 404

    admin = make_user(db_session, "Report Admin", "9000000089", UserRole.ADMIN)
    authenticate_as(api_client, admin)
    assert api_client.get(f"/api/v1/patients/{patient.id}/reports").status_code == 403

    assert db_session.scalar(
        select(MedicalReport).where(MedicalReport.id == UUID(report_id))
    ) is not None


def test_synthetic_end_to_end_care_journey(
    api_client: TestClient,
    db_session: Session,
    monkeypatch,
    tmp_path,
    lgd_location_codes: dict[str, str],
):
    from app.core.config import settings

    admin = make_user(db_session, "Journey Admin", "9000000190", UserRole.ADMIN)
    db_session.commit()
    authenticate_as(api_client, admin)

    doctor_response = api_client.post(
        "/api/v1/admin/doctors",
        json={
            "full_name": "Journey Doctor",
            "phone": "9000000191",
            "qualification": "MBBS",
            "specialization": "Family Medicine",
            "registration_number": "JOURNEY-REG-1",
        },
    )
    asha_response = api_client.post(
        "/api/v1/admin/asha-workers",
        json={
            "full_name": "Journey ASHA",
            "phone": "9000000192",
            "village": "Synthetic Village",
            "district": "Synthetic District",
            "state": "Synthetic State",
            **lgd_location_codes,
        },
    )
    assert doctor_response.status_code == 201
    assert asha_response.status_code == 201

    for staff in (doctor_response, asha_response):
        activation = api_client.post(
            "/api/v1/auth/activate",
            json={
                "token": staff.json()["activation_token"],
                "new_password": "JourneyPassword123!",
            },
        )
        assert activation.status_code == 200

    doctor_user = db_session.scalar(
        select(User).where(User.phone == "9000000191")
    )
    asha_user = db_session.scalar(
        select(User).where(User.phone == "9000000192")
    )
    doctor = db_session.scalar(
        select(Doctor).where(Doctor.user_id == doctor_user.id)
    )
    asha = db_session.scalar(
        select(ASHAWorker).where(ASHAWorker.user_id == asha_user.id)
    )
    assert doctor.is_verified is True

    authenticate_as(api_client, asha_user)
    registered = api_client.post(
        "/api/v1/asha/patients",
        json={
            "full_name": "Journey Patient",
            "phone": "9000000193",
            "address": "1 Synthetic Road",
            "village": "Synthetic Village",
            "district": "Synthetic District",
            "state": "Synthetic State",
            "consent_granted": True,
        },
    )
    assert registered.status_code == 201
    patient_id = registered.json()["id"]
    patient = db_session.get(Patient, UUID(patient_id))
    patient_user = db_session.get(User, patient.user_id)
    activation = api_client.post(
        "/api/v1/auth/activate",
        json={
            "token": registered.json()["activation_token"],
            "new_password": "JourneyPassword123!",
        },
    )
    assert activation.status_code == 200
    assert patient.account_status == "ACTIVE"
    authenticate_as(api_client, patient_user)
    patient_dashboard = api_client.get("/api/v1/patients/me/dashboard")
    assert patient_dashboard.status_code == 200
    assert patient_dashboard.json()["account_status"] == "ACTIVE"

    authenticate_as(api_client, admin)
    grant = api_client.post(
        f"/api/v1/admin/patients/{patient_id}/doctor-access",
        json={"doctor_id": str(doctor.id)},
    )
    assert grant.status_code == 201

    authenticate_as(api_client, asha_user)
    scheduled = api_client.post(
        f"/api/v1/asha/patients/{patient_id}/appointments",
        json={
            "doctor_id": str(doctor.id),
            "scheduled_at": datetime.combine(
                datetime.now(timezone.utc).date() + timedelta(days=1),
                time(hour=10),
                tzinfo=timezone.utc,
            ).isoformat(),
            "reason": "Synthetic check-up",
        },
    )
    assert scheduled.status_code == 201
    appointment_id = scheduled.json()["id"]

    authenticate_as(api_client, doctor_user)
    confirmed = api_client.patch(
        f"/api/v1/doctors/appointments/{appointment_id}/status",
        json={"status": "CONFIRMED"},
    )
    assert confirmed.status_code == 200
    consultation = api_client.post(
        f"/api/v1/doctors/appointments/{appointment_id}/consultation",
        json={
            "diagnosis": "Stable",
            "treatment_plan": "Continue prescribed medicine.",
        },
    )
    assert consultation.status_code == 201
    assert db_session.get(Appointment, UUID(appointment_id)).status == "CONFIRMED"
    prescription = api_client.post(
        f"/api/v1/doctors/consultations/{consultation.json()['id']}/prescription",
        json={
            "items": [{
                "medicine_name": "Synthetic medicine",
                "dosage": "10 mg",
                "frequency": "Once daily",
                "duration": "7 days",
            }],
        },
    )
    assert prescription.status_code == 201
    finalized = api_client.post(
        f"/api/v1/doctors/prescriptions/{prescription.json()['id']}/finalize"
    )
    assert finalized.status_code == 200
    follow_up = api_client.post(
        f"/api/v1/doctors/patients/{patient_id}/follow-ups",
        json={
            "due_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
            "reason": "Review treatment response",
            "instructions": "Bring the current prescription.",
            "appointment_id": appointment_id,
            "consultation_id": consultation.json()["id"],
            "prescription_id": prescription.json()["id"],
        },
    )
    assert follow_up.status_code == 201

    authenticate_as(api_client, asha_user)
    asha_follow_ups = api_client.get("/api/v1/asha/follow-ups")
    assert asha_follow_ups.status_code == 200
    assert asha_follow_ups.json()[0]["id"] == follow_up.json()["id"]
    sent = api_client.post(
        f"/api/v1/asha/patients/{patient_id}/messages",
        json={"body": "Please bring your prescription to the next visit."},
    )
    assert sent.status_code == 201
    monkeypatch.setattr(settings, "STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    uploaded = api_client.post(
        f"/api/v1/asha/patients/{patient_id}/reports",
        files={"file": ("journey-report.pdf", b"%PDF-1.4 synthetic", "application/pdf")},
    )
    assert uploaded.status_code == 201

    authenticate_as(api_client, patient_user)
    reply = api_client.post(
        "/api/v1/patients/me/messages",
        json={"body": "I will bring it."},
    )
    assert reply.status_code == 201
    self_report = api_client.post(
        f"/api/v1/patients/me/appointments/{appointment_id}/attendance",
        json={"attended": True},
    )
    assert self_report.status_code == 200
    assert self_report.json()["status"] == "CONFIRMED"

    authenticate_as(api_client, doctor_user)
    attendance = api_client.patch(
        f"/api/v1/doctors/appointments/{appointment_id}/attendance",
        json={"status": "ATTENDED"},
    )
    assert attendance.status_code == 200
    assert attendance.json()["facility_attendance"]["status"] == "ATTENDED"

    authenticate_as(api_client, patient_user)
    patient_prescriptions = api_client.get("/api/v1/patients/me/prescriptions")
    assert patient_prescriptions.status_code == 200
    assert patient_prescriptions.json()[0]["id"] == prescription.json()["id"]
    reports = api_client.get(f"/api/v1/patients/{patient_id}/reports")
    assert reports.status_code == 200
    report_id = reports.json()[0]["id"]
    download = api_client.get(
        f"/api/v1/patients/{patient_id}/reports/{report_id}"
    )
    assert download.status_code == 200
    assert download.content == b"%PDF-1.4 synthetic"
    upcoming_follow_ups = api_client.get("/api/v1/patients/me/follow-ups")
    assert upcoming_follow_ups.status_code == 200
    assert upcoming_follow_ups.json()[0]["id"] == follow_up.json()["id"]
    assert api_client.get("/api/v1/patients/me/messages").json()[0]["body"] == (
        "Please bring your prescription to the next visit."
    )
