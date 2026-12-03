"""Redis-backed login throttling with a bounded in-process fallback."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import Lock

from app.core.config import settings


class LoginRateLimiter:
    def __init__(self) -> None:
        self._redis = None
        self._redis_unavailable = False
        self._fallback: dict[str, tuple[int, datetime]] = {}
        self._lock = Lock()

    def _client(self):
        if self._redis is None and not self._redis_unavailable:
            try:
                import redis

                self._redis = redis.Redis.from_url(
                    settings.REDIS_URL,
                    socket_connect_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
                    socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SECONDS,
                    decode_responses=True,
                )
                self._redis.ping()
            except Exception:
                self._redis = None
                self._redis_unavailable = True
        return self._redis

    def is_blocked(self, identifier: str, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        client = self._client()
        if client is not None:
            try:
                return bool(client.exists(self._blocked_key(identifier)))
            except Exception:
                self._redis_unavailable = True
        with self._lock:
            attempts, expires_at = self._fallback.get(identifier, (0, now))
            return attempts >= settings.REDIS_LOGIN_LIMIT and expires_at > now

    def record_failure(self, identifier: str, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        client = self._client()
        if client is not None:
            try:
                key = self._attempt_key(identifier)
                attempts = int(client.incr(key))
                client.expire(key, settings.REDIS_LOGIN_WINDOW_SECONDS)
                if attempts >= settings.REDIS_LOGIN_LIMIT:
                    client.setex(
                        self._blocked_key(identifier),
                        settings.REDIS_LOGIN_WINDOW_SECONDS,
                        "1",
                    )
                return
            except Exception:
                self._redis_unavailable = True
        with self._lock:
            attempts, expires_at = self._fallback.get(identifier, (0, now))
            if expires_at <= now:
                attempts = 0
            attempts += 1
            self._fallback[identifier] = (
                attempts,
                now + timedelta(seconds=settings.REDIS_LOGIN_WINDOW_SECONDS),
            )

    def reset(self, identifier: str) -> None:
        client = self._client()
        if client is not None:
            try:
                client.delete(self._attempt_key(identifier), self._blocked_key(identifier))
                return
            except Exception:
                self._redis_unavailable = True
        with self._lock:
            self._fallback.pop(identifier, None)

    @staticmethod
    def _attempt_key(identifier: str) -> str:
        return f"healthcare:login:attempts:{identifier}"

    @staticmethod
    def _blocked_key(identifier: str) -> str:
        return f"healthcare:login:blocked:{identifier}"


login_rate_limiter = LoginRateLimiter()
