from datetime import datetime
import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


class StaffCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    full_name: str = Field(min_length=2, max_length=150)
    phone: str = Field(pattern=r"^\d{10,15}$")
    email: str | None = None
    qualification: str | None = Field(default=None, max_length=200)
    specialization: str | None = Field(default=None, max_length=150)
    registration_number: str | None = Field(default=None, max_length=100)
    facility_name: str | None = Field(default=None, max_length=200)
    facility_address: str | None = Field(default=None, max_length=300)
    village: str | None = Field(default=None, max_length=150)
    district: str | None = Field(default=None, max_length=150)
    state: str | None = Field(default=None, max_length=100)
    state_lgd_code: str | None = Field(default=None, max_length=20)
    district_lgd_code: str | None = Field(default=None, max_length=20)
    subdistrict_lgd_code: str | None = Field(default=None, max_length=20)
    village_lgd_code: str | None = Field(default=None, max_length=20)
    custom_location: bool = False

    @field_validator("email", mode="before")
    @classmethod
    def blank_email_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is not None and not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid email address")
        return value.lower() if value is not None else None


class DoctorCreate(StaffCreate):
    phone: str = Field(pattern=r"^\d{10}$")


class PatientAccessGrantCreate(BaseModel):
    doctor_id: UUID
    expires_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def expiry_must_be_timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Expiry timestamp must include a timezone")
        return value


class AdminUserUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, pattern=r"^\d{10,15}$")
    email: str | None = None
    qualification: str | None = Field(default=None, min_length=1, max_length=200)
    specialization: str | None = Field(default=None, min_length=1, max_length=150)
    registration_number: str | None = Field(default=None, min_length=1, max_length=100)
    facility_name: str | None = Field(default=None, min_length=1, max_length=200)
    facility_address: str | None = Field(default=None, min_length=1, max_length=300)
    village: str | None = Field(default=None, min_length=1, max_length=150)
    district: str | None = Field(default=None, min_length=1, max_length=150)
    state: str | None = Field(default=None, min_length=1, max_length=100)
    state_lgd_code: str | None = Field(default=None, max_length=20)
    district_lgd_code: str | None = Field(default=None, max_length=20)
    subdistrict_lgd_code: str | None = Field(default=None, max_length=20)
    village_lgd_code: str | None = Field(default=None, max_length=20)

    @field_validator("email", mode="before")
    @classmethod
    def blank_email_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        if value is not None and not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Enter a valid email address")
        return value.lower() if value is not None else None

    @model_validator(mode="after")
    def validate_changes(self) -> "AdminUserUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        for field in self.model_fields_set - {"email"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self
