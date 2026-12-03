"""add LGD location master and missing-location review

Revision ID: 20261127_location_master
Revises: 20261106_ai_agent
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261127_location_master"
down_revision: Union[str, Sequence[str], None] = "20261106_ai_agent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "location_states",
        sa.Column("lgd_code", sa.String(20), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()),
        sa.Column("replaced_by_lgd_code", sa.String(20), nullable=True),
    )
    op.create_index("ix_location_states_name", "location_states", ["name"])
    op.create_table(
        "location_districts",
        sa.Column("lgd_code", sa.String(20), primary_key=True),
        sa.Column("state_code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()),
        sa.Column("replaced_by_lgd_code", sa.String(20), nullable=True),
        sa.ForeignKeyConstraint(["state_code"], ["location_states.lgd_code"]),
    )
    op.create_index(
        "ix_location_districts_state_code", "location_districts", ["state_code"]
    )
    op.create_index("ix_location_districts_name", "location_districts", ["name"])
    op.create_index(
        "ix_location_districts_state_name",
        "location_districts",
        ["state_code", "name"],
    )
    op.create_table(
        "location_subdistricts",
        sa.Column("lgd_code", sa.String(20), primary_key=True),
        sa.Column("district_code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()),
        sa.Column("replaced_by_lgd_code", sa.String(20), nullable=True),
        sa.ForeignKeyConstraint(["district_code"], ["location_districts.lgd_code"]),
    )
    op.create_index(
        "ix_location_subdistricts_district_code",
        "location_subdistricts",
        ["district_code"],
    )
    op.create_index(
        "ix_location_subdistricts_name", "location_subdistricts", ["name"]
    )
    op.create_index(
        "ix_location_subdistricts_district_name",
        "location_subdistricts",
        ["district_code", "name"],
    )
    op.create_table(
        "location_villages",
        sa.Column("lgd_code", sa.String(20), primary_key=True),
        sa.Column("subdistrict_code", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=True, server_default=sa.true()),
        sa.Column("replaced_by_lgd_code", sa.String(20), nullable=True),
        sa.Column("source_status", sa.String(50), nullable=True),
        sa.Column("source_category", sa.String(50), nullable=True),
        sa.ForeignKeyConstraint(
            ["subdistrict_code"], ["location_subdistricts.lgd_code"]
        ),
    )
    op.create_index(
        "ix_location_villages_subdistrict_code",
        "location_villages",
        ["subdistrict_code"],
    )
    op.create_index("ix_location_villages_name", "location_villages", ["name"])
    op.create_index(
        "ix_location_villages_subdistrict_name",
        "location_villages",
        ["subdistrict_code", "name"],
    )
    op.create_table(
        "location_dataset_imports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version", sa.String(100), nullable=False, unique=True),
        sa.Column("source_url", sa.String(500), nullable=False),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state_count", sa.Integer(), nullable=False),
        sa.Column("district_count", sa.Integer(), nullable=False),
        sa.Column("subdistrict_count", sa.Integer(), nullable=False),
        sa.Column("village_count", sa.Integer(), nullable=False),
        sa.Column(
            "inserted_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "updated_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "unchanged_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "rejected_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("change_counts_json", sa.JSON(), nullable=True),
        sa.Column("source_metadata", sa.JSON(), nullable=True),
    )
    op.create_table(
        "missing_location_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("village_name", sa.String(200), nullable=False),
        sa.Column("state_code", sa.String(20), nullable=False),
        sa.Column("district_code", sa.String(20), nullable=False),
        sa.Column("subdistrict_code", sa.String(20), nullable=False),
        sa.Column("pin_code", sa.String(6), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("submitted_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["state_code"], ["location_states.lgd_code"]),
        sa.ForeignKeyConstraint(["district_code"], ["location_districts.lgd_code"]),
        sa.ForeignKeyConstraint(
            ["subdistrict_code"], ["location_subdistricts.lgd_code"]
        ),
        sa.ForeignKeyConstraint(["submitted_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["reviewed_by"], ["users.id"]),
    )
    op.create_index(
        "ix_missing_location_requests_state_code",
        "missing_location_requests",
        ["state_code"],
    )
    op.create_index(
        "ix_missing_location_requests_district_code",
        "missing_location_requests",
        ["district_code"],
    )
    op.create_index(
        "ix_missing_location_requests_subdistrict_code",
        "missing_location_requests",
        ["subdistrict_code"],
    )
    op.create_index(
        "ix_missing_location_requests_submitted_by",
        "missing_location_requests",
        ["submitted_by"],
    )
    op.create_index(
        "ix_missing_location_requests_created_at",
        "missing_location_requests",
        ["created_at"],
    )

    for table in ("asha_workers", "patients"):
        for level, reference_table in (
            ("state", "location_states"),
            ("district", "location_districts"),
            ("subdistrict", "location_subdistricts"),
            ("village", "location_villages"),
        ):
            column = f"{level}_lgd_code"
            op.add_column(table, sa.Column(column, sa.String(20), nullable=True))
            op.create_foreign_key(
                f"fk_{table}_{column}",
                table,
                reference_table,
                [column],
                ["lgd_code"],
            )
            op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade() -> None:
    for table in ("asha_workers", "patients"):
        for level in ("state", "district", "subdistrict", "village"):
            column = f"{level}_lgd_code"
            op.drop_index(f"ix_{table}_{column}", table_name=table)
            op.drop_constraint(f"fk_{table}_{column}", table, type_="foreignkey")
            op.drop_column(table, column)
    for index in (
        "ix_missing_location_requests_created_at",
        "ix_missing_location_requests_submitted_by",
        "ix_missing_location_requests_subdistrict_code",
        "ix_missing_location_requests_district_code",
        "ix_missing_location_requests_state_code",
    ):
        op.drop_index(index, table_name="missing_location_requests")
    op.drop_table("missing_location_requests")
    op.drop_table("location_dataset_imports")
    for table, indexes in (
        (
            "location_villages",
            (
                "ix_location_villages_subdistrict_name",
                "ix_location_villages_name",
                "ix_location_villages_subdistrict_code",
            ),
        ),
        (
            "location_subdistricts",
            (
                "ix_location_subdistricts_district_name",
                "ix_location_subdistricts_name",
                "ix_location_subdistricts_district_code",
            ),
        ),
        (
            "location_districts",
            (
                "ix_location_districts_state_name",
                "ix_location_districts_name",
                "ix_location_districts_state_code",
            ),
        ),
        ("location_states", ("ix_location_states_name",)),
    ):
        for index in indexes:
            op.drop_index(index, table_name=table)
        op.drop_table(table)
