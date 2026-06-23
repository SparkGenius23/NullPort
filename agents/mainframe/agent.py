#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import os
import socket
import sys
import time
from typing import Any
from xml.sax.saxutils import escape

import requests


SUPPORTED_RECIPES = ["mf_racf_grant_user", "mf_racf_revoke_user"]
DEMO_RAKF_USERS = ["ZZZ1008", "ZZZ1009"]
DEMO_RAKF_ROWS = [
    ("ZZZ1008", "PAYROLL"),
    ("ZZZ1008", "USER"),
]


@dataclass(frozen=True)
class AgentOptions:
    backend_url: str
    agent_token: str
    agent_name: str
    tn3270_host: str
    tn3270_port: int
    tn3270_lu_name: str
    tn3270_device_type: str
    tn3270_enhanced: bool
    tn3270_ssl: bool
    terminal_driver: str
    recipe_mode: str
    login_mode: str
    poll_seconds: int
    claim_limit: int
    evidence_dir: Path
    hercules_console_url: str
    bootstrap_demo: bool
    lookup_command: str
    grant_command: str
    revoke_command: str
    login_command: str
    username: str
    password: str
    run_once: bool
    max_jobs: int

    @classmethod
    def from_environment(cls, run_once: bool, max_jobs: int) -> "AgentOptions":
        token = os.environ.get("AAP_AGENT_TOKEN", "")
        if not token:
            raise RuntimeError("AAP_AGENT_TOKEN is required")
        evidence_dir = Path(os.environ.get("AAP_MAINFRAME_EVIDENCE_DIR", "/tmp/aap-mainframe-evidence"))
        return cls(
            backend_url=os.environ.get("AAP_BACKEND_URL", "http://127.0.0.1:8000/api/v1").rstrip("/"),
            agent_token=token,
            agent_name=os.environ.get("AAP_AGENT_NAME", "mainframe-bot-01"),
            tn3270_host=os.environ.get("AAP_TN3270_HOST", "127.0.0.1"),
            tn3270_port=int(os.environ.get("AAP_TN3270_PORT", "3270")),
            tn3270_lu_name=os.environ.get("AAP_TN3270_LU_NAME", ""),
            tn3270_device_type=os.environ.get("AAP_TN3270_DEVICE_TYPE", "IBM-3278-2"),
            tn3270_enhanced=os.environ.get("AAP_TN3270_ENHANCED", "0").lower() in {"1", "true", "yes"},
            tn3270_ssl=os.environ.get("AAP_TN3270_SSL", "0").lower() in {"1", "true", "yes"},
            terminal_driver=os.environ.get("AAP_MAINFRAME_TERMINAL_DRIVER", "py3270").lower(),
            recipe_mode=os.environ.get("AAP_MAINFRAME_RECIPE_MODE", "tk4_rakf").lower(),
            login_mode=os.environ.get("AAP_TN3270_LOGIN_MODE", "tk4").lower(),
            poll_seconds=int(os.environ.get("AAP_POLL_SECONDS", "5")),
            claim_limit=1,
            evidence_dir=evidence_dir,
            hercules_console_url=os.environ.get(
                "AAP_HERCULES_CONSOLE_URL",
                "http://127.0.0.1:8038/cgi-bin/tasks/syslog",
            ),
            bootstrap_demo=os.environ.get("AAP_MAINFRAME_BOOTSTRAP_DEMO", "0").lower() in {"1", "true", "yes"},
            lookup_command=os.environ.get("AAP_MAINFRAME_LOOKUP_COMMAND", "LISTUSER {user}"),
            grant_command=os.environ.get("AAP_MAINFRAME_GRANT_COMMAND", "CONNECT {user} GROUP({group})"),
            revoke_command=os.environ.get("AAP_MAINFRAME_REVOKE_COMMAND", "REMOVE {user} GROUP({group})"),
            login_command=os.environ.get("AAP_TN3270_LOGIN_COMMAND", ""),
            username=os.environ.get("AAP_TN3270_USER", "HERC01"),
            password=os.environ.get("AAP_TN3270_PASSWORD", "CUL8TR"),
            run_once=run_once,
            max_jobs=max_jobs,
        )


@dataclass
class RecipeResult:
    status: str
    message: str
    before_present: bool
    after_present: bool
    evidence_ids: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


class BackendClient:
    def __init__(self, options: AgentOptions) -> None:
        self.base_url = options.backend_url
        self.session = requests.Session()
        self.session.headers.update({"X-Agent-Token": options.agent_token})

    def heartbeat(self) -> None:
        response = self.session.post(
            f"{self.base_url}/agent/heartbeat",
            json={
                "status": "online",
                "capabilities": ["mainframe_3270"],
                "supported_app_keys": ["mainframe_racf_demo"],
                "supported_recipe_keys": SUPPORTED_RECIPES,
                "details": {"process_id": os.getpid(), "runtime": "mainframe_3270"},
            },
            timeout=20,
        )
        response.raise_for_status()

    def claim_jobs(self, limit: int) -> list[dict[str, Any]]:
        response = self.session.post(f"{self.base_url}/agent/jobs/claim", json={"limit": limit}, timeout=30)
        response.raise_for_status()
        return list(response.json().get("jobs", []))

    def event(self, job_id: str, event_type: str, message: str, payload: dict[str, Any] | None = None) -> None:
        response = self.session.post(
            f"{self.base_url}/agent/jobs/{job_id}/events",
            json={"event_type": event_type, "message": message, "payload": payload or {}},
            timeout=20,
        )
        response.raise_for_status()

    def upload_evidence(self, job_id: str, path: Path, label: str) -> str:
        content_type = "image/svg+xml" if path.suffix.lower() == ".svg" else "text/plain"
        with path.open("rb") as handle:
            response = self.session.post(
                f"{self.base_url}/agent/jobs/{job_id}/evidence",
                params={"label": label},
                files={"file": (path.name, handle, content_type)},
                timeout=60,
            )
        response.raise_for_status()
        return str(response.json()["id"])

    def complete(self, job_id: str, result: RecipeResult) -> None:
        response = self.session.post(
            f"{self.base_url}/agent/jobs/{job_id}/complete",
            json={
                "status": result.status,
                "message": result.message,
                "before_state": {"entitlement_present": result.before_present},
                "after_state": {"entitlement_present": result.after_present},
                "raw": result.raw,
                "evidence_ids": result.evidence_ids,
            },
            timeout=30,
        )
        response.raise_for_status()

    def fail(self, job_id: str, status: str, message: str, raw: dict[str, Any] | None = None) -> None:
        response = self.session.post(
            f"{self.base_url}/agent/jobs/{job_id}/fail",
            json={"status": status, "message": message, "retry_after_seconds": 60, "raw": raw or {}},
            timeout=30,
        )
        response.raise_for_status()


class TnzTerminal:
    def __init__(self, options: AgentOptions) -> None:
        self.options = options
        self._ati: Any | None = None

    def connect(self) -> None:
        try:
            from tnz.ati import Ati
        except ImportError as exc:
            raise RuntimeError("tnz is not installed; run pip install -r agents/mainframe/requirements.txt") from exc

        os.environ.setdefault("SESSION_SSL", "1" if self.options.tn3270_ssl else "0")
        self._ati = Ati()
        self._ati.session24 = 1
        self._ati.maxwait = 20
        self._ati.maxlostwarn = 20
        self._ati.set("SESSION_HOST", self.options.tn3270_host)
        self._ati.set("SESSION_PORT", str(self.options.tn3270_port))
        self._ati.set("SESSION_TN_ENHANCED", self.options.tn3270_enhanced)
        if self.options.tn3270_device_type:
            self._ati.set("SESSION_DEVICE_TYPE", self.options.tn3270_device_type)
        if self.options.tn3270_lu_name:
            self._ati.set("SESSION_LU_NAME", self.options.tn3270_lu_name)
        rc = self._ati.set("SESSION", "AAPMAINFRAME")
        if rc not in (0, 1):
            raise RuntimeError(
                f"unable to establish TN3270 session to "
                f"{self.options.tn3270_host}:{self.options.tn3270_port}; rc={rc}"
            )
        self.wait_ready()

    def login(self) -> list[tuple[str, str]]:
        if self.options.login_command:
            self.send_command(self.options.login_command)
            return [("02-login", self.screen_text())]
        if self.options.username:
            self.send_command(self.options.username)
        if self.options.password:
            self.send_command(self.options.password)
        return [("02-login", self.screen_text())]

    def send_command(self, command: str) -> None:
        ati = self._require_ati()
        ati.send(command)
        ati.send("[enter]")
        self.wait_ready()

    def wait_ready(self) -> None:
        ati = self._require_ati()
        try:
            ati.wait(lambda: not bool(int(str(ati.keylock or "0"))))
        except Exception:
            # Some hosts do not expose a stable keylock state during early login.
            time.sleep(1)

    def screen_text(self) -> str:
        ati = self._require_ati()
        rows = int(getattr(ati, "maxrow", 24) or 24)
        cols = int(getattr(ati, "maxcol", 80) or 80)
        lines: list[str] = []
        for row in range(1, rows + 1):
            try:
                lines.append(str(ati.extract(cols, (row, 1))).rstrip())
            except Exception:
                break
        return "\n".join(lines).rstrip() or "<screen unavailable>"

    def is_locked(self) -> bool:
        ati = self._require_ati()
        try:
            return str(ati.keylock or "0") != "0"
        except Exception:
            return True

    def close(self) -> None:
        if self._ati is None:
            return
        try:
            self._ati.drop("SESSION")
        except Exception:
            pass
        finally:
            self._ati = None

    def _require_ati(self) -> Any:
        if self._ati is None:
            raise RuntimeError("TN3270 session is not connected")
        return self._ati


class Py3270Terminal:
    def __init__(self, options: AgentOptions) -> None:
        self.options = options
        self._emulator: Any | None = None

    def connect(self) -> None:
        try:
            from py3270 import Emulator
        except ImportError as exc:
            raise RuntimeError("py3270 is not installed; run pip install -r agents/mainframe/requirements.txt") from exc

        args = []
        model = normalize_3270_model(self.options.tn3270_device_type)
        if model:
            args.extend(["-model", model])
        self._emulator = Emulator(visible=False, timeout=10, args=args)
        host = f"{self.options.tn3270_host}:{self.options.tn3270_port}"
        if self.options.tn3270_lu_name:
            host = f"{self.options.tn3270_lu_name}@{host}"
        self._emulator.connect(host)
        time.sleep(0.5)

    def login(self) -> list[tuple[str, str]]:
        if self.options.login_command:
            captures = []
            for index, action in enumerate(split_actions(self.options.login_command), start=1):
                self._exec_action(action)
                captures.append((f"02-login-action-{index}", self.screen_text()))
            return captures

        if self.options.login_mode != "tk4":
            if self.options.username:
                self.send_command(self.options.username)
            if self.options.password:
                self.send_command(self.options.password)
            return [("02-login", self.screen_text())]

        if not self.options.username or not self.options.password:
            raise RuntimeError("AAP_TN3270_USER and AAP_TN3270_PASSWORD are required for TK4 logon")

        captures = []
        ready_screen = self._normalize_tk4_ready()
        if ready_screen:
            captures.append(("02-ready-existing-session", ready_screen))
            return captures

        self._exec_action("Clear()")
        captures.append(("02-logon-panel", self.screen_text()))
        self._send_string(self.options.username)
        captures.append(("03-enter-user", self.screen_text()))
        self._exec_action("Enter")
        captures.append(("04-password-prompt", self.screen_text()))
        self._send_string(self.options.password)
        self._exec_action("Enter")
        captures.append(("05-welcome", self.screen_text()))
        self._exec_action("Enter")
        captures.append(("06-fortune", self.screen_text()))
        self._exec_action("Enter")
        captures.append(("07-tso-menu", self.screen_text()))
        self._exec_action("PF(3)")
        ready_screen = self.screen_text()
        captures.append(("08-ready", ready_screen))
        if "READY" not in ready_screen.upper():
            if "IN USE" in ready_screen.upper():
                raise RuntimeError(
                    f"TK4 user {self.options.username} is already logged on; "
                    "start the agent with a clean terminal session or log off the stale session"
                )
            raise RuntimeError("TK4 logon did not reach the TSO READY prompt")
        return captures

    def send_command(self, command: str) -> None:
        self._clear_output_hold()
        self._send_string(command)
        self._exec_action("Enter")

    def wait_ready(self) -> None:
        time.sleep(0.5)

    def screen_text(self) -> str:
        emulator = self._require_emulator()
        command = emulator.exec_command(b"Ascii()")
        lines = [line.decode("utf-8", "replace").rstrip() for line in command.data]
        return "\n".join(lines).rstrip() or "<screen unavailable>"

    def is_locked(self) -> bool:
        emulator = self._require_emulator()
        try:
            return emulator.status.keyboard not in {b"U", None}
        except Exception:
            return False

    def close(self) -> None:
        if self._emulator is None:
            return
        try:
            if self.options.login_mode == "tk4":
                try:
                    self._logout_tk4()
                except Exception:
                    pass
            self._emulator.terminate()
        finally:
            self._emulator = None

    def _send_string(self, value: str) -> None:
        emulator = self._require_emulator()
        emulator.send_string(value)
        self.wait_ready()

    def _exec_action(self, action: str) -> None:
        emulator = self._require_emulator()
        emulator.exec_command(action.encode("ascii"))
        self.wait_ready()

    def _clear_output_hold(self) -> None:
        if self.screen_text().rstrip().endswith("***"):
            self._exec_action("Enter")

    def _normalize_tk4_ready(self) -> str:
        for _ in range(6):
            self._clear_output_hold()
            screen = self.screen_text()
            upper = screen.upper()
            if "READY" in upper:
                return screen
            if "LOGON ===>" in upper or "ENTER CURRENT PASSWORD" in upper or "ENTER LOGON OR LOGOFF" in upper:
                return ""
            if "ENTER SAVE OR END" in upper or "NOTHING SAVED" in upper:
                self._send_string("END")
                self._exec_action("Enter")
                continue
            if "TSO APPLICATIONS" in upper or "OPTION ===>" in upper or "REVIEW FRONT END" in upper or "COMMAND ===>" in upper:
                self._exec_action("PF(3)")
                continue
            if " EDIT" in upper or upper.rstrip().endswith("EDIT"):
                self._send_string("END")
                self._exec_action("Enter")
                continue
            self._exec_action("Enter")
        return ""

    def _logout_tk4(self) -> None:
        for _ in range(6):
            screen = self._normalize_tk4_ready()
            if screen:
                self.send_command("LOGOFF")
                return
            upper = self.screen_text().upper()
            if "LOGON ===>" in upper or "ENTER LOGON OR LOGOFF" in upper:
                return

    def _require_emulator(self) -> Any:
        if self._emulator is None:
            raise RuntimeError("TN3270 session is not connected")
        return self._emulator


Terminal = TnzTerminal | Py3270Terminal


class EvidenceRecorder:
    def __init__(self, root: Path, job_id: str) -> None:
        self.root = root / job_id
        self.root.mkdir(parents=True, exist_ok=True)
        self.transcript: list[str] = []
        self.files: list[tuple[str, Path]] = []

    def capture(self, label: str, screen: str) -> None:
        safe = safe_name(label)
        path = self.root / f"{safe}.svg"
        path.write_text(render_terminal_svg(screen, label), encoding="utf-8")
        self.files.append((label, path))
        self.transcript.append(f"\n## {label}\n{screen}\n")

    def write_transcript(self) -> tuple[str, Path]:
        path = self.root / "terminal-transcript.txt"
        path.write_text("\n".join(self.transcript).strip() + "\n", encoding="utf-8")
        return "transcript", path


def process_job(job: dict[str, Any], backend: BackendClient, terminal: Terminal, options: AgentOptions) -> None:
    job_id = str(job["id"])
    user = read_string(job.get("user_ref", {}), "employee_id")
    group = read_string(job.get("entitlement_ref", {}), "role")
    action = str(job.get("action", ""))
    recorder = EvidenceRecorder(options.evidence_dir, job_id)

    try:
        backend.event(job_id, "started", f"started mainframe {action} for {user}/{group}")
        terminal.connect()
        recorder.capture("01-connect", terminal.screen_text())

        for label, screen in terminal.login():
            recorder.capture(label, screen)
        if terminal.is_locked():
            raise RuntimeError("TN3270 session connected but no unlocked application prompt is available")

        if options.recipe_mode == "tk4_rakf":
            result = run_tk4_rakf_recipe(job_id, user, group, action, backend, terminal, recorder, options)
            evidence_ids = upload_recording(job_id, backend, recorder)
            result.evidence_ids = evidence_ids
            backend.complete(job_id, result)
            return

        lookup = options.lookup_command.format(user=user, group=group)
        terminal.send_command(lookup)
        before_screen = terminal.screen_text()
        recorder.capture("09-before-lookup", before_screen)
        if has_terminal_command_error(before_screen):
            backend.event(job_id, "step", f"lookup command failed: {redact_command(lookup)}")
            result = RecipeResult(
                "escalated",
                f"lookup command failed on mainframe terminal; configure a TK4/RAKF-specific recipe for {lookup}",
                False,
                False,
                raw={"lookup_command": redact_command(lookup), "screen": before_screen},
            )
            evidence_ids = upload_recording(job_id, backend, recorder)
            result.evidence_ids = evidence_ids
            backend.complete(job_id, result)
            return
        before_present = group.lower() in before_screen.lower()

        if action == "grant":
            result = run_grant(job_id, user, group, before_present, backend, terminal, recorder, options)
        elif action == "remove":
            result = run_revoke(job_id, user, group, before_present, backend, terminal, recorder, options)
        else:
            backend.fail(job_id, "business_error", f"unsupported mainframe action '{action}'")
            return

        evidence_ids = upload_recording(job_id, backend, recorder)
        result.evidence_ids = evidence_ids
        backend.complete(job_id, result)
    except Exception as exc:
        try:
            screen = terminal.screen_text()
        except Exception as screen_exc:
            screen = f"<screen unavailable: {screen_exc.__class__.__name__}: {screen_exc}>"
        recorder.capture("99-error", f"{exc.__class__.__name__}: {exc}\n\n{screen}")
        try:
            evidence_ids = upload_recording(job_id, backend, recorder)
        except Exception as upload_exc:
            evidence_ids = []
            backend.event(
                job_id,
                "warning",
                f"failed to upload mainframe evidence: {upload_exc.__class__.__name__}: {upload_exc}",
            )
        backend.fail(job_id, "technical_error", f"{exc.__class__.__name__}: {exc}", {"evidence_ids": evidence_ids})
    finally:
        terminal.close()


def upload_recording(job_id: str, backend: BackendClient, recorder: EvidenceRecorder) -> list[str]:
    transcript_label, transcript_path = recorder.write_transcript()
    evidence_ids = []
    for label, path in [*recorder.files, (transcript_label, transcript_path)]:
        artifact_id = backend.upload_evidence(job_id, path, label)
        evidence_ids.append(artifact_id)
        backend.event(
            job_id,
            "screenshot" if path.suffix == ".svg" else "step",
            f"uploaded {label}",
            {"artifact_id": artifact_id},
        )
    return evidence_ids


def run_tk4_rakf_recipe(
    job_id: str,
    user: str,
    group: str,
    action: str,
    backend: BackendClient,
    terminal: Terminal,
    recorder: EvidenceRecorder,
    options: AgentOptions,
) -> RecipeResult:
    if len(user) > 8:
        return RecipeResult("business_error", f"TK4 RAKF user id '{user}' exceeds 8 characters", False, False)
    if len(group) > 8:
        return RecipeResult(
            "business_error",
            f"TK4 RAKF group '{group}' exceeds the 8-character RAKF id limit; use a valid demo group such as PAYROLL",
            False,
            False,
        )
    if action not in {"grant", "remove"}:
        return RecipeResult("business_error", f"unsupported TK4 RAKF action '{action}'", False, False)

    backend.event(job_id, "step", "opening TK4 RAKF users table with TSO EDIT")
    terminal.send_command("EDIT 'SYS1.SECURE.CNTL(USERS)' OLD DATA NONUM")
    recorder.capture("09-rakf-edit-open", terminal.screen_text())

    row = rakf_user_row(user, group)
    present = rakf_find_current_line(terminal, row)
    recorder.capture("10-before-lookup", terminal.screen_text())

    changed = False
    if action == "grant":
        if present:
            backend.event(job_id, "step", f"{group} already present for {user}")
            exit_tso_edit_without_save(terminal)
            recorder.capture("11-nochange-exit", terminal.screen_text())
            return RecipeResult("already_present", f"{group} already present for {user}", True, True)
        if is_demo_rakf_subject(user, group):
            backend.event(job_id, "step", f"rewriting sorted TK4 demo rows with {user}/{group} present")
            desired_rows = demo_rakf_state(terminal, user, group)
            desired_rows[(user, group)] = True
            rewrite_demo_rakf_rows(terminal, desired_rows)
            recorder.capture("11-rewrite-demo-rows", terminal.screen_text())
        else:
            backend.event(job_id, "step", f"adding RAKF user table row for {user}/{group}")
            terminal.send_command("BOTTOM")
            recorder.capture("11-bottom-before-insert", terminal.screen_text())
            terminal.send_command("INPUT")
            recorder.capture("12-input-mode", terminal.screen_text())
            terminal.send_command(row)
            recorder.capture("13-input-row", terminal.screen_text())
            terminal.send_command("")
            recorder.capture("14-input-end", terminal.screen_text())
        changed = True
    else:
        if not present:
            backend.event(job_id, "step", f"{group} already absent for {user}")
            exit_tso_edit_without_save(terminal)
            recorder.capture("11-nochange-exit", terminal.screen_text())
            return RecipeResult("already_absent", f"{group} already absent for {user}", False, False)
        if is_demo_rakf_subject(user, group):
            backend.event(job_id, "step", f"rewriting sorted TK4 demo rows with {user}/{group} absent")
            desired_rows = demo_rakf_state(terminal, user, group)
            desired_rows[(user, group)] = False
            rewrite_demo_rakf_rows(terminal, desired_rows)
            recorder.capture("11-rewrite-demo-rows", terminal.screen_text())
        else:
            backend.event(job_id, "step", f"deleting RAKF user table row for {user}/{group}")
            terminal.send_command("DELETE")
            recorder.capture("11-delete-row", terminal.screen_text())
        changed = True

    if changed:
        save_tso_edit(terminal)
        recorder.capture("15-save-users", terminal.screen_text())
        activation_screen = activate_rakf_users(options)
        recorder.capture("16-activate-rakfuser", activation_screen)
        if rakf_activation_failed(activation_screen):
            return RecipeResult(
                "escalated",
                f"TK4 RAKF activation failed after {action} {group} for {user}",
                present,
                present,
                raw={"activation": "failed"},
            )

    terminal.send_command("EDIT 'SYS1.SECURE.CNTL(USERS)' OLD DATA NONUM")
    recorder.capture("17-rakf-verify-open", terminal.screen_text())
    after_present = rakf_find_current_line(terminal, row)
    recorder.capture("18-after-lookup", terminal.screen_text())
    exit_tso_edit_without_save(terminal)
    recorder.capture("19-verify-exit", terminal.screen_text())

    if action == "grant" and after_present:
        return RecipeResult("succeeded", f"verified {group} grant for {user} in TK4 RAKF users table", False, True)
    if action == "remove" and not after_present:
        return RecipeResult("succeeded", f"verified {group} revoke for {user} in TK4 RAKF users table", True, False)
    return RecipeResult(
        "escalated",
        f"TK4 RAKF users table edit did not verify {action} {group} for {user}",
        present,
        after_present,
    )


def rakf_user_row(user: str, group: str, password: str = "PASS4U", update_allowed: str = "N") -> str:
    return f"{user:<8} {group:<8} {password:<8} {update_allowed}"


def is_demo_rakf_subject(user: str, group: str) -> bool:
    return user in DEMO_RAKF_USERS and group == "PAYROLL"


def demo_rakf_state(terminal: Terminal, user: str, group: str) -> dict[tuple[str, str], bool]:
    pairs = set(DEMO_RAKF_ROWS)
    pairs.add((user, group))
    return {
        pair: rakf_find_current_line(terminal, rakf_user_row(*pair))
        for pair in sorted(pairs)
    }


def rewrite_demo_rakf_rows(terminal: Terminal, desired_rows: dict[tuple[str, str], bool]) -> None:
    for demo_user in DEMO_RAKF_USERS:
        rakf_delete_user_rows(terminal, demo_user)

    rows = [
        rakf_user_row(user, group)
        for user, group in sorted(desired_rows)
        if desired_rows[(user, group)]
    ]
    if not rows:
        return

    terminal.send_command("BOTTOM")
    terminal.send_command("INPUT")
    for row in rows:
        terminal.send_command(row)
    terminal.send_command("")


def rakf_find_current_line(terminal: Terminal, row: str) -> bool:
    terminal.send_command("TOP")
    terminal.send_command(f"FIND /{rakf_user_group_key(row)}/")
    screen = terminal.screen_text()
    return "TEXT NOT FOUND" not in screen.upper()


def rakf_user_group_key(row: str) -> str:
    return row[:17].rstrip()


def rakf_delete_user_rows(terminal: Terminal, user: str) -> int:
    deleted = 0
    for _ in range(20):
        terminal.send_command("TOP")
        terminal.send_command(f"FIND /{user}/")
        screen = terminal.screen_text().upper()
        if "TEXT NOT FOUND" in screen:
            return deleted
        terminal.send_command("DELETE")
        deleted += 1
    raise RuntimeError(f"too many RAKF rows matched demo user {user}")


def bootstrap_tk4_rakf_demo(options: AgentOptions) -> None:
    if options.recipe_mode != "tk4_rakf":
        return

    terminal = build_terminal(options)
    terminal.connect()
    try:
        terminal.login()
        if terminal.is_locked():
            raise RuntimeError("TN3270 session connected but no unlocked application prompt is available")

        terminal.send_command("EDIT 'SYS1.SECURE.CNTL(USERS)' OLD DATA NONUM")
        for user in DEMO_RAKF_USERS:
            rakf_delete_user_rows(terminal, user)

        terminal.send_command("BOTTOM")
        terminal.send_command("INPUT")
        for user, group in DEMO_RAKF_ROWS:
            terminal.send_command(rakf_user_row(user, group))
        terminal.send_command("")
        save_tso_edit(terminal)

        activation_screen = activate_rakf_users(options)
        if rakf_activation_failed(activation_screen):
            raise RuntimeError("TK4 RAKF demo bootstrap activation failed")

        terminal.send_command("EDIT 'SYS1.SECURE.CNTL(USERS)' OLD DATA NONUM")
        missing = [
            rakf_user_row(user, group)
            for user, group in DEMO_RAKF_ROWS
            if not rakf_find_current_line(terminal, rakf_user_row(user, group))
        ]
        exit_tso_edit_without_save(terminal)
        if missing:
            raise RuntimeError(f"TK4 RAKF demo bootstrap did not verify rows: {', '.join(missing)}")
    finally:
        terminal.close()


def save_tso_edit(terminal: Terminal) -> None:
    terminal.send_command("END")
    screen = terminal.screen_text().upper()
    if "ENTER SAVE OR END" in screen or "NOTHING SAVED" in screen:
        terminal.send_command("SAVE")
        terminal.send_command("END")


def exit_tso_edit_without_save(terminal: Terminal) -> None:
    terminal.send_command("END")
    screen = terminal.screen_text().upper()
    if "ENTER SAVE OR END" in screen or "NOTHING SAVED" in screen:
        terminal.send_command("END")


def activate_rakf_users(options: AgentOptions) -> str:
    response = requests.post(
        options.hercules_console_url,
        data={
            "command": "/S RAKFUSER",
            "send": "Send",
            "norefresh": "1",
            "refresh_interval": "5",
            "msgcount": "40",
        },
        timeout=20,
    )
    response.raise_for_status()
    return response.text


def rakf_activation_failed(screen: str) -> bool:
    upper = latest_rakfuser_log_block(screen).upper()
    return any(
        marker in upper
        for marker in (
            "RAKFUIDS2",
            "PROGRAM TERMINATED",
            "ABEND S000 U0200",
        )
    )


def latest_rakfuser_log_block(screen: str) -> str:
    upper = screen.upper()
    starts = [
        upper.rfind("$HASP100 RAKFUSER"),
        upper.rfind("IEF403I RAKFUSER"),
        upper.rfind("RAKFUSER STARTED"),
    ]
    start = max(starts)
    if start < 0:
        return screen

    end_marker = "$HASP250 RAKFUSER IS PURGED"
    end = upper.find(end_marker, start)
    if end < 0:
        return screen[start:]
    end += len(end_marker)
    newline = upper.find("\n", end)
    if newline >= 0:
        end = newline
    return screen[start:end]


def run_grant(
    job_id: str,
    user: str,
    group: str,
    before_present: bool,
    backend: BackendClient,
    terminal: Terminal,
    recorder: EvidenceRecorder,
    options: AgentOptions,
) -> RecipeResult:
    if before_present:
        backend.event(job_id, "step", f"{group} already present for {user}")
        recorder.capture("10-verify-already-present", terminal.screen_text())
        return RecipeResult("already_present", f"{group} already present for {user}", True, True)

    command = options.grant_command.format(user=user, group=group)
    backend.event(job_id, "step", f"grant command: {redact_command(command)}")
    terminal.send_command(command)
    recorder.capture("10-grant-command", terminal.screen_text())

    terminal.send_command(options.lookup_command.format(user=user, group=group))
    after_screen = terminal.screen_text()
    recorder.capture("11-after-lookup", after_screen)
    after_present = group.lower() in after_screen.lower()
    recorder.capture("12-verify", after_screen)
    if not after_present:
        return RecipeResult("escalated", f"grant command completed but {group} was not verified for {user}", False, False)
    return RecipeResult("succeeded", f"verified {group} grant for {user}", False, True)


def run_revoke(
    job_id: str,
    user: str,
    group: str,
    before_present: bool,
    backend: BackendClient,
    terminal: Terminal,
    recorder: EvidenceRecorder,
    options: AgentOptions,
) -> RecipeResult:
    if not before_present:
        backend.event(job_id, "step", f"{group} already absent for {user}")
        recorder.capture("10-verify-already-absent", terminal.screen_text())
        return RecipeResult("already_absent", f"{group} already absent for {user}", False, False)

    command = options.revoke_command.format(user=user, group=group)
    backend.event(job_id, "step", f"revoke command: {redact_command(command)}")
    terminal.send_command(command)
    recorder.capture("10-revoke-command", terminal.screen_text())

    terminal.send_command(options.lookup_command.format(user=user, group=group))
    after_screen = terminal.screen_text()
    recorder.capture("11-after-lookup", after_screen)
    after_present = group.lower() in after_screen.lower()
    recorder.capture("12-verify", after_screen)
    if after_present:
        return RecipeResult("escalated", f"revoke command completed but {group} is still present for {user}", True, True)
    return RecipeResult("succeeded", f"verified {group} revoke for {user}", True, False)


def read_string(source: dict[str, Any], key: str) -> str:
    value = source.get(key)
    if value is None or str(value) == "":
        raise RuntimeError(f"job payload missing {key!r}")
    return str(value)


def redact_command(command: str) -> str:
    password = os.environ.get("AAP_TN3270_PASSWORD", "")
    return command.replace(password, "***") if password else command


def build_terminal(options: AgentOptions) -> Terminal:
    if options.terminal_driver == "py3270":
        return Py3270Terminal(options)
    if options.terminal_driver == "tnz":
        return TnzTerminal(options)
    raise RuntimeError(f"unsupported mainframe terminal driver '{options.terminal_driver}'")


def normalize_3270_model(device_type: str) -> str:
    value = device_type.upper().strip()
    if value.startswith("IBM-"):
        value = value[4:]
    if value.startswith("3278-") or value.startswith("3279-"):
        return value
    return ""


def split_actions(value: str) -> list[str]:
    return [part.strip() for part in value.replace("\n", ";").split(";") if part.strip()]


def has_terminal_command_error(screen: str) -> bool:
    upper = screen.upper()
    return any(
        marker in upper
        for marker in (
            "COMMAND LISTUSER NOT FOUND",
            "COMMAND CONNECT NOT FOUND",
            "COMMAND REMOVE NOT FOUND",
            "COMMAND NOT FOUND",
            "NOT ACCEPTED DURING LOGON",
        )
    )


def safe_name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in value.lower()).strip("-") or "screen"


def render_terminal_svg(screen: str, label: str) -> str:
    lines = screen.splitlines() or [""]
    width = 920
    line_height = 20
    top = 48
    height = max(220, top + line_height * len(lines) + 24)
    text_rows = "\n".join(
        f'<text x="24" y="{top + index * line_height}" xml:space="preserve">{escape(line[:132])}</text>'
        for index, line in enumerate(lines)
    )
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        '<rect width="100%" height="100%" fill="#101812"/>'
        f'<text x="24" y="28" fill="#9ee493" font-family="monospace" font-size="16">{escape(label)} - {generated}</text>'
        f'<g fill="#d7ffd7" font-family="monospace" font-size="15">{text_rows}</g>'
        "</svg>"
    )


def wait_for_port(host: str, port: int, timeout_seconds: int = 5) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Access Automation mainframe 3270 bot")
    parser.add_argument("--once", action="store_true", help="Run one poll/process cycle and exit")
    parser.add_argument("--max-jobs", type=int, default=0, help="Process up to N jobs, then exit")
    args = parser.parse_args(argv)
    options = AgentOptions.from_environment(args.once, max(0, args.max_jobs))
    backend = BackendClient(options)

    print(f"Access Automation Mainframe Agent starting as {options.agent_name}")
    print(f"Backend: {options.backend_url}")
    print(f"TN3270: {options.tn3270_host}:{options.tn3270_port}")
    print(f"Terminal driver: {options.terminal_driver}")

    if not wait_for_port(options.tn3270_host, options.tn3270_port, timeout_seconds=3):
        print("warning: TN3270 port is not reachable yet; bot will still poll and fail jobs with technical_error", file=sys.stderr)

    if options.bootstrap_demo:
        print("Bootstrapping TK4 RAKF demo rows")
        bootstrap_tk4_rakf_demo(options)
        print("TK4 RAKF demo rows ready")

    processed_jobs = 0
    while True:
        try:
            backend.heartbeat()
            jobs = backend.claim_jobs(options.claim_limit)
        except Exception as exc:
            print(f"backend poll failed: {exc.__class__.__name__}: {exc}", file=sys.stderr)
            jobs = []

        for job in jobs:
            process_job(job, backend, build_terminal(options), options)
            processed_jobs += 1

        if options.max_jobs and processed_jobs >= options.max_jobs:
            break

        if options.run_once:
            break
        time.sleep(options.poll_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
