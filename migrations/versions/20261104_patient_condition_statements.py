"""persist patient condition statements and offline translations

Revision ID: 20261104_condition_statements
Revises: 20261103_appointment_slots
Create Date: 2026-11-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261104_condition_statements"
down_revision: Union[str, Sequence[str], None] = "20261103_appointment_slots"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "patient_condition_statements",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recorded_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source_language", sa.String(length=35), nullable=False),
        sa.Column("translations", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"]),
        sa.ForeignKeyConstraint(["recorded_by"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_patient_condition_statements_patient_id"),
        "patient_condition_statements",
        ["patient_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_patient_condition_statements_recorded_at"),
        "patient_condition_statements",
        ["recorded_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_patient_condition_statements_recorded_at"),
        table_name="patient_condition_statements",
    )
    op.drop_index(
        op.f("ix_patient_condition_statements_patient_id"),
        table_name="patient_condition_statements",
    )
    op.drop_table("patient_condition_statements")
