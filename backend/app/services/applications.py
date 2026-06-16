from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TargetApplication
from app.domain.enums import Action
from app.domain.schemas import ApplicationCreate
from app.services.exceptions import ConflictError, NotFoundError


async def create_application(session: AsyncSession, data: ApplicationCreate) -> TargetApplication:
    existing = await get_application_by_key(session, data.app_key, raise_if_missing=False)
    if existing:
        raise ConflictError(f"application '{data.app_key}' already exists")

    app = TargetApplication(
        app_key=data.app_key,
        display_name=data.display_name,
        runtime_type=data.runtime_type.value,
        required_capability=data.required_capability,
        allowed_actions=[action.value for action in data.allowed_actions],
        active_recipe=data.active_recipe,
        config=data.config,
        enabled=data.enabled,
    )
    session.add(app)
    await session.commit()
    await session.refresh(app)
    return app


async def list_applications(session: AsyncSession) -> list[TargetApplication]:
    result = await session.execute(select(TargetApplication).order_by(TargetApplication.app_key))
    return list(result.scalars())


async def get_application(session: AsyncSession, application_id: str) -> TargetApplication:
    app = await session.get(TargetApplication, application_id)
    if not app:
        raise NotFoundError(f"application '{application_id}' not found")
    return app


async def get_application_by_key(
    session: AsyncSession,
    app_key: str,
    *,
    raise_if_missing: bool = True,
) -> TargetApplication | None:
    result = await session.execute(select(TargetApplication).where(TargetApplication.app_key == app_key))
    app = result.scalar_one_or_none()
    if not app and raise_if_missing:
        raise NotFoundError(f"application '{app_key}' not found")
    return app


def ensure_action_allowed(app: TargetApplication, action: Action) -> None:
    if action.value not in set(app.allowed_actions or []):
        raise ConflictError(f"action '{action.value}' is not allowed for application '{app.app_key}'")
    if not app.enabled:
        raise ConflictError(f"application '{app.app_key}' is disabled")

