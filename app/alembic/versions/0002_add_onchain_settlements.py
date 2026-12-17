"""add onchain_settlements table

Revision ID: 0002_add_onchain_settlements
Revises: 0001_add_tenant_id
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision = "0002_add_onchain_settlements"
down_revision = "0001_add_tenant_id"
branch_labels = None
depends_on = None

COLUMNS = [
    ("id", sa.UUID(), False),
    ("tx_id", sa.UUID(), False),
    ("owner_id", sa.String(255), False),
    ("idempotency_key", sa.String(255), False),
    ("amount_wei", sa.Numeric(78, 0), False),
    ("tx_hash", sa.String(255), True),
    ("block_number", sa.Integer(), True),
    ("confirmations", sa.Integer(), False),
    ("status", sa.String(32), False),
    ("tenant_id", sa.String(255), False),
    ("created_at", sa.DateTime(timezone=True), False),
    ("updated_at", sa.DateTime(timezone=True), True),
    ("settled_at", sa.DateTime(timezone=True), True),
]


def upgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    tables = insp.get_table_names()
    if "onchain_settlements" not in tables:
        op.create_table(
            "onchain_settlements",
            sa.Column("id", sa.UUID(), nullable=False),
            sa.Column("tx_id", sa.UUID(), nullable=False),
            sa.Column("owner_id", sa.String(255), nullable=False),
            sa.Column("idempotency_key", sa.String(255), nullable=False),
            sa.Column("amount_wei", sa.Numeric(78, 0), nullable=False),
            sa.Column("tx_hash", sa.String(255), nullable=True),
            sa.Column("block_number", sa.Integer(), nullable=True),
            sa.Column("confirmations", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
            sa.Column("tenant_id", sa.String(255), nullable=False, server_default="default"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_onchain_settlements_tx_id", "onchain_settlements", ["tx_id"], unique=True)
        op.create_index("ix_onchain_settlements_tenant_id", "onchain_settlements", ["tenant_id"])
    else:
        cols = [c["name"] for c in insp.get_columns("onchain_settlements")]
        if "updated_at" not in cols:
            op.add_column("onchain_settlements", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    bind = op.get_bind()
    insp = inspect(bind)
    if "onchain_settlements" in insp.get_table_names():
        op.drop_table("onchain_settlements")
