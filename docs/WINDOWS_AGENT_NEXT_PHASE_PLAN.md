# Windows Agent Next Phase Plan

Date: 2026-06-16

## 1. Current State

The backend and UI now prove the intake/control-plane side:

- ServiceNow connection can be tested from the UI.
- ServiceNow tickets can be pulled and persisted in PostgreSQL.
- Jobs can be queued manually and displayed in the UI.
- The backend already exposes agent registration, heartbeat, claim, event,
  evidence upload, complete, and fail APIs.
- A C# Windows agent scaffold already exists under
  `agents/windows/AccessAutomation.Agent`.

What is not running yet:

- No Windows agent process is registered/running in the VM.
- No job has been claimed by a real agent.
- No desktop app has been automated from the platform loop yet.
- ServiceNow tickets are not yet converted into automation jobs.

## 2. Install Decisions

### Arch Linux Host

Install .NET 8 SDK on Arch so we can edit, restore, and build .NET agent code
from the host when useful.

Recommended packages:

```bash
sudo pacman -Syu
sudo pacman -S dotnet-sdk-8.0 aspnet-targeting-pack-8.0
dotnet --info
```

Why these packages:

- `dotnet-sdk-8.0` matches the current project target framework.
- `aspnet-targeting-pack-8.0` is useful when restoring/building projects that
  use `Microsoft.NET.Sdk.Web`, such as the sidecar.

The Windows-specific app/sidecar still needs to be built and run inside Windows
because FlaUI and WinForms require a Windows desktop session.

### Windows 11 VM

Install the .NET 8 SDK x64 in Windows. The SDK includes the .NET runtime,
desktop runtime, and ASP.NET Core runtime, so we do not need separate runtime
installers for development.

Preferred command in an Administrator PowerShell:

```powershell
winget install Microsoft.DotNet.SDK.8
dotnet --info
```

Manual installer fallback:

```text
https://dotnet.microsoft.com/en-us/download/dotnet/thank-you/sdk-8.0.422-windows-x64-installer
```

Direct installer URL from Microsoft:

```text
https://builds.dotnet.microsoft.com/dotnet/Sdk/8.0.422/dotnet-sdk-8.0.422-win-x64.exe
```

## 3. Desktop Automation Shape

For the first demo, use the existing desktop demo instead of a random real
vendor app.

Existing demo components:

- `samples/windows-desktop/LegacyAccessAdmin`: WinForms legacy access admin stand-in.
- `samples/windows-desktop/LegacyAccessSidecar`: FlaUI-powered HTTP sidecar that controls
  the WinForms app.
- `agents/windows/AccessAutomation.Agent`: Windows agent that polls the backend,
  claims jobs, calls the sidecar, uploads evidence, and completes/fails jobs.

This is the right MVP because it demonstrates the hard part without licensing,
installer, or test-data risk from a real vendor app.

## 4. Component Flow

```text
ServiceNow ticket sync
        |
        v
PostgreSQL ticket snapshots
        |
        v
Manual/API job queued for MVP
        |
        v
Windows agent claims job by capability: desktop_fla_ui
        |
        v
Agent calls local sidecar: http://127.0.0.1:5055/operation
        |
        v
FlaUI controls Legacy Access Admin
        |
        v
Sidecar saves screenshot evidence to Z:\evidence
        |
        v
Agent uploads evidence and completes/fails job
        |
        v
UI shows job status, events, evidence
```

## 5. FlaUI Decision

Use FlaUI for the Windows desktop automation layer.

Reason:

- It wraps Microsoft UI Automation and supports WinForms/WPF/Win32 style apps.
- It gives C# APIs for launching/attaching to apps, finding elements by
  automation id, invoking controls, reading values, and capturing screenshots.
- It fits a Windows agent running inside an interactive Windows VM session.

Current packages in the sidecar:

```xml
<PackageReference Include="FlaUI.Core" Version="5.0.0" />
<PackageReference Include="FlaUI.UIA3" Version="5.0.0" />
```

Keep these pinned for the MVP so the demo is stable.

## 6. Next Implementation Slice

### Slice 1: Prove Toolchain

On Arch:

```bash
dotnet --info
dotnet build agents/windows/AccessAutomation.Agent/AccessAutomation.Agent.csproj
```

In Windows:

```powershell
dotnet --info
cd Z:\access-automation-platform\samples\windows-desktop
dotnet build .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
dotnet build .\LegacyAccessSidecar\LegacyAccessSidecar.csproj
cd Z:\access-automation-platform\agents\windows
dotnet build .\AccessAutomation.Agent\AccessAutomation.Agent.csproj
```

### Slice 2: Run Demo App And Sidecar

In Windows PowerShell terminal 1:

```powershell
cd Z:\access-automation-platform\samples\windows-desktop
dotnet run --project .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
```

In Windows PowerShell terminal 2:

```powershell
cd Z:\access-automation-platform\samples\windows-desktop
dotnet run --project .\LegacyAccessSidecar\LegacyAccessSidecar.csproj -- `
  --listen "http://0.0.0.0:5055" `
  --app-path "Z:\access-automation-platform\samples\windows-desktop\LegacyAccessAdmin\bin\Debug\net8.0-windows\LegacyAccessAdmin.exe" `
  --evidence-dir "Z:\evidence"
```

From Linux:

```bash
curl http://<windows-vm-ip>:5055/health
```

For the current VM run, use the helper script copied to the Samba share:

```powershell
powershell -ExecutionPolicy Bypass -File Z:\access-automation-platform\scripts\windows\run-desktop-mvp.ps1 `
  -AgentToken "<agent-token-from-registration>" `
  -ShareRoot "Z:\"
```

The script builds the demo app, FlaUI sidecar, and Windows agent, starts the
demo app and sidecar, checks health, then runs the agent once by default. Add
`-Continuous` to keep the agent polling.

### Slice 3: Register Agent

From Linux:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/agents/register \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "win-vm-01",
    "hostname": "win-vm-01",
    "os": "windows",
    "version": "0.1.0",
    "capabilities": ["desktop_fla_ui"]
  }'
```

Save the returned token.

### Slice 4: Run Agent Once

In Windows PowerShell:

```powershell
$env:AAP_BACKEND_URL = "http://192.168.122.1:8001/api/v1"
$env:AAP_AGENT_TOKEN = "<token-returned-by-register>"
$env:AAP_AGENT_NAME = "win-vm-01"
$env:AAP_DESKTOP_SIDECAR_URL = "http://127.0.0.1:5055"

cd Z:\access-automation-platform\agents\windows
dotnet run --project .\AccessAutomation.Agent\AccessAutomation.Agent.csproj -- --once
```

Expected result:

- Agent appears online in UI.
- One queued job moves from `queued` to `claimed`, then terminal status.
- Job detail shows events.
- Evidence table contains uploaded screenshot metadata.

### Slice 5: Run Agent Continuously

After run-once works:

```powershell
dotnet run --project .\AccessAutomation.Agent\AccessAutomation.Agent.csproj
```

Keep concurrency at 1 for the MVP. Desktop apps share one Windows session and
parallel UI automation is fragile.

## 7. Job Test Cases

Use these manual jobs first:

| Action | Employee | Role | Expected |
| --- | --- | --- | --- |
| grant | E1001 | Payroll Viewer | succeeds or already_present |
| remove | E1002 | Inventory Clerk | succeeds or already_absent |
| remove | ADM001 | System Admin | blocked/escalated because final admin |
| remove | SVC_PAYROLL | Payroll Viewer | blocked/escalated because service account |

## 8. What To Defer

Do not build these until the first end-to-end desktop job works:

- ServiceNow ticket-to-job auto-expansion.
- ServiceNow work-note/status writeback.
- Multi-agent scheduling.
- Windows service installer.
- Video capture.
- Mainframe/runtime plugins.
- Full recipe library UI.

## 9. How Much Older Code To Reuse

Use older repo material as reference, not as something to copy wholesale.

Keep now:

- The desktop demo app and sidecar concept.
- The recipe/state-transition ideas.
- The evidence/audit expectations.

Defer/reuse later:

- Larger recipe library abstractions.
- Mainframe/web runtime adapters.
- Advanced policy and exception handling.
- ServiceNow writeback patterns.

Reason:

- The new platform already has a cleaner control-plane model.
- Pull-agent execution is the core product architecture.
- Copying old abstractions now would slow the demo before the first desktop job
  is proven.

## 10. Sources Checked

- Microsoft .NET Linux install guidance:
  `https://learn.microsoft.com/en-us/dotnet/core/install/linux`
- Arch package for `dotnet-sdk-8.0`:
  `https://archlinux.org/packages/extra/x86_64/dotnet-sdk-8.0/`
- Microsoft .NET Windows install guidance:
  `https://learn.microsoft.com/en-us/dotnet/core/install/windows`
- Microsoft .NET 8 SDK download page:
  `https://dotnet.microsoft.com/en-us/download/dotnet/8.0`
- Windows x64 .NET 8 SDK installer:
  `https://dotnet.microsoft.com/en-us/download/dotnet/thank-you/sdk-8.0.422-windows-x64-installer`
- NuGet FlaUI packages:
  `https://www.nuget.org/packages/FlaUI.Core/5.0.0`
  `https://www.nuget.org/packages/FlaUI.UIA3/5.0.0`
- FlaUI GitHub:
  `https://github.com/FlaUI/FlaUI`
