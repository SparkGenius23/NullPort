from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import Action, AgentStatus, EventType, JobStatus, RuntimeType, WorkerStatus


class ApplicationCreate(BaseModel):
    app_key: str = Field(min_length=2, max_length=120)
    display_name: str = Field(min_length=2, max_length=240)
    runtime_type: RuntimeType
    required_capability: str = Field(min_length=2, max_length=120)
    allowed_actions: list[Action] = Field(default_factory=lambda: [Action.GRANT, Action.REMOVE])
    active_recipe: str = Field(default="default")
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class ApplicationRead(ApplicationCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime


class AgentRegister(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    hostname: str = Field(min_length=1, max_length=240)
    os: str = Field(min_length=1, max_length=80)
    version: str = Field(default="0.1.0", max_length=80)
    capabilities: list[str] = Field(default_factory=list)
    supported_app_keys: list[str] = Field(default_factory=list)
    supported_recipe_keys: list[str] = Field(default_factory=list)


class AgentHeartbeat(BaseModel):
    status: AgentStatus = AgentStatus.ONLINE
    capabilities: list[str] | None = None
    supported_app_keys: list[str] | None = None
    supported_recipe_keys: list[str] | None = None
    current_job_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class AgentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    hostname: str
    os: str
    version: str
    capabilities: list[str]
    supported_app_keys: list[str]
    supported_recipe_keys: list[str]
    status: AgentStatus
    last_seen_at: datetime | None
    stale_seconds: int = 0
    created_at: datetime
    updated_at: datetime


class AgentRegisterResponse(BaseModel):
    agent: AgentRead
    token: str


class WorkerHealthRead(BaseModel):
    id: str
    worker_name: str
    worker_type: str
    status: WorkerStatus
    hostname: str
    process_id: int
    last_heartbeat_at: datetime | None
    last_started_at: datetime | None
    last_completed_at: datetime | None
    last_error: str
    last_result: dict[str, Any]
    poll_seconds: int
    stale_seconds: int
    created_at: datetime
    updated_at: datetime


class JobCreate(BaseModel):
    application_id: str | None = None
    app_key: str | None = None
    action: Action
    user_ref: dict[str, Any]
    entitlement_ref: dict[str, Any]
    payload: dict[str, Any] = Field(default_factory=dict)
    recipe_key: str | None = Field(default=None, max_length=160)
    source_type: str = Field(default="manual", max_length=80)
    source_ref: dict[str, Any] = Field(default_factory=dict)
    requested_by: str = Field(default="", max_length=240)
    approval_ref: str = Field(default="", max_length=240)
    priority: int = 0
    max_attempts: int = Field(default=3, ge=1, le=20)
    target_agent_id: str | None = None


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    application_id: str
    action: Action
    user_ref: dict[str, Any]
    entitlement_ref: dict[str, Any]
    payload: dict[str, Any]
    recipe_key: str
    source_type: str
    source_ref: dict[str, Any]
    requested_by: str
    approval_ref: str
    status: JobStatus
    priority: int
    attempts: int
    max_attempts: int
    target_agent_id: str | None
    claimed_by_agent_id: str | None
    claimed_until: datetime | None
    available_at: datetime
    last_error: str
    result_summary: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class AgentClaimRequest(BaseModel):
    limit: int = Field(default=1, ge=1, le=10)
    lease_seconds: int | None = Field(default=None, ge=30, le=7200)


class AgentClaimResponse(BaseModel):
    jobs: list[JobRead]


class JobEventCreate(BaseModel):
    event_type: EventType
    message: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


class JobEventRead(JobEventCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str
    agent_id: str | None
    created_at: datetime


class JobCompleteRequest(BaseModel):
    status: JobStatus = JobStatus.SUCCEEDED
    message: str = ""
    before_state: dict[str, Any] = Field(default_factory=dict)
    after_state: dict[str, Any] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)


class JobFailRequest(BaseModel):
    status: JobStatus = JobStatus.TECHNICAL_ERROR
    message: str
    retry_after_seconds: int = Field(default=60, ge=0, le=86_400)
    raw: dict[str, Any] = Field(default_factory=dict)


class EvidenceArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str
    agent_id: str | None
    file_name: str
    content_type: str
    storage_path: str
    sha256: str
    size_bytes: int
    label: str
    created_at: datetime


class AutomationResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str
    final_status: JobStatus
    message: str
    before_state: dict[str, Any]
    after_state: dict[str, Any]
    raw: dict[str, Any]
    evidence_ids: list[str]
    created_at: datetime


class ServiceNowConnectionRead(BaseModel):
    configured: bool
    instance_url: str
    table: str
    assignment_query: str
    limit: int
    username_configured: bool


class ServiceNowTestResult(BaseModel):
    ok: bool
    message: str
    records_seen: int = 0


class ServiceNowSyncResult(BaseModel):
    ok: bool
    fetched: int
    created: int
    updated: int
    parsed: int = 0
    queued: int = 0
    writebacks: int = 0
    message: str


class ServiceNowTicketRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    number: str
    sys_id: str
    table_name: str
    requestor: str
    short_description: str
    description: str
    state: str
    assignment_group: str
    status: str
    parsed_payload: dict[str, Any]
    created_job_ids: list[str]
    writeback_status: str
    raw: dict[str, Any]
    last_error: str
    last_seen_at: datetime
    created_at: datetime
    updated_at: datetime


class ServiceNowTicketEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    ticket_id: str
    event_type: str
    message: str
    payload: dict[str, Any]
    created_at: datetime


class ServiceNowWorkerStatusRead(BaseModel):
    poll_interval_seconds: int
    service_now_intake_queue: dict[str, int]
    service_now_queue: dict[str, int]
    service_now_writeback_queue: dict[str, int]
    bot_job_queue: dict[str, int]


class SlackStatusRead(BaseModel):
    enabled: bool
    configured: bool
    live_feed_channel_id: str
    outbox_counts: dict[str, int]
    access_request_counts: dict[str, int]


class SlackAccessRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    workspace_id: str
    channel_id: str
    channel_name: str
    user_id: str
    user_name: str
    message_ts: str
    thread_ts: str
    input_payload: dict[str, Any]
    normalized_payload: dict[str, Any]
    preview_payload: dict[str, Any]
    confirmation_status: str
    servicenow_number: str
    servicenow_sys_id: str
    created_job_ids: list[str]
    last_error: str
    created_at: datetime
    updated_at: datetime


class SlackOutboxItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    event_source_type: str
    event_source_id: str
    ticket_number: str
    channel_id: str
    parent_message_ts: str
    thread_ts: str
    operation: str
    payload: dict[str, Any]
    attempts: int
    next_attempt_at: datetime | None
    last_error: str
    sent_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SlackTicketThreadRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    ticket_number: str
    servicenow_sys_id: str
    origin: str
    channel_id: str
    parent_message_ts: str
    thread_ts: str
    latest_status: str
    created_at: datetime
    updated_at: datetime


class FlowTraceEvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str
    agent_id: str | None
    file_name: str
    content_type: str
    sha256: str
    size_bytes: int
    label: str
    created_at: datetime


class FlowTraceTimelineEvent(BaseModel):
    source: str
    event_type: str
    message: str
    ref_id: str
    created_at: datetime


class FlowTraceRead(BaseModel):
    origin_summary: dict[str, Any]
    slack_request: SlackAccessRequestRead | None
    servicenow_ticket: ServiceNowTicketRead | None
    ticket_events: list[ServiceNowTicketEventRead]
    jobs: list[JobRead]
    job_events: list[JobEventRead]
    automation_results: list[AutomationResultRead]
    evidence: list[FlowTraceEvidenceRead]
    slack_ticket_thread: SlackTicketThreadRead | None
    slack_outbox: list[SlackOutboxItemRead]
    writeback_outcome: dict[str, Any]
    timeline: list[FlowTraceTimelineEvent]
