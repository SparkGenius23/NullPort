"""worker health table

Revision ID: 20260623_0005
Revises: 20260619_0004
Create Date: 2026-06-23
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260623_0005"
down_revision = "20260619_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_workers",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("worker_name", sa.String(length=160), nullable=False),
        sa.Column("worker_type", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("hostname", sa.String(length=240), nullable=False),
        sa.Column("process_id", sa.Integer(), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("last_result", sa.JSON(), nullable=False),
        sa.Column("poll_seconds", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_platform_workers_last_heartbeat_at", "platform_workers", ["last_heartbeat_at"])
    op.create_index("ix_platform_workers_status", "platform_workers", ["status"])
    op.create_index("ix_platform_workers_worker_name", "platform_workers", ["worker_name"], unique=True)
    op.create_index("ix_platform_workers_worker_type", "platform_workers", ["worker_type"])


def downgrade() -> None:
    op.drop_table("platform_workers")
