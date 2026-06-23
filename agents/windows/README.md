# Windows Agent

The Windows agent runs inside the Windows VM or target Windows host. It polls the
backend for jobs that require `desktop_fla_ui`, executes the desktop recipe
locally, uploads evidence, and marks the job complete or failed.

This first implementation drives the existing FlaUI sidecar contract:

```text
Windows Agent -> LegacyAccessSidecar /operation -> Legacy Access Admin desktop app
```

## Environment

```powershell
$env:AAP_BACKEND_URL = "http://192.168.122.1:8000/api/v1"
$env:AAP_AGENT_TOKEN = "<token returned by /agents/register>"
$env:AAP_AGENT_NAME = "win-vm-01"
$env:AAP_DESKTOP_SIDECAR_URL = "http://127.0.0.1:5055"
```

## Run Once

```powershell
dotnet run --project .\AccessAutomation.Agent\AccessAutomation.Agent.csproj -- --once
```

## Run Continuously

```powershell
dotnet run --project .\AccessAutomation.Agent\AccessAutomation.Agent.csproj
```

The agent currently handles one job at a time. That is deliberate for desktop
automation because Windows UI sessions are shared and easy to destabilize with
parallel automation.

## Terminal Trace

The foreground terminal prints a live operator trace:

- heartbeat and claim status
- job start with ticket, source, recipe, and attempt count
- each sidecar operation start/end
- evidence upload file names and artifact ids
- one terminal summary line with final status, before/after state, evidence
  count, and message

The terminal trace is for live observability. Backend job events and evidence
artifacts remain the durable audit record.
