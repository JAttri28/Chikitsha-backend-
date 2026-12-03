"""track whether each account has completed initial password activation

Revision ID: 20261102_password_set
Revises: a31c9e72b614
Create Date: 2026-11-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261102_password_set"
down_revision: Union[str, Sequence[str], None] = "a31c9e72b614"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("password_set_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE users
            SET password_set_at = (
                SELECT MAX(tokens.used_at)
                FROM account_activation_tokens AS tokens
                WHERE tokens.user_id = users.id
                  AND tokens.used_at IS NOT NULL
            )
            WHERE users.password_set_at IS NULL
              AND EXISTS (
                  SELECT 1
                  FROM account_activation_tokens AS tokens
                  WHERE tokens.user_id = users.id
                    AND tokens.used_at IS NOT NULL
              )
            """
        )
    )


def downgrade() -> None:
    op.drop_column("users", "password_set_at")
