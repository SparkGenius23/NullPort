# Setup Guide

This guide is for the first local demo topology:

```text
Arch Linux host:
  - Docker Compose
  - FastAPI backend
  - PostgreSQL
  - React/shadcn frontend

Windows VM:
  - Legacy Access Admin desktop demo
  - LegacyAccessSidecar
  - AccessAutomation.Agent

Local mainframe demo:
  - Dockerized TK4/TK5 Hercules target
  - Python TN3270 bot using py3270/s3270
  - Hercules web console for RAKF activation

Slack MVP:
  - Slack Socket Mode worker for /aap commands and modals
  - Slack outbox worker for durable live-feed delivery
  - Dashboard Slack tab for status, outbox, access requests, and ticket threads
```

## 1. Linux Host Prerequisites

On Arch Linux:

```bash
sudo pacman -Syu
sudo pacman -S docker docker-compose nodejs npm pnpm python python-pip
sudo pacman -S dotnet-sdk-8.0 aspnet-targeting-pack-8.0
```

Enable Docker:

```bash
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

Log out and back in after adding yourself to the `docker` group.

Check:

```bash
docker --version
docker compose version
node --version
pnpm --version
python --version
dotnet --info
```

The Windows desktop automation projects still need to build/run inside Windows.
The Arch .NET SDK is for host-side editing, restore, and build checks.

## 2. ServiceNow Credentials

The backend reuses the existing repo root `.env` used by
`scripts/servicenow_cli.py`.

Create or confirm `/home/bhavesh/codes/iam_prov_deprov_bot/.env`:

```dotenv
SN_INSTANCE=devXXXXX.service-now.com
SN_USER=admin
SN_PASS=<your-password>
```

Do not commit this file.

Smoke test with the existing CLI:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot
scripts/servicenow_cli.py ping
scripts/servicenow_cli.py list
```

The CLI defaults to a 90 second HTTP timeout because ServiceNow PDI incident
creation plus attachment upload can be slow. If a create call times out, check
recent incidents before retrying so you do not create duplicate demo tickets.
If an incident was created without its payroll workbook, repair it with
`scripts/servicenow_cli.py repair-payroll-attachment INC0010037`.

The new backend defaults to the same initial PDI ticket query:

```text
table: incident
query: short_descriptionLIKEIAM POC^ORDERBYDESCsys_created_on
```

## 3. Run Platform With Docker Compose

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform
docker compose up --build
```

Open:

```text
Backend OpenAPI: http://localhost:8000/docs
Frontend UI:     http://localhost:5173
Health:          http://localhost:8000/api/v1/health
```

In the UI:

1. Open the `ServiceNow` tab.
2. Confirm the connection status is configured.
3. Click `Test Connection`.
4. Let the ServiceNow intake worker poll automatically.
5. Use `Incoming` / `All` queue filters to switch between incoming work and
   historical terminal tickets.
6. Select a ticket to see intake, job, evidence, and writeback events.
7. Open `Flow Trace` to inspect the same request as one end-to-end journey
   across ServiceNow, bot jobs, evidence, writeback, and Slack notifications.

The ServiceNow worker summary also foregrounds active work: intake shows
`incoming`, writeback shows `pending`, and bot jobs show `active`. Terminal
history is collapsed into a hidden-terminal count so old closed/escalated tickets
do not look like new queue work.

Run a headless dashboard smoke check after frontend changes:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform
node scripts/ui_smoke_check.mjs
```

From the frontend package, the same check is available as:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform/frontend
pnpm smoke:dashboard
```

The smoke check launches headless Chromium, verifies the main dashboard
semantics, and writes screenshots such as `/tmp/aap-ui-servicenow-incoming.png`.
It runs desktop and mobile viewport passes, verifies that visible dashboard
scroll regions own their overflow, and writes a manifest at
`/tmp/aap-ui-smoke-manifest.json`. The manifest records the checked viewports,
git revision, dirty-worktree flag, named assertions, screenshot paths,
screenshot sizes and dimensions, and row-count summary.
Use `AAP_UI_SMOKE_SCREENSHOT_DIR` or `AAP_UI_SMOKE_MANIFEST` to redirect the
artifacts. The Chrome DevTools port is selected automatically; set
`AAP_UI_SMOKE_CDP_PORT` only when you need a fixed port.

## 3.1 Slack MVP Configuration

The Slack MVP can be developed without credentials, but live Slack testing needs
a Slack app with Socket Mode enabled.

Set these values outside git:

```dotenv
AAP_SLACK_ENABLED=true
AAP_SLACK_BOT_TOKEN=xoxb-...
AAP_SLACK_APP_TOKEN=xapp-...
AAP_SLACK_SIGNING_SECRET=...
AAP_SLACK_LIVE_FEED_CHANNEL_ID=C...
AAP_SLACK_ALLOWED_REQUESTER_IDS=U123,U456
```

Run the two Slack workers from the backend virtualenv:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform/backend
. .venv/bin/activate
python -m app.workers.slack_outbox_worker
python -m app.workers.slack_socket_worker
```

Useful Slack commands:

```text
/aap help
/aap options
/aap tickets
/aap status INC0010022
/aap request
```

The dashboard `Slack` tab shows configuration state, outbox counts, recent Slack
Access Requests, failed outbox items, and Ticket Thread mappings.

## 4. Backend Local Development

Use this if you want to run FastAPI outside Docker:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform/backend
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
export AAP_DATABASE_URL='sqlite+aiosqlite:///./dev.db'
export AAP_AUTO_CREATE_DB=true
uvicorn app.main:app --reload
```

Run tests against this repo's own Docker Compose Postgres:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform
docker compose up -d postgres
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform/backend
. .venv/bin/activate
pytest
```

## 5. Frontend Local Development

The frontend uses Vite + React + TanStack Query + shadcn/ui base primitives.

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform/frontend
pnpm install
pnpm dev
```

Open:

```text
http://localhost:5173
```

Build check:

```bash
pnpm build
```

Dashboard smoke check:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform
node scripts/ui_smoke_check.mjs
```

or:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform/frontend
pnpm smoke:dashboard
```

The run writes screenshots and `/tmp/aap-ui-smoke-manifest.json` by default.

## 6. Windows VM Prerequisites

Inside the Windows VM install the .NET 8 SDK x64.

Preferred Administrator PowerShell command:

```powershell
winget install Microsoft.DotNet.SDK.8
dotnet --info
```

Manual installer fallback:

```text
https://dotnet.microsoft.com/en-us/download/dotnet/thank-you/sdk-8.0.422-windows-x64-installer
```

Direct Microsoft installer:

```text
https://builds.dotnet.microsoft.com/dotnet/Sdk/8.0.422/dotnet-sdk-8.0.422-win-x64.exe
```

Also confirm access to the shared folder, for example `Z:\`.

From Linux, refresh the Windows-visible copy before asking the Windows VM to
build or run the demo:

```bash
cd /home/bhavesh/codes/iam_prov_deprov_bot/access-automation-platform
scripts/windows/sync-to-vmshare.sh
scripts/windows/sync-to-vmshare.sh --apply
```

The first command is a dry run. The applied sync writes to
`/home/bhavesh/vmshare/access-automation-platform`, which the Windows VM sees as
`Z:\access-automation-platform`. The sync excludes git metadata, local secrets,
dependency folders, build outputs, caches, and generated evidence.

Build the existing desktop demo:

```powershell
cd Z:\access-automation-platform\samples\windows-desktop
dotnet build .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
dotnet build .\LegacyAccessSidecar\LegacyAccessSidecar.csproj
```

Run the desktop app:

```powershell
dotnet run --project .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
```

Run the sidecar:

```powershell
dotnet run --project .\LegacyAccessSidecar\LegacyAccessSidecar.csproj -- `
  --listen "http://0.0.0.0:5055" `
  --app-path "Z:\access-automation-platform\samples\windows-desktop\LegacyAccessAdmin\bin\Debug\net8.0-windows\LegacyAccessAdmin.exe" `
  --evidence-dir "Z:\evidence"
```

## 7. Register A Windows Agent

From Linux, after the backend is running:

```bash
curl -X POST http://localhost:8000/api/v1/agents/register \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "win-vm-01",
    "hostname": "win-vm-01",
    "os": "windows",
    "version": "0.1.0",
    "capabilities": ["desktop_fla_ui"]
  }'
```

Save the returned `token`.

## 8. Run The Windows Agent

Copy or access the new agent folder in the Windows VM:

```text
access-automation-platform\agents\windows\AccessAutomation.Agent
```

Set environment variables in PowerShell:

```powershell
$env:AAP_BACKEND_URL = "http://192.168.122.1:8000/api/v1"
$env:AAP_AGENT_TOKEN = "<token-returned-by-register>"
$env:AAP_AGENT_NAME = "win-vm-01"
$env:AAP_DESKTOP_SIDECAR_URL = "http://127.0.0.1:5055"
```

Run once:

```powershell
dotnet run --project .\AccessAutomation.Agent\AccessAutomation.Agent.csproj -- --once
```

Run continuously:

```powershell
dotnet run --project .\AccessAutomation.Agent\AccessAutomation.Agent.csproj
```

## 9. Demo Checklist

1. Start Docker Compose on Linux.
2. Open the frontend.
3. Test ServiceNow connection.
4. Let the ServiceNow intake worker poll automatically.
5. Register `payroll-bot-01` and start the Windows bot.
6. Create a payroll ServiceNow ticket with a request workbook:

   ```bash
   scripts/servicenow_cli.py create-payroll-ticket --scenario standard-grant --attachment-format xlsx
   ```

7. Watch the ServiceNow ticket move from incoming work to a queued/running bot
   job and then writeback complete.
8. Open `Flow Trace` for the incident and confirm the request journey, job
   status, evidence count, and writeback status.
9. Open the job detail and confirm events/evidence.

## 10. Mainframe TN3270 Demo Setup

The mainframe demo runs on Linux. It does not require a Windows VM.

Register a mainframe bot:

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

Save the returned token somewhere outside git.

The runner starts the local TK4/TK5 target if needed:

```bash
scripts/mainframe/run-mainframe-mvp.sh \
  --agent-token "<agent token>" \
  --agent-name mainframe-bot-01 \
  --backend-url http://127.0.0.1:8000/api/v1
```

Important ports:

- `127.0.0.1:3270`: TN3270 endpoint. This is not a browser page.
- `127.0.0.1:8038`: Hercules web console.

The default `tk4_rakf` recipe logs in as `HERC01` / `CUL8TR`, edits
`SYS1.SECURE.CNTL(USERS)`, and activates changes with `/S RAKFUSER`.

## 11. Mainframe Back-To-Back Demo Checklist

1. Confirm backend and frontend are running.
2. Confirm ServiceNow CLI credentials load from `.env`.
3. Create a revoke and grant ticket:

```bash
AGENT_NAME=mainframe-bot-01
scripts/servicenow_cli.py create-mainframe-ticket --scenario revoke-group --target-bot "$AGENT_NAME" --attachment-format xlsx
scripts/servicenow_cli.py create-mainframe-ticket --scenario grant-group --target-bot "$AGENT_NAME" --attachment-format xlsx
```

4. Sync intake:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/servicenow/intake/sync | python3 -m json.tool
```

5. Get job IDs:

```bash
docker exec access-automation-platform-postgres-1 psql -U access -d access_automation \
  -c "select number, status, writeback_status, created_job_ids from servicenow_tickets order by created_at desc limit 5;"
```

6. Run one bot process for exactly two jobs:

```bash
scripts/mainframe/run-mainframe-mvp.sh \
  --agent-token "<agent token>" \
  --agent-name "$AGENT_NAME" \
  --backend-url http://127.0.0.1:8000/api/v1 \
  --max-jobs 2
```

7. Write back each current job explicitly:

```bash
curl -sS -X POST "http://127.0.0.1:8000/api/v1/servicenow/writeback/run?job_id=<job-id>" | python3 -m json.tool
```

8. Verify:

- Local ticket row is `closed` and `complete`.
- ServiceNow incident state is `6`.
- Close notes describe the specific mainframe grant or revoke result.
- Job evidence shows ordered terminal SVGs and a transcript.

If TK4 gets into a bad demo state, reset only the disposable target:

```bash
docker compose -f samples/mainframe/docker-compose.tk4.yml down
docker compose -f samples/mainframe/docker-compose.tk4.yml up -d
```
