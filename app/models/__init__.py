from app.models.user import User, UserRole
from app.models.asha_worker import ASHAWorker
from app.models.doctor import Doctor
from app.models.patient import Patient
from app.models.location import (
    LocationDatasetImport,
    LocationDistrict,
    LocationState,
    LocationSubdistrict,
    LocationVillage,
    MissingLocationRequest,
)
from app.models.patient_assignment import PatientAssignment
from app.models.patient_consent import PatientConsent
from app.models.platform import (
    AccountActivationToken,
    Appointment,
    AppointmentReminder,
    AppointmentStatusHistory,
    AuditLog,
    Consultation,
    FollowUp,
    MedicalReport,
    Notification,
    NotificationDelivery,
    NotificationPreference,
    MedicalHistoryRecord,
    PatientAllergy,
    PatientMedication,
    PatientConditionStatement,
    PasswordResetToken,
    PatientAccessGrant,
    PatientMessage,
    Prescription,
    PrescriptionItem,
    RefreshSession,
    VitalRecord,
)
from app.ai_agent.models import AIConversation, AIMessage
