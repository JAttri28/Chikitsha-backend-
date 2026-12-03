"""Provider-based outbound notification delivery.

The service is deliberately separate from in-app Notification rows. Provider
failures are reported to callers and logged without logging credentials or
message contents.
"""

from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
import logging
import smtplib
from typing import Literal
from uuid import uuid4

from app.core.config import settings
from app.services.sms_gateway import (
    SmsGatewayError,
    SmsGatewayNotConfigured,
    selected_sms_gateway,
)


logger = logging.getLogger(__name__)
Channel = Literal["email", "sms"]


@dataclass(frozen=True)
class DeliveryResult:
    channel: Channel
    status: Literal["sent", "skipped", "failed"]
    detail: str | None = None


class NotificationDeliveryService:
    def send(
        self,
        *,
        channel: Channel,
        recipient: str,
        subject: str,
        body: str,
    ) -> DeliveryResult:
        if channel == "email":
            return self._send_email(recipient, subject, body)
        return self._send_sms(recipient, body)

    def send_token(self, *, purpose: str, recipient: str, token: str) -> DeliveryResult:
        channel: Channel = "email" if "@" in recipient else "sms"
        subject = "Account activation" if purpose == "account_activation" else "Password reset"
        body = (
            f"Your {purpose.replace('_', ' ')} token is: {token}. "
            "It expires according to the security policy and can only be used once."
        )
        return self.send(channel=channel, recipient=recipient, subject=subject, body=body)

    def send_appointment_reminder(
        self,
        *,
        recipient: str,
        appointment_time: str,
        reason: str | None = None,
    ) -> DeliveryResult:
        detail = f" for {reason}" if reason else ""
        body = f"Reminder: your healthcare appointment is scheduled for {appointment_time}{detail}."
        return self.send(channel="sms", recipient=recipient, subject="Appointment reminder", body=body)

    def _send_email(self, recipient: str, subject: str, body: str) -> DeliveryResult:
        if settings.EMAIL_PROVIDER == "none":
            return DeliveryResult("email", "skipped", "email provider is not configured")
        smtp_host = settings.SMTP_HOST
        from_email = settings.SMTP_FROM_EMAIL
        if not smtp_host or not from_email:
            return self._failed("email", "SMTP configuration is incomplete")
        try:
            message = EmailMessage()
            message["Subject"] = subject
            message["From"] = from_email
            message["To"] = recipient
            message.set_content(body)
            with smtplib.SMTP(smtp_host, settings.SMTP_PORT, timeout=10) as smtp:
                if settings.SMTP_USE_TLS:
                    smtp.starttls()
                if settings.SMTP_USERNAME:
                    password = (
                        settings.SMTP_PASSWORD.get_secret_value()
                        if settings.SMTP_PASSWORD
                        else ""
                    )
                    smtp.login(settings.SMTP_USERNAME, password)
                smtp.send_message(message)
            return DeliveryResult("email", "sent")
        except Exception:
            logger.exception("email_delivery_failed")
            return self._failed("email", "provider delivery failed")

    def _send_sms(self, recipient: str, body: str) -> DeliveryResult:
        if settings.SMS_PROVIDER == "none":
            return DeliveryResult("sms", "skipped", "SMS provider is not configured")
        try:
            gateway = selected_sms_gateway()
            if gateway is None:
                return DeliveryResult("sms", "skipped", "SMS provider is not configured")
            gateway.send(
                number=recipient,
                text=body,
                correlation_id=uuid4().hex,
            )
            return DeliveryResult("sms", "sent")
        except SmsGatewayNotConfigured as error:
            logger.warning(
                "sms_delivery_not_configured error_type=%s",
                type(error).__name__,
            )
            return self._failed("sms", "SMS provider is not configured")
        except SmsGatewayError as error:
            logger.warning(
                "sms_delivery_failed provider=%s error_type=%s",
                settings.SMS_PROVIDER,
                type(error).__name__,
            )
            return self._failed("sms", "provider delivery failed")

    @staticmethod
    def _failed(channel: Channel, detail: str) -> DeliveryResult:
        return DeliveryResult(channel, "failed", detail)


notification_delivery = NotificationDeliveryService()
