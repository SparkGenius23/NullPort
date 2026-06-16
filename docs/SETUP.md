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
4. Click `Sync Tickets`.
5. Select a ticket to see intake events.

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
$env:AAP_DESKTOP_SIDECAR_URL = "http://localhost:5055"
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
4. Sync ServiceNow tickets.
5. Add `legacy_desktop_app` in Applications if not present.
6. Register Windows agent and start it.
7. Queue a grant job:
   - Employee ID: `E1001`
   - Role: `Payroll Viewer`
8. Watch job status change in the UI.
9. Open job detail and confirm events/evidence.
