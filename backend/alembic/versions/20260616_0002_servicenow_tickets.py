"""servicenow tickets

Revision ID: 20260616_0002
Revises: 20260616_0001
Create Date: 2026-06-16
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260616_0002"
down_revision = "20260616_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "servicenow_tickets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("number", sa.String(length=80), nullable=False),
        sa.Column("sys_id", sa.String(length=80), nullable=False),
        sa.Column("table_name", sa.String(length=120), nullable=False),
        sa.Column("requestor", sa.String(length=240), nullable=False),
        sa.Column("short_description", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=120), nullable=False),
        sa.Column("assignment_group", sa.String(length=240), nullable=False),
        sa.Column("status", sa.String(length=80), nullable=False),
        sa.Column("created_job_ids", sa.JSON(), nullable=False),
        sa.Column("raw", sa.JSON(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_servicenow_tickets_created_at", "servicenow_tickets", ["created_at"])
    op.create_index("ix_servicenow_tickets_last_seen_at", "servicenow_tickets", ["last_seen_at"])
    op.create_index("ix_servicenow_tickets_number", "servicenow_tickets", ["number"], unique=True)
    op.create_index("ix_servicenow_tickets_status", "servicenow_tickets", ["status"])
    op.create_index("ix_servicenow_tickets_sys_id", "servicenow_tickets", ["sys_id"])

    op.create_table(
        "servicenow_ticket_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("ticket_id", sa.String(length=36), sa.ForeignKey("servicenow_tickets.id"), nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_servicenow_ticket_events_created_at", "servicenow_ticket_events", ["created_at"])
    op.create_index("ix_servicenow_ticket_events_event_type", "servicenow_ticket_events", ["event_type"])
    op.create_index("ix_servicenow_ticket_events_ticket_id", "servicenow_ticket_events", ["ticket_id"])


def downgrade() -> None:
    op.drop_table("servicenow_ticket_events")
    op.drop_table("servicenow_tickets")
