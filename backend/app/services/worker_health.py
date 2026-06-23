from __future__ import annotations

import os
import socket
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.db.models import PlatformWorker
from app.domain.enums import WorkerStatus


DEFAULT_OFFLINE_AFTER_SECONDS = 60


def configured_worker_name(default: str) -> str:
    return os.environ.get("AAP_WORKER_NAME", "").strip() or default


async def record_heartbeat(
    session: AsyncSession,
    *,
    worker_name: str,
    worker_type: str,
    status: WorkerStatus,
    poll_seconds: int,
    last_error: str | None = "",
    last_result: dict[str, Any] | None = None,
    mark_started: bool = False,
    mark_completed: bool = False,
) -> PlatformWorker:
    now = utcnow()
    result = await session.execute(select(PlatformWorker).where(PlatformWorker.worker_name == worker_name))
    worker = result.scalar_one_or_none()
    if worker is None:
        worker = PlatformWorker(
            worker_name=worker_name,
            worker_type=worker_type,
            status=status.value,
            hostname=socket.gethostname(),
            process_id=os.getpid(),
            poll_seconds=poll_seconds,
            created_at=now,
            updated_at=now,
        )
        session.add(worker)

    worker.worker_type = worker_type
    worker.status = status.value
    worker.hostname = socket.gethostname()
    worker.process_id = os.getpid()
    worker.poll_seconds = poll_seconds
    worker.last_heartbeat_at = now
    if mark_started:
        worker.last_started_at = now
    if mark_completed:
        worker.last_completed_at = now
    if last_error is not None:
        worker.last_error = last_error[:8000]
    if last_result is not None:
        worker.last_result = last_result

    await session.commit()
    await session.refresh(worker)
    return worker


async def list_worker_health(
    session: AsyncSession,
    *,
    offline_after_seconds: int = DEFAULT_OFFLINE_AFTER_SECONDS,
) -> list[dict[str, Any]]:
    result = await session.execute(select(PlatformWorker).order_by(PlatformWorker.worker_type, PlatformWorker.worker_name))
    now = utcnow()
    rows: list[dict[str, Any]] = []
    for worker in result.scalars():
        stale_seconds = stale_age_seconds(worker.last_heartbeat_at, now=now)
        status = effective_status(
            worker.status,
            stale_seconds=stale_seconds,
            poll_seconds=worker.poll_seconds,
            offline_after_seconds=offline_after_seconds,
        )
        rows.append(
            {
                "id": worker.id,
                "worker_name": worker.worker_name,
                "worker_type": worker.worker_type,
                "status": status,
                "hostname": worker.hostname,
                "process_id": worker.process_id,
                "last_heartbeat_at": worker.last_heartbeat_at,
                "last_started_at": worker.last_started_at,
                "last_completed_at": worker.last_completed_at,
                "last_error": worker.last_error,
                "last_result": worker.last_result or {},
                "poll_seconds": worker.poll_seconds,
                "stale_seconds": stale_seconds,
                "created_at": worker.created_at,
                "updated_at": worker.updated_at,
            }
        )
    return rows


def stale_age_seconds(value: Any, *, now: Any | None = None) -> int:
    if not value:
        return 0
    now = now or utcnow()
    return max(0, int((now - value).total_seconds()))


def effective_status(
    stored_status: str,
    *,
    stale_seconds: int,
    poll_seconds: int,
    offline_after_seconds: int = DEFAULT_OFFLINE_AFTER_SECONDS,
) -> WorkerStatus:
    status = WorkerStatus(stored_status)
    if status in {WorkerStatus.DISABLED, WorkerStatus.MISSING_CONFIG}:
        return status
    threshold = max(offline_after_seconds, (poll_seconds or 0) * 3)
    if stale_seconds > threshold:
        return WorkerStatus.OFFLINE
    return status


def loop_result_status(result: dict[str, Any], *, work_keys: tuple[str, ...]) -> WorkerStatus:
    total = 0
    for key in work_keys:
        value = result.get(key, 0)
        if isinstance(value, int):
            total += value
    return WorkerStatus.ONLINE if total else WorkerStatus.IDLE
