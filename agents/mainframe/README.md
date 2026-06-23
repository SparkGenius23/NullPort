# Mainframe 3270 Agent

Python bot runtime for `mainframe_3270` jobs. It polls the Access Automation
Platform backend, claims jobs for `mainframe_racf_demo`, drives a TN3270
session through `py3270`/`s3270`, uploads terminal screen evidence, and completes
the job.

The `tnz` dependency remains available as an alternate driver, but the local TK4
target works reliably with the default `py3270` driver because it wraps the
x3270/s3270 emulator stack.

## Run Through The Demo Runner

This mirrors the Windows runner: pass the agent token to the launcher, and the
launcher exports `AAP_AGENT_TOKEN` before starting the bot.

```bash
scripts/mainframe/run-mainframe-mvp.sh --agent-token "<token from /api/v1/agents/register>"
```

Use `--continuous` to keep polling.

Use `--max-jobs 2` for a bounded back-to-back test: the same agent process keeps
polling, handles two incidents one at a time, then exits.

## Demo Runbook

Assumptions:

- Backend is reachable at `http://127.0.0.1:8000/api/v1`.
- ServiceNow credentials are available through `.env`.
- Docker is available on the Linux host.
- The bot token was registered and saved outside git, for example in
  `/tmp/aap-mainframe-agent-token`.

Register a mainframe bot if needed:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/agents/register \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "mainframe-bot-01",
    "hostname": "linux-mainframe-demo",
    "os": "linux",
    "version": "0.2.0-py3270",
    "capabilities": ["mainframe_3270"],
    "supported_app_keys": ["mainframe_racf_demo"],
    "supported_recipe_keys": ["mf_racf_grant_user", "mf_racf_revoke_user"]
  }'
```

Create two ServiceNow incidents from the mainframe seed CSV:

```bash
AGENT_NAME=mainframe-bot-01
scripts/servicenow_cli.py create-mainframe-ticket \
  --scenario revoke-group \
  --target-bot "$AGENT_NAME" \
  --attachment-format xlsx
scripts/servicenow_cli.py create-mainframe-ticket \
  --scenario grant-group \
  --target-bot "$AGENT_NAME" \
  --attachment-format xlsx
```

Sync intake and find the created job IDs:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/servicenow/intake/sync | python3 -m json.tool
docker exec access-automation-platform-postgres-1 psql -U access -d access_automation \
  -c "select number, status, writeback_status, created_job_ids from servicenow_tickets order by created_at desc limit 5;"
```

Run the bot once for a single ticket, or process two tickets back to back:

```bash
AGENT_TOKEN="$(sed -n '1p' /tmp/aap-mainframe-agent-token)"
scripts/mainframe/run-mainframe-mvp.sh \
  --agent-token "$AGENT_TOKEN" \
  --agent-name "$AGENT_NAME" \
  --backend-url http://127.0.0.1:8000/api/v1 \
  --max-jobs 2
```

Write back only the tickets from the current test:

```bash
curl -sS -X POST "http://127.0.0.1:8000/api/v1/servicenow/writeback/run?job_id=<job-id>" | python3 -m json.tool
```

Verify:

- Local `servicenow_tickets.status` should be `closed`.
- Local `servicenow_tickets.writeback_status` should be `complete`.
- ServiceNow incident state should be `6` with close notes describing the
  grant/revoke result.
- Job detail in the dashboard should show the ordered SVG terminal evidence and
  transcript in the inline evidence viewer.

## Direct Agent Environment

```bash
export AAP_BACKEND_URL=http://127.0.0.1:8000/api/v1
export AAP_AGENT_TOKEN=<token from /api/v1/agents/register>
export AAP_AGENT_NAME=mainframe-bot-01
export AAP_TN3270_HOST=127.0.0.1
export AAP_TN3270_PORT=3270
export AAP_MAINFRAME_TERMINAL_DRIVER=py3270
export AAP_TN3270_LOGIN_MODE=tk4
```

Default TK4 login values:

```bash
export AAP_TN3270_USER=HERC01
export AAP_TN3270_PASSWORD=CUL8TR
```

Default recipe mode:

```bash
export AAP_MAINFRAME_RECIPE_MODE=tk4_rakf
export AAP_HERCULES_CONSOLE_URL=http://127.0.0.1:8038/cgi-bin/tasks/syslog
```

`tk4_rakf` edits `SYS1.SECURE.CNTL(USERS)` with TSO `EDIT`, saves the member,
then posts `/S RAKFUSER` to the Hercules web console to activate the RAKF user
table. TK4/RACF identifiers are limited to 8 characters; use demo group
`PAYROLL`, not longer names such as `PAYROLLGRP`.

The demo runner sets `AAP_MAINFRAME_BOOTSTRAP_DEMO=1` by default. It resets only
the disposable `ZZZ1008`/`ZZZ1009` rows, seeds `ZZZ1008/PAYROLL` for the revoke
scenario, and leaves ServiceNow incidents untouched. Set it to `0` for a raw
target run.

## Implementation Notes Learned During E2E

- `127.0.0.1:3270` is TN3270, not HTTP. It will not show anything useful in a
  browser. Use `py3270`/`s3270`, x3270, or another 3270 client.
- `127.0.0.1:8038` is the Hercules web console. Guest MVS operator commands must
  be prefixed with `/`; use `/S RAKFUSER`, not `S RAKFUSER`.
- Stock TK4 has RAKF tables, not RACF TSO commands. `LISTUSER`, `CONNECT`, and
  `REMOVE` are useful placeholders only in `AAP_MAINFRAME_RECIPE_MODE=commands`.
- The reliable TK4 login path is: `CLEAR`, enter `HERC01`, enter `CUL8TR`, step
  through welcome/fortune screens, then press `PF3` at the TSO Applications menu
  to reach `READY`. Pressing Enter at that menu selects RFE and is the wrong path
  for this recipe.
- TSO can hold output with a trailing `***`. The agent clears held output before
  typing the next command, otherwise the next `EDIT`/`FIND` can be swallowed or
  run at the wrong prompt.
- Recipe execution normalizes the terminal back to `READY` so back-to-back jobs
  can start from a splash screen, menu, held-output prompt, or editor prompt.
- RAKF identifiers are 8 characters wide. Keep demo values such as `PAYROLL`,
  `ZZZ1008`, and `ZZZ1009`; longer names corrupt fixed-width fields.
- RAKF masks stored passwords after activation. Do not verify by full row text;
  match the stable user/group key instead.
- Demo cleanup must rewind with `TOP` before each `FIND`/`DELETE`; adjacent
  duplicate rows can otherwise be missed.
- The backend intentionally caps each claim to one job and refuses new claims
  while the same bot has an active lease. Back-to-back processing should happen
  as multiple claim/process cycles, not as one multi-job claim.
- Use targeted writeback during testing:
  `/servicenow/writeback/run?job_id=<job-id>`. This avoids touching older queued
  or diagnostic tickets.

The RACF-style command templates are still available for experiments by setting
`AAP_MAINFRAME_RECIPE_MODE=commands`:

```bash
export AAP_MAINFRAME_LOOKUP_COMMAND='LISTUSER {user}'
export AAP_MAINFRAME_GRANT_COMMAND='CONNECT {user} GROUP({group})'
export AAP_MAINFRAME_REVOKE_COMMAND='REMOVE {user} GROUP({group})'
```

## Run Directly

```bash
cd agents/mainframe
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python agent.py --once
```

Direct local runs require `s3270` on `PATH`. The repo runner falls back to a
Dockerized agent image with `s3270` installed when the host does not provide it.

For continuous polling, omit `--once`.
