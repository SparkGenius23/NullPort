from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.base import utcnow
from app.db.models import ServiceNowTicket, ServiceNowTicketEvent
from app.services.exceptions import ConflictError, NotFoundError, UpstreamError


@dataclass(frozen=True)
class ServiceNowRuntimeConfig:
    instance_url: str
    username: str
    password: str
    table: str
    assignment_query: str
    limit: int


def get_runtime_config(settings: Settings | None = None) -> ServiceNowRuntimeConfig:
    settings = settings or get_settings()
    load_legacy_env_files()
    instance_url = _setting_or_env(
        settings,
        "servicenow_instance_url",
        "AAP_SERVICENOW_INSTANCE_URL",
        "SN_INSTANCE",
        "SERVICENOW_INSTANCE",
    )
    username = _setting_or_env(
        settings,
        "servicenow_username",
        "AAP_SERVICENOW_USERNAME",
        "SN_USER",
        "SERVICENOW_USER",
    )
    password = _setting_or_env(
        settings,
        "servicenow_password",
        "AAP_SERVICENOW_PASSWORD",
        "SN_PASS",
        "SERVICENOW_PASS",
    )
    table = _setting_or_env(settings, "servicenow_table", "AAP_SERVICENOW_TABLE")
    assignment_query = _setting_or_env(
        settings,
        "servicenow_assignment_query",
        "AAP_SERVICENOW_ASSIGNMENT_QUERY",
    )
    limit = int(
        _setting_or_env(
            settings,
            "servicenow_limit",
            "AAP_SERVICENOW_LIMIT",
        )
    )
    if not instance_url:
        raise ConflictError("AAP_SERVICENOW_INSTANCE_URL is not configured")
    if not username or not password:
        raise ConflictError("ServiceNow username/password are required")

    return ServiceNowRuntimeConfig(
        instance_url=normalize_instance(instance_url),
        username=username,
        password=password,
        table=table,
        assignment_query=assignment_query,
        limit=limit,
    )


def connection_summary(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    load_legacy_env_files()
    instance_url = _setting_or_env(
        settings,
        "servicenow_instance_url",
        "AAP_SERVICENOW_INSTANCE_URL",
        "SN_INSTANCE",
        "SERVICENOW_INSTANCE",
    )
    username = _setting_or_env(
        settings,
        "servicenow_username",
        "AAP_SERVICENOW_USERNAME",
        "SN_USER",
        "SERVICENOW_USER",
    )
    password = _setting_or_env(
        settings,
        "servicenow_password",
        "AAP_SERVICENOW_PASSWORD",
        "SN_PASS",
        "SERVICENOW_PASS",
    )
    table = _setting_or_env(settings, "servicenow_table", "AAP_SERVICENOW_TABLE")
    assignment_query = _setting_or_env(
        settings,
        "servicenow_assignment_query",
        "AAP_SERVICENOW_ASSIGNMENT_QUERY",
    )
    limit = int(
        _setting_or_env(
            settings,
            "servicenow_limit",
            "AAP_SERVICENOW_LIMIT",
        )
    )
    return {
        "configured": bool(
            instance_url
            and username
            and password
        ),
        "instance_url": normalize_instance(instance_url) if instance_url else "",
        "table": table,
        "assignment_query": assignment_query,
        "limit": limit,
        "username_configured": bool(username),
    }


async def test_connection(settings: Settings | None = None) -> dict[str, Any]:
    cfg = get_runtime_config(settings)
    records = await _fetch_records(cfg, limit=1)
    return {
        "ok": True,
        "message": f"Connected to {cfg.instance_url}; table {cfg.table} returned {len(records)} record(s).",
        "records_seen": len(records),
    }


async def sync_tickets(session: AsyncSession, settings: Settings | None = None) -> dict[str, Any]:
    cfg = get_runtime_config(settings)
    records = await _fetch_records(cfg, limit=cfg.limit)
    created = 0
    updated = 0

    for record in records:
        number = _field(record, "number")
        if not number:
            continue
        sys_id = _field(record, "sys_id")

        result = await session.execute(select(ServiceNowTicket).where(ServiceNowTicket.number == number))
        ticket = result.scalar_one_or_none()
        if ticket is None:
            created += 1
            ticket = ServiceNowTicket(number=number, sys_id=sys_id, table_name=cfg.table)
            session.add(ticket)
            await session.flush()
            session.add(
                ServiceNowTicketEvent(
                    ticket_id=ticket.id,
                    event_type="discovered",
                    message="ticket discovered from ServiceNow polling",
                    payload={"source": "servicenow"},
                )
            )
        else:
            updated += 1

        ticket.sys_id = sys_id or ticket.sys_id
        ticket.table_name = cfg.table
        ticket.requestor = _field(record, "requested_for") or _field(record, "opened_by")
        ticket.short_description = _field(record, "short_description")
        ticket.state = _field(record, "state")
        ticket.assignment_group = _field(record, "assignment_group")
        ticket.raw = record
        ticket.status = "synced"
        ticket.last_seen_at = utcnow()

        session.add(
            ServiceNowTicketEvent(
                ticket_id=ticket.id,
                event_type="synced",
                message="ticket snapshot refreshed from ServiceNow",
                payload={
                    "state": ticket.state,
                    "assignment_group": ticket.assignment_group,
                    "short_description": ticket.short_description,
                },
            )
        )

    await session.commit()
    return {
        "ok": True,
        "fetched": len(records),
        "created": created,
        "updated": updated,
        "message": f"Fetched {len(records)} ServiceNow ticket(s).",
    }


async def list_tickets(session: AsyncSession, limit: int = 100) -> list[ServiceNowTicket]:
    result = await session.execute(
        select(ServiceNowTicket).order_by(ServiceNowTicket.last_seen_at.desc()).limit(limit)
    )
    return list(result.scalars())


async def get_ticket(session: AsyncSession, ticket_id: str) -> ServiceNowTicket:
    ticket = await session.get(ServiceNowTicket, ticket_id)
    if not ticket:
        raise NotFoundError(f"ServiceNow ticket '{ticket_id}' not found")
    return ticket


async def list_ticket_events(session: AsyncSession, ticket_id: str) -> list[ServiceNowTicketEvent]:
    await get_ticket(session, ticket_id)
    result = await session.execute(
        select(ServiceNowTicketEvent)
        .where(ServiceNowTicketEvent.ticket_id == ticket_id)
        .order_by(ServiceNowTicketEvent.created_at)
    )
    return list(result.scalars())


async def _fetch_records(cfg: ServiceNowRuntimeConfig, *, limit: int) -> list[dict[str, Any]]:
    url = f"{cfg.instance_url}/api/now/table/{cfg.table}"
    params = {
        "sysparm_query": cfg.assignment_query,
        "sysparm_limit": str(limit),
        "sysparm_display_value": "all",
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            response = await client.get(url, params=params, auth=(cfg.username, cfg.password))
            response.raise_for_status()
            body = response.json()
        except httpx.TimeoutException as exc:
            raise UpstreamError("ServiceNow request timed out. Check the instance URL, network path, and PDI state.") from exc
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            reason = exc.response.reason_phrase
            raise UpstreamError(f"ServiceNow returned HTTP {status} {reason}. Check credentials, table, and assignment query.") from exc
        except httpx.RequestError as exc:
            raise UpstreamError(f"ServiceNow request failed: {exc.__class__.__name__}. Check network connectivity and instance URL.") from exc
        except ValueError as exc:
            raise UpstreamError("ServiceNow returned a response that was not valid JSON.") from exc
    result = body.get("result", [])
    if not isinstance(result, list):
        raise ConflictError("ServiceNow table API returned an unexpected response")
    return [row for row in result if isinstance(row, dict)]


def _field(record: dict[str, Any], name: str) -> str:
    value = record.get(name, "")
    if isinstance(value, dict):
        return str(value.get("display_value") or value.get("value") or "")
    return str(value or "")


def normalize_instance(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        value = f"https://{value}"
    parsed = urlparse(value)
    if not parsed.netloc:
        raise ConflictError(f"invalid ServiceNow instance URL: {value!r}")
    return value


def _setting_or_env(settings: Settings, field_name: str, *env_names: str) -> str:
    value = getattr(settings, field_name)
    if field_name in settings.model_fields_set and value not in ("", None):
        return str(value)
    for env_name in env_names:
        env_value = os.environ.get(env_name)
        if env_value not in ("", None):
            return env_value
    return str(value or "")


def load_legacy_env_files() -> None:
    candidates = [
        Path.cwd() / ".env",
        Path.cwd().parent / ".env",
        Path.cwd().parent.parent / ".env",
        Path(__file__).resolve().parents[4] / ".env",
    ]
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen or not resolved.exists():
            continue
        seen.add(resolved)
        for raw_line in resolved.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key:
                os.environ.setdefault(key, parse_env_value(value))


def parse_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value
