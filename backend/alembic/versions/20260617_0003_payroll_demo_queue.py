"""payroll demo queue metadata

Revision ID: 20260617_0003
Revises: 20260616_0002
Create Date: 2026-06-17
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260617_0003"
down_revision = "20260616_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("automation_agents", sa.Column("supported_app_keys", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("automation_agents", sa.Column("supported_recipe_keys", sa.JSON(), nullable=False, server_default="[]"))

    op.add_column("automation_jobs", sa.Column("recipe_key", sa.String(length=160), nullable=False, server_default="default"))
    op.add_column("automation_jobs", sa.Column("target_agent_id", sa.String(length=36), nullable=True))
    op.create_index("ix_automation_jobs_recipe_key", "automation_jobs", ["recipe_key"])
    op.create_index("ix_automation_jobs_target_agent_id", "automation_jobs", ["target_agent_id"])
    op.create_foreign_key(
        "fk_automation_jobs_target_agent_id_automation_agents",
        "automation_jobs",
        "automation_agents",
        ["target_agent_id"],
        ["id"],
    )

    op.add_column("servicenow_tickets", sa.Column("description", sa.Text(), nullable=False, server_default=""))
    op.add_column("servicenow_tickets", sa.Column("parsed_payload", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("servicenow_tickets", sa.Column("writeback_status", sa.String(length=80), nullable=False, server_default="not_ready"))
    op.create_index("ix_servicenow_tickets_writeback_status", "servicenow_tickets", ["writeback_status"])

    op.alter_column("automation_agents", "supported_app_keys", server_default=None)
    op.alter_column("automation_agents", "supported_recipe_keys", server_default=None)
    op.alter_column("automation_jobs", "recipe_key", server_default=None)
    op.alter_column("servicenow_tickets", "description", server_default=None)
    op.alter_column("servicenow_tickets", "parsed_payload", server_default=None)
    op.alter_column("servicenow_tickets", "writeback_status", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_servicenow_tickets_writeback_status", table_name="servicenow_tickets")
    op.drop_column("servicenow_tickets", "writeback_status")
    op.drop_column("servicenow_tickets", "parsed_payload")
    op.drop_column("servicenow_tickets", "description")

    op.drop_constraint("fk_automation_jobs_target_agent_id_automation_agents", "automation_jobs", type_="foreignkey")
    op.drop_index("ix_automation_jobs_target_agent_id", table_name="automation_jobs")
    op.drop_index("ix_automation_jobs_recipe_key", table_name="automation_jobs")
    op.drop_column("automation_jobs", "target_agent_id")
    op.drop_column("automation_jobs", "recipe_key")

    op.drop_column("automation_agents", "supported_recipe_keys")
    op.drop_column("automation_agents", "supported_app_keys")
