from datetime import datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, require_role
from app.database.session import get_db
from app.models.location import (
    LocationDistrict,
    LocationState,
    LocationSubdistrict,
    LocationVillage,
    MissingLocationRequest,
)
from app.models.platform import AuditLog
from app.models.user import User, UserRole
from app.schemas.location import (
    MissingLocationRequestCreate,
    MissingLocationRequestReview,
)
from app.services.location_service import validate_request_hierarchy


router = APIRouter(prefix="/locations", tags=["Locations"])


def _item(code: str, name: str, parent_code: str | None = None) -> dict:
    return {
        "lgd_code": code,
        "name": name,
        "parent_code": parent_code,
    }


@router.get("/states")
def list_states(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    states = db.scalars(
        select(LocationState)
        .where(LocationState.is_active.is_not(False))
        .order_by(LocationState.name)
    )
    return [_item(row.lgd_code, row.name) for row in states]


@router.get("/districts")
def list_districts(
    state_code: str = Query(min_length=1, max_length=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    state = db.get(LocationState, state_code)
    if state is None or state.is_active is False:
        raise HTTPException(status_code=404, detail="Active state not found")
    rows = db.scalars(
        select(LocationDistrict)
        .where(
            LocationDistrict.state_code == state_code,
            LocationDistrict.is_active.is_not(False),
        )
        .order_by(LocationDistrict.name)
    )
    return [_item(row.lgd_code, row.name, row.state_code) for row in rows]


@router.get("/subdistricts")
def list_subdistricts(
    district_code: str = Query(min_length=1, max_length=20),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    district = db.get(LocationDistrict, district_code)
    if district is None or district.is_active is False:
        raise HTTPException(status_code=404, detail="Active district not found")
    rows = db.scalars(
        select(LocationSubdistrict)
        .where(
            LocationSubdistrict.district_code == district_code,
            LocationSubdistrict.is_active.is_not(False),
        )
        .order_by(LocationSubdistrict.name)
    )
    return [_item(row.lgd_code, row.name, row.district_code) for row in rows]


@router.get("/villages")
def list_villages(
    subdistrict_code: str = Query(min_length=1, max_length=20),
    search: str = Query(min_length=2, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    subdistrict = db.get(LocationSubdistrict, subdistrict_code)
    if subdistrict is None or subdistrict.is_active is False:
        raise HTTPException(status_code=404, detail="Active sub-district not found")
    rows = db.scalars(
        select(LocationVillage)
        .where(
            LocationVillage.subdistrict_code == subdistrict_code,
            LocationVillage.is_active.is_not(False),
            LocationVillage.name.ilike(f"%{search.strip()}%"),
        )
        .order_by(LocationVillage.name, LocationVillage.lgd_code)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return [_item(row.lgd_code, row.name, row.subdistrict_code) for row in rows]


@router.post(
    "/missing-requests",
    status_code=status.HTTP_201_CREATED,
)
def request_missing_location(
    body: MissingLocationRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_role(UserRole.ASHA, UserRole.ADMIN)
    ),
):
    try:
        validate_request_hierarchy(
            db,
            state_code=body.state_code,
            district_code=body.district_code,
            subdistrict_code=body.subdistrict_code,
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    request = MissingLocationRequest(
        village_name=body.village_name,
        state_code=body.state_code,
        district_code=body.district_code,
        subdistrict_code=body.subdistrict_code,
        pin_code=body.pin_code,
        submitted_by=current_user.id,
    )
    db.add(request)
    db.flush()
    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="SUBMIT_MISSING_LOCATION_REQUEST",
            resource_type="missing_location_request",
            resource_id=str(request.id),
        )
    )
    db.commit()
    return {"id": request.id, "status": request.status}


@router.get("/missing-requests")
def list_missing_location_requests(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    rows = db.scalars(
        select(MissingLocationRequest)
        .order_by(MissingLocationRequest.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return [
        {
            "id": str(row.id),
            "village_name": row.village_name,
            "state_code": row.state_code,
            "district_code": row.district_code,
            "subdistrict_code": row.subdistrict_code,
            "pin_code": row.pin_code,
            "status": row.status,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


@router.patch("/missing-requests/{request_id}")
def review_missing_location_request(
    request_id: uuid.UUID,
    body: MissingLocationRequestReview,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.ADMIN)),
):
    request = db.get(MissingLocationRequest, request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="Request not found")
    request.status = body.status
    request.review_note = body.review_note or None
    request.reviewed_by = current_user.id
    request.reviewed_at = datetime.now(timezone.utc)
    db.add(
        AuditLog(
            actor_id=current_user.id,
            action="REVIEW_MISSING_LOCATION_REQUEST",
            resource_type="missing_location_request",
            resource_id=str(request.id),
            metadata_json={"status": body.status},
        )
    )
    db.commit()
    return {"id": str(request.id), "status": request.status}
