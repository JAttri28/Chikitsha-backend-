import uuid
import secrets

from datetime import date, datetime, timezone

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status
)

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.session import get_db

from app.models.user import User, UserRole
from app.models.patient import Patient
from app.models.asha_worker import ASHAWorker
from app.models.patient_assignment import PatientAssignment
from app.models.patient_consent import PatientConsent
from app.models.platform import AuditLog

from app.schemas.patient import PatientCreate, PatientResponse
from app.schemas.patient import (
    PatientListResponse,
    PatientProfileResponse,
    PatientUpdate,
)

from app.core.dependencies import require_role
from app.core.security import create_one_time_token, hash_password
from app.core.config import settings
from app.services.account_activation import (
    ActivationNotAvailableError,
    ActivationRateLimitError,
    activation_status,
    issue_activation_token,
)
from app.services.patient_service import (
    PatientNotFoundError,
    get_patient_for_asha,
    list_patients_for_asha,
    patient_response_data,
    update_patient_for_asha,
)
from app.services.location_service import resolve_location_codes


router = APIRouter(
    prefix="/asha/patients",
    tags=["Patient Management"]
)


def _patient_response(db: Session, patient: Patient) -> PatientProfileResponse:
    data = patient_response_data(patient)
    data["account_status"] = activation_status(db, patient.user)[0]
    data["activation_complete"] = patient.user.password_set_at is not None
    return PatientProfileResponse.model_validate(
        data
    )


def _current_asha_profile(db: Session, current_user: User) -> ASHAWorker:
    asha_profile = db.scalar(
        select(ASHAWorker).where(ASHAWorker.user_id == current_user.id)
    )
    if asha_profile is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Complete your ASHA profile first",
        )
    return asha_profile


@router.get("", response_model=PatientListResponse)
def list_patients(
    search: str | None = Query(default=None, min_length=1, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha_profile = _current_asha_profile(db, current_user)

    patients, total = list_patients_for_asha(
        db,
        asha_profile.id,
        search=search,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PatientListResponse(
        items=[_patient_response(db, patient) for patient in patients],
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.get("/{patient_id}", response_model=PatientProfileResponse)
def get_patient(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha_profile = _current_asha_profile(db, current_user)

    try:
        patient = get_patient_for_asha(db, asha_profile.id, patient_id)
    except PatientNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient not found",
        )
    return _patient_response(db, patient)


@router.patch("/{patient_id}", response_model=PatientProfileResponse)
def update_patient(
    patient_id: uuid.UUID,
    patient_data: PatientUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha_profile = _current_asha_profile(db, current_user)

    try:
        patient = update_patient_for_asha(
            db,
            asha_profile.id,
            patient_id,
            patient_data,
        )
    except PatientNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient not found",
        )
    return _patient_response(db, patient)


@router.post(
    "",
    response_model=PatientResponse,
    status_code=status.HTTP_201_CREATED
)
def register_patient(
    patient_data: PatientCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_role(UserRole.ASHA)
    )
):

    # 1. Verify ASHA profile exists
    asha_profile = db.query(ASHAWorker).filter(
        ASHAWorker.user_id == current_user.id
    ).first()

    if not asha_profile:
        raise HTTPException(
            status_code=400,
            detail="Complete your ASHA profile first"
        )

    # 2. Verify consent
    if not patient_data.consent_granted:
        raise HTTPException(
            status_code=400,
            detail="Patient consent is required"
        )

    has_location_code = any(
        (
            patient_data.state_lgd_code,
            patient_data.district_lgd_code,
            patient_data.subdistrict_lgd_code,
            patient_data.village_lgd_code,
        )
    )
    if has_location_code:
        try:
            state, district, _, village = resolve_location_codes(
                db,
                state_code=patient_data.state_lgd_code,
                district_code=patient_data.district_lgd_code,
                subdistrict_code=patient_data.subdistrict_lgd_code,
                village_code=patient_data.village_lgd_code,
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        state_name, district_name, village_name = (
            state.name,
            district.name,
            village.name,
        )
    else:
        state_name, district_name, village_name = (
            patient_data.state,
            patient_data.district,
            patient_data.village,
        )

    # 3. Validate age
    if (
        patient_data.date_of_birth
        and patient_data.date_of_birth > date.today()
    ):
        raise HTTPException(
            status_code=400,
            detail="Date of birth cannot be in the future"
        )

    # 4. Check whether phone number already exists
    existing_user = db.query(User).filter(
        User.phone == patient_data.phone
    ).first()

    if existing_user:
        raise HTTPException(
            status_code=409,
            detail="This phone number is already registered"
        )

    # 5. Generate unique patient code
    patient_code = (
        f"PAT-{date.today().year}-"
        f"{uuid.uuid4().hex[:8].upper()}"
    )

    # 6. Generate an inaccessible temporary password hash.
    # Patient will set their own password during activation.
    temporary_secret = secrets.token_urlsafe(48)

    try:

        # 7. Create an enabled account that still requires password activation
        patient_user = User(
            full_name=patient_data.full_name,
            phone=patient_data.phone,
            password_hash=hash_password(temporary_secret),
            role=UserRole.PATIENT,
            is_active=True,
            password_set_at=None,
            preferred_language="hi"
        )

        db.add(patient_user)
        db.flush()

        # 8. Create patient profile
        new_patient = Patient(
            user_id=patient_user.id,
            patient_code=patient_code,
            registered_by_id=asha_profile.id,
            date_of_birth=patient_data.date_of_birth,
            gender=patient_data.gender,
            blood_group=patient_data.blood_group,
            address=patient_data.address,
            village=village_name,
            district=district_name,
            state=state_name,
            state_lgd_code=state.lgd_code if has_location_code else None,
            district_lgd_code=district.lgd_code if has_location_code else None,
            subdistrict_lgd_code=(
                patient_data.subdistrict_lgd_code if has_location_code else None
            ),
            village_lgd_code=village.lgd_code if has_location_code else None,
            emergency_contact=patient_data.emergency_contact,
            account_status="PENDING_ACTIVATION"
        )

        db.add(new_patient)
        db.flush()

        # 9. Create current ASHA assignment
        assignment = PatientAssignment(
            patient_id=new_patient.id,
            asha_worker_id=asha_profile.id,
            is_current=True
        )

        db.add(assignment)

        # 10. Record consent
        consent = PatientConsent(
            patient_id=new_patient.id,
            consent_type="PATIENT_REGISTRATION",
            status="GRANTED",
            recorded_by=current_user.id
        )

        db.add(consent)

        activation_token, activation_expires_at = issue_activation_token(
            db, patient_user
        )
        db.add(
            AuditLog(
                actor_id=current_user.id,
                action="CREATE_PATIENT_ACCOUNT",
                resource_type="patient",
                resource_id=str(new_patient.id),
            )
        )

        # 11. Save everything in one transaction
        db.commit()
        db.refresh(new_patient)

        response = {
            "success": True,
            "message": "Patient account created successfully",
            "id": new_patient.id,
            "patient_code": new_patient.patient_code,
            "full_name": patient_user.full_name,
            "phone": patient_user.phone,
            "account_status": new_patient.account_status,
            "activation_complete": False,
            "village": new_patient.village,
            "district": new_patient.district,
            "state": new_patient.state,
            "account": {
                "id": patient_user.id,
                "patient_id": new_patient.id,
                "name": patient_user.full_name,
                "role": patient_user.role.value,
                "phone": patient_user.phone,
                "patient_code": new_patient.patient_code,
            },
            "activation": {
                "token": activation_token,
                "expires_at": activation_expires_at,
                "expires_in_seconds": settings.ACTIVATION_TOKEN_EXPIRE_HOURS * 3600,
            },
            "activation_token": activation_token,
        }
        return response

    except Exception:
        db.rollback()
        raise


@router.post("/{patient_id}/activation")
def regenerate_patient_activation_token(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ASHA)),
):
    asha_profile = _current_asha_profile(db, current_user)
    patient = db.scalar(
        select(Patient)
        .where(
            Patient.id == patient_id,
            Patient.registered_by_id == asha_profile.id,
        )
        .with_for_update()
    )
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    patient_user = db.scalar(
        select(User).where(User.id == patient.user_id).with_for_update()
    )
    if patient_user is None:
        raise HTTPException(status_code=404, detail="Patient account not found")
    try:
        token, expires_at = issue_activation_token(db, patient_user)
    except ActivationNotAvailableError:
        raise HTTPException(status_code=409, detail="Account activation is already complete")
    except ActivationRateLimitError:
        raise HTTPException(status_code=429, detail="Too many activation tokens have been issued")
    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="REGENERATE_ACTIVATION_TOKEN",
            resource_type="patient",
            resource_id=str(patient.id),
        )
    )
    db.commit()
    return {
        "success": True,
        "message": "A new activation token was created",
        "account": {
            "id": patient_user.id,
            "patient_id": patient.id,
            "name": patient_user.full_name,
            "role": patient_user.role.value,
            "phone": patient_user.phone,
            "patient_code": patient.patient_code,
        },
        "activation": {
            "token": token,
            "expires_at": expires_at,
            "expires_in_seconds": settings.ACTIVATION_TOKEN_EXPIRE_HOURS * 3600,
        },
        "activation_token": token,
    }
