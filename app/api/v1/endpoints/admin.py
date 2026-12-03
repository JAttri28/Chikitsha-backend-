import uuid

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import aliased, Session

from app.core.config import settings
from app.core.dependencies import require_role
from app.core.security import create_one_time_token, hash_password
from app.database.session import get_db
from app.models import (
    AccountActivationToken,
    Appointment,
    ASHAWorker,
    AuditLog,
    Doctor,
    Patient,
    PatientAccessGrant,
    NotificationDelivery,
    User,
    UserRole,
)
from app.schemas.admin import (
    AdminUserUpdate,
    DoctorCreate,
    PatientAccessGrantCreate,
    StaffCreate,
)
from app.services.account_activation import (
    ActivationNotAvailableError,
    ActivationRateLimitError,
    activation_status,
    issue_activation_token,
)
from app.services.location_service import resolve_location_codes


router = APIRouter(prefix="/admin", tags=["Administration"])


def _ensure_unique_staff_identity(db: Session, phone: str, email: str | None) -> None:
    identity_filter = [User.phone == phone]
    if email:
        identity_filter.append(func.lower(User.email) == email.lower())
    if db.scalar(select(User).where(or_(*identity_filter))):
        raise HTTPException(status_code=409, detail="Phone number or email is already registered")


def _admin_user_record(
    user: User,
    account_status: str,
    activation_expires_at: datetime | None,
) -> dict:
    record = {
        "id": user.id,
        "full_name": user.full_name,
        "phone": user.phone,
        "email": user.email,
        "role": user.role.value,
        "is_active": user.is_active,
        "activation_complete": user.password_set_at is not None,
        "activation_status": account_status,
        "activation_expires_at": activation_expires_at,
        "created_at": user.created_at,
    }
    if user.doctor_profile is not None:
        record["doctor_profile"] = {
            "id": user.doctor_profile.id,
            "doctor_code": user.doctor_profile.doctor_code,
            "qualification": user.doctor_profile.qualification,
            "specialization": user.doctor_profile.specialization,
            "registration_number": user.doctor_profile.registration_number,
            "facility_name": user.doctor_profile.facility_name,
            "facility_address": user.doctor_profile.facility_address,
        }
    if user.asha_profile is not None:
        record["asha_profile"] = {
            "id": user.asha_profile.id,
            "worker_code": user.asha_profile.worker_code,
            "village": user.asha_profile.village,
            "district": user.asha_profile.district,
            "state": user.asha_profile.state,
            "state_lgd_code": user.asha_profile.state_lgd_code,
            "district_lgd_code": user.asha_profile.district_lgd_code,
            "subdistrict_lgd_code": user.asha_profile.subdistrict_lgd_code,
            "village_lgd_code": user.asha_profile.village_lgd_code,
            "assigned_patient_count": len(user.asha_profile.patients),
        }
    if user.patient_profile is not None:
        record["patient_profile"] = {
            "id": user.patient_profile.id,
            "patient_code": user.patient_profile.patient_code,
        }
    return record


def _created_account_response(
    user: User,
    activation_token: str,
    expires_at: datetime,
    *,
    profile: dict,
) -> dict:
    return {
        "success": True,
        "message": "Account created successfully",
        "account": {
            "id": user.id,
            "name": user.full_name,
            "role": user.role.value,
            "phone": user.phone,
            **profile,
        },
        "activation": {
            "token": activation_token,
            "expires_at": expires_at,
            "expires_in_seconds": settings.ACTIVATION_TOKEN_EXPIRE_HOURS * 3600,
        },
        "activation_token": activation_token,
        **profile,
    }


def _activation_response(
    user: User,
    activation_token: str,
    expires_at: datetime,
) -> dict:
    return {
        "success": True,
        "message": "A new activation token was created",
        "account": {
            "id": user.id,
            "name": user.full_name,
            "role": user.role.value,
            "phone": user.phone,
        },
        "activation": {
            "token": activation_token,
            "expires_at": expires_at,
            "expires_in_seconds": settings.ACTIVATION_TOKEN_EXPIRE_HOURS * 3600,
        },
        "activation_token": activation_token,
    }


def _get_activation_status(db: Session, user: User) -> tuple[str, datetime | None]:
    return activation_status(db, user)


def _activation_details_for_users(
    db: Session,
    users: list[User],
) -> dict[uuid.UUID, tuple[str, datetime | None]]:
    user_ids = [user.id for user in users]
    latest_tokens: dict[uuid.UUID, AccountActivationToken] = {}
    if user_ids:
        tokens = db.scalars(
            select(AccountActivationToken)
            .where(
                AccountActivationToken.user_id.in_(user_ids),
                AccountActivationToken.used_at.is_(None),
                AccountActivationToken.revoked_at.is_(None),
            )
            .order_by(AccountActivationToken.created_at.desc())
        )
        for token in tokens:
            latest_tokens.setdefault(token.user_id, token)

    now = datetime.now(timezone.utc)
    details = {}
    for user in users:
        if not user.is_active:
            details[user.id] = ("DISABLED", None)
        elif user.password_set_at is not None:
            details[user.id] = ("ACTIVE", None)
        else:
            token = latest_tokens.get(user.id)
            if token is None:
                details[user.id] = ("ACTIVATION_EXPIRED", None)
            else:
                expires_at = token.expires_at
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=timezone.utc)
                details[user.id] = (
                    "PENDING_ACTIVATION"
                    if expires_at > now
                    else "ACTIVATION_EXPIRED",
                    expires_at,
                )
    return details


def _audit_log_record(log: AuditLog, actor_name: str | None, actor_role: UserRole | None) -> dict:
    return {
        "id": log.id,
        "actor_id": log.actor_id,
        "actor_name": actor_name,
        "actor_role": actor_role.value if actor_role is not None else None,
        "action": log.action,
        "resource_type": log.resource_type,
        "resource_id": log.resource_id,
        "created_at": log.created_at,
    }


@router.post("/doctors", status_code=status.HTTP_201_CREATED)
def create_doctor(
    data: DoctorCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    if not data.qualification or not data.specialization or not data.registration_number:
        raise HTTPException(status_code=422, detail="Doctor qualification, specialization, and registration number are required")
    _ensure_unique_staff_identity(db, data.phone, data.email)
    if db.scalar(
        select(Doctor).where(
            func.lower(Doctor.registration_number)
            == data.registration_number.lower()
        )
    ):
        raise HTTPException(status_code=409, detail="Doctor registration number is already registered")
    now = datetime.now(timezone.utc)
    user = User(
        full_name=data.full_name,
        phone=data.phone,
        email=data.email,
        password_hash=hash_password(create_one_time_token()),
        role=UserRole.DOCTOR,
        is_active=True,
        password_set_at=None,
    )
    try:
        db.add(user)
        db.flush()
        doctor = Doctor(
            user_id=user.id,
            doctor_code=f"DOC-{uuid.uuid4().hex[:8].upper()}",
            qualification=data.qualification,
            specialization=data.specialization,
            registration_number=data.registration_number,
            facility_name=data.facility_name,
            facility_address=data.facility_address or (
                ", ".join([v for v in (data.village, data.district, data.state) if v])[:300]
                or None
            ),
            is_verified=True,
        )
        token, expires_at = issue_activation_token(db, user, now=now)
        db.add(doctor)
        db.add(AuditLog(actor_id=current_user.id, action="CREATE_DOCTOR", resource_type="doctor", resource_id=str(doctor.id)))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _created_account_response(
        user,
        token,
        expires_at,
        profile={
        "doctor_id": doctor.id,
        "doctor_code": doctor.doctor_code,
        },
    )


@router.post("/asha-workers", status_code=status.HTTP_201_CREATED)
def create_asha_worker(
    data: StaffCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    has_location_code = any(
        (
            data.state_lgd_code,
            data.district_lgd_code,
            data.subdistrict_lgd_code,
            data.village_lgd_code,
        )
    )
    if not data.custom_location or data.village_lgd_code:
        try:
            state, district, subdistrict, village = resolve_location_codes(
                db,
                state_code=data.state_lgd_code,
                district_code=data.district_lgd_code,
                subdistrict_code=data.subdistrict_lgd_code,
                village_code=data.village_lgd_code,
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        state_name, district_name, village_name = (
            state.name,
            district.name,
            village.name,
        )
    else:
        state_name = (data.state or "").strip()
        district_name = (data.district or "").strip()
        village_name = (data.village or "").strip()
        if not state_name or not district_name or not village_name:
            raise HTTPException(
                status_code=422,
                detail="State, district, and village are required",
            )
        state = district = subdistrict = village = None
    _ensure_unique_staff_identity(db, data.phone, data.email)
    now = datetime.now(timezone.utc)
    user = User(
        full_name=data.full_name,
        phone=data.phone,
        email=data.email,
        password_hash=hash_password(create_one_time_token()),
        role=UserRole.ASHA,
        is_active=True,
        password_set_at=None,
    )
    try:
        db.add(user)
        db.flush()
        worker = ASHAWorker(
            user_id=user.id,
            worker_code=f"ASHA-{uuid.uuid4().hex[:8].upper()}",
            village=village_name,
            district=district_name,
            state=state_name,
            state_lgd_code=state.lgd_code if state else None,
            district_lgd_code=district.lgd_code if district else None,
            subdistrict_lgd_code=subdistrict.lgd_code if subdistrict else None,
            village_lgd_code=village.lgd_code if village else None,
        )
        token, expires_at = issue_activation_token(db, user, now=now)
        db.add(worker)
        db.add(AuditLog(actor_id=current_user.id, action="CREATE_ASHA_WORKER", resource_type="asha_worker", resource_id=str(worker.id)))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _created_account_response(
        user,
        token,
        expires_at,
        profile={"worker_id": worker.id, "worker_code": worker.worker_code},
    )


@router.post("/admins", status_code=status.HTTP_201_CREATED)
def create_admin(
    data: StaffCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    _ensure_unique_staff_identity(db, data.phone, data.email)
    now = datetime.now(timezone.utc)
    user = User(
        full_name=data.full_name,
        phone=data.phone,
        email=data.email,
        password_hash=hash_password(create_one_time_token()),
        role=UserRole.ADMIN,
        is_active=True,
        password_set_at=None,
    )
    try:
        db.add(user)
        db.flush()
        token, expires_at = issue_activation_token(db, user, now=now)
        db.add(
            AuditLog(
                actor_id=current_user.id,
                action="CREATE_ADMIN",
                resource_type="user",
                resource_id=str(user.id),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _created_account_response(user, token, expires_at, profile={})


@router.post("/patients/{patient_id}/doctor-access", status_code=status.HTTP_201_CREATED)
def grant_doctor_access(
    patient_id: uuid.UUID,
    data: PatientAccessGrantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    patient = db.get(Patient, patient_id)
    if patient is None:
        raise HTTPException(status_code=404, detail="Patient not found")
    if data.expires_at is not None and data.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="Access expiry must be in the future")
    from app.api.v1.endpoints.clinical import has_active_registration_consent

    if not has_active_registration_consent(db, patient.id):
        raise HTTPException(status_code=409, detail="Patient clinical consent is not active")
    doctor = db.get(Doctor, data.doctor_id)
    if doctor is None:
        raise HTTPException(status_code=404, detail="Doctor not found")
    doctor_user = db.get(User, doctor.user_id)
    if (
        doctor_user is None
        or doctor_user.is_active is not True
        or doctor_user.password_set_at is None
    ):
        raise HTTPException(status_code=409, detail="Doctor must have an active, activated account before access is granted")
    now = datetime.now(timezone.utc)
    existing_grant = db.scalar(
        select(PatientAccessGrant).where(
            PatientAccessGrant.patient_id == patient_id,
            PatientAccessGrant.doctor_id == doctor.id,
            PatientAccessGrant.revoked_at.is_(None),
            or_(PatientAccessGrant.expires_at.is_(None), PatientAccessGrant.expires_at > now),
        )
    )
    if existing_grant is not None:
        raise HTTPException(status_code=409, detail="Doctor already has active access to this patient")
    grant = PatientAccessGrant(
        patient_id=patient_id,
        doctor_id=data.doctor_id,
        granted_by=current_user.id,
        expires_at=data.expires_at,
    )
    db.add(grant)
    db.add(AuditLog(actor_id=current_user.id, action="GRANT_DOCTOR_PATIENT_ACCESS", resource_type="patient", resource_id=str(patient_id)))
    db.commit()
    db.refresh(grant)
    return grant


@router.delete("/patients/{patient_id}/doctor-access/{grant_id}")
def revoke_doctor_access(
    patient_id: uuid.UUID,
    grant_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    grant = db.scalar(
        select(PatientAccessGrant).where(
            PatientAccessGrant.id == grant_id,
            PatientAccessGrant.patient_id == patient_id,
        )
    )
    if grant is None:
        raise HTTPException(status_code=404, detail="Access grant not found")
    if grant.revoked_at is not None:
        raise HTTPException(status_code=409, detail="Access grant is already revoked")

    grant.revoked_at = datetime.now(timezone.utc)
    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="REVOKE_DOCTOR_PATIENT_ACCESS",
            resource_type="patient_access_grant",
            resource_id=str(grant.id),
        )
    )
    db.commit()
    return {"grant_id": grant.id, "revoked_at": grant.revoked_at}


@router.get("/statistics")
def system_statistics(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    activity_rows = db.execute(
        select(AuditLog, User.full_name, User.role)
        .outerjoin(User, AuditLog.actor_id == User.id)
        .order_by(AuditLog.created_at.desc())
        .limit(10)
    )
    recent_activity = [
        _audit_log_record(log, actor_name, actor_role)
        for log, actor_name, actor_role in activity_rows
    ]
    return {
        "users": db.scalar(select(func.count()).select_from(User)) or 0,
        "patients": db.scalar(select(func.count()).select_from(Patient)) or 0,
        "doctors": db.scalar(select(func.count()).select_from(Doctor)) or 0,
        "pending_doctors": db.scalar(
            select(func.count())
            .select_from(Doctor)
            .where(Doctor.is_verified.is_(False))
        ) or 0,
        "verified_doctors": db.scalar(
            select(func.count())
            .select_from(Doctor)
            .where(Doctor.is_verified.is_(True))
        ) or 0,
        "asha_workers": db.scalar(select(func.count()).select_from(ASHAWorker)) or 0,
        "active_accounts": db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0,
        "inactive_accounts": db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(False))) or 0,
        "eligible_doctors": db.scalar(
            select(func.count())
            .select_from(Doctor)
            .join(User, User.id == Doctor.user_id)
            .where(User.is_active.is_(True), User.password_set_at.is_not(None))
        ) or 0,
        "appointments": db.scalar(select(func.count()).select_from(Appointment)) or 0,
        "recent_activity": recent_activity,
    }


@router.patch("/doctors/{doctor_id}/verify")
def verify_doctor(
    doctor_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    doctor = db.get(Doctor, doctor_id)
    if doctor is None:
        raise HTTPException(status_code=404, detail="Doctor not found")
    doctor.is_verified = True
    db.add(AuditLog(actor_id=current_user.id, action="VERIFY_DOCTOR", resource_type="doctor", resource_id=str(doctor.id)))
    db.commit()
    return {"doctor_id": doctor.id, "is_verified": doctor.is_verified}


@router.get("/users")
def list_users(
    search: str | None = Query(default=None, min_length=1, max_length=100),
    role: UserRole | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    query = select(User).order_by(User.created_at.desc())
    if search:
        pattern = f"%{search}%"
        query = query.where(or_(User.full_name.ilike(pattern), User.phone.ilike(pattern), User.email.ilike(pattern)))
    if role is not None:
        query = query.where(User.role == role)
    users = list(db.scalars(query.limit(500)))
    activation_details = _activation_details_for_users(db, users)
    return [
        _admin_user_record(user, *activation_details[user.id])
        for user in users
    ]


@router.get("/users/{user_id}")
def get_admin_user(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return _admin_user_record(user, *_get_activation_status(db, user))


@router.patch("/users/{user_id}")
def update_admin_user(
    user_id: uuid.UUID,
    data: AdminUserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    changes = data.model_dump(exclude_unset=True)
    doctor_fields = {
        "qualification",
        "specialization",
        "registration_number",
        "facility_name",
        "facility_address",
    }
    asha_fields = {"village", "district", "state"}
    asha_location_codes = {
        "state_lgd_code",
        "district_lgd_code",
        "subdistrict_lgd_code",
        "village_lgd_code",
    }
    asha_fields.update(asha_location_codes)
    if user.role == UserRole.DOCTOR:
        allowed_profile_fields = doctor_fields
        profile = user.doctor_profile
    elif user.role == UserRole.ASHA:
        allowed_profile_fields = asha_fields
        profile = user.asha_profile
    else:
        allowed_profile_fields = set()
        profile = None
    invalid_fields = changes.keys() - {"full_name", "phone", "email"} - allowed_profile_fields
    if invalid_fields:
        raise HTTPException(
            status_code=422,
            detail=f"Fields are not editable for this account: {', '.join(sorted(invalid_fields))}",
        )
    if allowed_profile_fields.intersection(changes) and profile is None:
        raise HTTPException(status_code=409, detail="The account profile is incomplete")
    if user.role == UserRole.ASHA and asha_location_codes.intersection(changes):
        codes = {
            "state_lgd_code": changes.get(
                "state_lgd_code", profile.state_lgd_code
            ),
            "district_lgd_code": changes.get(
                "district_lgd_code", profile.district_lgd_code
            ),
            "subdistrict_lgd_code": changes.get(
                "subdistrict_lgd_code", profile.subdistrict_lgd_code
            ),
            "village_lgd_code": changes.get(
                "village_lgd_code", profile.village_lgd_code
            ),
        }
        current_codes = {
            "state_lgd_code": profile.state_lgd_code,
            "district_lgd_code": profile.district_lgd_code,
            "subdistrict_lgd_code": profile.subdistrict_lgd_code,
            "village_lgd_code": profile.village_lgd_code,
        }
        if codes != current_codes:
            try:
                state, district, _, village = resolve_location_codes(
                    db,
                    state_code=codes["state_lgd_code"],
                    district_code=codes["district_lgd_code"],
                    subdistrict_code=codes["subdistrict_lgd_code"],
                    village_code=codes["village_lgd_code"],
                )
            except ValueError as error:
                raise HTTPException(status_code=422, detail=str(error)) from error
            changes.update(
                state=state.name,
                district=district.name,
                village=village.name,
            )
        else:
            changes.update(
                state=profile.state,
                district=profile.district,
                village=profile.village,
            )

    if "phone" in changes or "email" in changes:
        identity_filters = []
        if "phone" in changes:
            identity_filters.append(User.phone == changes["phone"])
        if "email" in changes and changes["email"] is not None:
            identity_filters.append(func.lower(User.email) == changes["email"].lower())
        if identity_filters and db.scalar(
            select(User).where(User.id != user.id, or_(*identity_filters))
        ):
            raise HTTPException(status_code=409, detail="Phone number or email is already registered")

    if (
        user.role == UserRole.DOCTOR
        and "registration_number" in changes
        and db.scalar(
            select(Doctor).where(
                func.lower(Doctor.registration_number)
                == changes["registration_number"].lower(),
                Doctor.user_id != user.id,
            )
        )
    ):
        raise HTTPException(status_code=409, detail="Doctor registration number is already registered")

    for field in ("full_name", "phone", "email"):
        if field in changes:
            setattr(user, field, changes[field])
    for field in allowed_profile_fields:
        if field in changes:
            setattr(profile, field, changes[field])

    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="UPDATE_USER_PROFILE",
            resource_type="user",
            resource_id=str(user.id),
            metadata_json={"fields": sorted(changes)},
        )
    )
    db.commit()
    db.refresh(user)
    return _admin_user_record(user, *_get_activation_status(db, user))


@router.post("/users/{user_id}/activation")
def regenerate_activation_token(
    user_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    user = db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    try:
        token, expires_at = issue_activation_token(db, user)
    except ActivationNotAvailableError:
        raise HTTPException(status_code=409, detail="Account activation is already complete")
    except ActivationRateLimitError:
        raise HTTPException(status_code=429, detail="Too many activation tokens have been issued")
    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="REGENERATE_ACTIVATION_TOKEN",
            resource_type="user",
            resource_id=str(user.id),
        )
    )
    db.commit()
    return _activation_response(user, token, expires_at)


@router.patch("/users/{user_id}/status")
def update_user_status(
    user_id: uuid.UUID,
    is_active: bool,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == current_user.id and not is_active:
        raise HTTPException(status_code=400, detail="Administrators cannot deactivate themselves")
    user.is_active = is_active
    db.add(AuditLog(
        actor_id=current_user.id,
        action="ENABLE_ACCOUNT" if is_active else "DISABLE_ACCOUNT",
        resource_type="user",
        resource_id=str(user.id),
    ))
    db.commit()
    account_status, expires_at = _get_activation_status(db, user)
    return {
        "user_id": user.id,
        "is_active": user.is_active,
        "activation_complete": user.password_set_at is not None,
        "activation_status": account_status,
        "activation_expires_at": expires_at,
    }


@router.get("/audit-logs")
def audit_logs(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    rows = db.execute(
        select(AuditLog, User.full_name, User.role)
        .outerjoin(User, AuditLog.actor_id == User.id)
        .order_by(AuditLog.created_at.desc())
        .limit(200)
    )
    return [
        _audit_log_record(log, actor_name, actor_role)
        for log, actor_name, actor_role in rows
    ]


@router.get("/doctor-access")
def list_doctor_access_grants(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    doctor_user = aliased(User)
    rows = db.execute(
        select(
            PatientAccessGrant,
            Patient.patient_code,
            Doctor.doctor_code,
            doctor_user.full_name,
        )
        .join(Patient, PatientAccessGrant.patient_id == Patient.id)
        .join(Doctor, PatientAccessGrant.doctor_id == Doctor.id)
        .join(doctor_user, Doctor.user_id == doctor_user.id)
        .order_by(PatientAccessGrant.created_at.desc())
        .limit(200)
    )
    return [
        {
            "id": grant.id,
            "patient_id": grant.patient_id,
            "patient_code": patient_code,
            "doctor_id": grant.doctor_id,
            "doctor_code": doctor_code,
            "doctor_name": doctor_name,
            "granted_by": grant.granted_by,
            "created_at": grant.created_at,
            "expires_at": grant.expires_at,
            "revoked_at": grant.revoked_at,
        }
        for grant, patient_code, doctor_code, doctor_name in rows
    ]


@router.get("/notification-deliveries")
def notification_deliveries(
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    return list(db.scalars(
        select(NotificationDelivery)
        .order_by(NotificationDelivery.created_at.desc())
        .limit(min(limit, 100))
    ))
