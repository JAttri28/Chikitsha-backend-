from datetime import date
from uuid import UUID
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class PatientCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)

    phone: str = Field(min_length=10, max_length=15)

    date_of_birth: date | None = None

    gender: str | None = Field(default=None, max_length=20)

    blood_group: str | None = Field(default=None, max_length=5)

    address: str = Field(min_length=3, max_length=300)

    village: str = Field(min_length=2, max_length=150)

    district: str = Field(min_length=2, max_length=150)

    state: str = Field(min_length=2, max_length=100)
    state_lgd_code: str | None = Field(default=None, max_length=20)
    district_lgd_code: str | None = Field(default=None, max_length=20)
    subdistrict_lgd_code: str | None = Field(default=None, max_length=20)
    village_lgd_code: str | None = Field(default=None, max_length=20)

    emergency_contact: str | None = Field(
        default=None,
        min_length=10,
        max_length=15
    )

    consent_granted: bool


class PatientResponse(BaseModel):
    id: UUID
    patient_code: str
    full_name: str
    phone: str
    account_status: str
    village: str
    district: str
    state: str
    activation_token: str | None = None
    activation: dict[str, Any] | None = None
    account: dict[str, Any] | None = None
    activation_complete: bool = False
    success: bool = True
    message: str | None = None

    model_config = ConfigDict(from_attributes=True)


class PatientUpdate(BaseModel):
    """Fields an assigned ASHA worker may update on a patient profile."""

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    blood_group: str | None = Field(default=None, max_length=5)
    address: str | None = Field(default=None, min_length=3, max_length=300)
    village: str | None = Field(default=None, min_length=2, max_length=150)
    district: str | None = Field(default=None, min_length=2, max_length=150)
    state: str | None = Field(default=None, min_length=2, max_length=100)
    state_lgd_code: str | None = Field(default=None, max_length=20)
    district_lgd_code: str | None = Field(default=None, max_length=20)
    subdistrict_lgd_code: str | None = Field(default=None, max_length=20)
    village_lgd_code: str | None = Field(default=None, max_length=20)
    emergency_contact: str | None = Field(
        default=None,
        min_length=10,
        max_length=15,
    )

    @field_validator("date_of_birth")
    @classmethod
    def validate_date_of_birth(cls, value: date | None) -> date | None:
        if value is not None and value > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return value

    @model_validator(mode="after")
    def require_update_field(self) -> "PatientUpdate":
        if not self.model_fields_set:
            raise ValueError("At least one patient field must be provided")
        for field in ("full_name", "address", "village", "district", "state"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class PatientProfileResponse(BaseModel):
    id: UUID
    patient_code: str
    full_name: str
    phone: str
    date_of_birth: date | None
    gender: str | None
    blood_group: str | None
    address: str
    village: str
    district: str
    state: str
    state_lgd_code: str | None = None
    district_lgd_code: str | None = None
    subdistrict_lgd_code: str | None = None
    village_lgd_code: str | None = None
    emergency_contact: str | None
    account_status: str
    activation_complete: bool = True
    registration_date: date
    registered_by_name: str | None = None
    registered_by_worker_code: str | None = None


class PatientListResponse(BaseModel):
    items: list[PatientProfileResponse]
    total: int
    page: int
    page_size: int
    has_next: bool
