# First OpenSTA attempt for the unified SoC.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/run_opensta.ps1 `
#     -Liberty C:\path\cells.lib -Netlist C:\path\besm6_soc_complete_netlist.v
#
# Required inputs, all deliberately explicit:
#   - sta.exe / OpenSTA on PATH or in known locations
#   - a target liberty file (.lib) for the standard-cell/FPGA primitives
#   - a gate-level netlist mapped to that liberty file
#   - synth/complete/besm6_complete.sdc (placeholder constraints)
#
# Without all four this script reports BLOCKED and produces no timing numbers.
# Do not substitute a generic Yosys netlist ($_AND_ etc.) for a mapped netlist:
# OpenSTA cannot link it without a matching library.

[CmdletBinding()]
param(
  [string]$Sta = '',
  [string]$Liberty = '',
  [string]$Netlist = '',
  [string]$Sdc = 'synth/complete/besm6_complete.sdc',
  [switch]$NoLog
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

function Resolve-Sta {
  param([string]$Explicit)
  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) {
      throw "sta.exe not found at '$Explicit'"
    }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }
  $cmd = Get-Command sta -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd -and $cmd.Source -match '\.exe$') { return $cmd.Source }
  $fallbacks = @(
    (Join-Path $env:TEMP 'oss-cad-suite\bin\sta.exe'),
    'C:\Users\sysadm\AppData\Local\Temp\opencode\oss-cad\oss-cad-suite\bin\sta.exe',
    'C:\tools\opensta\sta.exe',
    'C:\OpenSTA\sta.exe'
  )
  foreach ($candidate in $fallbacks) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "opensta_attempt_$stamp.log"

$exe = Resolve-Sta -Explicit $Sta
$missing = @()
if (-not $exe) { $missing += 'OpenSTA (sta.exe)' }
if (-not $Liberty -or -not (Test-Path -LiteralPath $Liberty -PathType Leaf)) {
  $missing += 'timing liberty file (-Liberty <cells.lib>)'
}
if (-not $Netlist -or -not (Test-Path -LiteralPath $Netlist -PathType Leaf)) {
  $missing += 'mapped gate-level netlist (-Netlist <netlist.v>)'
}
if (-not (Test-Path -LiteralPath $Sdc -PathType Leaf)) {
  $missing += "SDC ($Sdc)"
}

$lines = @(
  "OpenSTA attempt $(Get-Date -Format o)",
  "sta: $(if ($exe) { $exe } else { 'MISSING' })",
  "liberty: $(if ($Liberty) { $Liberty } else { 'MISSING' })",
  "netlist: $(if ($Netlist) { $Netlist } else { 'MISSING' })",
  "sdc: $Sdc",
  ''
)

if ($missing.Count -gt 0) {
  $lines += 'RESULT: BLOCKED'
  foreach ($item in $missing) { $lines += "MISSING: $item" }
  $lines += 'timingStatus=unknown; no timing numbers produced.'
  $lines | ForEach-Object { Write-Host $_ }
  if (-not $NoLog) { $lines | Set-Content -LiteralPath $log; Write-Host "Log: $log" }
  exit 127
}

$tcl = Join-Path $logDir "opensta_$stamp.tcl"
@"
read_liberty {$Liberty}
read_verilog {$Netlist}
link_design besm6_soc_complete_top
read_sdc {$Sdc}
check_setup -verbose
report_clock_properties
report_checks -path_delay max -format full_clock_expanded
report_checks -path_delay min -format full_clock_expanded
report_checks -unconstrained
report_tns
report_wns
exit
"@ | Set-Content -LiteralPath $tcl

$lines += "Command: sta -no_init -exit $tcl"
$lines | ForEach-Object { Write-Host $_ }

& $exe -no_init -exit $tcl 2>&1 | Tee-Object -FilePath $log -Append |
  ForEach-Object { Write-Host $_ }
$code = $LASTEXITCODE
Write-Host ''
Write-Host "RESULT: OpenSTA exit code $code"
Write-Host "Log: $log"
exit $code
