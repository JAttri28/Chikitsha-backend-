import logging
import time
from datetime import datetime, timedelta, timezone
from math import ceil
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, update

from app.database.session import get_db
from app.models.user import User
from app.models.user import UserRole
from app.models.asha_worker import ASHAWorker
from app.models.doctor import Doctor
from app.models.patient import Patient
from app.models.patient_assignment import PatientAssignment
from app.models.platform import (
    AccountActivationToken,
    AuditLog,
    PasswordResetToken,
    RefreshSession,
)
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    ActivationRequest,
    ActivationResendRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    TokenRequest,
    OtpRequest,
    OtpVerifyRequest,
)
from app.core.security import (
    verify_password,
    create_access_token
)
from app.core.security import (
    create_one_time_token,
    hash_password,
    hash_token,
)
from app.core.config import settings
from app.services.login_rate_limiter import login_rate_limiter
from app.services.token_delivery import deliver_token
from app.services.account_activation import (
    ActivationNotAvailableError,
    ActivationRateLimitError,
    issue_activation_token,
)
from app.services.otp_service import (
    OtpHmacSecretUnavailable,
    OtpStoreUnavailable,
    OtpVerificationResult,
    generate_otp,
    normalize_phone,
    otp_hash,
    otp_hash_candidates,
    otp_store,
    require_otp_hmac_secret,
)
from app.services.sms_gateway import (
    SmsGatewayError,
    SmsGatewayAuthenticationError,
    SmsGatewayNotConfigured,
    SmsGatewayTimeout,
    SmsGatewayUnavailable,
    opensms_gateway,
    selected_sms_gateway,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"]
)

logger = logging.getLogger(__name__)

OTP_REQUEST_MESSAGE = (
    "If your account supports phone-code sign-in, a code may arrive; "
    "SMS delivery is not confirmed."
)


def _create_login_response(db: Session, user: User) -> LoginResponse:
    access_token = create_access_token(
        user_id=str(user.id),
        role=user.role.value
    )
    refresh_token = create_one_time_token()
    db.add(
        RefreshSession(
            user_id=user.id,
            token_hash=hash_token(refresh_token),
            expires_at=datetime.now(timezone.utc)
            + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    db.commit()
    return LoginResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user_id=str(user.id),
        full_name=user.full_name,
        role=user.role.value,
        preferred_language=user.preferred_language
    )


def _has_authorized_role_profile(db: Session, user: User) -> bool:
    if user.role == UserRole.ADMIN:
        return False

    if user.role == UserRole.ASHA:
        profile = db.query(ASHAWorker).filter(
            ASHAWorker.user_id == user.id
        ).first()
        return (
            profile is not None
            and user.is_active
            and user.password_set_at is not None
        )

    if user.role == UserRole.DOCTOR:
        doctor = db.query(Doctor).filter(
            Doctor.user_id == user.id
        ).first()
        return (
            doctor is not None
            and doctor.is_verified
            and user.is_active
            and user.password_set_at is not None
        )

    if user.role == UserRole.PATIENT:
        patient = db.query(Patient).filter(
            Patient.user_id == user.id
        ).first()
        if (
            patient is None
            or patient.account_status != "ACTIVE"
            or not user.is_active
            or user.password_set_at is None
        ):
            return False

        registered_by = db.query(ASHAWorker).filter(
            ASHAWorker.id == patient.registered_by_id
        ).first()
        assignment = db.query(PatientAssignment).filter(
            PatientAssignment.patient_id == patient.id,
            PatientAssignment.is_current.is_(True),
        ).first()
        assigned_asha = (
            db.query(ASHAWorker).filter(
                ASHAWorker.id == assignment.asha_worker_id
            ).first()
            if assignment is not None
            else None
        )
        if registered_by is None or assigned_asha is None:
            return False

        registered_user = db.query(User).filter(
            User.id == registered_by.user_id
        ).first()
        assigned_user = db.query(User).filter(
            User.id == assigned_asha.user_id
        ).first()
        return (
            registered_user is not None
            and registered_user.role == UserRole.ASHA
            and registered_user.is_active
            and registered_user.password_set_at is not None
            and assigned_user is not None
            and assigned_user.role == UserRole.ASHA
            and assigned_user.is_active
            and assigned_user.password_set_at is not None
        )

    return False


@router.post("/login", response_model=LoginResponse)
def login(
    login_data: LoginRequest,
    db: Session = Depends(get_db)
):
    now = datetime.now(timezone.utc)
    if login_rate_limiter.is_blocked(login_data.phone, now):
        raise HTTPException(status_code=429, detail="Too many login attempts; try again later")

    # Find user using phone number
    user = db.query(User).filter(
        User.phone == login_data.phone
    ).first()

    # Check whether user exists
    if not user:
        login_rate_limiter.record_failure(login_data.phone, now)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid phone number or password"
        )

    # Check account status
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive"
        )
    if user.password_set_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Complete account activation before signing in"
        )

    # Verify password
    if not verify_password(
        login_data.password,
        user.password_hash
    ):
        login_rate_limiter.record_failure(login_data.phone, now)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid phone number or password"
        )

    login_rate_limiter.reset(login_data.phone)
    return _create_login_response(db, user)


def _otp_phone_lookup_values(phone_number: str) -> set[str]:
    digits = normalize_phone(phone_number)
    if not digits:
        return set()
    return {
        digits,
        f"+91{digits}",
        f"91{digits}",
        f"0{digits}",
        f"0091{digits}",
    }


def _otp_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _delete_otp_state(state_key: str) -> None:
    try:
        otp_store.delete(state_key)
    except OtpStoreUnavailable:
        raise HTTPException(
            status_code=503,
            detail="OTP service is temporarily unavailable",
        ) from None


def _raise_otp_cooldown(remaining_seconds: int) -> None:
    remaining_seconds = max(1, remaining_seconds)
    raise HTTPException(
        status_code=429,
        detail=(
            "Please wait "
            f"{remaining_seconds} seconds before requesting another code."
        ),
        headers={"Retry-After": str(remaining_seconds)},
    )


@router.post("/otp/request")
def request_otp(
    request_data: OtpRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    correlation_id = uuid4().hex
    logger.info("otp_request_received correlation_id=%s", correlation_id)
    try:
        return _request_otp(
            request_data=request_data,
            request=request,
            db=db,
            correlation_id=correlation_id,
        )
    except HTTPException as exc:
        logger.info(
            "otp_request_final correlation_id=%s outcome=http_error status_code=%d",
            correlation_id,
            exc.status_code,
        )
        raise
    except Exception as exc:
        logger.error(
            "otp_request_final correlation_id=%s outcome=internal_error "
            "error_type=%s",
            correlation_id,
            type(exc).__name__,
        )
        raise


def _request_otp(
    *,
    request_data: OtpRequest,
    request: Request,
    db: Session,
    correlation_id: str,
):
    digits = normalize_phone(request_data.phone)
    if not digits:
        logger.info(
            "otp_account_eligibility correlation_id=%s result=ineligible "
            "reason=invalid_phone",
            correlation_id,
        )
        raise HTTPException(status_code=422, detail="Enter a valid mobile number")
    try:
        require_otp_hmac_secret()
    except OtpHmacSecretUnavailable:
        logger.info(
            "otp_account_eligibility correlation_id=%s result=not_checked "
            "reason=otp_service_unavailable",
            correlation_id,
        )
        raise HTTPException(
            status_code=503,
            detail="OTP service is temporarily unavailable",
        ) from None

    phone_key = f"otp-phone-window:v2:{hash_token(digits)}"
    ip_key = f"otp-ip-window:v2:{hash_token(_otp_client_ip(request))}"
    state_key = f"healthcare:otp:{hash_token(digits)}"
    cooldown_key = f"otp-cooldown:{hash_token(digits)}"
    now = time.time()
    try:
        existing = otp_store.get(state_key)
        if existing and float(existing.get("resend_available_at", 0)) > now:
            remaining = max(
                1,
                ceil(float(existing["resend_available_at"]) - now),
            )
            logger.info(
                "otp_account_eligibility correlation_id=%s result=not_checked "
                "reason=resend_cooldown",
                correlation_id,
            )
            _raise_otp_cooldown(remaining)

        cooldown_remaining = otp_store.ttl(cooldown_key)
        if cooldown_remaining > 0:
            logger.info(
                "otp_account_eligibility correlation_id=%s result=not_checked "
                "reason=resend_cooldown",
                correlation_id,
            )
            _raise_otp_cooldown(cooldown_remaining)

        allowed, retry_after = otp_store.consume_request_limits(
            phone_key,
            ip_key,
            now=now,
            window_seconds=settings.OTP_REQUEST_WINDOW_SECONDS,
            phone_limit=settings.OTP_REQUEST_LIMIT,
            ip_limit=settings.OTP_REQUEST_IP_LIMIT,
            member=correlation_id,
        )
    except OtpStoreUnavailable:
        logger.info(
            "otp_account_eligibility correlation_id=%s result=not_checked "
            "reason=otp_store_unavailable",
            correlation_id,
        )
        raise HTTPException(
            status_code=503,
            detail="OTP service is temporarily unavailable",
        ) from None

    if not allowed:
        logger.info(
            "otp_account_eligibility correlation_id=%s result=not_checked "
            "reason=request_rate_limited",
            correlation_id,
        )
        raise HTTPException(
            status_code=429,
            detail=(
                "Too many OTP requests; try again in "
                f"{max(1, retry_after)} seconds."
            ),
            headers={"Retry-After": str(max(1, retry_after))},
        )

    users = db.query(User).filter(
        User.phone.in_(_otp_phone_lookup_values(request_data.phone))
    ).limit(2).all()
    if len(users) != 1:
        logger.info(
            "otp_account_eligibility correlation_id=%s result=ineligible "
            "reason=no_unique_account",
            correlation_id,
        )
        logger.info(
            "otp_request_final correlation_id=%s outcome=not_eligible status_code=200",
            correlation_id,
        )
        return {"message": OTP_REQUEST_MESSAGE}

    user = users[0]
    if user.role == UserRole.ADMIN:
        logger.info(
            "otp_account_eligibility correlation_id=%s result=ineligible "
            "reason=admin_restricted",
            correlation_id,
        )
        logger.info(
            "otp_request_final correlation_id=%s outcome=not_eligible status_code=200",
            correlation_id,
        )
        return {"message": OTP_REQUEST_MESSAGE}
    if not _has_authorized_role_profile(db, user):
        logger.info(
            "otp_account_eligibility correlation_id=%s result=ineligible "
            "reason=account_or_profile_ineligible",
            correlation_id,
        )
        logger.info(
            "otp_request_final correlation_id=%s outcome=not_eligible status_code=200",
            correlation_id,
        )
        return {"message": OTP_REQUEST_MESSAGE}
    logger.info(
        "otp_account_eligibility correlation_id=%s result=eligible",
        correlation_id,
    )

    try:
        reserved = otp_store.reserve_cooldown(
            cooldown_key,
            settings.OTP_RESEND_COOLDOWN_SECONDS,
        )
    except OtpStoreUnavailable:
        logger.info(
            "otp_account_eligibility correlation_id=%s result=not_checked "
            "reason=otp_store_unavailable",
            correlation_id,
        )
        raise HTTPException(
            status_code=503,
            detail="OTP service is temporarily unavailable",
        ) from None
    if not reserved:
        try:
            remaining = max(1, otp_store.ttl(cooldown_key))
        except OtpStoreUnavailable:
            raise HTTPException(
                status_code=503,
                detail="OTP service is temporarily unavailable",
            ) from None
        logger.info(
            "otp_account_eligibility correlation_id=%s result=not_checked "
            "reason=resend_cooldown",
            correlation_id,
        )
        _raise_otp_cooldown(remaining)

    otp = generate_otp()
    try:
        otp_store.set(
            state_key,
            {
                "otp_hash": otp_hash(otp),
                "hmac_version": 2,
                "expires_at": now + settings.OTP_EXPIRE_SECONDS,
                "resend_available_at": now + settings.OTP_RESEND_COOLDOWN_SECONDS,
                "attempts": 0,
            },
            settings.OTP_EXPIRE_SECONDS + settings.OTP_RESEND_COOLDOWN_SECONDS,
        )
    except OtpStoreUnavailable:
        logger.info(
            "otp_request_storage_failed correlation_id=%s",
            correlation_id,
        )
        raise HTTPException(
            status_code=503,
            detail="OTP service is temporarily unavailable",
        ) from None
    logger.info(
        "otp_generated_and_stored correlation_id=%s",
        correlation_id,
    )

    logger.info(
        "sms_gateway_invocation_started correlation_id=%s",
        correlation_id,
    )
    try:
        gateway = selected_sms_gateway()
        if gateway is None:
            raise SmsGatewayNotConfigured("SMS provider is disabled")
        gateway.send(
            number=f"+91{digits}",
            text=f"Your SwasthyaSetu login OTP is {otp}. It expires in 5 minutes.",
            correlation_id=correlation_id,
        )
    except SmsGatewayNotConfigured:
        logger.warning(
            "otp_sms_gateway_not_configured correlation_id=%s",
            correlation_id,
        )
        _delete_otp_state(state_key)
        raise HTTPException(
            status_code=503,
            detail="SMS delivery is temporarily unavailable",
        ) from None
    except SmsGatewayTimeout:
        logger.info(
            "otp_request_final correlation_id=%s outcome=provider_outcome_unknown "
            "status_code=202",
            correlation_id,
        )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"message": OTP_REQUEST_MESSAGE},
        )
    except SmsGatewayUnavailable:
        logger.info(
            "otp_request_final correlation_id=%s outcome=provider_outcome_unknown "
            "status_code=202",
            correlation_id,
        )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"message": OTP_REQUEST_MESSAGE},
        )
    except SmsGatewayAuthenticationError:
        logger.warning(
            "otp_sms_gateway_auth_failed correlation_id=%s",
            correlation_id,
        )
        _delete_otp_state(state_key)
        logger.info(
            "otp_request_final correlation_id=%s "
            "outcome=provider_authentication_rejected status_code=502",
            correlation_id,
        )
        raise HTTPException(
            status_code=502,
            detail=(
                "The SMS provider rejected authentication. "
                "Contact support before trying again."
            ),
        ) from None
    except SmsGatewayError:
        logger.warning(
            "otp_sms_gateway_rejected correlation_id=%s",
            correlation_id,
        )
        _delete_otp_state(state_key)
        raise HTTPException(
            status_code=502,
            detail="SMS request was rejected; please try again later",
        ) from None
    except Exception as exc:
        logger.error(
            "otp_sms_gateway_exception correlation_id=%s error_type=%s",
            correlation_id,
            type(exc).__name__,
        )
        raise

    logger.info(
        "otp_request_final correlation_id=%s outcome=provider_accepted "
        "delivery_confirmed=false status_code=200",
        correlation_id,
    )
    return {"message": OTP_REQUEST_MESSAGE}


@router.post("/otp/verify", response_model=LoginResponse)
def verify_otp(
    request_data: OtpVerifyRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    digits = normalize_phone(request_data.phone)
    if not digits:
        raise HTTPException(status_code=422, detail="Enter a valid mobile number")

    state_key = f"healthcare:otp:{hash_token(digits)}"
    try:
        verification = otp_store.verify_and_consume(
            state_key,
            otp_hash_candidates(request_data.otp),
            max_attempts=settings.OTP_MAX_ATTEMPTS,
            now=time.time(),
        )
    except OtpStoreUnavailable:
        raise HTTPException(
            status_code=503,
            detail="OTP service is temporarily unavailable",
        ) from None
    if verification == OtpVerificationResult.EXPIRED:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")
    if verification == OtpVerificationResult.ATTEMPTS_EXHAUSTED:
        try:
            cooldown_remaining = otp_store.ttl(
                f"otp-cooldown:{hash_token(digits)}"
            )
        except OtpStoreUnavailable:
            raise HTTPException(
                status_code=503,
                detail="OTP service is temporarily unavailable",
            ) from None
        if cooldown_remaining > 0:
            raise HTTPException(
                status_code=429,
                detail=(
                    "Too many verification attempts; request a new code in "
                    f"{cooldown_remaining} seconds."
                ),
                headers={"Retry-After": str(cooldown_remaining)},
            )
        raise HTTPException(
            status_code=429,
            detail="Too many verification attempts. Request a new code.",
        )
    if verification == OtpVerificationResult.INVALID:
        raise HTTPException(status_code=401, detail="Invalid verification code")

    users = db.query(User).filter(
        User.phone.in_(_otp_phone_lookup_values(request_data.phone))
    ).limit(2).all()
    if len(users) != 1:
        raise HTTPException(status_code=401, detail="Phone verification could not be completed")
    user = users[0]
    if user.role == UserRole.ADMIN or not _has_authorized_role_profile(db, user):
        raise HTTPException(status_code=403, detail="Your account is not eligible for phone sign-in")

    return _create_login_response(db, user)


@router.post("/activate")
def activate_account(
    token_data: ActivationRequest,
    db: Session = Depends(get_db),
):
    activation = db.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.token_hash == hash_token(token_data.token),
        )
    )
    if activation is None:
        raise HTTPException(status_code=400, detail="Invalid or expired activation token")
    user = db.scalar(
        select(User).where(User.id == activation.user_id).with_for_update()
    )
    if user is None or user.password_set_at is not None:
        raise HTTPException(status_code=400, detail="Invalid activation token")
    now = datetime.now(timezone.utc)
    activation = db.scalar(
        select(AccountActivationToken).where(
            AccountActivationToken.id == activation.id,
            AccountActivationToken.used_at.is_(None),
            AccountActivationToken.revoked_at.is_(None),
            AccountActivationToken.expires_at > now,
        ).with_for_update()
    )
    if activation is None:
        raise HTTPException(status_code=400, detail="Invalid or expired activation token")
    try:
        activation.used_at = now
        user.password_hash = hash_password(token_data.new_password)
        user.password_set_at = now
        db.execute(
            update(AccountActivationToken)
            .where(
                AccountActivationToken.user_id == user.id,
                AccountActivationToken.id != activation.id,
                AccountActivationToken.used_at.is_(None),
                AccountActivationToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        patient = db.scalar(select(Patient).where(Patient.user_id == user.id))
        if patient is not None:
            patient.account_status = "ACTIVE"
        db.add(
            AuditLog(
                actor_id=user.id,
                action="ACTIVATE_ACCOUNT",
                resource_type="user",
                resource_id=str(user.id),
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"message": "Account activated successfully"}


@router.post("/activation/resend")
def resend_activation(
    request: ActivationResendRequest,
    db: Session = Depends(get_db),
):
    """Issue a fresh activation token without revealing account existence."""
    response = {"message": "If the account is eligible, activation instructions were sent"}
    limiter_key = f"activation-resend:{hash_token(request.phone)}"
    if login_rate_limiter.is_blocked(limiter_key):
        return response
    login_rate_limiter.record_failure(limiter_key)
    user = db.scalar(select(User).where(User.phone == request.phone))
    if user is None or user.password_set_at is not None:
        return response
    user = db.scalar(select(User).where(User.id == user.id).with_for_update())
    if user is None or user.password_set_at is not None:
        return response
    try:
        token, _ = issue_activation_token(db, user)
    except (ActivationNotAvailableError, ActivationRateLimitError):
        db.rollback()
        return response
    db.add(
        AuditLog(
            actor_id=None,
            action="REGENERATE_ACTIVATION_TOKEN",
            resource_type="user",
            resource_id=str(user.id),
        )
    )
    db.commit()
    deliver_token(purpose="account_activation", recipient=user.email or user.phone, token=token)
    return response


@router.post("/refresh", response_model=LoginResponse)
def refresh_access_token(
    token_data: TokenRequest,
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    session = db.scalar(
        select(RefreshSession).where(
            RefreshSession.token_hash == hash_token(token_data.token),
            RefreshSession.revoked_at.is_(None),
            RefreshSession.expires_at > now,
        )
    )
    if session is None:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active or user.password_set_at is None:
        raise HTTPException(status_code=401, detail="User not found or inactive")

    new_refresh_token = create_one_time_token()
    new_session = RefreshSession(
        user_id=user.id,
        token_hash=hash_token(new_refresh_token),
        expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(new_session)
    db.flush()
    session.revoked_at = now
    session.replaced_by_id = new_session.id
    db.commit()
    return LoginResponse(
        access_token=create_access_token(str(user.id), user.role.value),
        refresh_token=new_refresh_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        user_id=str(user.id),
        full_name=user.full_name,
        role=user.role.value,
        preferred_language=user.preferred_language,
    )


@router.post("/logout")
def logout(
    token_data: TokenRequest,
    db: Session = Depends(get_db),
):
    session = db.scalar(
        select(RefreshSession).where(
            RefreshSession.token_hash == hash_token(token_data.token),
            RefreshSession.revoked_at.is_(None),
        )
    )
    if session is not None:
        session.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return {"message": "Logged out"}


@router.post("/password-reset/request")
def request_password_reset(
    request: PasswordResetRequest,
    db: Session = Depends(get_db),
):
    user = db.scalar(select(User).where(User.phone == request.phone))
    response = {"message": "If the account exists, reset instructions were created"}
    limiter_key = f"password-reset:{hash_token(request.phone)}"
    if login_rate_limiter.is_blocked(limiter_key):
        return response
    login_rate_limiter.record_failure(limiter_key)
    if user is None:
        return response
    now = datetime.now(timezone.utc)
    user = db.scalar(select(User).where(User.id == user.id).with_for_update())
    if user is None:
        return response
    try:
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.revoked_at.is_(None),
        ).update({PasswordResetToken.revoked_at: now})
        token = create_one_time_token()
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(token),
                expires_at=now + timedelta(
                    minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES
                ),
            )
        )
        db.add(
            AuditLog(
                actor_id=None,
                action="REQUEST_PASSWORD_RECOVERY",
                resource_type="user",
                resource_id=str(user.id),
                metadata_json={"legacy_account": user.password_set_at is None},
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    delivered_token = deliver_token(
        purpose="password_reset",
        recipient=user.email or user.phone,
        token=token,
    )
    if delivered_token is not None:
        response["reset_token"] = delivered_token
    return response


@router.post("/password-reset/confirm")
def confirm_password_reset(
    request: PasswordResetConfirm,
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    reset = db.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.token_hash == hash_token(request.token),
        )
    )
    if reset is None:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user = db.scalar(
        select(User).where(User.id == reset.user_id).with_for_update()
    )
    if user is None:
        raise HTTPException(status_code=400, detail="Invalid reset token")
    reset = db.scalar(
        select(PasswordResetToken).where(
            PasswordResetToken.id == reset.id,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.revoked_at.is_(None),
            PasswordResetToken.expires_at > now,
        ).with_for_update()
    )
    if reset is None:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    was_legacy_account = user.password_set_at is None
    try:
        user.password_hash = hash_password(request.new_password)
        user.password_set_at = now
        reset.used_at = now
        db.query(RefreshSession).filter(
            RefreshSession.user_id == user.id,
            RefreshSession.revoked_at.is_(None),
        ).update({RefreshSession.revoked_at: now})
        db.execute(
            update(AccountActivationToken)
            .where(
                AccountActivationToken.user_id == user.id,
                AccountActivationToken.used_at.is_(None),
                AccountActivationToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        patient = db.scalar(select(Patient).where(Patient.user_id == user.id))
        if patient is not None and user.is_active:
            patient.account_status = "ACTIVE"
        db.add(
            AuditLog(
                actor_id=user.id,
                action="COMPLETE_PASSWORD_RECOVERY",
                resource_type="user",
                resource_id=str(user.id),
                metadata_json={"legacy_account": was_legacy_account},
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"message": "Password reset successfully"}
