from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TargetApplication
from app.domain.enums import Action, RuntimeType
from app.domain.schemas import ApplicationCreate
from app.services.exceptions import ConflictError, NotFoundError


PAYROLL_APP_KEY = "payroll_management"
PAYROLL_RECIPES = [
    {
        "key": "standard_grant_role",
        "label": "Standard grant role",
        "actions": [Action.GRANT.value],
        "requires_confirmation": False,
    },
    {
        "key": "standard_remove_role",
        "label": "Standard remove role",
        "actions": [Action.REMOVE.value],
        "requires_confirmation": False,
    },
    {
        "key": "elevated_grant_payroll_admin_confirm",
        "label": "Elevated grant Payroll Admin",
        "actions": [Action.GRANT.value],
        "roles": ["Payroll Admin"],
        "requires_confirmation": True,
    },
    {
        "key": "disable_account_confirm",
        "label": "Disable account",
        "actions": [Action.DISABLE.value],
        "requires_confirmation": True,
    },
]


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
    await ensure_payroll_demo_application(session)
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


async def ensure_payroll_demo_application(session: AsyncSession) -> TargetApplication:
    existing = await get_application_by_key(session, PAYROLL_APP_KEY, raise_if_missing=False)
    config = {
        "assigned_bot": "payroll-bot-01",
        "capabilities": ["desktop_fla_ui"],
        "recipes": PAYROLL_RECIPES,
        "demo_dataset": "payroll-users.csv",
    }
    if existing:
        changed = False
        if existing.display_name != "Payroll Management App":
            existing.display_name = "Payroll Management App"
            changed = True
        if existing.runtime_type != RuntimeType.DESKTOP_FLA_UI.value:
            existing.runtime_type = RuntimeType.DESKTOP_FLA_UI.value
            changed = True
        if existing.required_capability != "desktop_fla_ui":
            existing.required_capability = "desktop_fla_ui"
            changed = True
        allowed = {Action.GRANT.value, Action.REMOVE.value, Action.DISABLE.value}
        if set(existing.allowed_actions or []) != allowed:
            existing.allowed_actions = sorted(allowed)
            changed = True
        merged_config = {**(existing.config or {}), **config}
        if existing.config != merged_config:
            existing.config = merged_config
            changed = True
        if existing.active_recipe != "standard_grant_role":
            existing.active_recipe = "standard_grant_role"
            changed = True
        if not existing.enabled:
            existing.enabled = True
            changed = True
        if changed:
            await session.commit()
            await session.refresh(existing)
        return existing

    app = TargetApplication(
        app_key=PAYROLL_APP_KEY,
        display_name="Payroll Management App",
        runtime_type=RuntimeType.DESKTOP_FLA_UI.value,
        required_capability="desktop_fla_ui",
        allowed_actions=[Action.DISABLE.value, Action.GRANT.value, Action.REMOVE.value],
        active_recipe="standard_grant_role",
        config=config,
        enabled=True,
    )
    session.add(app)
    await session.commit()
    await session.refresh(app)
    return app
