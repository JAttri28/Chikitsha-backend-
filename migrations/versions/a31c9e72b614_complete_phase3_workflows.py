"""complete follow-up data and notification idempotency

Revision ID: a31c9e72b614
Revises: 8b5e2f1c4a70
Create Date: 2026-11-02

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a31c9e72b614"
down_revision: Union[str, Sequence[str], None] = "8b5e2f1c4a70"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "follow_ups",
        sa.Column("consultation_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "follow_ups",
        sa.Column("prescription_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("follow_ups", sa.Column("reason", sa.Text(), nullable=True))
    op.add_column("follow_ups", sa.Column("instructions", sa.Text(), nullable=True))
    op.add_column("follow_ups", sa.Column("coordination_note", sa.Text(), nullable=True))
    op.add_column(
        "follow_ups",
        sa.Column(
            "coordination_status",
            sa.String(length=30),
            server_default="PENDING",
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_follow_ups_consultation_id_consultations",
        "follow_ups",
        "consultations",
        ["consultation_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_follow_ups_prescription_id_prescriptions",
        "follow_ups",
        "prescriptions",
        ["prescription_id"],
        ["id"],
    )
    op.execute(
        """
        UPDATE follow_ups
        SET reason = 'Clinical follow-up',
            instructions = COALESCE(notes, '')
        WHERE reason IS NULL OR instructions IS NULL
        """
    )
    op.alter_column("follow_ups", "reason", nullable=False)
    op.alter_column("follow_ups", "instructions", nullable=False)

    op.add_column("notifications", sa.Column("source_id", sa.String(length=150), nullable=True))
    op.create_unique_constraint(
        "uq_notification_user_type_source",
        "notifications",
        ["user_id", "notification_type", "source_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_notification_user_type_source",
        "notifications",
        type_="unique",
    )
    op.drop_column("notifications", "source_id")
    op.drop_constraint(
        "fk_follow_ups_prescription_id_prescriptions",
        "follow_ups",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_follow_ups_consultation_id_consultations",
        "follow_ups",
        type_="foreignkey",
    )
    op.drop_column("follow_ups", "coordination_status")
    op.drop_column("follow_ups", "coordination_note")
    op.drop_column("follow_ups", "instructions")
    op.drop_column("follow_ups", "reason")
    op.drop_column("follow_ups", "prescription_id")
    op.drop_column("follow_ups", "consultation_id")
