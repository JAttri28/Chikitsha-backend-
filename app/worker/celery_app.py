from celery import Celery

from app.core.config import settings


celery_app = Celery(
    "healthcare_backend",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.worker.tasks"],
)

celery_app.conf.update(
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    beat_schedule={
        "process-appointment-reminders": {
            "task": "app.worker.tasks.process_appointment_reminders",
            "schedule": settings.REMINDER_POLL_INTERVAL_SECONDS,
        },
        "process-follow-up-notifications": {
            "task": "app.worker.tasks.process_follow_up_notifications",
            "schedule": settings.REMINDER_POLL_INTERVAL_SECONDS,
        },
    },
)
