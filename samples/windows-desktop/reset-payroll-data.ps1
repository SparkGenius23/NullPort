$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$seed = Join-Path $root "payroll-users.seed.csv"
$runtime = Join-Path $root "payroll-users.csv"

Copy-Item -Path $seed -Destination $runtime -Force
Write-Host "Reset payroll demo data: $runtime"
