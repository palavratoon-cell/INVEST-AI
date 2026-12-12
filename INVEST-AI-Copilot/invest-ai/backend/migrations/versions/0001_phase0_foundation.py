"""Fase 0: extensões, schemas lógicos e trilha de auditoria append-only.

Revision ID: 0001
Revises:
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMAS = ("market", "research", "portfolio", "execution", "audit")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    for schema in SCHEMAS:
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

    op.create_table(
        "audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("action", sa.String(128), nullable=False),
        sa.Column("correlation_id", sa.String(64)),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
        schema="audit",
    )
    op.create_index("ix_audit_events_occurred_at", "audit_events", ["occurred_at"], schema="audit")
    op.execute(
        """
        CREATE FUNCTION audit.forbid_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit.audit_events é append-only (% bloqueado)', TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_append_only
        BEFORE UPDATE OR DELETE ON audit.audit_events
        FOR EACH ROW EXECUTE FUNCTION audit.forbid_mutation()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS audit_events_append_only ON audit.audit_events")
    op.execute("DROP FUNCTION IF EXISTS audit.forbid_mutation()")
    op.drop_table("audit_events", schema="audit")
    for schema in ("execution", "portfolio", "research", "market"):
        op.execute(f"DROP SCHEMA IF EXISTS {schema}")
    op.execute("DROP SCHEMA IF EXISTS audit")
