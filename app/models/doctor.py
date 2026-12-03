import uuid

from sqlalchemy import String, ForeignKey, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class Doctor(Base):
    __tablename__ = "doctors"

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

    doctor_code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False
    )

    qualification: Mapped[str] = mapped_column(
        String(200),
        nullable=False
    )

    specialization: Mapped[str] = mapped_column(
        String(150),
        nullable=False
    )

    registration_number: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False
    )

    facility_name: Mapped[str | None] = mapped_column(String(200))

    facility_address: Mapped[str | None] = mapped_column(String(300))

    is_verified: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )

    user: Mapped["User"] = relationship(
        back_populates="doctor_profile"
    )