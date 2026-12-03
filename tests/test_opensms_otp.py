import hashlib
import hmac
import json
import logging
import math
import time
from threading import RLock

import httpx
import pytest
import redis
from pydantic import SecretStr
from redis.exceptions import WatchError
from sqlalchemy.orm import Session

from app.api.v1.endpoints import auth as auth_endpoints
from app.core.config import settings
from app.core.security import hash_password, hash_token
from app.models import ASHAWorker, User, UserRole
from app.services.otp_service import (
    normalize_phone,
    otp_hash,
    otp_hash_candidates,
    otp_store,
)
from app.services import sms_gateway


class _MemoryRedis:
    def __init__(self) -> None:
        self._values: dict[str, tuple[str, float]] = {}
        self._versions: dict[str, int] = {}
        self._windows: dict[str, list[tuple[int, str]]] = {}
        self._lock = RLock()

    def ping(self) -> bool:
        return True

    def _value(self, key: str) -> str | None:
        stored = self._values.get(key)
        if stored is None:
            return None
        value, expires_at = stored
        if expires_at <= time.monotonic():
            self._values.pop(key, None)
            self._versions[key] = self._versions.get(key, 0) + 1
            return None
        return value

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._value(key)

    def setex(self, key: str, ttl: int, value: str) -> bool:
        with self._lock:
            self._values[key] = (value, time.monotonic() + ttl)
            self._versions[key] = self._versions.get(key, 0) + 1
        return True

    def set(
        self,
        key: str,
        value: str,
        *,
        ex: int,
        nx: bool,
    ) -> bool | None:
        with self._lock:
            if nx and self._value(key) is not None:
                return None
            self._values[key] = (value, time.monotonic() + ex)
            self._versions[key] = self._versions.get(key, 0) + 1
            return True

    def delete(self, key: str) -> int:
        with self._lock:
            existed = self._values.pop(key, None) is not None
            self._versions[key] = self._versions.get(key, 0) + 1
        return int(existed)

    def ttl(self, key: str) -> int:
        with self._lock:
            stored = self._values.get(key)
            if stored is None or self._value(key) is None:
                return -2
            return max(0, math.ceil(stored[1] - time.monotonic()))

    def eval(self, script: str, numkeys: int, *args):
        assert "swasthyasetu_otp_request_rate_limit_v2" in script
        assert numkeys == 2
        phone_key, ip_key, now_ms, window_ms, phone_limit, ip_limit, member = args
        now_ms = int(now_ms)
        window_ms = int(window_ms)
        phone_limit = int(phone_limit)
        ip_limit = int(ip_limit)
        with self._lock:
            cutoff = now_ms - window_ms
            for key in (phone_key, ip_key):
                self._windows[key] = [
                    item
                    for item in self._windows.get(key, [])
                    if item[0] > cutoff
                ]

            phone_entries = self._windows[phone_key]
            ip_entries = self._windows[ip_key]

            def retry_after(entries: list[tuple[int, str]], limit: int) -> int:
                if len(entries) < limit:
                    return 0
                return max(
                    1,
                    math.ceil((entries[0][0] + window_ms - now_ms) / 1000),
                )

            retry = max(
                retry_after(phone_entries, phone_limit),
                retry_after(ip_entries, ip_limit),
            )
            if retry > 0:
                return [0, retry]

            self._windows[phone_key].append((now_ms, member))
            self._windows[ip_key].append((now_ms, member))
            return [1, 0]

    def pipeline(self):
        return _MemoryRedisPipeline(self)


class _MemoryRedisPipeline:
    def __init__(self, client: _MemoryRedis) -> None:
        self._client = client
        self._watched_key: str | None = None
        self._watched_version = 0
        self._commands: list[tuple[str, tuple]] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        self.reset()

    def watch(self, key: str) -> None:
        with self._client._lock:
            self._watched_key = key
            self._watched_version = self._client._versions.get(key, 0)

    def get(self, key: str) -> str | None:
        return self._client.get(key)

    def multi(self) -> None:
        pass

    def delete(self, key: str) -> None:
        self._commands.append(("delete", (key,)))

    def setex(self, key: str, ttl: int, value: str) -> None:
        self._commands.append(("setex", (key, ttl, value)))

    def execute(self) -> list:
        with self._client._lock:
            if (
                self._watched_key is not None
                and self._client._versions.get(self._watched_key, 0)
                != self._watched_version
            ):
                raise WatchError()
            results = []
            for operation, args in self._commands:
                results.append(getattr(self._client, operation)(*args))
            self._commands.clear()
            return results

    def reset(self) -> None:
        self._commands.clear()


def _asha(db_session: Session, phone: str = "9000000001") -> User:
    user = User(
        full_name="OTP ASHA",
        phone=phone,
        password_hash=hash_password("OTPPassword123!"),
        role=UserRole.ASHA,
        is_active=True,
        preferred_language="en",
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(
        ASHAWorker(
            user_id=user.id,
            worker_code=f"OTP-{phone}",
            village="Test",
            district="Test",
            state="Test",
        )
    )
    db_session.commit()
    return user


@pytest.fixture(autouse=True)
def reset_otp_store(monkeypatch: pytest.MonkeyPatch) -> None:
    otp_store._redis = _MemoryRedis()
    monkeypatch.setattr(settings, "SMS_PROVIDER", "opensms")
    monkeypatch.setattr(settings, "OPENSMS_ENABLED", True)
    monkeypatch.setattr(
        settings,
        "OPENSMS_BASE_URL",
        "https://opensms.example.invalid",
    )
    monkeypatch.setattr(settings, "OPENSMS_API_KEY", SecretStr("test-key"))
    monkeypatch.setattr(
        settings,
        "OTP_HMAC_SECRET",
        "test-only-otp-hmac-secret-not-for-production-32-bytes",
    )
    monkeypatch.setattr(settings, "OTP_REQUEST_LIMIT", 20)


def test_opensms_request_and_correct_otp_login(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    user = _asha(db_session)
    sent = {}

    def fake_send(*, number: str, text: str, correlation_id: str):
        sent["number"] = number
        sent["text"] = text
        sent["correlation_id"] = correlation_id

    monkeypatch.setattr(auth_endpoints.opensms_gateway, "send", fake_send)
    monkeypatch.setattr(auth_endpoints, "generate_otp", lambda: "123456")

    requested = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": "+919000000001"},
    )
    assert requested.status_code == 200
    assert sent["number"] == "+919000000001"
    assert len(sent["correlation_id"]) == 32
    state_key = f"healthcare:otp:{hash_token(normalize_phone(user.phone))}"
    stored_state = json.loads(otp_store._redis.get(state_key))
    assert stored_state["otp_hash"] == otp_hash("123456")
    assert set(stored_state) == {
        "otp_hash",
        "hmac_version",
        "expires_at",
        "resend_available_at",
        "attempts",
    }
    assert "123456" not in str(requested.json())
    assert requested.json()["message"] == (
        "If your account supports phone-code sign-in, a code may arrive; "
        "SMS delivery is not confirmed."
    )
    assert "otp_request_received" in caplog.text
    assert f"correlation_id={sent['correlation_id']}" in caplog.text
    assert "otp_account_eligibility" in caplog.text
    assert "otp_generated_and_stored" in caplog.text
    assert "sms_gateway_invocation_started" in caplog.text
    assert "outcome=provider_accepted" in caplog.text
    assert "delivery_confirmed=false" in caplog.text
    assert "9000000001" not in caplog.text
    assert "123456" not in caplog.text

    verified = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": "+919000000001", "otp": "123456"},
    )
    assert verified.status_code == 200
    assert verified.json()["role"] == "ASHA"
    assert verified.json()["refresh_token"]


def test_opensms_authentication_failure_is_actionable_and_clears_otp_state(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _asha(db_session)
    monkeypatch.setattr(auth_endpoints, "generate_otp", lambda: "123456")

    def reject_authentication(**_kwargs):
        raise sms_gateway.SmsGatewayAuthenticationError()

    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        reject_authentication,
    )
    response = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    )

    state_key = f"healthcare:otp:{hash_token(normalize_phone(user.phone))}"
    assert response.status_code == 502
    assert response.json()["detail"] == (
        "The SMS provider rejected authentication. "
        "Contact support before trying again."
    )
    assert otp_store.get(state_key) is None


def test_incorrect_then_reused_otp_is_rejected(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _asha(db_session)
    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        lambda *, number, text, correlation_id: None,
    )
    monkeypatch.setattr(auth_endpoints, "generate_otp", lambda: "654321")
    assert api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    ).status_code == 200

    incorrect = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": user.phone, "otp": "111111"},
    )
    assert incorrect.status_code == 401

    verified = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": user.phone, "otp": "654321"},
    )
    assert verified.status_code == 200

    reused = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": user.phone, "otp": "654321"},
    )
    assert reused.status_code == 400


def test_admin_otp_request_is_rejected(
    api_client,
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    admin = User(
        full_name="OTP Admin",
        phone="9000000099",
        password_hash=hash_password("AdminPassword123!"),
        role=UserRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    db_session.commit()

    response = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": admin.phone},
    )
    assert response.status_code == 200
    assert response.json()["message"] == (
        "If your account supports phone-code sign-in, a code may arrive; "
        "SMS delivery is not confirmed."
    )
    assert "reason=admin_restricted" in caplog.text
    assert "sms_gateway_invocation_started" not in caplog.text


def test_unknown_phone_is_logged_as_ineligible_without_gateway_call(
    api_client,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    response = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": "9000000098"},
    )

    assert response.status_code == 200
    assert "reason=no_unique_account" in caplog.text
    assert "sms_gateway_invocation_started" not in caplog.text
    assert "9000000098" not in caplog.text


def test_account_without_authorized_profile_is_logged_as_ineligible(
    api_client,
    db_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    user = User(
        full_name="OTP ASHA without profile",
        phone="9000000097",
        password_hash=hash_password("OTPPassword123!"),
        role=UserRole.ASHA,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()

    response = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    )

    assert response.status_code == 200
    assert "reason=account_or_profile_ineligible" in caplog.text
    assert "sms_gateway_invocation_started" not in caplog.text
    assert user.phone not in caplog.text


@pytest.mark.parametrize(
    "phone",
    [
        "1234567890",
        "0123456789",
        "919876543210",
        "0091976543210",
        "+14155552671",
        "+915123456789",
        "+91 9876543210",
        "+91-9876543210",
        "abc9876543210",
        "98765432100",
    ],
)
def test_otp_request_rejects_noncanonical_indian_numbers(
    api_client,
    monkeypatch: pytest.MonkeyPatch,
    phone: str,
) -> None:
    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        lambda **_kwargs: pytest.fail("Gateway must not be invoked"),
    )

    response = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": phone},
    )

    assert response.status_code == 422
    assert otp_store._redis._windows == {}


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("9876543210", "9876543210"),
        ("+919876543210", "9876543210"),
        ("+14155552671", ""),
        ("98765432100", ""),
    ],
)
def test_otp_phone_normalization_accepts_only_indian_mobile_values(
    phone: str,
    expected: str,
) -> None:
    assert normalize_phone(phone) == expected


def test_opensms_gateway_contract(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    captured = {}
    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        captured["url"] = url
        captured.update(kwargs)
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(sms_gateway.httpx, "post", fake_post)
    sms_gateway.opensms_gateway.send(
        number="+919000000001",
        text="test",
        correlation_id="test-correlation",
    )
    assert len(calls) == 1
    assert captured["url"] == "https://opensms.example.invalid/sms/"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["timeout"].connect == 3.0
    assert captured["json"] == {
        "number": "+919000000001",
        "text": "test",
    }
    assert "correlation_id=test-correlation" in caplog.text
    assert "status_code=200" in caplog.text
    assert "provider_accepted=true" in caplog.text
    assert "delivery_confirmed=false" in caplog.text


def test_opensms_gateway_timeout(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls = []

    def timeout(url, **kwargs):
        calls.append(url)
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(sms_gateway.httpx, "post", timeout)
    with pytest.raises(sms_gateway.SmsGatewayTimeout):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="test",
            correlation_id="test-correlation",
        )
    assert len(calls) == 1
    assert "opensms_timeout" in caplog.text


def test_opensms_gateway_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable(url, **kwargs):
        return httpx.Response(
            503,
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(sms_gateway.httpx, "post", unavailable)
    with pytest.raises(sms_gateway.SmsGatewayUnavailable):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="test",
            correlation_id="test-correlation",
        )


@pytest.mark.parametrize("status_code", [400, 401, 403, 429])
def test_opensms_gateway_http_rejection_is_logged_without_body(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    status_code: int,
) -> None:
    caplog.set_level(logging.INFO)

    def rejected(url, **_kwargs):
        return httpx.Response(
            status_code,
            request=httpx.Request("POST", url),
            text="sensitive provider response body",
        )

    monkeypatch.setattr(sms_gateway.httpx, "post", rejected)

    error_type = (
        sms_gateway.SmsGatewayAuthenticationError
        if status_code in (401, 403)
        else sms_gateway.SmsGatewayError
    )
    with pytest.raises(error_type):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="sensitive message",
            correlation_id="test-correlation",
        )

    assert f"status_code={status_code}" in caplog.text
    assert "delivery_confirmed=false" in caplog.text
    assert "sensitive provider response body" not in caplog.text
    assert "sensitive message" not in caplog.text
    if status_code in (401, 403):
        assert "opensms_authentication_failed" in caplog.text


def test_opensms_missing_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "OPENSMS_ENABLED", False)
    with pytest.raises(sms_gateway.SmsGatewayNotConfigured):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="test",
            correlation_id="test-correlation",
        )


def test_opensms_rejects_api_key_with_edge_whitespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "OPENSMS_API_KEY", " test-key ")
    monkeypatch.setattr(
        sms_gateway.httpx,
        "post",
        lambda *_args, **_kwargs: pytest.fail("Gateway request must not be sent"),
    )

    with pytest.raises(sms_gateway.SmsGatewayNotConfigured):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="test",
            correlation_id="test-correlation",
        )


def test_opensms_gateway_connection_failure_is_logged(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def connection_failure(url, **_kwargs):
        raise httpx.ConnectError(
            "sensitive connection details",
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(sms_gateway.httpx, "post", connection_failure)

    with pytest.raises(sms_gateway.SmsGatewayUnavailable):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="sensitive message",
            correlation_id="test-correlation",
        )

    assert "opensms_connection_failed" in caplog.text
    assert "sensitive connection details" not in caplog.text
    assert "sensitive message" not in caplog.text


def test_opensms_gateway_unexpected_exception_is_logged_safely(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def unexpected_failure(url, **_kwargs):
        raise ValueError("sensitive exception details")

    monkeypatch.setattr(sms_gateway.httpx, "post", unexpected_failure)

    with pytest.raises(ValueError):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="sensitive message",
            correlation_id="test-correlation",
        )

    assert "opensms_gateway_exception" in caplog.text
    assert "error_type=ValueError" in caplog.text
    assert "sensitive exception details" not in caplog.text
    assert "sensitive message" not in caplog.text


def test_opensms_rejects_unprotected_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        settings,
        "OPENSMS_BASE_URL",
        "http://192.0.2.10:9292",
    )
    monkeypatch.setattr(
        sms_gateway.httpx,
        "post",
        lambda *_args, **_kwargs: pytest.fail("HTTP gateway request was sent"),
    )

    with pytest.raises(sms_gateway.SmsGatewayNotConfigured):
        sms_gateway.opensms_gateway.send(
            number="+919000000001",
            text="test",
            correlation_id="test-correlation",
        )


def test_tailscale_http_transport_requires_overlay_address() -> None:
    sms_gateway._validate_base_url("http://100.64.0.1:9292")


def test_resend_cooldown_and_request_rate_limit(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _asha(db_session)
    sent = []
    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        lambda **kwargs: sent.append(kwargs),
    )
    request_data = {"phone": user.phone}

    first = api_client.post("/api/v1/auth/otp/request", json=request_data)
    cooldown = api_client.post("/api/v1/auth/otp/request", json=request_data)
    assert first.status_code == 200
    assert cooldown.status_code == 429
    assert cooldown.json()["detail"] == (
        "Please wait 60 seconds before requesting another code."
    )
    assert cooldown.headers["retry-after"] == "60"
    assert len(sent) == 1

    current_time = time.time()
    monkeypatch.setattr(auth_endpoints.time, "time", lambda: current_time + 23)
    remaining = api_client.post(
        "/api/v1/auth/otp/request",
        json=request_data,
    )
    assert remaining.status_code == 429
    assert remaining.json()["detail"] == (
        "Please wait 37 seconds before requesting another code."
    )
    assert remaining.headers["retry-after"] == "37"


def test_otp_request_limits_are_rolling_and_separate_by_phone_and_ip() -> None:
    phone_key = "phone-window-test"
    ip_key = "ip-window-test"

    for request_number in range(5):
        allowed, _ = otp_store.consume_request_limits(
            phone_key,
            ip_key,
            now=1000 + request_number,
            window_seconds=900,
            phone_limit=5,
            ip_limit=10,
            member=f"phone-request-{request_number}",
        )
        assert allowed

    allowed, retry_after = otp_store.consume_request_limits(
        phone_key,
        ip_key,
        now=1005,
        window_seconds=900,
        phone_limit=5,
        ip_limit=10,
        member="phone-request-blocked",
    )
    assert not allowed
    assert retry_after == 895

    allowed, _ = otp_store.consume_request_limits(
        phone_key,
        ip_key,
        now=1900,
        window_seconds=900,
        phone_limit=5,
        ip_limit=10,
        member="phone-request-after-window",
    )
    assert allowed

    shared_ip_key = "shared-ip-window-test"
    for request_number in range(10):
        allowed, _ = otp_store.consume_request_limits(
            f"ip-phone-{request_number}",
            shared_ip_key,
            now=2000 + request_number,
            window_seconds=900,
            phone_limit=5,
            ip_limit=10,
            member=f"ip-request-{request_number}",
        )
        assert allowed

    allowed, retry_after = otp_store.consume_request_limits(
        "ip-phone-last",
        shared_ip_key,
        now=2010,
        window_seconds=900,
        phone_limit=5,
        ip_limit=10,
        member="ip-request-blocked",
    )
    assert not allowed
    assert retry_after == 890


def test_otp_cooldown_reservation_only_succeeds_once() -> None:
    key = "test-otp-cooldown"

    assert otp_store.reserve_cooldown(key, 60)
    assert not otp_store.reserve_cooldown(key, 60)


def test_expired_otp_is_rejected(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _asha(db_session, "9000000011")
    now = [time.time()]
    monkeypatch.setattr(auth_endpoints.time, "time", lambda: now[0])
    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        lambda **_kwargs: None,
    )
    monkeypatch.setattr(auth_endpoints, "generate_otp", lambda: "777777")

    requested = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    )
    assert requested.status_code == 200
    now[0] += settings.OTP_EXPIRE_SECONDS + 1

    expired = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": user.phone, "otp": "777777"},
    )
    assert expired.status_code == 400


def test_redis_failure_prevents_sending_otp(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _UnavailableRedis:
        def get(self, *_args, **_kwargs):
            raise redis.ConnectionError("hidden connection details")

        def ttl(self, *_args, **_kwargs):
            raise redis.ConnectionError("hidden connection details")

        def eval(self, *_args, **_kwargs):
            raise redis.ConnectionError("hidden connection details")

    user = _asha(db_session)
    otp_store._redis = _UnavailableRedis()
    sent = []
    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        lambda **kwargs: sent.append(kwargs),
    )

    response = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "OTP service is temporarily unavailable"
    assert sent == []


def test_expired_and_attempt_limit(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _asha(db_session, "9000000011")
    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        lambda *, number, text, correlation_id: None,
    )
    monkeypatch.setattr(auth_endpoints, "generate_otp", lambda: "777777")
    assert api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    ).status_code == 200

    for attempt in range(settings.OTP_MAX_ATTEMPTS):
        response = api_client.post(
            "/api/v1/auth/otp/verify",
            json={"phone": user.phone, "otp": "000000"},
        )
        if attempt + 1 == settings.OTP_MAX_ATTEMPTS:
            assert response.status_code == 429
            retry_after = int(response.headers["retry-after"])
            assert 1 <= retry_after <= settings.OTP_RESEND_COOLDOWN_SECONDS
            assert response.json()["detail"].startswith(
                "Too many verification attempts; request a new code in "
            )
        else:
            assert response.status_code == 401

    reused = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": user.phone, "otp": "777777"},
    )
    assert reused.status_code in (400, 429)


def test_missing_dedicated_hmac_secret_fails_closed(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _asha(db_session)
    monkeypatch.setattr(settings, "OTP_HMAC_SECRET", None)
    sent = []
    monkeypatch.setattr(
        auth_endpoints.opensms_gateway,
        "send",
        lambda **kwargs: sent.append(kwargs),
    )

    response = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    )

    assert response.status_code == 503
    assert sent == []


def test_legacy_active_otp_survives_dedicated_key_transition(
    api_client,
    db_session: Session,
) -> None:
    user = _asha(db_session)
    otp = "834219"
    legacy_hash = hmac.new(
        settings.JWT_SECRET_KEY.encode("utf-8"),
        otp.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    state_key = f"healthcare:otp:{hash_token(normalize_phone(user.phone))}"
    otp_store.set(
        state_key,
        {
            "otp_hash": legacy_hash,
            "expires_at": time.time() + settings.OTP_EXPIRE_SECONDS,
            "resend_available_at": time.time() + settings.OTP_RESEND_COOLDOWN_SECONDS,
            "attempts": 0,
        },
        settings.OTP_EXPIRE_SECONDS,
    )

    verified = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": user.phone, "otp": otp},
    )

    assert verified.status_code == 200
    assert otp_store.get(state_key) is None


def test_otp_hash_uses_dedicated_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dedicated = "test-only-otp-hmac-secret-not-for-production-32-bytes"
    monkeypatch.setattr(settings, "OTP_HMAC_SECRET", dedicated)
    expected = hmac.new(
        dedicated.encode("utf-8"),
        b"123456",
        hashlib.sha256,
    ).hexdigest()

    assert otp_hash("123456") == expected
    assert otp_hash_candidates("123456")[2] == expected


@pytest.mark.parametrize(
    "error_type",
    [sms_gateway.SmsGatewayTimeout, sms_gateway.SmsGatewayUnavailable],
)
def test_uncertain_gateway_result_keeps_otp_verifiable(
    api_client,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
) -> None:
    user = _asha(db_session)
    otp = "834219"
    calls = []

    def fail_once(**_kwargs):
        calls.append(True)
        raise error_type("provider outcome is unknown")

    monkeypatch.setattr(auth_endpoints.opensms_gateway, "send", fail_once)
    monkeypatch.setattr(auth_endpoints, "generate_otp", lambda: otp)

    requested = api_client.post(
        "/api/v1/auth/otp/request",
        json={"phone": user.phone},
    )

    assert requested.status_code == 202
    assert calls == [True]
    verified = api_client.post(
        "/api/v1/auth/otp/verify",
        json={"phone": user.phone, "otp": otp},
    )
    assert verified.status_code == 200
