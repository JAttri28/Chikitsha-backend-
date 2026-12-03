import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.models.user import User, UserRole
from app.models.asha_worker import ASHAWorker
from app.schemas.asha import (
    ASHAProfileCreate,
    ASHAProfileResponse
)
from app.core.dependencies import require_role
from app.services.location_service import resolve_location_codes


router = APIRouter(
    prefix="/asha",
    tags=["ASHA Worker"]
)


@router.post(
    "/profile",
    response_model=ASHAProfileResponse,
    status_code=status.HTTP_201_CREATED
)
def create_asha_profile(
    profile_data: ASHAProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_role(UserRole.ASHA)
    )
):

    # Check whether the profile already exists
    existing_profile = db.query(ASHAWorker).filter(
        ASHAWorker.user_id == current_user.id
    ).first()

    if existing_profile:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="ASHA profile already exists"
        )

    has_location_code = any(
        (
            profile_data.state_lgd_code,
            profile_data.district_lgd_code,
            profile_data.subdistrict_lgd_code,
            profile_data.village_lgd_code,
        )
    )
    if has_location_code:
        try:
            state, district, _, village = resolve_location_codes(
                db,
                state_code=profile_data.state_lgd_code,
                district_code=profile_data.district_lgd_code,
                subdistrict_code=profile_data.subdistrict_lgd_code,
                village_code=profile_data.village_lgd_code,
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        state_name, district_name, village_name = (
            state.name,
            district.name,
            village.name,
        )
    else:
        state_name = profile_data.state
        district_name = profile_data.district
        village_name = profile_data.village

    # Generate worker code on the server
    worker_code = f"ASHA-{uuid.uuid4().hex[:8].upper()}"

    new_profile = ASHAWorker(
        user_id=current_user.id,
        worker_code=worker_code,
        village=village_name,
        district=district_name,
        state=state_name,
        state_lgd_code=state.lgd_code if has_location_code else None,
        district_lgd_code=district.lgd_code if has_location_code else None,
        subdistrict_lgd_code=(
            profile_data.subdistrict_lgd_code if has_location_code else None
        ),
        village_lgd_code=village.lgd_code if has_location_code else None,
    )

    try:
        db.add(new_profile)
        db.commit()
        db.refresh(new_profile)

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to create ASHA profile"
        )

    return new_profile


@router.get(
    "/profile",
    response_model=ASHAProfileResponse
)
def get_asha_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_role(UserRole.ASHA)
    )
):

    profile = db.query(ASHAWorker).filter(
        ASHAWorker.user_id == current_user.id
    ).first()

    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="ASHA profile not found"
        )

    return profile