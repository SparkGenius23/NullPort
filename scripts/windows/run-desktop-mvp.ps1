param(
    [Parameter(Mandatory = $true)]
    [string]$AgentToken,

    [string]$ShareRoot = "Z:\",

    [string]$BackendUrl = "http://192.168.122.1:8001/api/v1",

    [switch]$Continuous
)

$ErrorActionPreference = "Stop"

function Join-SharePath {
    param([string]$ChildPath)
    return Join-Path -Path $ShareRoot -ChildPath $ChildPath
}

function Invoke-Checked {
    param(
        [string]$Command,
        [string[]]$Arguments
    )

    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Command failed with exit code $LASTEXITCODE"
    }
}

function Write-LogTail {
    param(
        [string]$Path,
        [string]$Label
    )

    if (Test-Path $Path) {
        Write-Host "----- $Label -----"
        Get-Content -Path $Path -Tail 80 | Out-Host
        Write-Host "----- end $Label -----"
    }
}

function Wait-HttpHealthy {
    param(
        [string]$Uri,
        [int]$TimeoutSeconds,
        [System.Diagnostics.Process]$Process,
        [string]$ProcessName,
        [string]$StdoutLog,
        [string]$StderrLog
    )

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    do {
        try {
            return Invoke-RestMethod -Uri $Uri -TimeoutSec 2
        }
        catch {
            if ($null -ne $Process -and $Process.HasExited) {
                Write-LogTail -Path $StdoutLog -Label "$ProcessName stdout"
                Write-LogTail -Path $StderrLog -Label "$ProcessName stderr"
                throw "$ProcessName exited before becoming healthy. Exit code: $($Process.ExitCode)"
            }

            Start-Sleep -Seconds 1
        }
    } while ((Get-Date) -lt $deadline)

    Write-LogTail -Path $StdoutLog -Label "$ProcessName stdout"
    Write-LogTail -Path $StderrLog -Label "$ProcessName stderr"
    throw "Timed out waiting for $ProcessName at $Uri after $TimeoutSeconds seconds."
}

$desktopRoot = Join-SharePath "access-automation-platform\samples\windows-desktop"
$adminProject = Join-Path $desktopRoot "LegacyAccessAdmin\LegacyAccessAdmin.csproj"
$sidecarProject = Join-Path $desktopRoot "LegacyAccessSidecar\LegacyAccessSidecar.csproj"
$agentRoot = Join-SharePath "access-automation-platform\agents\windows\AccessAutomation.Agent"
$agentProject = Join-Path $agentRoot "AccessAutomation.Agent.csproj"
$evidenceDir = Join-SharePath "evidence"
$sidecarStdoutLog = Join-Path $evidenceDir "sidecar.stdout.log"
$sidecarStderrLog = Join-Path $evidenceDir "sidecar.stderr.log"
$adminBuildDir = Join-Path $desktopRoot "LegacyAccessAdmin\bin\Debug\net8.0-windows"
$localRunRoot = Join-Path $env:TEMP "access-automation-mvp"
$localAdminDir = Join-Path $localRunRoot "LegacyAccessAdmin"
$adminExe = Join-Path $localAdminDir "LegacyAccessAdmin.exe"

Write-Host "Share root: $ShareRoot"
Write-Host "Backend URL: $BackendUrl"
Write-Host "Evidence dir: $evidenceDir"

New-Item -ItemType Directory -Force -Path $evidenceDir | Out-Null

Write-Host "Checking .NET SDK..."
Invoke-Checked "dotnet" @("--info")

Write-Host "Building desktop demo app..."
Invoke-Checked "dotnet" @("build", $adminProject)

Write-Host "Building FlaUI sidecar..."
Invoke-Checked "dotnet" @("build", $sidecarProject)

Write-Host "Building Windows agent..."
Invoke-Checked "dotnet" @("build", $agentProject)

Write-Host "Copying desktop app output to local temp run directory..."
New-Item -ItemType Directory -Force -Path $localAdminDir | Out-Null
Copy-Item -Path (Join-Path $adminBuildDir "*") -Destination $localAdminDir -Recurse -Force

$adminProcess = Get-Process -Name "LegacyAccessAdmin" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($null -eq $adminProcess) {
    Write-Host "Starting Legacy Access Admin..."
    Start-Process -FilePath $adminExe -WorkingDirectory (Split-Path $adminExe)
    Start-Sleep -Seconds 3
}
else {
    Write-Host "Legacy Access Admin already running as PID $($adminProcess.Id)."
}

$sidecarHealthy = $false
$sidecarProcess = $null
try {
    Invoke-RestMethod -Uri "http://localhost:5055/health" -TimeoutSec 2 | Out-Null
    $sidecarHealthy = $true
}
catch {
    $sidecarHealthy = $false
}

if (-not $sidecarHealthy) {
    Write-Host "Starting FlaUI sidecar..."
    Remove-Item -Path $sidecarStdoutLog, $sidecarStderrLog -ErrorAction SilentlyContinue
    $sidecarArgs = @(
        "run",
        "--project",
        $sidecarProject,
        "--",
        "--app-path",
        $adminExe,
        "--evidence-dir",
        $evidenceDir
    )
    $sidecarProcess = Start-Process `
        -FilePath "dotnet" `
        -ArgumentList $sidecarArgs `
        -WorkingDirectory $desktopRoot `
        -RedirectStandardOutput $sidecarStdoutLog `
        -RedirectStandardError $sidecarStderrLog `
        -PassThru
}
else {
    Write-Host "FlaUI sidecar is already healthy."
}

Write-Host "Checking sidecar health..."
Wait-HttpHealthy `
    -Uri "http://localhost:5055/health" `
    -TimeoutSeconds 60 `
    -Process $sidecarProcess `
    -ProcessName "FlaUI sidecar" `
    -StdoutLog $sidecarStdoutLog `
    -StderrLog $sidecarStderrLog |
    Format-List

Write-Host "Checking backend health..."
Invoke-RestMethod -Uri "$BackendUrl/health" -TimeoutSec 10 | Format-List

$env:AAP_BACKEND_URL = $BackendUrl
$env:AAP_AGENT_TOKEN = $AgentToken
$env:AAP_AGENT_NAME = "win11-qemu-desktop-01"
$env:AAP_DESKTOP_SIDECAR_URL = "http://localhost:5055"
$env:AAP_CLAIM_LIMIT = "1"
$env:AAP_POLL_SECONDS = "5"

$agentArgs = @("run", "--project", $agentProject)
if (-not $Continuous) {
    $agentArgs += "--"
    $agentArgs += "--once"
}

Write-Host "Starting Windows agent..."
& dotnet @agentArgs
