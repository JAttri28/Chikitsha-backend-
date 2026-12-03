import uuid

from sqlalchemy import String, ForeignKey
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class ASHAWorker(Base):
    __tablename__ = "asha_workers"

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

    worker_code: Mapped[str] = mapped_column(
        String(50),
        unique=True,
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

    user: Mapped["User"] = relationship(
        back_populates="asha_profile"
    )

    patients: Mapped[list["Patient"]] = relationship(
        back_populates="registered_by"
    )