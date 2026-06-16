# Desktop Demo

This folder contains the Windows desktop non-connected MVP:

- `LegacyAccessAdmin`: a WinForms legacy access admin stand-in.
- `LegacyAccessSidecar`: a FlaUI-powered HTTP sidecar that operates the desktop app.

Build and run these inside the Windows VM, preferably from the shared folder:

```powershell
Z:
cd \access-automation-platform\samples\windows-desktop
dotnet build .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
dotnet build .\LegacyAccessSidecar\LegacyAccessSidecar.csproj
dotnet run --project .\LegacyAccessAdmin\LegacyAccessAdmin.csproj
```

In a second PowerShell window:

```powershell
dotnet run --project .\LegacyAccessSidecar\LegacyAccessSidecar.csproj -- --app-path "Z:\access-automation-platform\samples\windows-desktop\LegacyAccessAdmin\bin\Debug\net8.0-windows\LegacyAccessAdmin.exe" --evidence-dir "Z:\evidence"
```

The Linux engine should call the sidecar at:

```text
http://<windows-vm-ip>:5055
```

