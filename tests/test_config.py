import pytest
from pydantic import ValidationError

from app.core.config import Settings


def make_settings(**overrides: str | bool) -> Settings:
    return Settings(
        DATABASE_URL="postgresql+psycopg://demo:demo@localhost/demo",
        JWT_SECRET_KEY="test-only-secret",
        TOKEN_DELIVERY_MODE="provider",
        ENABLE_DEV_TOKEN_EXPOSURE=False,
        **overrides,
    )


@pytest.mark.parametrize("app_env", ["staging", "production"])
def test_local_storage_requires_explicit_demo_override_in_deployed_envs(
    app_env: str,
) -> None:
    with pytest.raises(ValidationError, match="DEMO_ALLOW_LOCAL_STORAGE_IN_PRODUCTION"):
        make_settings(APP_ENV=app_env, STORAGE_PROVIDER="local")


@pytest.mark.parametrize("app_env", ["staging", "production"])
def test_local_storage_can_be_enabled_for_demo_in_deployed_envs(app_env: str) -> None:
    settings = make_settings(
        APP_ENV=app_env,
        STORAGE_PROVIDER="local",
        DEMO_ALLOW_LOCAL_STORAGE_IN_PRODUCTION=True,
    )

    assert settings.STORAGE_PROVIDER == "local"


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_local_storage_remains_allowed_in_nonproduction_envs(app_env: str) -> None:
    settings = make_settings(APP_ENV=app_env, STORAGE_PROVIDER="local")

    assert settings.STORAGE_PROVIDER == "local"
