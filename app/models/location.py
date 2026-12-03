import uuid

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class LocationState(Base):
    __tablename__ = "location_states"

    lgd_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    is_active: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=True
    )
    replaced_by_lgd_code: Mapped[str | None] = mapped_column(String(20))


class LocationDistrict(Base):
    __tablename__ = "location_districts"
    __table_args__ = (
        Index("ix_location_districts_state_name", "state_code", "name"),
    )

    lgd_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    state_code: Mapped[str] = mapped_column(
        ForeignKey("location_states.lgd_code"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    is_active: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=True
    )
    replaced_by_lgd_code: Mapped[str | None] = mapped_column(String(20))


class LocationSubdistrict(Base):
    __tablename__ = "location_subdistricts"
    __table_args__ = (
        Index("ix_location_subdistricts_district_name", "district_code", "name"),
    )

    lgd_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    district_code: Mapped[str] = mapped_column(
        ForeignKey("location_districts.lgd_code"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    is_active: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=True
    )
    replaced_by_lgd_code: Mapped[str | None] = mapped_column(String(20))


class LocationVillage(Base):
    __tablename__ = "location_villages"
    __table_args__ = (
        Index("ix_location_villages_subdistrict_name", "subdistrict_code", "name"),
    )

    lgd_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    subdistrict_code: Mapped[str] = mapped_column(
        ForeignKey("location_subdistricts.lgd_code"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    is_active: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True, default=True
    )
    replaced_by_lgd_code: Mapped[str | None] = mapped_column(String(20))
    source_status: Mapped[str | None] = mapped_column(String(50))
    source_category: Mapped[str | None] = mapped_column(String(50))


class LocationDatasetImport(Base):
    __tablename__ = "location_dataset_imports"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    version: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    source_url: Mapped[str] = mapped_column(String(500), nullable=False)
    downloaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    state_count: Mapped[int] = mapped_column(nullable=False)
    district_count: Mapped[int] = mapped_column(nullable=False)
    subdistrict_count: Mapped[int] = mapped_column(nullable=False)
    village_count: Mapped[int] = mapped_column(nullable=False)
    inserted_count: Mapped[int] = mapped_column(nullable=False, default=0)
    updated_count: Mapped[int] = mapped_column(nullable=False, default=0)
    unchanged_count: Mapped[int] = mapped_column(nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(nullable=False, default=0)
    change_counts_json: Mapped[dict | None] = mapped_column(JSON)
    source_metadata: Mapped[dict | None] = mapped_column(JSON)


class MissingLocationRequest(Base):
    __tablename__ = "missing_location_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    village_name: Mapped[str] = mapped_column(String(200), nullable=False)
    state_code: Mapped[str] = mapped_column(
        ForeignKey("location_states.lgd_code"), nullable=False, index=True
    )
    district_code: Mapped[str] = mapped_column(
        ForeignKey("location_districts.lgd_code"), nullable=False, index=True
    )
    subdistrict_code: Mapped[str] = mapped_column(
        ForeignKey("location_subdistricts.lgd_code"), nullable=False, index=True
    )
    pin_code: Mapped[str | None] = mapped_column(String(6))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    submitted_by: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )
