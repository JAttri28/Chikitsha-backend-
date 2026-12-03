"""Regression tests for the additive password-activation migration."""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


MIGRATION_FILE = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "20261102_add_password_set_at.py"
)
SPEC = importlib.util.spec_from_file_location(
    "password_set_migration", MIGRATION_FILE
)
assert SPEC is not None and SPEC.loader is not None
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


def _migration_database():
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    users = sa.Table(
        "users",
        metadata,
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("password_hash", sa.String, nullable=False),
        sa.Column("is_active", sa.Boolean, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    tokens = sa.Table(
        "account_activation_tokens",
        metadata,
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("user_id", sa.String, nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )
    clinical_records = sa.Table(
        "clinical_records",
        metadata,
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("patient_id", sa.String, nullable=False),
        sa.Column("record_data", sa.String, nullable=False),
    )
    metadata.create_all(engine)

    created_at = datetime(2024, 1, 1, tzinfo=timezone.utc)
    activated_at = datetime(2025, 2, 3, 4, 5, tzinfo=timezone.utc)
    connection = engine.connect()
    transaction = connection.begin()
    connection.execute(
        users.insert(),
        [
            {
                "id": "activated",
                "password_hash": "existing-activated-hash",
                "is_active": True,
                "created_at": created_at,
            },
            {
                "id": "pending-unused",
                "password_hash": "existing-pending-hash",
                "is_active": True,
                "created_at": created_at,
            },
            {
                "id": "pending-revoked",
                "password_hash": "existing-revoked-hash",
                "is_active": False,
                "created_at": created_at,
            },
            {
                "id": "no-history",
                "password_hash": "existing-unknown-hash",
                "is_active": True,
                "created_at": created_at,
            },
        ],
    )
    connection.execute(
        tokens.insert(),
        [
            {
                "id": "used-token",
                "user_id": "activated",
                "used_at": activated_at,
                "revoked_at": None,
            },
            {
                "id": "unused-token",
                "user_id": "pending-unused",
                "used_at": None,
                "revoked_at": None,
            },
            {
                "id": "revoked-token",
                "user_id": "pending-revoked",
                "used_at": None,
                "revoked_at": activated_at,
            },
        ],
    )
    connection.execute(
        clinical_records.insert(),
        {
            "id": "clinical-1",
            "patient_id": "pending-unused",
            "record_data": "untouched",
        },
    )
    return engine, connection, transaction, users, clinical_records, activated_at


def _upgrade(connection) -> None:
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        MIGRATION.upgrade()


def test_migration_uses_used_token_timestamp_as_activation_evidence():
    engine, connection, transaction, users, clinical_records, activated_at = (
        _migration_database()
    )
    try:
        original_hashes = dict(
            connection.execute(
                sa.select(users.c.id, users.c.password_hash)
            ).all()
        )
        _upgrade(connection)
        activated = connection.execute(
            sa.text(
                "SELECT password_set_at FROM users WHERE id = 'activated'"
            ).columns(password_set_at=sa.DateTime(timezone=True))
        ).scalar_one()
        assert activated.replace(tzinfo=timezone.utc) == activated_at
        assert dict(
            connection.execute(
                sa.select(users.c.id, users.c.password_hash)
            ).all()
        ) == original_hashes
        assert connection.execute(
            sa.select(clinical_records.c.record_data)
        ).scalar_one() == "untouched"
    finally:
        transaction.rollback()
        connection.close()
        engine.dispose()


def test_migration_leaves_pending_or_unknown_accounts_unreconciled():
    engine, connection, transaction, users, _, _ = _migration_database()
    try:
        _upgrade(connection)
        states = dict(
            connection.execute(
                sa.text("SELECT id, password_set_at FROM users")
            ).all()
        )
        assert states["pending-unused"] is None
        assert states["pending-revoked"] is None
        assert states["no-history"] is None
        assert states["activated"] is not None
    finally:
        transaction.rollback()
        connection.close()
        engine.dispose()
