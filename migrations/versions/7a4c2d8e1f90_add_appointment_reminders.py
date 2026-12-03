"""add durable appointment reminder delivery state

Revision ID: 7a4c2d8e1f90
Revises: 6f3b2c9d4e10
Create Date: 2026-11-01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "7a4c2d8e1f90"
down_revision: Union[str, Sequence[str], None] = "6f3b2c9d4e10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "appointment_reminders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("appointment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reminder_key", sa.String(length=32), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), server_default=sa.text("'PENDING'"), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["appointment_id"], ["appointments.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("appointment_id", "reminder_key", name="uq_appointment_reminder_key"),
    )
    op.create_index(
        op.f("ix_appointment_reminders_appointment_id"),
        "appointment_reminders",
        ["appointment_id"],
    )
    op.create_index(
        op.f("ix_appointment_reminders_due_at"),
        "appointment_reminders",
        ["due_at"],
    )
    op.create_index(
        op.f("ix_appointment_reminders_status"),
        "appointment_reminders",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_appointment_reminders_status"), table_name="appointment_reminders")
    op.drop_index(op.f("ix_appointment_reminders_due_at"), table_name="appointment_reminders")
    op.drop_index(op.f("ix_appointment_reminders_appointment_id"), table_name="appointment_reminders")
    op.drop_table("appointment_reminders")
