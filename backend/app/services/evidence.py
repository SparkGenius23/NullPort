from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import AutomationAgent, EvidenceArtifact
from app.services.exceptions import NotFoundError
from app.services.jobs import ensure_agent_owns_job, get_job


async def save_evidence_artifact(
    session: AsyncSession,
    job_id: str,
    upload: UploadFile,
    *,
    agent: AutomationAgent,
    label: str = "",
) -> EvidenceArtifact:
    job = await get_job(session, job_id)
    ensure_agent_owns_job(agent, job)

    file_name = Path(upload.filename or "artifact.bin").name
    target_dir = get_settings().artifact_root / job_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / file_name

    digest = hashlib.sha256()
    size = 0
    with target_path.open("wb") as handle:
        while chunk := await upload.read(1024 * 1024):
            size += len(chunk)
            digest.update(chunk)
            handle.write(chunk)

    if size == 0:
        raise NotFoundError("uploaded evidence file is empty")

    artifact = EvidenceArtifact(
        job_id=job.id,
        agent_id=agent.id,
        file_name=file_name,
        content_type=upload.content_type or "application/octet-stream",
        storage_path=str(target_path),
        sha256=digest.hexdigest(),
        size_bytes=size,
        label=label,
    )
    session.add(artifact)
    await session.commit()
    await session.refresh(artifact)
    return artifact

