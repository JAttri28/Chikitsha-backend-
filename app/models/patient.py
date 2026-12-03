import uuid

from datetime import date

from sqlalchemy import (
    String,
    Date,
    ForeignKey,
    DateTime,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Patient(Base):
    __tablename__ = "patients"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        unique=True,
        nullable=False
    )

    patient_code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False
    )

    registered_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("asha_workers.id"),
        nullable=False
    )

    date_of_birth: Mapped[date | None] = mapped_column(
        Date,
        nullable=True
    )

    gender: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )

    blood_group: Mapped[str | None] = mapped_column(
        String(5),
        nullable=True
    )

    address: Mapped[str] = mapped_column(
        String(300),
        nullable=False
    )

    village: Mapped[str] = mapped_column(
        String(150),
        nullable=False
    )

    district: Mapped[str] = mapped_column(
        String(150),
        nullable=False
    )

    state: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    state_lgd_code: Mapped[str | None] = mapped_column(
        ForeignKey("location_states.lgd_code"), nullable=True, index=True
    )
    district_lgd_code: Mapped[str | None] = mapped_column(
        ForeignKey("location_districts.lgd_code"), nullable=True, index=True
    )
    subdistrict_lgd_code: Mapped[str | None] = mapped_column(
        ForeignKey("location_subdistricts.lgd_code"), nullable=True, index=True
    )
    village_lgd_code: Mapped[str | None] = mapped_column(
        ForeignKey("location_villages.lgd_code"), nullable=True, index=True
    )

    emergency_contact: Mapped[str | None] = mapped_column(
        String(15),
        nullable=True
    )

    account_status: Mapped[str] = mapped_column(
        String(30),
        default="PENDING_ACTIVATION",
        nullable=False
    )

    registration_date: Mapped[date] = mapped_column(
        Date,
        default=date.today,
        nullable=False
    )

    user: Mapped["User"] = relationship(
        back_populates="patient_profile"
    )

    registered_by: Mapped["ASHAWorker"] = relationship(
        back_populates="patients"
    )