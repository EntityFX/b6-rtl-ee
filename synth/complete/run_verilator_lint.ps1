# Verilator lint-only baseline for the unified SoC (besm6_soc_complete_top).
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1
#   pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1 -Strict
#   pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1 -Verilator C:\path\verilator.exe
#
# Default mode keeps -Wno-fatal so every diagnostic is collected in one run;
# -Strict removes it (warnings become a non-zero exit) for CI gating.
#
# Documented waivers (keep this list short and justified):
#   DECLFILENAME    besm6_pkg.sv also defines besm6_fpu_pkg via an `include.
#                   Renaming would break the single-package compile list used
#                   by the simulation harness.
#   UNUSEDSIGNAL    Observability/debug ports are intentionally exposed by the
#                   complete top and left unread inside it.
#   UNUSEDPARAM    Reserved ISA/encoding constants in besm6_pkg / besm6_fpu_pkg.
#   PINCONNECTEMPTY Structural wrapper instances intentionally leave optional
#                   observability outputs open.
#
# Deliberately NOT waived: LATCH, MULTIDRIVEN, UNDRIVEN, WIDTH, CASEINCOMPLETE,
# BLKSEQ, COMBDLY, IMPLICIT.  Those are exactly the classes this baseline is
# meant to surface.

[CmdletBinding()]
param(
  [string]$Verilator = '',
  [switch]$Strict,
  [switch]$NoLog,
  [string[]]$ExtraArgs = @()
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

function Resolve-Verilator {
  param([string]$Explicit)

  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) {
      throw "verilator.exe not found at '$Explicit'"
    }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }

  $cmd = Get-Command verilator -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd -and $cmd.Source -match '\.exe$') { return $cmd.Source }

  # Windows OSS CAD Suite ships verilator_bin.exe (the Perl `verilator`
  # wrapper has no .exe extension and is not found by Get-Command).
  $fallbacks = @(
    (Join-Path $env:TEMP 'oss-cad-suite\bin\verilator_bin.exe'),
    'C:\Users\sysadm\AppData\Local\Temp\opencode\oss-cad\oss-cad-suite\bin\verilator_bin.exe',
    (Join-Path $env:TEMP 'oss-cad-suite\bin\verilator.exe'),
    'C:\tools\oss-cad-suite\bin\verilator.exe',
    'C:\msys64\mingw64\bin\verilator.exe',
    'C:\Program Files\Verilator\bin\verilator.exe'
  )
  foreach ($candidate in $fallbacks) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

$exe = Resolve-Verilator -Explicit $Verilator
if (-not $exe) {
  Write-Host 'BLOCKED: verilator not found on PATH or in known locations.'
  Write-Host '         Install Verilator or pass -Verilator <path>.'
  Write-Host '         No lint results were produced.'
  exit 127
}

# The portable Windows OSS CAD Suite needs its bin/ and lib/ directories on
# PATH so the DLLs resolve.  No system-wide change.
$suiteRoot = Split-Path -Parent (Split-Path -Parent $exe)
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:VERILATOR_ROOT = Join-Path $suiteRoot 'share\verilator'
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "verilator_lint_$stamp.log"
$objDir = Join-Path $logDir 'verilator_obj'

$waivers = @(
  '-Wno-DECLFILENAME',
  '-Wno-UNUSEDSIGNAL',
  '-Wno-UNUSEDPARAM',
  '-Wno-PINCONNECTEMPTY'
)

$verilatorArgs = @(
  '--lint-only',
  '-Wall',
  '--top-module', 'besm6_soc_complete_top',
  '-f', 'synth/complete/besm6_complete.f',
  '--Mdir', $objDir
)
if (-not $Strict) { $verilatorArgs += '-Wno-fatal' }
$verilatorArgs += $waivers
$verilatorArgs += $ExtraArgs

Write-Host "Verilator: $exe"
Write-Host "Mode: $(if ($Strict) { 'strict' } else { 'collect-all (-Wno-fatal)' })"
Write-Host "Command: verilator $($verilatorArgs -join ' ')"

if ($NoLog) {
  & $exe @verilatorArgs 2>&1 | ForEach-Object { Write-Host $_ }
} else {
  & $exe @verilatorArgs 2>&1 | Tee-Object -FilePath $log | ForEach-Object { Write-Host $_ }
}
$code = $LASTEXITCODE

$counts = @{}
if (-not $NoLog -and (Test-Path -LiteralPath $log)) {
  foreach ($m in (Select-String -LiteralPath $log -Pattern '%Warning-([A-Z0-9_]+)' -AllMatches)) {
    foreach ($hit in $m.Matches) {
      $name = $hit.Groups[1].Value
      $counts[$name] = 1 + [int]$counts[$name]
    }
  }
}

Write-Host ''
if ($code -eq 0) {
  Write-Host "RESULT: lint completed ($($counts.Values | Measure-Object -Sum | Select-Object -ExpandProperty Sum) warnings collected)."
} else {
  Write-Host "RESULT: lint failed with exit code $code."
}
if ($counts.Count -gt 0) {
  Write-Host 'Warning classes:'
  $counts.GetEnumerator() | Sort-Object Name |
    ForEach-Object { Write-Host ("  {0}: {1}" -f $_.Key, $_.Value) }
}
if (-not $NoLog) { Write-Host "Log: $log" }
exit $code
