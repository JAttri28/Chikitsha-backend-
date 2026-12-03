from __future__ import annotations

import ipaddress
import logging
import re
from urllib.parse import urlsplit

import httpx
from pydantic import SecretStr

from app.core.config import settings


logger = logging.getLogger(__name__)


class SmsGatewayError(Exception):
    pass


class SmsGatewayAuthenticationError(SmsGatewayError):
    pass


class SmsGatewayNotConfigured(SmsGatewayError):
    pass


class SmsGatewayUnavailable(SmsGatewayError):
    pass


class SmsGatewayTimeout(SmsGatewayError):
    pass


def _validate_base_url(base_url: str) -> None:
    try:
        parsed = urlsplit(base_url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise SmsGatewayNotConfigured("SMS gateway URL is invalid") from None

    if (
        hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise SmsGatewayNotConfigured("SMS gateway URL is invalid")

    if parsed.scheme == "https":
        return
    if parsed.scheme != "http" or port != 9292:
        raise SmsGatewayNotConfigured(
            "HTTP SMS gateway access requires the Tailscale overlay"
        )

    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        raise SmsGatewayNotConfigured(
            "HTTP SMS gateway access requires a Tailscale IP address"
        ) from None

    tailscale_ipv4 = ipaddress.ip_network("100.64.0.0/10")
    tailscale_ipv6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
    if address not in tailscale_ipv4 and address not in tailscale_ipv6:
        raise SmsGatewayNotConfigured(
            "HTTP SMS gateway access requires a Tailscale IP address"
        )


class OpenSmsGateway:
    def send(
        self,
        *,
        number: str,
        text: str,
        correlation_id: str,
    ) -> None:
        configured_api_key = settings.OPENSMS_API_KEY
        api_key = (
            configured_api_key.get_secret_value()
            if isinstance(configured_api_key, SecretStr)
            else configured_api_key
        )
        if not settings.OPENSMS_ENABLED:
            raise SmsGatewayNotConfigured("SMS gateway is disabled")
        if not settings.OPENSMS_BASE_URL or not api_key:
            raise SmsGatewayNotConfigured("SMS gateway configuration is incomplete")
        if (
            not api_key.isascii()
            or any(character.isspace() for character in api_key)
            or api_key != api_key.strip()
        ):
            raise SmsGatewayNotConfigured(
                "SMS gateway configuration is incomplete"
            )

        _validate_base_url(settings.OPENSMS_BASE_URL)
        url = f"{settings.OPENSMS_BASE_URL.rstrip('/')}/sms/"
        timeout_seconds = settings.OPENSMS_TIMEOUT_SECONDS
        try:
            response = httpx.post(
                url,
                headers={"Authorization": f"Bearer {api_key}"},
                json={"number": number, "text": text},
                timeout=httpx.Timeout(
                    timeout_seconds,
                    connect=min(3.0, timeout_seconds),
                ),
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            logger.warning(
                "opensms_timeout correlation_id=%s",
                correlation_id,
            )
            raise SmsGatewayTimeout("SMS gateway timed out") from None
        except httpx.ConnectError:
            logger.warning(
                "opensms_connection_failed correlation_id=%s",
                correlation_id,
            )
            raise SmsGatewayUnavailable("SMS gateway is unreachable") from None
        except httpx.HTTPError as exc:
            logger.warning(
                "opensms_transport_failed correlation_id=%s error_type=%s",
                correlation_id,
                type(exc).__name__,
            )
            raise SmsGatewayUnavailable("SMS gateway is unreachable") from None
        except Exception as exc:
            logger.error(
                "opensms_gateway_exception correlation_id=%s error_type=%s",
                correlation_id,
                type(exc).__name__,
            )
            raise

        provider_accepted = 200 <= response.status_code < 300
        logger.info(
            "opensms_http_response_received correlation_id=%s status_code=%d "
            "provider_accepted=%s delivery_confirmed=false",
            correlation_id,
            response.status_code,
            str(provider_accepted).lower(),
        )

        if response.status_code in (401, 403):
            logger.error(
                "opensms_authentication_failed correlation_id=%s status_code=%d",
                correlation_id,
                response.status_code,
            )
            raise SmsGatewayAuthenticationError(
                "SMS gateway authentication failed"
            )

        if response.status_code >= 500:
            raise SmsGatewayUnavailable("SMS gateway is unavailable")
        if response.status_code < 200 or response.status_code >= 300:
            raise SmsGatewayError("SMS gateway rejected the request")


opensms_gateway = OpenSmsGateway()


class TwilioSmsGateway:
    def send(
        self,
        *,
        number: str,
        text: str,
        correlation_id: str,
    ) -> None:
        if settings.APP_ENV != "production":
            raise SmsGatewayNotConfigured(
                "Hosted SMS is disabled outside production"
            )

        account_sid = settings.TWILIO_ACCOUNT_SID
        configured_auth_token = settings.TWILIO_AUTH_TOKEN
        sender = settings.TWILIO_FROM_NUMBER
        if (
            not account_sid
            or not configured_auth_token
            or not configured_auth_token.get_secret_value()
            or not sender
        ):
            raise SmsGatewayNotConfigured(
                "Hosted SMS provider configuration is incomplete"
            )

        if re.fullmatch(r"[6-9][0-9]{9}", number):
            number = f"+91{number}"
        elif not re.fullmatch(r"\+[1-9][0-9]{1,14}", number):
            raise SmsGatewayNotConfigured("SMS recipient number is invalid")

        url = (
            "https://api.twilio.com/2010-04-01/Accounts/"
            f"{account_sid}/Messages.json"
        )
        try:
            response = httpx.post(
                url,
                data={"To": number, "From": sender, "Body": text},
                auth=(account_sid, configured_auth_token.get_secret_value()),
                timeout=httpx.Timeout(10.0, connect=3.0),
                follow_redirects=False,
            )
        except httpx.TimeoutException:
            logger.warning(
                "twilio_timeout correlation_id=%s",
                correlation_id,
            )
            raise SmsGatewayTimeout("SMS provider timed out") from None
        except httpx.ConnectError:
            logger.warning(
                "twilio_connection_failed correlation_id=%s",
                correlation_id,
            )
            raise SmsGatewayUnavailable("SMS provider is unreachable") from None
        except httpx.HTTPError as error:
            logger.warning(
                "twilio_transport_failed correlation_id=%s error_type=%s",
                correlation_id,
                type(error).__name__,
            )
            raise SmsGatewayUnavailable("SMS provider is unreachable") from None

        provider_accepted = 200 <= response.status_code < 300
        logger.info(
            "sms_provider_response_received provider=twilio correlation_id=%s "
            "status_code=%d provider_accepted=%s delivery_confirmed=false",
            correlation_id,
            response.status_code,
            str(provider_accepted).lower(),
        )

        if response.status_code in (401, 403):
            logger.error(
                "twilio_authentication_failed correlation_id=%s status_code=%d",
                correlation_id,
                response.status_code,
            )
            raise SmsGatewayAuthenticationError(
                "SMS provider authentication failed"
            )
        if response.status_code == 429 or response.status_code >= 500:
            raise SmsGatewayUnavailable("SMS provider is unavailable")
        if not provider_accepted:
            raise SmsGatewayError("SMS provider rejected the request")


twilio_sms_gateway = TwilioSmsGateway()


def selected_sms_gateway() -> OpenSmsGateway | TwilioSmsGateway | None:
    if settings.SMS_PROVIDER == "none":
        return None
    if settings.SMS_PROVIDER == "opensms":
        if settings.APP_ENV not in {"development", "test"} or not settings.OPENSMS_ENABLED:
            raise SmsGatewayNotConfigured(
                "OpenSMS is available only when explicitly enabled in development"
            )
        return opensms_gateway
    if settings.SMS_PROVIDER == "twilio":
        if settings.APP_ENV != "production":
            raise SmsGatewayNotConfigured(
                "Hosted SMS is disabled outside production"
            )
        return twilio_sms_gateway
    raise SmsGatewayNotConfigured("SMS provider is not supported")
