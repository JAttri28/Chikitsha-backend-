"""Token delivery boundary for activation and password-reset workflows."""

from dataclasses import dataclass
import logging
from typing import Protocol

from app.core.config import settings
from app.services.notification_delivery import notification_delivery


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TokenDeliveryResult:
    """Result of handing a token to the configured delivery boundary."""

    exposed_token: str | None = None


class TokenDelivery(Protocol):
    def deliver(self, *, purpose: str, recipient: str, token: str) -> TokenDeliveryResult:
        """Deliver a token without storing or logging the raw value."""


class ConfiguredTokenDelivery:
    """Development delivery is opt-in; provider delivery withholds the token."""

    def deliver(self, *, purpose: str, recipient: str, token: str) -> TokenDeliveryResult:
        if settings.exposes_development_tokens:
            return TokenDeliveryResult(exposed_token=token)

        result = notification_delivery.send_token(
            purpose=purpose,
            recipient=recipient,
            token=token,
        )
        logger.info(
            "token_delivery_completed",
            extra={"purpose": purpose, "channel": result.channel, "status": result.status},
        )
        return TokenDeliveryResult()


token_delivery: TokenDelivery = ConfiguredTokenDelivery()


def deliver_token(*, purpose: str, recipient: str, token: str) -> str | None:
    return token_delivery.deliver(
        purpose=purpose,
        recipient=recipient,
        token=token,
    ).exposed_token
