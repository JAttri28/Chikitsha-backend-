from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class VitalCreate(BaseModel):
    temperature_c: float | None = Field(default=None, ge=25, le=45)
    pulse_rate: int | None = Field(default=None, ge=20, le=250)
    systolic_bp: int | None = Field(default=None, ge=50, le=250)
    diastolic_bp: int | None = Field(default=None, ge=20, le=180)
    respiratory_rate: int | None = Field(default=None, ge=5, le=80)
    oxygen_saturation: float | None = Field(default=None, ge=50, le=100)
    blood_sugar_mg_dl: float | None = Field(default=None, ge=20, le=1000)
    weight_kg: float | None = Field(default=None, ge=0, le=500)
    notes: str | None = Field(default=None, max_length=1000)


class PatientConditionStatementCreate(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    source_language: str = Field(default="auto", min_length=2, max_length=35)
    english_fallback: str | None = Field(default=None, min_length=1, max_length=10000)

    @field_validator("text")
    @classmethod
    def require_nonempty_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Patient condition description cannot be blank")
        return value

    @field_validator("source_language")
    @classmethod
    def normalize_source_language(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("english_fallback")
    @classmethod
    def normalize_english_fallback(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("English fallback translation cannot be blank")
        return value


class PatientConditionTranslationsUpdate(BaseModel):
    translations: dict[Literal["en", "hi", "ta"], Annotated[str, Field(min_length=1, max_length=10000)]]

    @model_validator(mode="after")
    def require_nonempty_translations(self):
        if not self.translations or any(not text.strip() for text in self.translations.values()):
            raise ValueError("Translations cannot be empty")
        self.translations = {language: text.strip() for language, text in self.translations.items()}
        return self


class AppointmentCreate(BaseModel):
    scheduled_at: datetime
    doctor_id: UUID
    reason: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_appointment(self):
        if self.scheduled_at.tzinfo is None or self.scheduled_at <= datetime.now().astimezone():
            raise ValueError("Appointment time must be in the future and include a timezone")
        if not self.reason.strip():
            raise ValueError("Appointment purpose is required")
        return self


class AppointmentReschedule(BaseModel):
    scheduled_at: datetime

    @model_validator(mode="after")
    def require_timezone(self):
        if self.scheduled_at.tzinfo is None:
            raise ValueError("Appointment time must include a timezone")
        return self


class MedicalHistoryCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    details: str = Field(min_length=1, max_length=10000)
    occurred_on: datetime | None = None


class AllergyCreate(BaseModel):
    allergen: str = Field(min_length=1, max_length=200)
    reaction: str | None = Field(default=None, max_length=500)
    severity: str = Field(default="UNKNOWN", pattern="^(UNKNOWN|MILD|MODERATE|SEVERE)$")


class MedicationCreate(BaseModel):
    medication_name: str = Field(min_length=1, max_length=200)
    dosage: str = Field(min_length=1, max_length=100)
    frequency: str = Field(min_length=1, max_length=100)
    start_date: datetime
    end_date: datetime | None = None
    notes: str | None = Field(default=None, max_length=5000)


class MedicationStatusUpdate(BaseModel):
    is_active: bool
    end_date: datetime | None = None


class AppointmentStatusUpdate(BaseModel):
    status: str = Field(pattern="^(SCHEDULED|CONFIRMED|COMPLETED|MISSED|CANCELLED|ATTENDED|RESCHEDULED)$")
    note: str | None = Field(default=None, max_length=500)


class AttendanceConfirmUpdate(BaseModel):
    status: str = Field(pattern="^(ATTENDED|MISSED)$")
    note: str | None = Field(default=None, max_length=500)


class PatientAttendanceReport(BaseModel):
    attended: bool
    note: str | None = Field(default=None, max_length=500)


class FollowUpStatusUpdate(BaseModel):
    status: str = Field(pattern="^(OPEN|COMPLETED|CANCELLED)$")
    note: str | None = Field(default=None, max_length=500)


class FollowUpCoordinationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(pattern="^(PENDING|CONTACTED|COMPLETED|UNABLE_TO_REACH)$")
    note: str | None = Field(default=None, max_length=500)


class ConsultationCreate(BaseModel):
    diagnosis: str = Field(min_length=1, max_length=5000)
    treatment_plan: str = Field(min_length=1, max_length=5000)
    notes: str | None = Field(default=None, max_length=5000)


class PrescriptionItemCreate(BaseModel):
    medicine_name: str = Field(min_length=1, max_length=200)
    dosage: str = Field(min_length=1, max_length=100)
    frequency: str = Field(min_length=1, max_length=100)
    duration: str = Field(min_length=1, max_length=100)
    instructions: str | None = Field(default=None, max_length=500)


class PrescriptionCreate(BaseModel):
    items: list[PrescriptionItemCreate] = Field(min_length=1, max_length=50)


class PatientMessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class FollowUpCreate(BaseModel):
    due_at: datetime
    reason: str | None = Field(default=None, min_length=1, max_length=1000)
    instructions: str | None = Field(default=None, max_length=5000)
    notes: str | None = Field(default=None, max_length=2000)
    appointment_id: UUID | None = None
    consultation_id: UUID | None = None
    prescription_id: UUID | None = None

    @model_validator(mode="after")
    def require_reason_or_legacy_notes(self):
        if self.reason is not None and not self.reason.strip():
            raise ValueError("Follow-up reason cannot be blank")
        if self.reason is None and self.notes is None:
            raise ValueError("Follow-up reason is required")
        return self


class AccessGrantCreate(BaseModel):
    doctor_id: UUID
    expires_at: datetime | None = None
