"""slack integration tables

Revision ID: 20260619_0004
Revises: 20260617_0003
Create Date: 2026-06-19
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260619_0004"
down_revision = "20260617_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "slack_access_requests",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("status", sa.String(length=80), nullable=False),
        sa.Column("workspace_id", sa.String(length=120), nullable=False),
        sa.Column("channel_id", sa.String(length=120), nullable=False),
        sa.Column("channel_name", sa.String(length=240), nullable=False),
        sa.Column("user_id", sa.String(length=120), nullable=False),
        sa.Column("user_name", sa.String(length=240), nullable=False),
        sa.Column("message_ts", sa.String(length=80), nullable=False),
        sa.Column("thread_ts", sa.String(length=80), nullable=False),
        sa.Column("input_payload", sa.JSON(), nullable=False),
        sa.Column("normalized_payload", sa.JSON(), nullable=False),
        sa.Column("preview_payload", sa.JSON(), nullable=False),
        sa.Column("confirmation_status", sa.String(length=80), nullable=False),
        sa.Column("servicenow_number", sa.String(length=80), nullable=False),
        sa.Column("servicenow_sys_id", sa.String(length=120), nullable=False),
        sa.Column("created_job_ids", sa.JSON(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_slack_access_requests_channel_id", "slack_access_requests", ["channel_id"])
    op.create_index("ix_slack_access_requests_created_at", "slack_access_requests", ["created_at"])
    op.create_index("ix_slack_access_requests_servicenow_number", "slack_access_requests", ["servicenow_number"])
    op.create_index("ix_slack_access_requests_servicenow_sys_id", "slack_access_requests", ["servicenow_sys_id"])
    op.create_index("ix_slack_access_requests_status", "slack_access_requests", ["status"])
    op.create_index("ix_slack_access_requests_user_id", "slack_access_requests", ["user_id"])
    op.create_index("ix_slack_access_requests_workspace_id", "slack_access_requests", ["workspace_id"])

    op.create_table(
        "slack_outbox_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("status", sa.String(length=80), nullable=False),
        sa.Column("event_source_type", sa.String(length=120), nullable=False),
        sa.Column("event_source_id", sa.String(length=120), nullable=False),
        sa.Column("ticket_number", sa.String(length=80), nullable=False),
        sa.Column("channel_id", sa.String(length=120), nullable=False),
        sa.Column("parent_message_ts", sa.String(length=80), nullable=False),
        sa.Column("thread_ts", sa.String(length=80), nullable=False),
        sa.Column("operation", sa.String(length=80), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_slack_outbox_items_channel_id", "slack_outbox_items", ["channel_id"])
    op.create_index("ix_slack_outbox_items_created_at", "slack_outbox_items", ["created_at"])
    op.create_index("ix_slack_outbox_items_event_source_id", "slack_outbox_items", ["event_source_id"])
    op.create_index("ix_slack_outbox_items_event_source_type", "slack_outbox_items", ["event_source_type"])
    op.create_index("ix_slack_outbox_items_next_attempt_at", "slack_outbox_items", ["next_attempt_at"])
    op.create_index("ix_slack_outbox_items_operation", "slack_outbox_items", ["operation"])
    op.create_index("ix_slack_outbox_items_status", "slack_outbox_items", ["status"])
    op.create_index("ix_slack_outbox_items_ticket_number", "slack_outbox_items", ["ticket_number"])

    op.create_table(
        "slack_ticket_threads",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("ticket_number", sa.String(length=80), nullable=False),
        sa.Column("servicenow_sys_id", sa.String(length=120), nullable=False),
        sa.Column("origin", sa.String(length=80), nullable=False),
        sa.Column("channel_id", sa.String(length=120), nullable=False),
        sa.Column("parent_message_ts", sa.String(length=80), nullable=False),
        sa.Column("thread_ts", sa.String(length=80), nullable=False),
        sa.Column("latest_status", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("ticket_number", name="uq_slack_ticket_threads_ticket_number"),
    )
    op.create_index("ix_slack_ticket_threads_channel_id", "slack_ticket_threads", ["channel_id"])
    op.create_index("ix_slack_ticket_threads_created_at", "slack_ticket_threads", ["created_at"])
    op.create_index("ix_slack_ticket_threads_servicenow_sys_id", "slack_ticket_threads", ["servicenow_sys_id"])
    op.create_index("ix_slack_ticket_threads_ticket_number", "slack_ticket_threads", ["ticket_number"])


def downgrade() -> None:
    op.drop_table("slack_ticket_threads")
    op.drop_table("slack_outbox_items")
    op.drop_table("slack_access_requests")
