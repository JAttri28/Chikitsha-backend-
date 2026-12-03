"""Celery tasks for durable appointment reminder delivery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

from celery import shared_task
from sqlalchemy import or_, select

from app.core.config import settings
from app.database.session import SessionLocal
from app.models import (
    Appointment,
    AppointmentReminder,
    ASHAWorker,
    FollowUp,
    NotificationDelivery,
    NotificationPreference,
    Patient,
    PatientAssignment,
    PatientConsent,
    User,
)
from app.services.notification_delivery import notification_delivery
from app.services.workflow_notifications import create_notification_once


logger = logging.getLogger(__name__)
ACTIVE_APPOINTMENT_STATUSES = {"SCHEDULED", "CONFIRMED", "RESCHEDULED"}
PENDING_REMINDER_STATUSES = {"PENDING", "FAILED", "PROCESSING"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _create_due_reminders(db, now: datetime) -> int:
    intervals = settings.reminder_intervals
    if not intervals:
        return 0
    appointments = db.scalars(
        select(Appointment).where(
            Appointment.status.in_(ACTIVE_APPOINTMENT_STATUSES),
            Appointment.scheduled_at > now,
            Appointment.scheduled_at <= now + timedelta(minutes=max(intervals)),
        )
    ).all()
    created = 0
    for appointment in appointments:
        for interval in intervals:
            due_at = appointment.scheduled_at - timedelta(minutes=interval)
            if due_at > now:
                continue
            reminder_key = f"{interval}m:{int(appointment.scheduled_at.timestamp())}"
            existing = db.scalar(
                select(AppointmentReminder).where(
                    AppointmentReminder.appointment_id == appointment.id,
                    AppointmentReminder.reminder_key == reminder_key,
                )
            )
            if existing is None:
                db.add(
                    AppointmentReminder(
                        appointment_id=appointment.id,
                        reminder_key=reminder_key,
                        scheduled_for=appointment.scheduled_at,
                        due_at=due_at,
                    )
                )
                created += 1
    if created:
        db.commit()
    return created


def _claim_due_reminders(db, now: datetime, limit: int = 100):
    reminders = db.scalars(
        select(AppointmentReminder)
        .where(
            AppointmentReminder.status.in_(PENDING_REMINDER_STATUSES),
            AppointmentReminder.due_at <= now,
            or_(
                AppointmentReminder.next_attempt_at.is_(None),
                AppointmentReminder.next_attempt_at <= now,
            ),
        )
        .order_by(AppointmentReminder.due_at)
        .with_for_update(skip_locked=True)
        .limit(limit)
    ).all()
    for reminder in reminders:
        reminder.status = "PROCESSING"
        reminder.attempts += 1
        reminder.next_attempt_at = now + timedelta(seconds=settings.REMINDER_RETRY_DELAY_SECONDS)
    if reminders:
        db.commit()
    return reminders


def _finish_reminder(db, reminder: AppointmentReminder, status: str, *, error: str | None = None) -> None:
    reminder.status = status
    reminder.last_error = error
    if status == "SENT":
        reminder.sent_at = utc_now()
        reminder.next_attempt_at = None
    db.commit()


def create_follow_up_notifications(db, now: datetime) -> int:
    approaching_cutoff = now + timedelta(hours=24)
    follow_ups = db.scalars(
        select(FollowUp).where(
            FollowUp.status == "OPEN",
            FollowUp.due_at <= approaching_cutoff,
        )
    ).all()
    created = 0
    for follow_up in follow_ups:
        due_at = follow_up.due_at
        if due_at.tzinfo is None:
            due_at = due_at.replace(tzinfo=timezone.utc)
        is_overdue = due_at < now
        notification_type = "FOLLOW_UP_OVERDUE" if is_overdue else "FOLLOW_UP_APPROACHING"
        notification_suffix = "overdue" if is_overdue else "approaching"
        source_id = f"follow-up:{follow_up.id}:{notification_suffix}"
        patient = db.get(Patient, follow_up.patient_id)
        if patient is None:
            continue

        patient_notification = create_notification_once(
            db,
            user_id=patient.user_id,
            notification_type=notification_type,
            source_id=source_id,
            title="Follow-up overdue" if is_overdue else "Follow-up approaching",
            body=(
                f"Your follow-up is overdue: {follow_up.reason}"
                if is_overdue
                else f"Your follow-up is due soon: {follow_up.reason}"
            ),
        )
        created += patient_notification is not None

        assignment = db.execute(
            select(ASHAWorker, User)
            .join(PatientAssignment, PatientAssignment.asha_worker_id == ASHAWorker.id)
            .join(User, User.id == ASHAWorker.user_id)
            .where(
                PatientAssignment.patient_id == patient.id,
                PatientAssignment.is_current.is_(True),
            )
        ).first()
        if assignment is None:
            continue
        consent = db.scalar(
            select(PatientConsent)
            .where(
                PatientConsent.patient_id == patient.id,
                PatientConsent.consent_type == "PATIENT_REGISTRATION",
            )
            .order_by(PatientConsent.recorded_at.desc())
        )
        if consent is not None and consent.status != "GRANTED":
            continue
        _, asha_user = assignment
        asha_notification = create_notification_once(
            db,
            user_id=asha_user.id,
            notification_type=notification_type,
            source_id=source_id,
            title="Patient follow-up overdue" if is_overdue else "Patient follow-up approaching",
            body=f"Follow-up for {patient.patient_code}: {follow_up.reason}",
        )
        created += asha_notification is not None
    return created


@shared_task(name="app.worker.tasks.process_follow_up_notifications")
def process_follow_up_notifications() -> dict[str, int]:
    db = SessionLocal()
    try:
        created = create_follow_up_notifications(db, utc_now())
        db.commit()
        return {"created": created}
    except Exception:
        db.rollback()
        logger.exception("follow_up_notification_batch_failed")
        raise
    finally:
        db.close()


@shared_task(name="app.worker.tasks.process_appointment_reminders")
def process_appointment_reminders() -> dict[str, int]:
    """Create due reminder rows and deliver a bounded batch.

    This task is invoked by Celery Beat and executed by a worker. The unique
    appointment/reminder key and PROCESSING state prevent duplicate sends
    when multiple workers are running.
    """
    db = SessionLocal()
    sent = failed = skipped = 0
    try:
        now = utc_now()
        _create_due_reminders(db, now)
        reminders = _claim_due_reminders(db, now)
        for reminder in reminders:
            appointment, patient_user = db.execute(
                select(Appointment, User)
                .join(Patient, Patient.id == Appointment.patient_id)
                .join(User, User.id == Patient.user_id)
                .where(Appointment.id == reminder.appointment_id)
            ).one_or_none() or (None, None)

            if appointment is None:
                _finish_reminder(db, reminder, "SKIPPED", error="appointment no longer exists")
                skipped += 1
                continue
            if (
                appointment.status not in ACTIVE_APPOINTMENT_STATUSES
                or appointment.scheduled_at != reminder.scheduled_for
            ):
                _finish_reminder(db, reminder, "SKIPPED", error="appointment was cancelled or rescheduled")
                skipped += 1
                continue
            if not patient_user.phone:
                _finish_reminder(db, reminder, "SKIPPED", error="patient has no phone number")
                skipped += 1
                continue
            preference = db.scalar(
                select(NotificationPreference).where(NotificationPreference.user_id == patient_user.id)
            )
            if preference is not None and (not preference.appointment_reminders or not preference.sms_enabled):
                db.add(NotificationDelivery(
                    user_id=patient_user.id,
                    notification_type="APPOINTMENT_REMINDER",
                    channel="sms",
                    status="SKIPPED",
                    error_message="patient notification preferences disabled appointment SMS reminders",
                ))
                _finish_reminder(db, reminder, "SKIPPED", error="disabled by patient notification preferences")
                skipped += 1
                continue

            result = notification_delivery.send_appointment_reminder(
                recipient=patient_user.phone,
                appointment_time=appointment.scheduled_at.isoformat(),
                reason=appointment.reason,
            )
            db.add(NotificationDelivery(
                user_id=patient_user.id,
                notification_type="APPOINTMENT_REMINDER",
                channel=result.channel,
                status=result.status.upper(),
                error_message=result.detail if result.status != "sent" else None,
                sent_at=utc_now() if result.status == "sent" else None,
            ))
            if result.status == "sent":
                _finish_reminder(db, reminder, "SENT")
                sent += 1
            elif result.status == "failed":
                if reminder.attempts >= settings.REMINDER_MAX_ATTEMPTS:
                    _finish_reminder(db, reminder, "FAILED", error=result.detail)
                else:
                    reminder.status = "PENDING"
                    reminder.last_error = result.detail
                    db.commit()
                failed += 1
            else:
                _finish_reminder(db, reminder, "SKIPPED", error=result.detail)
                skipped += 1
        return {"sent": sent, "failed": failed, "skipped": skipped}
    except Exception:
        db.rollback()
        logger.exception("appointment_reminder_batch_failed")
        raise
    finally:
        db.close()
