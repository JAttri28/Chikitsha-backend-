from pydantic import BaseModel, ConfigDict


class ConsentCreate(BaseModel):
    consent_type: str
    evidence_reference: str | None = None


class NotificationPreferenceUpdate(BaseModel):
    email_enabled: bool = True
    sms_enabled: bool = True
    in_app_enabled: bool = True
    appointment_reminders: bool = True


class NotificationPreferenceResponse(NotificationPreferenceUpdate):
    model_config = ConfigDict(from_attributes=True)
