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
