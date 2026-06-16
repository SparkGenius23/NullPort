"""initial control plane

Revision ID: 20260616_0001
Revises:
Create Date: 2026-06-16
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260616_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "target_applications",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("app_key", sa.String(length=120), nullable=False),
        sa.Column("display_name", sa.String(length=240), nullable=False),
        sa.Column("runtime_type", sa.String(length=80), nullable=False),
        sa.Column("required_capability", sa.String(length=120), nullable=False),
        sa.Column("allowed_actions", sa.JSON(), nullable=False),
        sa.Column("active_recipe", sa.String(length=160), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_target_applications_app_key", "target_applications", ["app_key"], unique=True)
    op.create_index("ix_target_applications_required_capability", "target_applications", ["required_capability"])

    op.create_table(
        "automation_agents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("hostname", sa.String(length=240), nullable=False),
        sa.Column("os", sa.String(length=80), nullable=False),
        sa.Column("version", sa.String(length=80), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_automation_agents_name", "automation_agents", ["name"], unique=True)
    op.create_index("ix_automation_agents_token_hash", "automation_agents", ["token_hash"], unique=True)

    op.create_table(
        "automation_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("application_id", sa.String(length=36), sa.ForeignKey("target_applications.id"), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("user_ref", sa.JSON(), nullable=False),
        sa.Column("entitlement_ref", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("source_type", sa.String(length=80), nullable=False),
        sa.Column("source_ref", sa.JSON(), nullable=False),
        sa.Column("requested_by", sa.String(length=240), nullable=False),
        sa.Column("approval_ref", sa.String(length=240), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("claimed_by_agent_id", sa.String(length=36), sa.ForeignKey("automation_agents.id"), nullable=True),
        sa.Column("claimed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("result_summary", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_automation_jobs_application_id", "automation_jobs", ["application_id"])
    op.create_index("ix_automation_jobs_available_at", "automation_jobs", ["available_at"])
    op.create_index("ix_automation_jobs_claimed_by_agent_id", "automation_jobs", ["claimed_by_agent_id"])
    op.create_index("ix_automation_jobs_claimed_until", "automation_jobs", ["claimed_until"])
    op.create_index("ix_automation_jobs_created_at", "automation_jobs", ["created_at"])
    op.create_index("ix_automation_jobs_status", "automation_jobs", ["status"])

    op.create_table(
        "automation_job_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("automation_jobs.id"), nullable=False),
        sa.Column("agent_id", sa.String(length=36), sa.ForeignKey("automation_agents.id"), nullable=True),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_automation_job_events_agent_id", "automation_job_events", ["agent_id"])
    op.create_index("ix_automation_job_events_created_at", "automation_job_events", ["created_at"])
    op.create_index("ix_automation_job_events_event_type", "automation_job_events", ["event_type"])
    op.create_index("ix_automation_job_events_job_id", "automation_job_events", ["job_id"])

    op.create_table(
        "evidence_artifacts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("automation_jobs.id"), nullable=False),
        sa.Column("agent_id", sa.String(length=36), sa.ForeignKey("automation_agents.id"), nullable=True),
        sa.Column("file_name", sa.String(length=260), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("storage_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_evidence_artifacts_agent_id", "evidence_artifacts", ["agent_id"])
    op.create_index("ix_evidence_artifacts_created_at", "evidence_artifacts", ["created_at"])
    op.create_index("ix_evidence_artifacts_job_id", "evidence_artifacts", ["job_id"])
    op.create_index("ix_evidence_artifacts_sha256", "evidence_artifacts", ["sha256"])

    op.create_table(
        "automation_results",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("job_id", sa.String(length=36), sa.ForeignKey("automation_jobs.id"), nullable=False),
        sa.Column("final_status", sa.String(length=40), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("before_state", sa.JSON(), nullable=False),
        sa.Column("after_state", sa.JSON(), nullable=False),
        sa.Column("raw", sa.JSON(), nullable=False),
        sa.Column("evidence_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("job_id", name="uq_automation_results_job_id"),
    )
    op.create_index("ix_automation_results_created_at", "automation_results", ["created_at"])
    op.create_index("ix_automation_results_job_id", "automation_results", ["job_id"])


def downgrade() -> None:
    op.drop_table("automation_results")
    op.drop_table("evidence_artifacts")
    op.drop_table("automation_job_events")
    op.drop_table("automation_jobs")
    op.drop_table("automation_agents")
    op.drop_table("target_applications")

