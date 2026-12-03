import pytest

from app.core.config import settings
from app.services import notification_delivery
from app.services.sms_gateway import (
    SmsGatewayNotConfigured,
    selected_sms_gateway,
)


def test_none_provider_does_not_select_a_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "SMS_PROVIDER", "none")

    assert selected_sms_gateway() is None


def test_opensms_is_restricted_to_explicit_development_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "SMS_PROVIDER", "opensms")
    monkeypatch.setattr(settings, "OPENSMS_ENABLED", True)
    monkeypatch.setattr(settings, "APP_ENV", "production")

    with pytest.raises(SmsGatewayNotConfigured):
        selected_sms_gateway()


def test_twilio_is_restricted_to_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "SMS_PROVIDER", "twilio")
    monkeypatch.setattr(settings, "APP_ENV", "staging")

    with pytest.raises(SmsGatewayNotConfigured):
        selected_sms_gateway()


def test_notification_sms_uses_the_selected_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, str]] = []

    class FakeGateway:
        def send(
            self,
            *,
            number: str,
            text: str,
            correlation_id: str,
        ) -> None:
            calls.append(
                {
                    "number": number,
                    "text": text,
                    "correlation_id": correlation_id,
                }
            )

    monkeypatch.setattr(settings, "SMS_PROVIDER", "twilio")
    monkeypatch.setattr(
        notification_delivery,
        "selected_sms_gateway",
        lambda: FakeGateway(),
    )
    result = notification_delivery.notification_delivery._send_sms(
        "+919000000001",
        "Reminder",
    )

    assert result.status == "sent"
    assert calls[0]["number"] == "+919000000001"
    assert calls[0]["text"] == "Reminder"
    assert len(calls[0]["correlation_id"]) == 32
