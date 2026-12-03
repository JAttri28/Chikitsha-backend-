import re

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app import main


def test_health_is_liveness_only(api_client, monkeypatch):
    def database_unavailable():
        raise SQLAlchemyError("private database details")

    monkeypatch.setattr(main, "_check_database_ready", database_unavailable)

    response = api_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_readiness_reports_safe_dependency_status(api_client, monkeypatch):
    def database_unavailable():
        raise SQLAlchemyError("private database details")

    monkeypatch.setattr(main, "_check_database_ready", database_unavailable)
    monkeypatch.setattr(main, "_check_redis_ready", lambda: None)

    response = api_client.get("/ready")

    assert response.status_code == 503
    assert response.json()["detail"] == {
        "status": "unavailable",
        "dependencies": {
            "database": "unavailable",
            "redis": "ready",
        },
    }
    assert "private database details" not in response.text


def test_readiness_returns_ready_when_dependencies_are_available(
    api_client, monkeypatch
):
    monkeypatch.setattr(main, "_check_database_ready", lambda: None)
    monkeypatch.setattr(main, "_check_redis_ready", lambda: None)

    response = api_client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "dependencies": {"database": "ready", "redis": "ready"},
    }


def test_development_cors_allows_only_loopback_origin_pattern():
    policy = main._cors_configuration("development", "")
    pattern = re.compile(policy["allow_origin_regex"])

    assert pattern.fullmatch("http://127.0.0.1:8765")
    assert pattern.fullmatch("http://localhost:5000")
    assert not pattern.fullmatch("http://192.168.1.20:8765")
    assert policy["allow_credentials"] is False


def test_production_cors_uses_explicit_origins_and_rejects_wildcards():
    policy = main._cors_configuration(
        "production",
        "https://app.example.test, https://admin.example.test",
    )

    assert policy["allow_origins"] == [
        "https://app.example.test",
        "https://admin.example.test",
    ]
    assert policy["allow_origin_regex"] is None
    assert policy["allow_credentials"] is False
    assert "Authorization" in policy["allow_headers"]
    with pytest.raises(ValueError, match="wildcard"):
        main._cors_configuration("production", "*")
