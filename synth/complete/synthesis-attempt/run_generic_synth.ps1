# Generic (technology-independent) gate-level synthesis attempt.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/synthesis-attempt/run_generic_synth.ps1 `
#     -Snapshot C:\path\to\frozen\snapshot
#
#   # optional: also write the generic netlist into the output directory
#   pwsh -NoProfile -File ... -Snapshot ... -WriteNetlist
#
# The snapshot must be a pristine checkout/archive root that contains
# sv/rtl/ and synth/complete/besm6_complete.f.  The script never modifies the
# snapshot.
#
# WHAT IT DOES
#   read_slang -> hierarchy -check -> proc -> opt -full -> memory_map -> opt
#   -> techmap -> opt -> check -> stat -> stat -tech cmos
#   -> write_verilog -noexpr (only with -WriteNetlist)
#
# Known limit: the full flat SoC aborts in techmap on this Yosys build while
# lowering the 192-bit math logic (exit 3); the SAT-based `synth` default aborts
# earlier in `share` (0xC00000FD).  This script is honest about that failure;
# see README.md and run_bounded_sv2v_synth.ps1 for the bounded path.
#
# WHAT IT DOES NOT DO
#   No Liberty file, no ABC technology mapping, no OpenSTA, no SDC timing.
#   The output is a generic gate-level netlist (internal Yosys $_* cells) and
#   is explicitly NOT a mapped/signoff netlist.  No area/fmax/slack claim
#   follows.  Do not feed it to run_sta.ps1.
#
# Exit codes: 0 generic flow completed; 2 no snapshot/inputs; 127 tool missing;
#             otherwise the Yosys exit code.

[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Snapshot,
  [string]$Yosys = '',
  [string]$OutDir = '',
  [int]$UnrollLimit = 16000,
  [switch]$WriteNetlist
)

$ErrorActionPreference = 'Stop'

function Resolve-Yosys {
  param([string]$Explicit)
  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) {
      throw "yosys.exe not found at '$Explicit'"
    }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }
  $cmd = Get-Command yosys -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd -and $cmd.Source -match '\.exe$') { return $cmd.Source }
  $fallbacks = @(
    (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe'),
    (Join-Path $env:TEMP 'oss-cad-suite\bin\yosys.exe'),
    'C:\tools\oss-cad-suite\bin\yosys.exe'
  )
  foreach ($candidate in $fallbacks) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

if (-not (Test-Path -LiteralPath $Snapshot -PathType Container)) {
  Write-Host "BLOCKED: snapshot not found: $Snapshot"
  exit 2
}
$Snapshot = (Resolve-Path -LiteralPath $Snapshot).Path
$fileList = Join-Path $Snapshot 'synth\complete\besm6_complete.f'
if (-not (Test-Path -LiteralPath $fileList -PathType Leaf)) {
  Write-Host "BLOCKED: source list not found in snapshot: $fileList"
  exit 2
}
if ($UnrollLimit -lt 1) { throw 'UnrollLimit must be positive.' }

$exe = Resolve-Yosys -Explicit $Yosys
if (-not $exe) {
  Write-Host 'BLOCKED: yosys not found on PATH or in known locations.'
  Write-Host '         Pass -Yosys <path>; this script does not install anything.'
  exit 127
}
$suiteRoot = Split-Path -Parent (Split-Path -Parent $exe)
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}

# Refuse to pretend: this flow must not be pointed at a liberty.
if ($env:YOSYS_LIBERTY) {
  Write-Host 'WARNING: YOSYS_LIBERTY is set but ignored; this flow is generic only.'
}

if ([string]::IsNullOrWhiteSpace($OutDir)) {
  $OutDir = Join-Path $PSScriptRoot 'logs'
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $OutDir "generic_synth_$stamp.log"
$netlist = Join-Path $OutDir 'besm6_soc_complete_generic_gates.v'

$scriptParts = @(
  "read_slang -j 1 --unroll-limit $UnrollLimit --single-unit -f synth/complete/besm6_complete.f --top besm6_soc_complete_top",
  'hierarchy -check -top besm6_soc_complete_top',
  'proc',
  'opt -full',
  'memory_map',
  'opt',
  'techmap',
  'opt',
  'check',
  'stat',
  'stat -tech cmos'
)
if ($WriteNetlist) {
  $scriptParts += "write_verilog -noexpr -noattr $netlist"
}
$scriptText = $scriptParts -join '; '

Write-Host '=== Generic (NOT mapped) synthesis attempt ==='
Write-Host "Snapshot: $Snapshot"
Write-Host "Yosys:    $exe"
Write-Host "Log:      $log"
Write-Host "Netlist:  $(if ($WriteNetlist) { $netlist } else { 'not written (pass -WriteNetlist)' })"
Write-Host 'Liberty:  none (generic internal gate cells only)'
Write-Host ''
Write-Host "Command: yosys -Q -m slang -l `"$log`" -p `"$scriptText`""

Push-Location $Snapshot
try {
  & $exe -Q -m slang -l $log -p $scriptText 2>&1 |
    ForEach-Object { Write-Host $_ }
  $code = $LASTEXITCODE
} finally {
  Pop-Location
}

if ($code -eq 0) {
  Write-Host ''
  Write-Host 'RESULT: generic gate-level flow completed (Yosys internal $_* cells).'
  Write-Host '        NOT technology mapped. No area, fmax or slack number exists.'
  if ($WriteNetlist) { Write-Host "Netlist: $netlist" }
} else {
  Write-Host ''
  Write-Host "RESULT: FAIL - yosys exit code $code"
  if (Test-Path -LiteralPath $log) {
    $first = Select-String -LiteralPath $log -Pattern 'ERROR:|error:' |
      Select-Object -First 1
    if ($first) { Write-Host "First error: $($first.Line.Trim())" }
  }
  Write-Host "Log: $log"
}
exit $code
