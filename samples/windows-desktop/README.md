# Desktop Demo

This folder contains the Windows desktop non-connected MVP:

- `LegacyAccessAdmin`: a WinForms Payroll Management App stand-in.
- `LegacyAccessSidecar`: a FlaUI-powered HTTP sidecar that operates the desktop app.
- `payroll-users.seed.csv`: reset source data.
- `payroll-users.csv`: mutable runtime data used by the app.

For the end-to-end demo, run the wrapper from the Windows VM. It resets the CSV,
builds the desktop app, sidecar, and bot, starts the desktop app and sidecar,
then runs the bot.

```powershell
powershell -ExecutionPolicy Bypass -File Z:\access-automation-platform\scripts\windows\run-desktop-mvp.ps1 `
  -AgentToken "<token from /api/v1/agents/register>" `
  -BackendUrl "http://192.168.122.1:8000/api/v1" `
  -Continuous
```

Login: `admin / admin`.

The app is intentionally split into operator-style views:

- login
- employee list
- employee detail
- edit access
- review changes
- save confirmation
- activity / audit

The sidecar drives that same visible workflow. For successful access changes it
captures detail, edit, review, save confirmation, and final detail screenshots.
Idempotent, blocked, and business-error outcomes also return best-effort screen
evidence when the UI is reachable.

If you only want to inspect the app by hand, you can still run it directly:

```powershell
Z:
cd \access-automation-platform\samples\windows-desktop
.\reset-payroll-data.ps1
dotnet run --project .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
```

The Linux backend should call the sidecar at:

```text
http://<windows-vm-ip>:5055
```

See `PAYROLL_DEMO_DATA.md` for built-in ticket scenarios.
