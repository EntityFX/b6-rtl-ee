# Tang Mega 60K static checks.
#
# Compiles the 32K board wrapper, runs the shared Tang boot smoke and the
# paged-MMU integration test, and optionally runs a Yosys/Slang hierarchy/stat
# pass.  No Gowin EDA is invoked; no fit, fmax, timing or bitstream claim is
# made by this script.
#
# Usage:
#   pwsh -NoProfile -File fpga/tang60k/run_checks.ps1
#   pwsh -NoProfile -File fpga/tang60k/run_checks.ps1 -Yosys
[CmdletBinding()]
param(
  [switch]$Yosys
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root
$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

function Find-Exe([string]$name, [string[]]$fallbacks) {
  $cmd = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd) { return $cmd.Source }
  foreach ($candidate in $fallbacks) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
  }
  return $null
}

$iverilog = Find-Exe 'iverilog' @(
  $(if ($env:IVERILOG_BIN) { Join-Path $env:IVERILOG_BIN 'iverilog.exe' }),
  (Join-Path $env:TEMP 'iverilog-portable\app\bin\iverilog.exe'),
  'C:\iverilog\bin\iverilog.exe'
)
$vvp = Find-Exe 'vvp' @(
  $(if ($env:IVERILOG_BIN) { Join-Path $env:IVERILOG_BIN 'vvp.exe' }),
  (Join-Path $env:TEMP 'iverilog-portable\app\bin\vvp.exe'),
  'C:\iverilog\bin\vvp.exe'
)
$yosysExe = Find-Exe 'yosys' @(
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe')
)

$sources = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'besm6_tang60k.f') |
  ForEach-Object { $_.Trim() } |
  Where-Object {
    $_ -and -not $_.StartsWith('//') -and -not $_.StartsWith('#') -and
    -not $_.StartsWith('+incdir+')
  }
if (-not $sources) { throw 'No RTL sources in besm6_tang60k.f' }

function Run-Step([string]$name, [scriptblock]$body) {
  $log = Join-Path $logDir "$name-$stamp.log"
  Write-Host "=== $name"
  $output = & $body 2>&1
  $output | Tee-Object -FilePath $log | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -ne 0) {
    throw "$name failed (exit $LASTEXITCODE); see $log"
  }
  Write-Host "PASS: $name"
}

if (-not $iverilog -or -not $vvp) {
  Write-Host 'BLOCKED: Icarus not found (set IVERILOG_BIN).'
  exit 127
}

Run-Step 'elaboration-32k' {
  $vvpOut = Join-Path $logDir "elaboration-32k-$stamp.vvp"
  & $iverilog -g2012 -s besm6_tang60k_top -I sv/rtl -o $vvpOut @sources
}

Run-Step 'smoke' {
  $vvpOut = Join-Path $logDir "smoke-$stamp.vvp"
  $smokeSrc = $sources + @('sv/tb/besm6_media_stub.sv',
                           'sv/tb/tb_besm6_tang138k.sv')
  & $iverilog -g2012 -DBESM6_SIM -s tb_besm6_tang138k `
    -I sv/rtl -o $vvpOut @smokeSrc
  if ($LASTEXITCODE -ne 0) { return }
  & $vvp $vvpOut
}

Run-Step 'paging-integration' {
  $vvpOut = Join-Path $logDir "paging-$stamp.vvp"
  $pagingSrc = $sources + @('sv/tb/tb_besm6_tang138k_paging.sv')
  & $iverilog -g2012 -s tb_besm6_tang138k_paging `
    -I sv/rtl -o $vvpOut @pagingSrc
  if ($LASTEXITCODE -ne 0) { return }
  & $vvp $vvpOut
}

if ($Yosys) {
  if (-not $yosysExe) {
    Write-Host 'BLOCKED: Yosys not found.'
    exit 127
  }
  Run-Step 'yosys-hierarchy' {
    $log = Join-Path $logDir "yosys-$stamp.log"
    $script = "read_slang -j 1 --unroll-limit 16000 --single-unit --no-proc " +
              "-f fpga/tang60k/besm6_tang60k.f --top besm6_tang60k_top; " +
              "hierarchy -check -top besm6_tang60k_top; stat"
    & $yosysExe -Q -m slang -l $log -p $script
  }
}

Write-Host 'ALL REQUESTED TANG 60K CHECKS PASSED'
