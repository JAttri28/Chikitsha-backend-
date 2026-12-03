from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DATABASE_URL: str
    POSTGRES_DB: str = "healthcare"
    POSTGRES_USER: str = "healthcare"
    POSTGRES_PASSWORD: str | None = None
    POSTGRES_PORT: int = 5432
    BACKEND_PORT: int = 8000
    JWT_SECRET_KEY: str
    APP_ENV: Literal["development", "test", "staging", "production"] = "production"
    TOKEN_DELIVERY_MODE: Literal["provider", "development"] = "provider"
    ENABLE_DEV_TOKEN_EXPOSURE: bool = False
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    ACTIVATION_TOKEN_EXPIRE_HOURS: int = 24
    ACTIVATION_TOKEN_RATE_LIMIT: int = 5
    ACTIVATION_TOKEN_RATE_WINDOW_SECONDS: int = 3600
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 30
    MEDIA_ROOT: str = "./storage/reports"
    MAX_REPORT_SIZE_BYTES: int = 10 * 1024 * 1024
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_SOCKET_TIMEOUT_SECONDS: float = 1.0
    REDIS_LOGIN_LIMIT: int = 5
    REDIS_LOGIN_WINDOW_SECONDS: int = 300
    REMINDER_INTERVALS_MINUTES: str = "1440,60"
    REMINDER_POLL_INTERVAL_SECONDS: int = 60
    REMINDER_MAX_ATTEMPTS: int = 5
    REMINDER_RETRY_DELAY_SECONDS: int = 300
    APPOINTMENT_DURATION_MINUTES: int = 30
    EMAIL_PROVIDER: Literal["none", "smtp"] = "none"
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    SMTP_FROM_EMAIL: str | None = None
    SMTP_USE_TLS: bool = True
    SMS_PROVIDER: Literal["none", "opensms", "twilio"] = "none"
    TWILIO_ACCOUNT_SID: str | None = None
    TWILIO_AUTH_TOKEN: SecretStr | None = None
    TWILIO_FROM_NUMBER: str | None = None
    STORAGE_PROVIDER: Literal["local", "azure_blob"] = "azure_blob"
    DEMO_ALLOW_LOCAL_STORAGE_IN_PRODUCTION: bool = False
    AZURE_STORAGE_ACCOUNT_URL: str | None = None
    AZURE_STORAGE_ACCOUNT_KEY: SecretStr | None = None
    AZURE_STORAGE_CONTAINER: str = "medical-reports"
    STORAGE_SIGNED_URL_TTL_SECONDS: int = 300
    CORS_ALLOWED_ORIGINS: str = ""
    GROQ_API_KEY: str | None = None
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    AI_AGENT_ENABLED: bool = False
    OPENSMS_BASE_URL: str | None = None
    OPENSMS_API_KEY: SecretStr | None = None
    OPENSMS_TIMEOUT_SECONDS: float = 10.0
    OPENSMS_ENABLED: bool = False
    OTP_HMAC_SECRET: SecretStr | None = None
    OTP_LENGTH: int = 6
    OTP_EXPIRE_SECONDS: int = 300
    OTP_MAX_ATTEMPTS: int = 5
    OTP_RESEND_COOLDOWN_SECONDS: int = 60
    OTP_REQUEST_LIMIT: int = 5
    OTP_REQUEST_IP_LIMIT: int = 10
    OTP_REQUEST_WINDOW_SECONDS: int = 900


    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
    )

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def use_psycopg_driver_for_postgres_urls(cls, value: str) -> str:
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value.removeprefix("postgres://")
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value.removeprefix("postgresql://")
        return value

    @model_validator(mode="after")
    def validate_token_delivery_configuration(self) -> "Settings":
        development_exposure = (
            self.TOKEN_DELIVERY_MODE == "development"
            or self.ENABLE_DEV_TOKEN_EXPOSURE
        )
        if development_exposure and self.APP_ENV not in {"development", "test"}:
            raise ValueError(
                "Development token delivery is permitted only in development or test environments"
            )
        if self.TOKEN_DELIVERY_MODE == "development" and not self.ENABLE_DEV_TOKEN_EXPOSURE:
            raise ValueError(
                "Development token delivery requires ENABLE_DEV_TOKEN_EXPOSURE=true"
            )
        if (
            self.STORAGE_PROVIDER == "local"
            and self.APP_ENV in {"staging", "production"}
            and not self.DEMO_ALLOW_LOCAL_STORAGE_IN_PRODUCTION
        ):
            raise ValueError(
                "Local medical-report storage in staging or production requires "
                "DEMO_ALLOW_LOCAL_STORAGE_IN_PRODUCTION=true"
            )
        return self

    @property
    def exposes_development_tokens(self) -> bool:
        return (
            self.APP_ENV in {"development", "test"}
            and self.TOKEN_DELIVERY_MODE == "development"
            and self.ENABLE_DEV_TOKEN_EXPOSURE
        )

    @property
    def reminder_intervals(self) -> tuple[int, ...]:
        values = {
            int(value.strip())
            for value in self.REMINDER_INTERVALS_MINUTES.split(",")
            if value.strip()
        }
        return tuple(sorted((value for value in values if value > 0), reverse=True))


settings = Settings()
