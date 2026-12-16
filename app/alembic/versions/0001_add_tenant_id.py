"""add tenant_id to accounts, journal_transactions, ledger_entries, outbox_events

Revision ID: 0001_add_tenant_id
Revises:
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0001_add_tenant_id"
down_revision = None
branch_labels = None
depends_on = None

TABLES = ("accounts", "journal_transactions", "ledger_entries", "outbox_events")


def upgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    for table in TABLES:
        cols = [c["name"] for c in insp.get_columns(table)]
        if "tenant_id" not in cols:
            op.add_column(table, sa.Column("tenant_id", sa.String(255), nullable=False, server_default="default"))
        indexes = [ix["name"] for ix in insp.get_indexes(table)]
        if f"ix_{table}_tenant_id" not in indexes:
            op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])


def downgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    for table in reversed(TABLES):
        indexes = [ix["name"] for ix in insp.get_indexes(table)]
        if f"ix_{table}_tenant_id" in indexes:
            op.drop_index(f"ix_{table}_tenant_id", table_name=table)
        cols = [c["name"] for c in insp.get_columns(table)]
        if "tenant_id" in cols:
            op.drop_column(table, "tenant_id")
