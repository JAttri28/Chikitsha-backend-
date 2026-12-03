from uuid import UUID

from sqlalchemy.orm import Session

from app.models.patient import Patient
from app.repositories.patient_repository import (
    get_assigned_patient,
    list_assigned_patients,
)
from app.schemas.patient import PatientUpdate
from app.services.location_service import resolve_location_codes


class PatientNotFoundError(LookupError):
    """Raised when a patient is not assigned to the requesting ASHA worker."""


def list_patients_for_asha(
    db: Session,
    asha_worker_id: UUID,
    *,
    search: str | None,
    offset: int,
    limit: int,
) -> tuple[list[Patient], int]:
    return list_assigned_patients(
        db,
        asha_worker_id,
        search=search,
        offset=offset,
        limit=limit,
    )


def get_patient_for_asha(
    db: Session,
    asha_worker_id: UUID,
    patient_id: UUID,
) -> Patient:
    patient = get_assigned_patient(db, asha_worker_id, patient_id)
    if patient is None:
        raise PatientNotFoundError
    return patient


def update_patient_for_asha(
    db: Session,
    asha_worker_id: UUID,
    patient_id: UUID,
    changes: PatientUpdate,
) -> Patient:
    patient = get_patient_for_asha(db, asha_worker_id, patient_id)
    values = changes.model_dump(exclude_unset=True)

    if "full_name" in values:
        patient.user.full_name = values.pop("full_name")

    location_fields = {
        "state_lgd_code",
        "district_lgd_code",
        "subdistrict_lgd_code",
        "village_lgd_code",
    }
    if location_fields.intersection(values):
        codes = {
            "state_lgd_code": values.get("state_lgd_code", patient.state_lgd_code),
            "district_lgd_code": values.get(
                "district_lgd_code", patient.district_lgd_code
            ),
            "subdistrict_lgd_code": values.get(
                "subdistrict_lgd_code", patient.subdistrict_lgd_code
            ),
            "village_lgd_code": values.get(
                "village_lgd_code", patient.village_lgd_code
            ),
        }
        current_codes = {
            "state_lgd_code": patient.state_lgd_code,
            "district_lgd_code": patient.district_lgd_code,
            "subdistrict_lgd_code": patient.subdistrict_lgd_code,
            "village_lgd_code": patient.village_lgd_code,
        }
        if codes == current_codes:
            values.update(
                state=patient.state,
                district=patient.district,
                village=patient.village,
            )
        else:
            state, district, _, village = resolve_location_codes(
                db,
                state_code=codes["state_lgd_code"],
                district_code=codes["district_lgd_code"],
                subdistrict_code=codes["subdistrict_lgd_code"],
                village_code=codes["village_lgd_code"],
            )
            values.update(
                state=state.name,
                district=district.name,
                village=village.name,
            )
        values.update(codes)

    for field, value in values.items():
        setattr(patient, field, value)

    db.commit()
    db.refresh(patient)
    return patient


def patient_response_data(patient: Patient) -> dict:
    return {
        "id": patient.id,
        "patient_code": patient.patient_code,
        "full_name": patient.user.full_name,
        "phone": patient.user.phone,
        "date_of_birth": patient.date_of_birth,
        "gender": patient.gender,
        "blood_group": patient.blood_group,
        "address": patient.address,
        "village": patient.village,
        "district": patient.district,
        "state": patient.state,
        "state_lgd_code": patient.state_lgd_code,
        "district_lgd_code": patient.district_lgd_code,
        "subdistrict_lgd_code": patient.subdistrict_lgd_code,
        "village_lgd_code": patient.village_lgd_code,
        "emergency_contact": patient.emergency_contact,
        "account_status": patient.account_status,
        "registration_date": patient.registration_date,
        "registered_by_name": (
            patient.registered_by.user.full_name
            if patient.registered_by is not None
            and patient.registered_by.user is not None
            else None
        ),
        "registered_by_worker_code": (
            patient.registered_by.worker_code
            if patient.registered_by is not None
            else None
        ),
    }
