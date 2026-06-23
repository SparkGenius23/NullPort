from __future__ import annotations

from enum import StrEnum


class Action(StrEnum):
    GRANT = "grant"
    REMOVE = "remove"
    DISABLE = "disable"


class RuntimeType(StrEnum):
    DESKTOP_FLA_UI = "desktop_fla_ui"
    WEB_PLAYWRIGHT = "web_playwright"
    MAINFRAME_3270 = "mainframe_3270"


class AgentStatus(StrEnum):
    ONLINE = "online"
    OFFLINE = "offline"
    DISABLED = "disabled"


class WorkerStatus(StrEnum):
    STARTING = "starting"
    ONLINE = "online"
    IDLE = "idle"
    RUNNING = "running"
    MISSING_CONFIG = "missing_config"
    DEGRADED = "degraded"
    FAILED = "failed"
    OFFLINE = "offline"
    DISABLED = "disabled"


class EventType(StrEnum):
    CLAIMED = "claimed"
    STARTED = "started"
    PREAMBLE = "preamble"
    STEP = "step"
    SCREENSHOT = "screenshot"
    WARNING = "warning"
    ERROR = "error"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class JobStatus(StrEnum):
    QUEUED = "queued"
    CLAIMED = "claimed"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    ALREADY_PRESENT = "already_present"
    ALREADY_ABSENT = "already_absent"
    BLOCKED = "blocked"
    ESCALATED = "escalated"
    BUSINESS_ERROR = "business_error"
    TECHNICAL_ERROR = "technical_error"
    RETRY_SCHEDULED = "retry_scheduled"
    DEAD_LETTERED = "dead_lettered"
    CANCELLED = "cancelled"


TERMINAL_JOB_STATUSES = {
    JobStatus.SUCCEEDED,
    JobStatus.ALREADY_PRESENT,
    JobStatus.ALREADY_ABSENT,
    JobStatus.BLOCKED,
    JobStatus.ESCALATED,
    JobStatus.BUSINESS_ERROR,
    JobStatus.TECHNICAL_ERROR,
    JobStatus.DEAD_LETTERED,
    JobStatus.CANCELLED,
}


RETRYABLE_JOB_STATUSES = {JobStatus.TECHNICAL_ERROR}


class SlackAccessRequestStatus(StrEnum):
    DRAFT = "draft"
    PREVIEWED = "previewed"
    CANCELLED = "cancelled"
    CONFIRMED = "confirmed"
    SERVICENOW_CREATED = "servicenow_created"
    INTAKE_SYNCED = "intake_synced"
    JOB_QUEUED = "job_queued"
    COMPLETED = "completed"
    ESCALATED = "escalated"
    FAILED = "failed"


class SlackOutboxStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"
    SENT = "sent"
    RETRY_SCHEDULED = "retry_scheduled"
    FAILED = "failed"


class SlackOutboxOperation(StrEnum):
    POST_PARENT = "post_parent"
    POST_THREAD_REPLY = "post_thread_reply"
    UPDATE_PARENT = "update_parent"
    EPHEMERAL_RESPONSE = "ephemeral_response"
