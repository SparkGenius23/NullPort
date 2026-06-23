param(
    [Parameter(Mandatory = $true)]
    [string]$AgentToken,

    [string]$ShareRoot = "Z:\",

    [string]$BackendUrl = "http://192.168.122.1:8000/api/v1",

    [string]$AgentName = "payroll-bot-01",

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

function Stop-ExistingProcess {
    param([string]$Name)

    $processes = Get-Process -Name $Name -ErrorAction SilentlyContinue
    foreach ($process in $processes) {
        Write-Host "Stopping existing $Name PID $($process.Id)..."
        Stop-Process -Id $process.Id -Force
    }
    if ($processes) {
        Start-Sleep -Seconds 1
    }
}

$desktopRoot = Join-SharePath "access-automation-platform\samples\windows-desktop"
$resetScript = Join-Path $desktopRoot "reset-payroll-data.ps1"
$payrollSeedCsv = Join-Path $desktopRoot "payroll-users.seed.csv"
$payrollRuntimeCsv = Join-Path $desktopRoot "payroll-users.csv"
$adminProject = Join-Path $desktopRoot "LegacyAccessAdmin\LegacyAccessAdmin.csproj"
$sidecarProject = Join-Path $desktopRoot "LegacyAccessSidecar\LegacyAccessSidecar.csproj"
$agentRoot = Join-SharePath "access-automation-platform\agents\windows\AccessAutomation.Agent"
$agentProject = Join-Path $agentRoot "AccessAutomation.Agent.csproj"
$evidenceDir = Join-SharePath "evidence"
$sidecarStdoutLog = Join-Path $evidenceDir "sidecar.stdout.log"
$sidecarStderrLog = Join-Path $evidenceDir "sidecar.stderr.log"
$adminBuildDir = Join-Path $desktopRoot "LegacyAccessAdmin\bin\Debug\net8.0-windows"
$sidecarBuildDir = Join-Path $desktopRoot "LegacyAccessSidecar\bin\Debug\net8.0-windows"
$agentBuildDir = Join-Path $agentRoot "bin\Debug\net8.0"
$localRunRoot = Join-Path $env:TEMP "access-automation-mvp"
$localAdminDir = Join-Path $localRunRoot "LegacyAccessAdmin"
$localSidecarDir = Join-Path $localRunRoot "LegacyAccessSidecar"
$localAgentDir = Join-Path $localRunRoot "AccessAutomation.Agent"
$adminExe = Join-Path $localAdminDir "LegacyAccessAdmin.exe"
$sidecarExe = Join-Path $localSidecarDir "LegacyAccessSidecar.exe"
$agentExe = Join-Path $localAgentDir "AccessAutomation.Agent.exe"
$localPayrollSeedCsv = Join-Path $localAdminDir "payroll-users.seed.csv"
$localPayrollRuntimeCsv = Join-Path $localAdminDir "payroll-users.csv"

Write-Host "Share root: $ShareRoot"
Write-Host "Backend URL: $BackendUrl"
Write-Host "Evidence dir: $evidenceDir"
Write-Host "Sidecar stdout log: $sidecarStdoutLog"
Write-Host "Sidecar stderr log: $sidecarStderrLog"

New-Item -ItemType Directory -Force -Path $evidenceDir | Out-Null

Write-Host "Checking .NET SDK..."
Invoke-Checked "dotnet" @("--info")

Write-Host "Resetting payroll demo data..."
Invoke-Checked "powershell.exe" @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $resetScript)

Write-Host "Building desktop demo app..."
Invoke-Checked "dotnet" @("build", $adminProject)

Write-Host "Building FlaUI sidecar..."
Invoke-Checked "dotnet" @("build", $sidecarProject)

Write-Host "Building Windows agent..."
Invoke-Checked "dotnet" @("build", $agentProject)

Stop-ExistingProcess -Name "AccessAutomation.Agent"
Stop-ExistingProcess -Name "LegacyAccessSidecar"
Stop-ExistingProcess -Name "LegacyAccessAdmin"

Write-Host "Copying desktop app output to local temp run directory..."
New-Item -ItemType Directory -Force -Path $localAdminDir, $localSidecarDir, $localAgentDir | Out-Null
Copy-Item -Path (Join-Path $adminBuildDir "*") -Destination $localAdminDir -Recurse -Force
Copy-Item -Path $payrollSeedCsv -Destination $localPayrollSeedCsv -Force
Copy-Item -Path $payrollRuntimeCsv -Destination $localPayrollRuntimeCsv -Force

Write-Host "Copying sidecar output to local temp run directory..."
Copy-Item -Path (Join-Path $sidecarBuildDir "*") -Destination $localSidecarDir -Recurse -Force

Write-Host "Copying agent output to local temp run directory..."
Copy-Item -Path (Join-Path $agentBuildDir "*") -Destination $localAgentDir -Recurse -Force

$env:AAP_PAYROLL_USERS_CSV = $localPayrollRuntimeCsv

Write-Host "Starting Payroll Management App..."
$adminProcess = Start-Process -FilePath $adminExe -WorkingDirectory (Split-Path $adminExe) -PassThru
Start-Sleep -Seconds 3
if ($adminProcess.HasExited) {
    throw "Payroll Management App exited immediately. Expected CSV at $localPayrollRuntimeCsv"
}

$sidecarHealthy = $false
$sidecarProcess = $null
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:5055/health" -TimeoutSec 2 | Out-Null
    $sidecarHealthy = $true
}
catch {
    $sidecarHealthy = $false
}

if (-not $sidecarHealthy) {
    Write-Host "Starting FlaUI sidecar..."
    Remove-Item -Path $sidecarStdoutLog, $sidecarStderrLog -ErrorAction SilentlyContinue
    $sidecarArgs = @(
        "--app-path",
        $adminExe,
        "--evidence-dir",
        $evidenceDir
    )
    $sidecarProcess = Start-Process `
        -FilePath $sidecarExe `
        -ArgumentList $sidecarArgs `
        -WorkingDirectory $localSidecarDir `
        -RedirectStandardOutput $sidecarStdoutLog `
        -RedirectStandardError $sidecarStderrLog `
        -PassThru
}
else {
    Write-Host "FlaUI sidecar is already healthy."
}

Write-Host "Checking sidecar health..."
Wait-HttpHealthy `
    -Uri "http://127.0.0.1:5055/health" `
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
$env:AAP_AGENT_NAME = $AgentName
$env:AAP_DESKTOP_SIDECAR_URL = "http://127.0.0.1:5055"
$env:AAP_CLAIM_LIMIT = "1"
$env:AAP_POLL_SECONDS = "5"

$agentArgs = @()
if (-not $Continuous) {
    $agentArgs += "--once"
}

Write-Host "Starting Windows agent..."
Write-Host "Windows agent terminal will stream heartbeat, claim, recipe step, evidence upload, and completion logs."
& $agentExe @agentArgs
