from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.location import (
    LocationDistrict,
    LocationState,
    LocationSubdistrict,
    LocationVillage,
)


def validate_location_codes(
    db: Session,
    *,
    state_code: str | None,
    district_code: str | None,
    subdistrict_code: str | None,
    village_code: str | None,
) -> None:
    codes = (state_code, district_code, subdistrict_code, village_code)
    if not any(codes):
        return
    if not all(codes):
        raise ValueError("Select state, district, sub-district, and village")
    resolve_location_codes(
        db,
        state_code=state_code,
        district_code=district_code,
        subdistrict_code=subdistrict_code,
        village_code=village_code,
    )


def resolve_location_codes(
    db: Session,
    *,
    state_code: str | None,
    district_code: str | None,
    subdistrict_code: str | None,
    village_code: str | None,
):
    if not all((state_code, district_code, subdistrict_code, village_code)):
        raise ValueError("Select state, district, sub-district, and village")
    state = db.get(LocationState, state_code)
    district = db.get(LocationDistrict, district_code)
    subdistrict = db.get(LocationSubdistrict, subdistrict_code)
    village = db.get(LocationVillage, village_code)
    if (
        state is None
        or district is None
        or subdistrict is None
        or village is None
        or state.is_active is False
        or district.is_active is False
        or subdistrict.is_active is False
        or village.is_active is False
        or district.state_code != state.lgd_code
        or subdistrict.district_code != district.lgd_code
        or village.subdistrict_code != subdistrict.lgd_code
    ):
        raise ValueError("Selected location codes do not form an active LGD hierarchy")
    return state, district, subdistrict, village


def validate_request_hierarchy(
    db: Session,
    *,
    state_code: str,
    district_code: str,
    subdistrict_code: str,
) -> None:
    state = db.get(LocationState, state_code)
    district = db.get(LocationDistrict, district_code)
    subdistrict = db.get(LocationSubdistrict, subdistrict_code)
    if (
        state is None
        or district is None
        or subdistrict is None
        or state.is_active is False
        or district.is_active is False
        or subdistrict.is_active is False
        or district.state_code != state.lgd_code
        or subdistrict.district_code != district.lgd_code
    ):
        raise ValueError("Selected location codes do not form an active LGD hierarchy")


def active_states(db: Session) -> list[LocationState]:
    return list(
        db.scalars(
            select(LocationState)
            .where(LocationState.is_active.is_not(False))
            .order_by(LocationState.name)
        )
    )
