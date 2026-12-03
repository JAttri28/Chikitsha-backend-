from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import secrets
from enum import Enum

import redis
from pydantic import SecretStr
from redis.exceptions import WatchError

from app.core.config import settings


_OTP_REQUEST_RATE_LIMIT_SCRIPT = """
-- swasthyasetu_otp_request_rate_limit_v2
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local phone_limit = tonumber(ARGV[3])
local ip_limit = tonumber(ARGV[4])
local member = ARGV[5]

local function trim(key)
    redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
    return tonumber(redis.call('ZCARD', key))
end

local function retry_after(key, limit, count)
    if count < limit then
        return 0
    end
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    if #oldest == 0 then
        return 0
    end
    return math.max(1, math.ceil((tonumber(oldest[2]) + window - now) / 1000))
end

local function refresh_ttl(key)
    local newest = redis.call('ZREVRANGE', key, 0, 0, 'WITHSCORES')
    if #newest > 0 then
        local ttl = math.max(1, math.ceil((tonumber(newest[2]) + window - now) / 1000))
        redis.call('EXPIRE', key, ttl)
    end
end

local phone_count = trim(KEYS[1])
local ip_count = trim(KEYS[2])
local phone_retry = retry_after(KEYS[1], phone_limit, phone_count)
local ip_retry = retry_after(KEYS[2], ip_limit, ip_count)

if phone_retry > 0 or ip_retry > 0 then
    refresh_ttl(KEYS[1])
    refresh_ttl(KEYS[2])
    return {0, math.max(phone_retry, ip_retry)}
end

redis.call('ZADD', KEYS[1], now, member)
redis.call('ZADD', KEYS[2], now, member)
refresh_ttl(KEYS[1])
refresh_ttl(KEYS[2])
return {1, 0}
"""


class OtpStoreUnavailable(Exception):
    pass


class OtpHmacSecretUnavailable(Exception):
    pass


class OtpVerificationResult(str, Enum):
    VERIFIED = "verified"
    INVALID = "invalid"
    EXPIRED = "expired"
    ATTEMPTS_EXHAUSTED = "attempts_exhausted"


class OtpStore:
    def __init__(self) -> None:
        self._redis: redis.Redis | None = None

    def _client(self) -> redis.Redis:
        if self._redis is None:
            try:
                client = redis.Redis.from_url(
                    settings.REDIS_URL,
                    socket_connect_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
                    socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
                    decode_responses=True,
                )
                client.ping()
                self._redis = client
            except (redis.RedisError, ValueError):
                raise OtpStoreUnavailable(
                    "OTP storage is unavailable"
                ) from None
        return self._redis

    @staticmethod
    def _decode(value: str | None) -> dict | None:
        if value is None:
            return None
        try:
            payload = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            raise OtpStoreUnavailable("OTP storage contains invalid data") from None
        if not isinstance(payload, dict):
            raise OtpStoreUnavailable("OTP storage contains invalid data")
        return payload

    def get(self, key: str) -> dict | None:
        client = self._client()
        try:
            value = client.get(key)
            if value is not None and not isinstance(value, str):
                raise OtpStoreUnavailable("OTP storage returned invalid data")
            return self._decode(value)
        except redis.RedisError:
            raise OtpStoreUnavailable("OTP storage is unavailable") from None

    def set(self, key: str, payload: dict, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            raise ValueError("OTP storage TTL must be positive")
        encoded = json.dumps(payload)
        client = self._client()
        try:
            client.setex(key, ttl_seconds, encoded)
        except redis.RedisError:
            raise OtpStoreUnavailable("OTP storage is unavailable") from None

    def delete(self, key: str) -> None:
        client = self._client()
        try:
            client.delete(key)
        except redis.RedisError:
            raise OtpStoreUnavailable("OTP storage is unavailable") from None

    def reserve_cooldown(self, key: str, ttl_seconds: int) -> bool:
        if ttl_seconds <= 0:
            raise ValueError("OTP cooldown must be positive")
        client = self._client()
        try:
            return bool(client.set(key, "1", ex=ttl_seconds, nx=True))
        except redis.RedisError:
            raise OtpStoreUnavailable("OTP storage is unavailable") from None

    def ttl(self, key: str) -> int:
        client = self._client()
        try:
            ttl = client.ttl(key)
            if not isinstance(ttl, (str, int)):
                raise OtpStoreUnavailable("OTP storage returned invalid data")
            return int(ttl)
        except redis.RedisError:
            raise OtpStoreUnavailable("OTP storage is unavailable") from None

    def consume_request_limits(
        self,
        phone_key: str,
        ip_key: str,
        *,
        now: float,
        window_seconds: int,
        phone_limit: int,
        ip_limit: int,
        member: str,
    ) -> tuple[bool, int]:
        if window_seconds <= 0 or phone_limit <= 0 or ip_limit <= 0:
            raise ValueError("OTP request limits and window must be positive")
        client = self._client()
        try:
            result = client.eval(
                _OTP_REQUEST_RATE_LIMIT_SCRIPT,
                2,
                phone_key,
                ip_key,
                str(int(now * 1000)),
                str(window_seconds * 1000),
                str(phone_limit),
                str(ip_limit),
                member,
            )
            if (
                not isinstance(result, (list, tuple))
                or len(result) != 2
                or not all(isinstance(value, (str, int)) for value in result)
            ):
                raise OtpStoreUnavailable("OTP storage returned invalid data")
            return int(result[0]) == 1, int(result[1])
        except redis.RedisError:
            raise OtpStoreUnavailable("OTP storage is unavailable") from None

    def verify_and_consume(
        self,
        key: str,
        candidate_hashes: dict[int, str],
        *,
        max_attempts: int,
        now: float,
    ) -> OtpVerificationResult:
        client = self._client()
        for _ in range(5):
            try:
                with client.pipeline() as pipeline:
                    pipeline.watch(key)
                    value = pipeline.get(key)
                    if value is not None and not isinstance(value, str):
                        raise OtpStoreUnavailable(
                            "OTP storage returned invalid data"
                        )
                    state = self._decode(value)
                    if state is None:
                        return OtpVerificationResult.EXPIRED

                    try:
                        state_expires_at = float(state["expires_at"])
                        attempts = int(state["attempts"])
                        stored_hash = str(state["otp_hash"])
                        hmac_version = int(state.get("hmac_version", 1))
                    except (KeyError, TypeError, ValueError):
                        raise OtpStoreUnavailable(
                            "OTP storage contains invalid data"
                        ) from None
                    if hmac_version not in (1, 2):
                        raise OtpStoreUnavailable(
                            "OTP storage contains invalid data"
                        )
                    candidate_hash = candidate_hashes.get(hmac_version)
                    if candidate_hash is None:
                        raise OtpStoreUnavailable(
                            "OTP verification key is unavailable"
                        )

                    if state_expires_at <= now:
                        pipeline.multi()
                        pipeline.delete(key)
                        pipeline.execute()
                        return OtpVerificationResult.EXPIRED
                    if attempts >= max_attempts:
                        pipeline.multi()
                        pipeline.delete(key)
                        pipeline.execute()
                        return OtpVerificationResult.ATTEMPTS_EXHAUSTED

                    if not hmac.compare_digest(stored_hash, candidate_hash):
                        attempts += 1
                        pipeline.multi()
                        if attempts >= max_attempts:
                            pipeline.delete(key)
                            pipeline.execute()
                            return OtpVerificationResult.ATTEMPTS_EXHAUSTED
                        state["attempts"] = attempts
                        remaining = max(
                            1,
                            math.ceil(state_expires_at - now),
                        )
                        pipeline.setex(
                            key,
                            remaining,
                            json.dumps(state),
                        )
                        pipeline.execute()
                        return OtpVerificationResult.INVALID

                    pipeline.multi()
                    pipeline.delete(key)
                    pipeline.execute()
                    return OtpVerificationResult.VERIFIED
            except WatchError:
                continue
            except redis.RedisError:
                raise OtpStoreUnavailable("OTP storage is unavailable") from None
        raise OtpStoreUnavailable("OTP verification is busy; retry the request")


otp_store = OtpStore()


def _otp_hmac_key() -> bytes:
    configured_secret = settings.OTP_HMAC_SECRET
    if isinstance(configured_secret, SecretStr):
        secret = configured_secret.get_secret_value()
    elif isinstance(configured_secret, str):
        secret = configured_secret
    else:
        secret = ""
    key = secret.encode("utf-8")
    if len(key) < 32:
        raise OtpHmacSecretUnavailable(
            "OTP HMAC secret must contain at least 32 bytes"
        )
    return key


def require_otp_hmac_secret() -> None:
    _otp_hmac_key()


def _hash_with_key(otp: str, key: bytes) -> str:
    return hmac.new(
        key,
        otp.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def otp_hash(otp: str) -> str:
    return _hash_with_key(otp, _otp_hmac_key())


def otp_hash_candidates(otp: str) -> dict[int, str]:
    # Version 1 hashes were keyed with JWT_SECRET_KEY before the dedicated key.
    hashes = {
        1: _hash_with_key(otp, settings.JWT_SECRET_KEY.encode("utf-8")),
    }
    try:
        hashes[2] = otp_hash(otp)
    except OtpHmacSecretUnavailable:
        pass
    return hashes


def generate_otp() -> str:
    length = max(4, min(settings.OTP_LENGTH, 10))
    upper = 10 ** length
    return f"{secrets.randbelow(upper):0{length}d}"


def normalize_phone(phone: str) -> str:
    if re.fullmatch(r"[6-9][0-9]{9}", phone):
        return phone
    if re.fullmatch(r"\+91[6-9][0-9]{9}", phone):
        return phone[3:]
    return ""
