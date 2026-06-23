#!/usr/bin/env python3
"""Small ServiceNow PDI helper CLI for the IAM POC.

Credentials are read from .env files and environment variables by default:

  SN_INSTANCE=dev376881.service-now.com
  SN_USER=admin
  SN_PASS=...

The backend-style names are also supported:

  AAP_SERVICENOW_INSTANCE_URL=https://dev376881.service-now.com
  AAP_SERVICENOW_USERNAME=admin
  AAP_SERVICENOW_PASSWORD=...

If SN_PASS is not set, the CLI prompts for it. Avoid passing passwords on the
command line because they can be captured in shell history/process listings.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import io
import json
import mimetypes
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from xml.sax.saxutils import escape
import zipfile

import requests


DEFAULT_QUERY = "short_descriptionLIKEIAM POC^ORDERBYDESCsys_created_on"
DEFAULT_FIELDS = "number,sys_id,short_description,state,active,sys_created_on"
DEFAULT_TIMEOUT_SECONDS = 90.0
DEFAULT_LOCAL_BACKEND_URL = "http://127.0.0.1:8000/api/v1"
DEFAULT_WINDOWS_BACKEND_URL = "http://192.168.122.1:8000/api/v1"
DEFAULT_WINDOWS_AGENT_NAME = "payroll-bot-01"
DEFAULT_WINDOWS_AGENT_HOSTNAME = "win-vm-01"
DEFAULT_WINDOWS_SHARE_ROOT = "Z:\\"
DEFAULT_WINDOWS_AGENT_CAPABILITIES = ["desktop_fla_ui"]
DEFAULT_WINDOWS_AGENT_APP_KEYS = ["payroll_management"]
DEFAULT_WINDOWS_AGENT_RECIPE_KEYS = [
    "standard_grant_role",
    "standard_remove_role",
    "elevated_grant_payroll_admin_confirm",
    "disable_account_confirm",
]
PAYROLL_DEMO_QUERY = "short_descriptionLIKEIAM POC^short_descriptionLIKEapp=payroll_management^ORDERBYDESCsys_created_on"
MAINFRAME_DEMO_QUERY = "short_descriptionLIKEIAM POC^short_descriptionLIKEapp=mainframe_racf_demo^ORDERBYDESCsys_created_on"
PAYROLL_DEMO_FIELDS = "number,sys_id,short_description,state,active,sys_created_on"
PAYROLL_REQUEST_COLUMNS = [
    "app",
    "employee",
    "email",
    "department",
    "manager",
    "action",
    "role",
    "target_bot",
    "requested_by",
    "scenario",
]
PAYROLL_SCENARIOS = {
    "standard-grant": {
        "action": "grant",
        "role": "Payroll Viewer",
        "preferred_employee": "E1007",
        "description": "Grant Payroll Viewer to an active human who does not have it.",
    },
    "standard-remove": {
        "action": "remove",
        "role": "Payroll Viewer",
        "preferred_employee": "E1008",
        "description": "Remove Payroll Viewer from an active human who has it.",
    },
    "elevated-admin-grant": {
        "action": "grant",
        "role": "Payroll Admin",
        "preferred_employee": "E1018",
        "description": "Grant Payroll Admin to an active human; bot must type CONFIRM.",
    },
    "disable-account": {
        "action": "disable",
        "role": "",
        "preferred_employee": "E1010",
        "description": "Disable an active human account; bot must type CONFIRM.",
    },
}
MAINFRAME_REQUEST_COLUMNS = [
    "app",
    "mainframe_user",
    "action",
    "group",
    "target_bot",
    "requested_by",
    "scenario",
]
MAINFRAME_SCENARIOS = {
    "grant-group": {
        "action": "grant",
        "group": "PAYROLL",
        "preferred_user": "ZZZ1009",
        "description": "Grant PAYROLL group access to a TK4/RAKF demo user.",
    },
    "revoke-group": {
        "action": "remove",
        "group": "PAYROLL",
        "preferred_user": "ZZZ1008",
        "description": "Remove PAYROLL group access from a TK4/RAKF demo user.",
    },
}
SYS_ID_RE = re.compile(r"^[0-9a-f]{32}$", re.IGNORECASE)


class ServiceNowCliError(RuntimeError):
    pass


def parse_env_value(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1]
    return value


def load_env_file(path: Path, *, required: bool = False) -> None:
    """Load simple KEY=VALUE entries from a .env file into os.environ.

    Existing environment variables win. This intentionally avoids logging values
    because the file contains credentials.
    """
    if not path.exists():
        if required:
            raise ServiceNowCliError(f"env file not found: {path}")
        return
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            raise ServiceNowCliError(f"{path}:{line_number}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            raise ServiceNowCliError(f"{path}:{line_number}: empty env key")
        os.environ.setdefault(key, parse_env_value(value))


def load_default_env(args: argparse.Namespace) -> None:
    if args.env_file:
        load_env_file(Path(args.env_file), required=True)
        return

    script_root = Path(__file__).resolve().parents[1]
    candidates = [
        Path.cwd() / ".env",
        Path.cwd() / "backend" / ".env",
        Path.cwd().parent / ".env",
        Path.cwd().parent.parent / ".env",
        script_root / ".env",
        script_root / "backend" / ".env",
        script_root.parent / ".env",
    ]
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        load_env_file(resolved)


def normalize_instance(value: str) -> str:
    if not value:
        raise ServiceNowCliError(
            "missing instance; set SN_INSTANCE/AAP_SERVICENOW_INSTANCE_URL "
            "or pass --instance devXXXXX.service-now.com"
        )
    value = value.strip().rstrip("/")
    if not value.startswith(("http://", "https://")):
        value = f"https://{value}"
    parsed = urlparse(value)
    if not parsed.netloc:
        raise ServiceNowCliError(f"invalid ServiceNow instance URL: {value!r}")
    return value


def compact_json(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=True)


def discover_payroll_seed_csv(explicit_path: str | None = None) -> Path:
    if explicit_path:
        path = Path(explicit_path)
        if not path.is_file():
            raise ServiceNowCliError(f"payroll data file not found: {path}")
        return path

    candidates = [
        Path.cwd() / "access-automation-platform" / "samples" / "windows-desktop" / "payroll-users.seed.csv",
        Path.cwd() / "samples" / "windows-desktop" / "payroll-users.seed.csv",
        Path(__file__).resolve().parents[1] / "access-automation-platform" / "samples" / "windows-desktop" / "payroll-users.seed.csv",
        Path(__file__).resolve().parents[1] / "desktop-demo" / "payroll-users.seed.csv",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ServiceNowCliError("could not find payroll-users.seed.csv; pass --data-file")


def load_payroll_users(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row["roles_list"] = [
            role.strip()
            for role in str(row.get("roles", "")).split(";")
            if role.strip()
        ]
    return rows


def pick_payroll_user(users: list[dict[str, Any]], scenario: str) -> dict[str, Any]:
    scenario_def = PAYROLL_SCENARIOS[scenario]
    role = scenario_def["role"]

    def is_active_human(user: dict[str, Any]) -> bool:
        return (
            str(user.get("status", "")).lower() == "active"
            and str(user.get("account_type", "")).lower() == "human"
        )

    def has_role(user: dict[str, Any], candidate: str) -> bool:
        return candidate.lower() in {role_name.lower() for role_name in user.get("roles_list", [])}

    predicates = {
        "standard-grant": lambda user: is_active_human(user) and not has_role(user, role),
        "standard-remove": lambda user: is_active_human(user) and has_role(user, role),
        "elevated-admin-grant": lambda user: is_active_human(user) and not has_role(user, role),
        "disable-account": lambda user: is_active_human(user) and not has_role(user, "Payroll Admin"),
    }
    preferred = str(scenario_def.get("preferred_employee", "")).lower()
    if preferred:
        for user in users:
            if str(user.get("employee_id", "")).lower() == preferred and predicates[scenario](user):
                return user

    for user in users:
        if predicates[scenario](user):
            return user
    raise ServiceNowCliError(f"no payroll seed user matches scenario {scenario!r}")


def payroll_suggestions(data_file: str | None = None) -> list[dict[str, str]]:
    path = discover_payroll_seed_csv(data_file)
    users = load_payroll_users(path)
    suggestions: list[dict[str, str]] = []
    for scenario, scenario_def in PAYROLL_SCENARIOS.items():
        user = pick_payroll_user(users, scenario)
        suggestions.append(
            {
                "scenario": scenario,
                "employee": str(user["employee_id"]),
                "email": str(user["email"]),
                "action": str(scenario_def["action"]),
                "role": str(scenario_def["role"]),
                "description": str(scenario_def["description"]),
                "data_file": str(path),
            }
        )
    return suggestions


def discover_mainframe_seed_csv(explicit_path: str | None = None) -> Path:
    if explicit_path:
        path = Path(explicit_path)
        if not path.is_file():
            raise ServiceNowCliError(f"mainframe data file not found: {path}")
        return path

    candidates = [
        Path.cwd() / "access-automation-platform" / "samples" / "mainframe" / "mainframe-users.seed.csv",
        Path.cwd() / "samples" / "mainframe" / "mainframe-users.seed.csv",
        Path(__file__).resolve().parents[1] / "samples" / "mainframe" / "mainframe-users.seed.csv",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ServiceNowCliError("could not find mainframe-users.seed.csv; pass --data-file")


def load_mainframe_users(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        row["groups_list"] = [
            group.strip()
            for group in str(row.get("groups", "")).split(";")
            if group.strip()
        ]
    return rows


def pick_mainframe_user(users: list[dict[str, Any]], scenario: str) -> dict[str, Any]:
    scenario_def = MAINFRAME_SCENARIOS[scenario]
    group = scenario_def["group"]

    def has_group(user: dict[str, Any], candidate: str) -> bool:
        return candidate.lower() in {group_name.lower() for group_name in user.get("groups_list", [])}

    predicates = {
        "grant-group": lambda user: not has_group(user, group),
        "revoke-group": lambda user: has_group(user, group),
    }
    preferred = str(scenario_def.get("preferred_user", "")).lower()
    if preferred:
        for user in users:
            if str(user.get("mainframe_user", "")).lower() == preferred and predicates[scenario](user):
                return user

    for user in users:
        if predicates[scenario](user):
            return user
    raise ServiceNowCliError(f"no mainframe seed user matches scenario {scenario!r}")


def mainframe_suggestions(data_file: str | None = None) -> list[dict[str, str]]:
    path = discover_mainframe_seed_csv(data_file)
    users = load_mainframe_users(path)
    suggestions: list[dict[str, str]] = []
    for scenario, scenario_def in MAINFRAME_SCENARIOS.items():
        user = pick_mainframe_user(users, scenario)
        suggestions.append(
            {
                "scenario": scenario,
                "mainframe_user": str(user["mainframe_user"]),
                "action": str(scenario_def["action"]),
                "group": str(scenario_def["group"]),
                "description": str(scenario_def["description"]),
                "data_file": str(path),
            }
        )
    return suggestions


def response_error(resp: requests.Response) -> ServiceNowCliError:
    body = resp.text[:1000].replace("\n", " ")
    return ServiceNowCliError(f"HTTP {resp.status_code} {resp.reason}: {body}")


class ServiceNowClient:
    def __init__(self, instance: str, username: str, password: str, timeout: float) -> None:
        self.instance = normalize_instance(instance)
        self.auth = (username, password)
        self.timeout = timeout
        self.session = requests.Session()

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        raw: bool = False,
    ) -> Any:
        request_headers = {"Accept": "application/json"}
        if json_body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)

        resp = self.session.request(
            method,
            f"{self.instance}{path}",
            params=params,
            json=json_body,
            data=data,
            headers=request_headers,
            auth=self.auth,
            timeout=self.timeout,
        )
        if resp.status_code >= 400:
            raise response_error(resp)
        if raw:
            return resp.content
        if not resp.content:
            return {}
        return resp.json()

    def list_records(self, table: str, query: str, limit: int, fields: str | None) -> dict:
        params: dict[str, Any] = {
            "sysparm_query": query,
            "sysparm_limit": limit,
        }
        if fields:
            params["sysparm_fields"] = fields
        return self.request("GET", f"/api/now/table/{table}", params=params)

    def get_record(self, table: str, sys_id: str, fields: str | None) -> dict:
        params = {"sysparm_fields": fields} if fields else None
        return self.request("GET", f"/api/now/table/{table}/{sys_id}", params=params)

    def resolve_record_ref(self, table: str, record_ref: str) -> str:
        """Return sys_id for either a ServiceNow sys_id or display number.

        Attachment and PATCH endpoints require the internal sys_id. Humans usually
        have the visible ticket number, so resolve numbers through Table API.
        """
        if SYS_ID_RE.fullmatch(record_ref):
            return record_ref
        data = self.list_records(table, f"number={record_ref}", 2, "number,sys_id")
        records = data.get("result", [])
        if not records:
            raise ServiceNowCliError(
                f"could not find {table} record number {record_ref!r}; "
                "pass the 32-char sys_id or confirm --table is correct"
            )
        if len(records) > 1:
            raise ServiceNowCliError(
                f"multiple {table} records matched number {record_ref!r}; use sys_id"
            )
        sys_id = records[0].get("sys_id")
        if not sys_id:
            raise ServiceNowCliError(f"{table} record {record_ref!r} had no sys_id")
        return sys_id

    def create_incident(self, payload: dict[str, Any]) -> dict:
        return self.request("POST", "/api/now/table/incident", json_body=payload)

    def delete_record(self, table: str, sys_id: str) -> dict:
        return self.request("DELETE", f"/api/now/table/{table}/{sys_id}")

    def current_user_sys_id(self) -> str:
        data = self.request(
            "GET",
            "/api/now/table/sys_user",
            params={
                "sysparm_query": f"user_name={self.auth[0]}",
                "sysparm_limit": 1,
                "sysparm_fields": "sys_id,user_name,name",
            },
        )
        records = data.get("result", [])
        return records[0].get("sys_id", "") if records else ""

    def patch_record(self, table: str, sys_id: str, payload: dict[str, Any]) -> dict:
        return self.request("PATCH", f"/api/now/table/{table}/{sys_id}", json_body=payload)

    def list_attachments(self, table: str, sys_id: str, limit: int) -> dict:
        return self.request(
            "GET",
            "/api/now/attachment",
            params={
                "sysparm_query": f"table_name={table}^table_sys_id={sys_id}",
                "sysparm_limit": limit,
            },
        )

    def upload_attachment(
        self,
        table: str,
        sys_id: str,
        file_path: Path,
        file_name: str | None = None,
    ) -> dict:
        if not file_path.is_file():
            raise ServiceNowCliError(f"file not found: {file_path}")
        upload_name = file_name or file_path.name
        return self.upload_attachment_bytes(table, sys_id, upload_name, file_path.read_bytes())

    def upload_attachment_bytes(
        self,
        table: str,
        sys_id: str,
        file_name: str,
        content: bytes,
    ) -> dict:
        content_type = (
            mimetypes.guess_type(file_name)[0]
            or "application/octet-stream"
        )
        return self.request(
            "POST",
            "/api/now/attachment/file",
            params={
                "table_name": table,
                "table_sys_id": sys_id,
                "file_name": file_name,
            },
            headers={"Content-Type": content_type},
            data=content,
        )

    def download_attachment(self, attachment_sys_id: str) -> bytes:
        return self.request(
            "GET",
            f"/api/now/attachment/{attachment_sys_id}/file",
            headers={"Accept": "*/*"},
            raw=True,
        )


def build_client(args: argparse.Namespace) -> ServiceNowClient:
    load_default_env(args)
    instance = (
        args.instance
        or os.environ.get("SN_INSTANCE")
        or os.environ.get("AAP_SERVICENOW_INSTANCE_URL")
        or os.environ.get("SERVICENOW_INSTANCE")
    )
    username = (
        args.user
        or os.environ.get("SN_USER")
        or os.environ.get("AAP_SERVICENOW_USERNAME")
        or os.environ.get("SERVICENOW_USER")
    )
    password = os.environ.get(args.password_env) if args.password_env else None
    password = (
        password
        or os.environ.get("SN_PASS")
        or os.environ.get("AAP_SERVICENOW_PASSWORD")
        or os.environ.get("SERVICENOW_PASS")
    )

    if not username:
        raise ServiceNowCliError("missing username; set SN_USER/AAP_SERVICENOW_USERNAME or pass --user")
    if not password:
        password = getpass.getpass(f"Password for {username}: ")
    return ServiceNowClient(instance or "", username, password, args.timeout)


def normalize_backend_url(value: str) -> str:
    value = value.strip().rstrip("/")
    if not value:
        raise ServiceNowCliError("backend URL cannot be empty")
    if not value.startswith(("http://", "https://")):
        value = f"http://{value}"
    parsed = urlparse(value)
    if not parsed.netloc:
        raise ServiceNowCliError(f"invalid backend URL: {value!r}")
    if not parsed.path.rstrip("/").endswith("/api/v1"):
        value = f"{value}/api/v1"
    return value.rstrip("/")


def powershell_quote(value: str) -> str:
    return '"' + value.replace("`", "``").replace('"', '`"') + '"'


def windows_join(root: str, child: str) -> str:
    root = root.rstrip("\\/")
    child = child.lstrip("\\/")
    return f"{root}\\{child}"


def build_windows_agent_command(
    *,
    token: str,
    windows_backend_url: str,
    share_root: str,
    continuous: bool,
) -> str:
    script_path = windows_join(
        share_root,
        "access-automation-platform\\scripts\\windows\\run-desktop-mvp.ps1",
    )
    lines = [
        f"powershell -ExecutionPolicy Bypass -File {powershell_quote(script_path)} `",
        f"  -AgentToken {powershell_quote(token)} `",
        f"  -BackendUrl {powershell_quote(windows_backend_url)} `",
        f"  -ShareRoot {powershell_quote(share_root)}",
    ]
    if continuous:
        lines[-1] = f"{lines[-1]} `"
        lines.append("  -Continuous")
    return "\n".join(lines)


def issue_agent_command_token(args: argparse.Namespace) -> dict[str, Any]:
    load_default_env(args)
    backend_url = normalize_backend_url(
        args.backend_url
        or os.environ.get("AAP_BACKEND_URL")
        or os.environ.get("BACKEND_URL")
        or DEFAULT_LOCAL_BACKEND_URL
    )
    windows_backend_url = normalize_backend_url(args.windows_backend_url)
    capabilities = args.capability or DEFAULT_WINDOWS_AGENT_CAPABILITIES
    app_keys = args.app_key or DEFAULT_WINDOWS_AGENT_APP_KEYS
    recipe_keys = args.recipe_key or DEFAULT_WINDOWS_AGENT_RECIPE_KEYS
    payload = {
        "name": args.agent_name,
        "hostname": args.hostname,
        "os": args.os_name,
        "version": args.version,
        "capabilities": capabilities,
        "supported_app_keys": app_keys,
        "supported_recipe_keys": recipe_keys,
    }
    response = requests.post(
        f"{backend_url}/agents/ensure-token",
        json=payload,
        timeout=args.timeout,
    )
    if response.status_code >= 400:
        raise ServiceNowCliError(
            f"backend token request failed: HTTP {response.status_code} {response.text}"
        )
    body = response.json()
    token = body["token"]
    command = build_windows_agent_command(
        token=token,
        windows_backend_url=windows_backend_url,
        share_root=args.share_root,
        continuous=not args.once,
    )
    return {
        "backend_url": backend_url,
        "windows_backend_url": windows_backend_url,
        "share_root": args.share_root,
        "agent": body["agent"],
        "token": token,
        "command": command,
    }


def print_record_summary(records: list[dict[str, Any]]) -> None:
    if not records:
        print("No records found.")
        return
    for rec in records:
        print(
            f"{rec.get('number', '<no-number>')}  "
            f"sys_id={rec.get('sys_id', '<no-sys-id>')}  "
            f"state={rec.get('state', '')}  "
            f"active={rec.get('active', '')}  "
            f"{rec.get('short_description', '')}"
        )


def cmd_windows_agent_command(args: argparse.Namespace) -> None:
    result = issue_agent_command_token(args)
    if args.json:
        print(compact_json(result))
        return

    agent = result["agent"]
    print(f"Agent: {agent['name']} ({agent['id']})")
    print(f"Backend API used for token: {result['backend_url']}")
    print(f"Windows backend URL in command: {result['windows_backend_url']}")
    print()
    print("Token:")
    print(result["token"])
    print()
    print("PowerShell:")
    print(result["command"])


def cmd_ping(client: ServiceNowClient, args: argparse.Namespace) -> None:
    data = client.list_records(args.table, args.query, 1, args.fields)
    print("OK: ServiceNow API reachable")
    print_record_summary(data.get("result", []))


def cmd_list(client: ServiceNowClient, args: argparse.Namespace) -> None:
    data = client.list_records(args.table, args.query, args.limit, args.fields)
    if args.json:
        print(compact_json(data))
    else:
        print_record_summary(data.get("result", []))


def cmd_get(client: ServiceNowClient, args: argparse.Namespace) -> None:
    sys_id = client.resolve_record_ref(args.table, args.record)
    data = client.get_record(args.table, sys_id, args.fields)
    print(compact_json(data if args.json else data.get("result", data)))


def cmd_create_incident(client: ServiceNowClient, args: argparse.Namespace) -> None:
    payload: dict[str, Any] = {
        "short_description": args.short_description,
        "description": args.description,
        "category": args.category,
        "impact": args.impact,
        "urgency": args.urgency,
    }
    if args.caller_id:
        payload["caller_id"] = args.caller_id
    elif args.caller_self:
        caller_id = client.current_user_sys_id()
        if caller_id:
            payload["caller_id"] = caller_id
    payload.update(dict(field.split("=", 1) for field in args.field))
    data = client.create_incident(payload)
    result = data.get("result", {})
    if args.json:
        print(compact_json(data))
    else:
        print(f"Created incident {result.get('number')} sys_id={result.get('sys_id')}")


def build_payroll_ticket_context(args: argparse.Namespace, client: ServiceNowClient) -> dict[str, Any]:
    data_file = discover_payroll_seed_csv(args.data_file)
    users = load_payroll_users(data_file)
    scenario_def = PAYROLL_SCENARIOS[args.scenario]
    if args.employee:
        user = next(
            (
                row for row in users
                if str(row.get("employee_id", "")).lower() == args.employee.lower()
            ),
            None,
        )
        if user is None:
            raise ServiceNowCliError(f"employee {args.employee!r} not found in {data_file}")
    else:
        user = pick_payroll_user(users, args.scenario)

    action = (args.action or scenario_def["action"]).lower()
    role = args.role if args.role is not None else scenario_def["role"]
    if action in {"grant", "remove"} and not role:
        raise ServiceNowCliError("--role is required for grant/remove payroll tickets")
    email = args.email or str(user.get("email", ""))

    request_row = {
        "app": "payroll_management",
        "employee": str(user["employee_id"]),
        "email": email,
        "department": str(user.get("department", "")),
        "manager": str(user.get("manager", "")),
        "action": action,
        "role": str(role or ""),
        "target_bot": args.target_bot,
        "requested_by": args.requested_by,
        "scenario": args.scenario,
    }
    fields = [(key, request_row[key]) for key in PAYROLL_REQUEST_COLUMNS if request_row.get(key)]

    structured = "IAM POC | " + " | ".join(f"{key}={value}" for key, value in fields)
    description = "\n".join(
        [
            "IAM POC payroll automation request.",
            "The attached payroll-request workbook is the source of truth for the bot job.",
            f"scenario={args.scenario}",
            structured,
            f"requested_by={args.requested_by}",
            f"source_data={data_file}",
        ]
    )
    payload: dict[str, Any] = {
        "short_description": structured,
        "description": description,
        "category": args.category,
        "impact": args.impact,
        "urgency": args.urgency,
    }
    if args.caller_id:
        payload["caller_id"] = args.caller_id
    elif args.caller_self:
        caller_id = client.current_user_sys_id()
        if caller_id:
            payload["caller_id"] = caller_id
    payload.update(dict(field.split("=", 1) for field in args.field))
    return {
        "payload": payload,
        "request_row": request_row,
        "data_file": str(data_file),
        "user": user,
    }


def build_payroll_ticket_payload(args: argparse.Namespace, client: ServiceNowClient) -> dict[str, Any]:
    return build_payroll_ticket_context(args, client)["payload"]


def build_mainframe_ticket_context(args: argparse.Namespace, client: ServiceNowClient) -> dict[str, Any]:
    data_file = discover_mainframe_seed_csv(args.data_file)
    users = load_mainframe_users(data_file)
    scenario_def = MAINFRAME_SCENARIOS[args.scenario]
    if args.mainframe_user:
        user = next(
            (
                row for row in users
                if str(row.get("mainframe_user", "")).lower() == args.mainframe_user.lower()
            ),
            None,
        )
        if user is None:
            raise ServiceNowCliError(f"mainframe user {args.mainframe_user!r} not found in {data_file}")
    else:
        user = pick_mainframe_user(users, args.scenario)

    action = (args.action or scenario_def["action"]).lower()
    group = args.group if args.group is not None else scenario_def["group"]
    if action in {"grant", "remove"} and not group:
        raise ServiceNowCliError("--group is required for grant/remove mainframe tickets")

    request_row = {
        "app": "mainframe_racf_demo",
        "mainframe_user": str(user["mainframe_user"]),
        "action": action,
        "group": str(group or ""),
        "target_bot": args.target_bot,
        "requested_by": args.requested_by,
        "scenario": args.scenario,
    }
    fields = [(key, request_row[key]) for key in MAINFRAME_REQUEST_COLUMNS if request_row.get(key)]

    structured = "IAM POC | " + " | ".join(f"{key}={value}" for key, value in fields)
    description = "\n".join(
        [
            "IAM POC mainframe automation request.",
            "The attached mainframe-request workbook is the source of truth for the bot job.",
            f"scenario={args.scenario}",
            structured,
            f"requested_by={args.requested_by}",
            f"source_data={data_file}",
        ]
    )
    payload: dict[str, Any] = {
        "short_description": structured,
        "description": description,
        "category": args.category,
        "impact": args.impact,
        "urgency": args.urgency,
    }
    if args.caller_id:
        payload["caller_id"] = args.caller_id
    elif args.caller_self:
        caller_id = client.current_user_sys_id()
        if caller_id:
            payload["caller_id"] = caller_id
    payload.update(dict(field.split("=", 1) for field in args.field))
    return {
        "payload": payload,
        "request_row": request_row,
        "data_file": str(data_file),
        "user": user,
    }


def build_payroll_request_attachment(row: dict[str, str], attachment_format: str) -> tuple[str, bytes]:
    if attachment_format == "csv":
        return "payroll-request.csv", build_payroll_request_csv([row])
    if attachment_format == "xlsx":
        return "payroll-request.xlsx", build_payroll_request_xlsx([row])
    raise ServiceNowCliError(f"unsupported attachment format {attachment_format!r}")


def parse_structured_request_fields(text: str) -> dict[str, str]:
    best_fields: dict[str, str] = {}
    for line in text.splitlines():
        if "IAM POC | " not in line:
            continue
        _, structured = line.split("IAM POC | ", 1)
        fields: dict[str, str] = {}
        for part in structured.split(" | "):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            fields[key.strip()] = value.strip()
        if len(fields) > len(best_fields):
            best_fields = fields
    return best_fields


def payroll_request_row_from_incident(record: dict[str, Any]) -> dict[str, str]:
    fields = parse_structured_request_fields(
        "\n".join(
            [
                str(record.get("short_description") or ""),
                str(record.get("description") or ""),
            ]
        )
    )
    if fields.get("app") != "payroll_management":
        number = record.get("number") or record.get("sys_id") or "incident"
        raise ServiceNowCliError(f"{number} does not look like a payroll_management IAM POC ticket")
    missing = [key for key in ("employee", "action", "target_bot", "requested_by", "scenario") if not fields.get(key)]
    if missing:
        number = record.get("number") or record.get("sys_id") or "incident"
        raise ServiceNowCliError(f"{number} is missing structured payroll field(s): {', '.join(missing)}")
    return {key: str(fields.get(key, "")) for key in PAYROLL_REQUEST_COLUMNS}


def build_mainframe_request_attachment(row: dict[str, str], attachment_format: str) -> tuple[str, bytes]:
    if attachment_format == "csv":
        return "mainframe-request.csv", build_request_csv([row], MAINFRAME_REQUEST_COLUMNS)
    if attachment_format == "xlsx":
        return "mainframe-request.xlsx", build_request_xlsx([row], MAINFRAME_REQUEST_COLUMNS, "Mainframe Request")
    raise ServiceNowCliError(f"unsupported attachment format {attachment_format!r}")


def build_payroll_request_csv(rows: list[dict[str, str]]) -> bytes:
    return build_request_csv(rows, PAYROLL_REQUEST_COLUMNS)


def build_request_csv(rows: list[dict[str, str]], columns: list[str]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow({column: row.get(column, "") for column in columns})
    return buffer.getvalue().encode("utf-8")


def build_payroll_request_xlsx(rows: list[dict[str, str]]) -> bytes:
    return build_request_xlsx(rows, PAYROLL_REQUEST_COLUMNS, "Payroll Request")


def build_request_xlsx(rows: list[dict[str, str]], columns: list[str], sheet_name: str) -> bytes:
    sheet_rows = [columns]
    sheet_rows.extend([[row.get(column, "") for column in columns] for row in rows])
    row_xml: list[str] = []
    for row_index, values in enumerate(sheet_rows, start=1):
        cells: list[str] = []
        for column_index, value in enumerate(values, start=1):
            cell_ref = f"{xlsx_col(column_index)}{row_index}"
            cells.append(f'<c r="{cell_ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
        row_xml.append(f'<row r="{row_index}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml)}</sheetData>'
        "</worksheet>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    package_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as workbook:
        workbook.writestr("[Content_Types].xml", content_types_xml)
        workbook.writestr("_rels/.rels", package_rels_xml)
        workbook.writestr("xl/workbook.xml", workbook_xml)
        workbook.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        workbook.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buffer.getvalue()


def xlsx_col(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(ord("A") + remainder) + result
    return result


def cmd_create_payroll_ticket(client: ServiceNowClient, args: argparse.Namespace) -> None:
    context = build_payroll_ticket_context(args, client)
    payload = context["payload"]
    incident_data = client.create_incident(payload)
    result = incident_data.get("result", {})
    sys_id = result.get("sys_id")
    if not sys_id:
        raise ServiceNowCliError("ServiceNow create response did not include sys_id")

    attachment_name, attachment_content = build_payroll_request_attachment(
        context["request_row"],
        args.attachment_format,
    )
    attachment_data = client.upload_attachment_bytes(
        "incident",
        str(sys_id),
        attachment_name,
        attachment_content,
    )
    attachment = attachment_data.get("result", {})
    if args.json:
        print(
            compact_json(
                {
                    "incident": result,
                    "attachment": attachment,
                    "request": context["request_row"],
                    "source_data": context["data_file"],
                }
            )
        )
    else:
        print(f"Created payroll incident {result.get('number')} sys_id={result.get('sys_id')}")
        print(f"Uploaded request attachment {attachment.get('file_name', attachment_name)} sys_id={attachment.get('sys_id')}")
        print(payload["short_description"])


def cmd_repair_payroll_attachment(client: ServiceNowClient, args: argparse.Namespace) -> None:
    sys_id = client.resolve_record_ref("incident", args.record)
    record_data = client.get_record("incident", sys_id, "number,sys_id,short_description,description")
    record = record_data.get("result", {})
    request_row = payroll_request_row_from_incident(record)
    attachment_name, attachment_content = build_payroll_request_attachment(request_row, args.attachment_format)

    attachment_data = client.list_attachments("incident", sys_id, args.limit)
    existing = [
        attachment
        for attachment in attachment_data.get("result", [])
        if attachment.get("file_name") == attachment_name
    ]
    if existing and not args.force:
        result = {
            "incident": record,
            "attachment": existing[0],
            "request": request_row,
            "repaired": False,
            "message": f"{attachment_name} already exists; pass --force to upload another copy",
        }
        if args.json:
            print(compact_json(result))
        else:
            print(result["message"])
        return

    uploaded_data = client.upload_attachment_bytes(
        "incident",
        str(sys_id),
        attachment_name,
        attachment_content,
    )
    uploaded = uploaded_data.get("result", {})
    result = {
        "incident": record,
        "attachment": uploaded,
        "request": request_row,
        "repaired": True,
    }
    if args.json:
        print(compact_json(result))
        return
    print(
        f"Uploaded {uploaded.get('file_name', attachment_name)} to "
        f"{record.get('number', sys_id)} attachment_sys_id={uploaded.get('sys_id')}"
    )


def cmd_suggest_payroll_tickets(args: argparse.Namespace) -> None:
    suggestions = payroll_suggestions(args.data_file)
    if args.json:
        print(compact_json({"suggestions": suggestions}))
        return

    for item in suggestions:
        role = f" role={item['role']}" if item["role"] else ""
        print(
            f"{item['scenario']}: employee={item['employee']} email={item['email']} "
            f"action={item['action']}{role} - {item['description']}"
        )


def cmd_create_mainframe_ticket(client: ServiceNowClient, args: argparse.Namespace) -> None:
    context = build_mainframe_ticket_context(args, client)
    payload = context["payload"]
    incident_data = client.create_incident(payload)
    result = incident_data.get("result", {})
    sys_id = result.get("sys_id")
    if not sys_id:
        raise ServiceNowCliError("ServiceNow create response did not include sys_id")

    attachment_name, attachment_content = build_mainframe_request_attachment(
        context["request_row"],
        args.attachment_format,
    )
    attachment_data = client.upload_attachment_bytes(
        "incident",
        str(sys_id),
        attachment_name,
        attachment_content,
    )
    attachment = attachment_data.get("result", {})
    if args.json:
        print(
            compact_json(
                {
                    "incident": result,
                    "attachment": attachment,
                    "request": context["request_row"],
                    "source_data": context["data_file"],
                }
            )
        )
    else:
        print(f"Created mainframe incident {result.get('number')} sys_id={result.get('sys_id')}")
        print(f"Uploaded request attachment {attachment.get('file_name', attachment_name)} sys_id={attachment.get('sys_id')}")
        print(payload["short_description"])


def cmd_suggest_mainframe_tickets(args: argparse.Namespace) -> None:
    suggestions = mainframe_suggestions(args.data_file)
    if args.json:
        print(compact_json({"suggestions": suggestions}))
        return

    for item in suggestions:
        print(
            f"{item['scenario']}: mainframe_user={item['mainframe_user']} "
            f"action={item['action']} group={item['group']} - {item['description']}"
        )


def cmd_delete_poc_incidents(client: ServiceNowClient, args: argparse.Namespace) -> None:
    if not args.yes:
        raise ServiceNowCliError(
            "refusing to delete demo incidents without --yes; "
            "default scope is IAM POC payroll incidents only"
        )

    query = PAYROLL_DEMO_QUERY
    if args.scope == "mainframe":
        query = MAINFRAME_DEMO_QUERY
    elif args.scope == "all":
        query = "short_descriptionLIKEIAM POC^ORDERBYDESCsys_created_on"
    data = client.list_records("incident", query, args.limit, PAYROLL_DEMO_FIELDS)
    records = data.get("result", [])
    deleted: list[dict[str, Any]] = []
    for record in records:
        sys_id = record.get("sys_id")
        if not sys_id:
            continue
        client.delete_record("incident", sys_id)
        deleted.append(record)

    if args.json:
        print(compact_json({"query": query, "deleted": deleted, "count": len(deleted)}))
        return

    print(f"Deleted {len(deleted)} IAM POC {args.scope} incident(s).")
    for record in deleted:
        print(f"{record.get('number')}  sys_id={record.get('sys_id')}  {record.get('short_description', '')}")


def cmd_note(client: ServiceNowClient, args: argparse.Namespace) -> None:
    sys_id = client.resolve_record_ref(args.table, args.record)
    data = client.patch_record(args.table, sys_id, {"work_notes": args.note})
    if args.json:
        print(compact_json(data))
    else:
        print(f"Added work note to {args.table}/{sys_id}")


def cmd_patch(client: ServiceNowClient, args: argparse.Namespace) -> None:
    payload = dict(field.split("=", 1) for field in args.field)
    sys_id = client.resolve_record_ref(args.table, args.record)
    data = client.patch_record(args.table, sys_id, payload)
    if args.json:
        print(compact_json(data))
    else:
        print(f"Patched {args.table}/{sys_id}: {', '.join(payload)}")


def cmd_attach(client: ServiceNowClient, args: argparse.Namespace) -> None:
    sys_id = client.resolve_record_ref(args.table, args.record)
    data = client.upload_attachment(args.table, sys_id, Path(args.file), args.name)
    result = data.get("result", {})
    if args.json:
        print(compact_json(data))
    else:
        print(
            f"Uploaded {result.get('file_name')} "
            f"attachment_sys_id={result.get('sys_id')}"
        )


def cmd_attachments(client: ServiceNowClient, args: argparse.Namespace) -> None:
    sys_id = client.resolve_record_ref(args.table, args.record)
    data = client.list_attachments(args.table, sys_id, args.limit)
    if args.json:
        print(compact_json(data))
        return
    for att in data.get("result", []):
        print(
            f"{att.get('file_name')}  "
            f"sys_id={att.get('sys_id')}  "
            f"size={att.get('size_bytes', '')}"
        )


def cmd_download(client: ServiceNowClient, args: argparse.Namespace) -> None:
    content = client.download_attachment(args.attachment_sys_id)
    out = Path(args.output)
    out.write_bytes(content)
    print(f"Wrote {len(content)} bytes to {out}")


def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--instance", help="ServiceNow host or URL; defaults to SN_INSTANCE/AAP_SERVICENOW_INSTANCE_URL")
    parser.add_argument("--user", help="ServiceNow username; defaults to SN_USER/AAP_SERVICENOW_USERNAME")
    parser.add_argument("--env-file", help="Load credentials from this .env file")
    parser.add_argument(
        "--password-env",
        default="SN_PASS",
        help="env var containing password; defaults to SN_PASS; AAP_SERVICENOW_PASSWORD is also supported",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"HTTP timeout seconds; defaults to {DEFAULT_TIMEOUT_SECONDS:g} because PDI attachment calls can be slow",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ServiceNow PDI helper CLI")
    add_common(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    ping = sub.add_parser("ping", help="Test API connectivity")
    ping.add_argument("--table", default="incident")
    ping.add_argument("--query", default=DEFAULT_QUERY)
    ping.add_argument("--fields", default=DEFAULT_FIELDS)
    ping.set_defaults(func=cmd_ping)

    list_cmd = sub.add_parser("list", help="List records from a table")
    list_cmd.add_argument("--table", default="incident")
    list_cmd.add_argument("--query", default=DEFAULT_QUERY)
    list_cmd.add_argument("--limit", type=int, default=10)
    list_cmd.add_argument("--fields", default=DEFAULT_FIELDS)
    list_cmd.add_argument("--json", action="store_true")
    list_cmd.set_defaults(func=cmd_list)

    get_cmd = sub.add_parser("get", help="Get one record by sys_id or number")
    get_cmd.add_argument("record", help="32-char sys_id or ticket number, e.g. INC0010001")
    get_cmd.add_argument("--table", default="incident")
    get_cmd.add_argument("--fields", default=None)
    get_cmd.add_argument("--json", action="store_true")
    get_cmd.set_defaults(func=cmd_get)

    create = sub.add_parser("create-incident", help="Create a POC incident")
    create.add_argument(
        "--short-description",
        default="IAM POC - grant FINANCE_VIEW to E100",
    )
    create.add_argument(
        "--description",
        default="Non-connected app access request. Spreadsheet attached.",
    )
    create.add_argument("--category", default="inquiry")
    create.add_argument("--impact", default="3")
    create.add_argument("--urgency", default="3")
    create.add_argument(
        "--caller-self",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Set caller_id to the current API user; enabled by default",
    )
    create.add_argument("--caller-id", help="Explicit caller_id sys_id")
    create.add_argument(
        "--field",
        action="append",
        default=[],
        help="Additional field=value to include in the create payload",
    )
    create.add_argument("--json", action="store_true")
    create.set_defaults(func=cmd_create_incident)

    suggest_payroll = sub.add_parser("suggest-payroll-tickets", help="Suggest valid payroll demo tickets from the seed CSV")
    suggest_payroll.add_argument("--data-file", help="Override payroll-users.seed.csv path")
    suggest_payroll.add_argument("--json", action="store_true")
    suggest_payroll.set_defaults(func=cmd_suggest_payroll_tickets, no_client=True)

    suggest_mainframe = sub.add_parser("suggest-mainframe-tickets", help="Suggest valid mainframe demo tickets from the seed CSV")
    suggest_mainframe.add_argument("--data-file", help="Override mainframe-users.seed.csv path")
    suggest_mainframe.add_argument("--json", action="store_true")
    suggest_mainframe.set_defaults(func=cmd_suggest_mainframe_tickets, no_client=True)

    windows_agent = sub.add_parser(
        "windows-agent-command",
        help="Create or rotate a Windows bot token and print the PowerShell run command",
    )
    windows_agent.add_argument(
        "--backend-url",
        help=f"Backend API URL to call from this machine; defaults to AAP_BACKEND_URL or {DEFAULT_LOCAL_BACKEND_URL}",
    )
    windows_agent.add_argument(
        "--windows-backend-url",
        default=DEFAULT_WINDOWS_BACKEND_URL,
        help="Backend API URL that the Windows VM should use in the printed command",
    )
    windows_agent.add_argument("--share-root", default=DEFAULT_WINDOWS_SHARE_ROOT)
    windows_agent.add_argument("--agent-name", default=DEFAULT_WINDOWS_AGENT_NAME)
    windows_agent.add_argument("--hostname", default=DEFAULT_WINDOWS_AGENT_HOSTNAME)
    windows_agent.add_argument("--os", dest="os_name", default="windows")
    windows_agent.add_argument("--version", default="0.1.0")
    windows_agent.add_argument("--capability", action="append", help="Supported runtime capability; repeatable")
    windows_agent.add_argument("--app-key", action="append", help="Supported app key; repeatable")
    windows_agent.add_argument("--recipe-key", action="append", help="Supported recipe key; repeatable")
    windows_agent.add_argument("--once", action="store_true", help="Print command without -Continuous")
    windows_agent.add_argument("--json", action="store_true")
    windows_agent.set_defaults(func=cmd_windows_agent_command, no_client=True)

    payroll = sub.add_parser("create-payroll-ticket", help="Create an IAM POC payroll incident with a request workbook from demo data")
    payroll.add_argument(
        "--scenario",
        choices=sorted(PAYROLL_SCENARIOS),
        default="standard-grant",
        help="Demo scenario to create from payroll-users.seed.csv",
    )
    payroll.add_argument("--data-file", help="Override payroll-users.seed.csv path")
    payroll.add_argument("--employee", help="Optional employee override; normally resolved from --scenario")
    payroll.add_argument("--email", help="Optional email override; normally read from payroll seed data")
    payroll.add_argument("--action", choices=["grant", "remove", "disable"], help="Optional action override")
    payroll.add_argument("--role", help="Optional role override; normally read from --scenario")
    payroll.add_argument("--target-bot", default="payroll-bot-01")
    payroll.add_argument("--requested-by", default="IAM POC Demo")
    payroll.add_argument(
        "--attachment-format",
        choices=["xlsx", "csv"],
        default="xlsx",
        help="Request attachment format uploaded to the incident",
    )
    payroll.add_argument("--category", default="inquiry")
    payroll.add_argument("--impact", default="3")
    payroll.add_argument("--urgency", default="3")
    payroll.add_argument(
        "--caller-self",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Set caller_id to the current API user; enabled by default",
    )
    payroll.add_argument("--caller-id", help="Explicit caller_id sys_id")
    payroll.add_argument(
        "--field",
        action="append",
        default=[],
        help="Additional field=value to include in the create payload",
    )
    payroll.add_argument("--json", action="store_true")
    payroll.set_defaults(func=cmd_create_payroll_ticket)

    repair_payroll = sub.add_parser(
        "repair-payroll-attachment",
        help="Regenerate and upload a missing payroll request workbook for an IAM POC incident",
    )
    repair_payroll.add_argument("record", help="Incident number or sys_id, e.g. INC0010037")
    repair_payroll.add_argument(
        "--attachment-format",
        choices=["xlsx", "csv"],
        default="xlsx",
        help="Request attachment format uploaded to the incident",
    )
    repair_payroll.add_argument("--limit", type=int, default=20, help="Attachment list limit when checking for existing files")
    repair_payroll.add_argument("--force", action="store_true", help="Upload even if the request attachment already exists")
    repair_payroll.add_argument("--json", action="store_true")
    repair_payroll.set_defaults(func=cmd_repair_payroll_attachment)

    mainframe = sub.add_parser("create-mainframe-ticket", help="Create an IAM POC mainframe incident with a request workbook from demo data")
    mainframe.add_argument(
        "--scenario",
        choices=sorted(MAINFRAME_SCENARIOS),
        default="grant-group",
        help="Demo scenario to create from mainframe-users.seed.csv",
    )
    mainframe.add_argument("--data-file", help="Override mainframe-users.seed.csv path")
    mainframe.add_argument("--mainframe-user", help="Optional user override; normally resolved from --scenario")
    mainframe.add_argument("--action", choices=["grant", "remove"], help="Optional action override")
    mainframe.add_argument("--group", help="Optional RACF group override; normally read from --scenario")
    mainframe.add_argument("--target-bot", default="mainframe-bot-01")
    mainframe.add_argument("--requested-by", default="IAM POC Demo")
    mainframe.add_argument(
        "--attachment-format",
        choices=["xlsx", "csv"],
        default="xlsx",
        help="Request attachment format uploaded to the incident",
    )
    mainframe.add_argument("--category", default="inquiry")
    mainframe.add_argument("--impact", default="3")
    mainframe.add_argument("--urgency", default="3")
    mainframe.add_argument(
        "--caller-self",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Set caller_id to the current API user; enabled by default",
    )
    mainframe.add_argument("--caller-id", help="Explicit caller_id sys_id")
    mainframe.add_argument(
        "--field",
        action="append",
        default=[],
        help="Additional field=value to include in the create payload",
    )
    mainframe.add_argument("--json", action="store_true")
    mainframe.set_defaults(func=cmd_create_mainframe_ticket)

    delete_poc = sub.add_parser("delete-poc-incidents", help="Delete IAM POC demo incidents")
    delete_poc.add_argument("--yes", action="store_true", help="Required confirmation")
    delete_poc.add_argument(
        "--scope",
        choices=["payroll", "mainframe", "all"],
        default="payroll",
        help="Delete scope; defaults to payroll for backwards compatibility",
    )
    delete_poc.add_argument("--limit", type=int, default=50)
    delete_poc.add_argument("--json", action="store_true")
    delete_poc.set_defaults(func=cmd_delete_poc_incidents)

    note = sub.add_parser("note", help="Add a work note to a record")
    note.add_argument("record", help="32-char sys_id or ticket number, e.g. INC0010001")
    note.add_argument("note")
    note.add_argument("--table", default="incident")
    note.add_argument("--json", action="store_true")
    note.set_defaults(func=cmd_note)

    patch = sub.add_parser("patch", help="Patch arbitrary field=value pairs")
    patch.add_argument("record", help="32-char sys_id or ticket number, e.g. INC0010001")
    patch.add_argument("field", nargs="+")
    patch.add_argument("--table", default="incident")
    patch.add_argument("--json", action="store_true")
    patch.set_defaults(func=cmd_patch)

    attach = sub.add_parser("attach", help="Upload an attachment to a record")
    attach.add_argument("record", help="32-char sys_id or ticket number, e.g. INC0010001")
    attach.add_argument("file")
    attach.add_argument("--table", default="incident")
    attach.add_argument("--name", help="Override uploaded file name")
    attach.add_argument("--json", action="store_true")
    attach.set_defaults(func=cmd_attach)

    attachments = sub.add_parser("attachments", help="List record attachments")
    attachments.add_argument("record", help="32-char sys_id or ticket number, e.g. INC0010001")
    attachments.add_argument("--table", default="incident")
    attachments.add_argument("--limit", type=int, default=20)
    attachments.add_argument("--json", action="store_true")
    attachments.set_defaults(func=cmd_attachments)

    download = sub.add_parser("download", help="Download attachment by attachment sys_id")
    download.add_argument("attachment_sys_id")
    download.add_argument("--output", "-o", required=True)
    download.set_defaults(func=cmd_download)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "delete-poc-incidents" and not args.yes:
            raise ServiceNowCliError(
                "refusing to delete demo incidents without --yes; "
                "default scope is IAM POC payroll incidents only; pass --scope mainframe for mainframe cleanup"
            )
        if getattr(args, "no_client", False):
            args.func(args)
            return 0
        client = build_client(args)
        args.func(client, args)
    except (ServiceNowCliError, requests.RequestException, KeyboardInterrupt) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
