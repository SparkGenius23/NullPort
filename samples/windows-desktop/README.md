# Desktop Demo

This folder contains the Windows desktop non-connected MVP:

- `LegacyAccessAdmin`: a WinForms Payroll Management App stand-in.
- `LegacyAccessSidecar`: a FlaUI-powered HTTP sidecar that operates the desktop app.
- `payroll-users.seed.csv`: reset source data.
- `payroll-users.csv`: mutable runtime data used by the app.

Build and run these inside the Windows VM, preferably from the shared folder:

```powershell
Z:
cd \access-automation-platform\samples\windows-desktop
.\reset-payroll-data.ps1
dotnet build .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
dotnet build .\LegacyAccessSidecar\LegacyAccessSidecar.csproj
dotnet run --project .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
```

Login: `admin / admin`.

In a second PowerShell window:

```powershell
dotnet run --project .\LegacyAccessSidecar\LegacyAccessSidecar.csproj -- --app-path "Z:\access-automation-platform\samples\windows-desktop\LegacyAccessAdmin\bin\Debug\net8.0-windows\LegacyAccessAdmin.exe" --evidence-dir "Z:\evidence"
```

The Linux backend should call the sidecar at:

```text
http://<windows-vm-ip>:5055
```

Run the Windows bot as `payroll-bot-01` with the backend token:

```powershell
$env:AAP_AGENT_NAME = "payroll-bot-01"
$env:AAP_BACKEND_URL = "http://<linux-host>:8000/api/v1"
$env:AAP_DESKTOP_SIDECAR_URL = "http://localhost:5055"
$env:AAP_AGENT_TOKEN = "<token from /api/v1/agents/register>"
dotnet run --project ..\..\agents\windows\AccessAutomation.Agent\AccessAutomation.Agent.csproj
```

See `PAYROLL_DEMO_DATA.md` for built-in ticket scenarios.
