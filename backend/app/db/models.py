from __future__ import annotations

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, new_id, utcnow
from app.domain.enums import Action, AgentStatus, JobStatus, RuntimeType, WorkerStatus


class TargetApplication(Base):
    __tablename__ = "target_applications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    app_key: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(240))
    runtime_type: Mapped[str] = mapped_column(String(80), default=RuntimeType.DESKTOP_FLA_UI.value)
    required_capability: Mapped[str] = mapped_column(String(120), index=True)
    allowed_actions: Mapped[list[str]] = mapped_column(JSON, default=lambda: [Action.GRANT.value, Action.REMOVE.value])
    active_recipe: Mapped[str] = mapped_column(String(160), default="default")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    jobs: Mapped[list["AutomationJob"]] = relationship(back_populates="application")


class AutomationAgent(Base):
    __tablename__ = "automation_agents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    hostname: Mapped[str] = mapped_column(String(240))
    os: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(80), default="0.1.0")
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    supported_app_keys: Mapped[list[str]] = mapped_column(JSON, default=list)
    supported_recipe_keys: Mapped[list[str]] = mapped_column(JSON, default=list)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(40), default=AgentStatus.ONLINE.value)
    last_seen_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    jobs: Mapped[list["AutomationJob"]] = relationship(
        back_populates="claimed_by_agent",
        foreign_keys="AutomationJob.claimed_by_agent_id",
    )


class PlatformWorker(Base):
    __tablename__ = "platform_workers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    worker_name: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    worker_type: Mapped[str] = mapped_column(String(120), index=True)
    status: Mapped[str] = mapped_column(String(40), default=WorkerStatus.STARTING.value, index=True)
    hostname: Mapped[str] = mapped_column(String(240), default="")
    process_id: Mapped[int] = mapped_column(Integer, default=0)
    last_heartbeat_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_started_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_completed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    last_result: Mapped[dict] = mapped_column(JSON, default=dict)
    poll_seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AutomationJob(Base):
    __tablename__ = "automation_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    application_id: Mapped[str] = mapped_column(ForeignKey("target_applications.id"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    user_ref: Mapped[dict] = mapped_column(JSON, default=dict)
    entitlement_ref: Mapped[dict] = mapped_column(JSON, default=dict)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    recipe_key: Mapped[str] = mapped_column(String(160), default="default", index=True)
    source_type: Mapped[str] = mapped_column(String(80), default="manual")
    source_ref: Mapped[dict] = mapped_column(JSON, default=dict)
    requested_by: Mapped[str] = mapped_column(String(240), default="")
    approval_ref: Mapped[str] = mapped_column(String(240), default="")
    status: Mapped[str] = mapped_column(String(40), default=JobStatus.QUEUED.value, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    target_agent_id: Mapped[str | None] = mapped_column(ForeignKey("automation_agents.id"), nullable=True, index=True)
    claimed_by_agent_id: Mapped[str | None] = mapped_column(ForeignKey("automation_agents.id"), nullable=True, index=True)
    claimed_until: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    available_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    result_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    completed_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)

    application: Mapped[TargetApplication] = relationship(back_populates="jobs")
    claimed_by_agent: Mapped[AutomationAgent | None] = relationship(
        back_populates="jobs",
        foreign_keys=[claimed_by_agent_id],
    )
    target_agent: Mapped[AutomationAgent | None] = relationship(foreign_keys=[target_agent_id])
    events: Mapped[list["AutomationJobEvent"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    evidence: Mapped[list["EvidenceArtifact"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    result: Mapped["AutomationResult | None"] = relationship(back_populates="job", cascade="all, delete-orphan")


class AutomationJobEvent(Base):
    __tablename__ = "automation_job_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("automation_jobs.id"), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("automation_agents.id"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    job: Mapped[AutomationJob] = relationship(back_populates="events")


class EvidenceArtifact(Base):
    __tablename__ = "evidence_artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("automation_jobs.id"), index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("automation_agents.id"), nullable=True, index=True)
    file_name: Mapped[str] = mapped_column(String(260))
    content_type: Mapped[str] = mapped_column(String(120), default="application/octet-stream")
    storage_path: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    job: Mapped[AutomationJob] = relationship(back_populates="evidence")


class AutomationResult(Base):
    __tablename__ = "automation_results"
    __table_args__ = (UniqueConstraint("job_id", name="uq_automation_results_job_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_id: Mapped[str] = mapped_column(ForeignKey("automation_jobs.id"), index=True)
    final_status: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(Text, default="")
    before_state: Mapped[dict] = mapped_column(JSON, default=dict)
    after_state: Mapped[dict] = mapped_column(JSON, default=dict)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    job: Mapped[AutomationJob] = relationship(back_populates="result")


class ServiceNowTicket(Base):
    __tablename__ = "servicenow_tickets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    number: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    sys_id: Mapped[str] = mapped_column(String(80), index=True)
    table_name: Mapped[str] = mapped_column(String(120), default="incident")
    requestor: Mapped[str] = mapped_column(String(240), default="")
    short_description: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    state: Mapped[str] = mapped_column(String(120), default="")
    assignment_group: Mapped[str] = mapped_column(String(240), default="")
    status: Mapped[str] = mapped_column(String(80), default="discovered", index=True)
    parsed_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_job_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    writeback_status: Mapped[str] = mapped_column(String(80), default="not_ready", index=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    last_error: Mapped[str] = mapped_column(Text, default="")
    last_seen_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    events: Mapped[list["ServiceNowTicketEvent"]] = relationship(
        back_populates="ticket",
        cascade="all, delete-orphan",
    )


class ServiceNowTicketEvent(Base):
    __tablename__ = "servicenow_ticket_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    ticket_id: Mapped[str] = mapped_column(ForeignKey("servicenow_tickets.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(80), index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    ticket: Mapped[ServiceNowTicket] = relationship(back_populates="events")


class SlackAccessRequest(Base):
    __tablename__ = "slack_access_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(80), default="draft", index=True)
    workspace_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    channel_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    channel_name: Mapped[str] = mapped_column(String(240), default="")
    user_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    user_name: Mapped[str] = mapped_column(String(240), default="")
    message_ts: Mapped[str] = mapped_column(String(80), default="")
    thread_ts: Mapped[str] = mapped_column(String(80), default="")
    input_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    normalized_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    preview_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    confirmation_status: Mapped[str] = mapped_column(String(80), default="")
    servicenow_number: Mapped[str] = mapped_column(String(80), default="", index=True)
    servicenow_sys_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    created_job_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SlackOutboxItem(Base):
    __tablename__ = "slack_outbox_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(80), default="pending", index=True)
    event_source_type: Mapped[str] = mapped_column(String(120), default="", index=True)
    event_source_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    ticket_number: Mapped[str] = mapped_column(String(80), default="", index=True)
    channel_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    parent_message_ts: Mapped[str] = mapped_column(String(80), default="")
    thread_ts: Mapped[str] = mapped_column(String(80), default="")
    operation: Mapped[str] = mapped_column(String(80), default="", index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    sent_at: Mapped[object | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SlackTicketThread(Base):
    __tablename__ = "slack_ticket_threads"
    __table_args__ = (UniqueConstraint("ticket_number", name="uq_slack_ticket_threads_ticket_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    ticket_number: Mapped[str] = mapped_column(String(80), default="", index=True)
    servicenow_sys_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    origin: Mapped[str] = mapped_column(String(80), default="")
    channel_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    parent_message_ts: Mapped[str] = mapped_column(String(80), default="")
    thread_ts: Mapped[str] = mapped_column(String(80), default="")
    latest_status: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[object] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
