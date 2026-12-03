"""persist appointment ranges, doctor facilities, and blood sugar readings

Revision ID: 20261103_appointment_slots
Revises: 20261102_password_set
Create Date: 2026-11-03

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261103_appointment_slots"
down_revision: Union[str, Sequence[str], None] = "20261102_password_set"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "vital_records",
        sa.Column("blood_sugar_mg_dl", sa.Float(), nullable=True),
    )
    op.add_column(
        "appointments",
        sa.Column("scheduled_end_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE appointments
        SET scheduled_end_at = scheduled_at + INTERVAL '30 minutes'
        WHERE scheduled_end_at IS NULL
        """
    )
    op.alter_column("appointments", "scheduled_end_at", nullable=False)

    op.add_column("doctors", sa.Column("facility_name", sa.String(length=200), nullable=True))
    op.add_column("doctors", sa.Column("facility_address", sa.String(length=300), nullable=True))

    op.create_index(
        "ix_appointments_doctor_active_slot",
        "appointments",
        ["doctor_id", "status", "scheduled_at", "scheduled_end_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_appointments_doctor_active_slot", table_name="appointments")
    op.drop_column("doctors", "facility_address")
    op.drop_column("doctors", "facility_name")
    op.drop_column("vital_records", "blood_sugar_mg_dl")
    op.drop_column("appointments", "scheduled_end_at")
