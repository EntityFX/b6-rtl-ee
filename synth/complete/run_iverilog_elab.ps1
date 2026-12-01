# Icarus Verilog elaboration sanity check for the unified SoC top.
#
# Icarus is a simulator, not a synthesizer: PASS means the synthesizable RTL
# source set parses and elaborates around besm6_soc_complete_top.  It does not
# report latches, multiple drivers, cell counts or timing.
#
# This compiles the RTL only (no testbench, no simulation-only media memory
# model); see synth/complete/run_iverilog_tb.ps1 for the directed testbench.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/run_iverilog_elab.ps1
#   pwsh -NoProfile -File synth/complete/run_iverilog_elab.ps1 -Iverilog C:\path\iverilog.exe

[CmdletBinding()]
param(
  [string]$Iverilog = '',
  [switch]$NoLog
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

function Resolve-Iverilog {
  param([string]$Explicit)
  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) {
      throw "iverilog.exe not found at '$Explicit'"
    }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }
  $cmd = Get-Command iverilog -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd) { return $cmd.Source }
  $fallbacks = @()
  if ($env:IVERILOG_BIN) { $fallbacks += (Join-Path $env:IVERILOG_BIN 'iverilog.exe') }
  $fallbacks += @(
    (Join-Path $env:TEMP 'iverilog-portable\app\bin\iverilog.exe'),
    'C:\iverilog\bin\iverilog.exe',
    'C:\Program Files\iverilog\bin\iverilog.exe'
  )
  foreach ($candidate in $fallbacks) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

$exe = Resolve-Iverilog -Explicit $Iverilog
if (-not $exe) {
  Write-Host 'BLOCKED: iverilog not found on PATH or in known portable locations.'
  exit 127
}

$fileList = Join-Path $PSScriptRoot 'besm6_complete.f'
$sources = Get-Content -LiteralPath $fileList |
  ForEach-Object { $_.Trim() } |
  Where-Object {
    $_ -and
    -not $_.StartsWith('//') -and
    -not $_.StartsWith('#') -and
    -not $_.StartsWith('+incdir+')
  }
if (-not $sources) { throw "No sources found in $fileList" }

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "iverilog_elab_complete_$stamp.log"
$vvp = Join-Path $logDir "besm6_complete_elab_$stamp.vvp"

$iverilogArgs = @(
  '-g2012'
  '-Wall'
  '-I', 'sv/rtl'
  '-s', 'besm6_soc_complete_top'
  '-o', $vvp
) + $sources

Write-Host "Icarus: $exe"
Write-Host "Sources: $($sources.Count) files from synth/complete/besm6_complete.f"
Write-Host "Command: iverilog $($iverilogArgs -join ' ')"

if ($NoLog) {
  & $exe @iverilogArgs 2>&1 | ForEach-Object { Write-Host $_ }
} else {
  & $exe @iverilogArgs 2>&1 | Tee-Object -FilePath $log | ForEach-Object { Write-Host $_ }
}
$code = $LASTEXITCODE

if ($code -eq 0) {
  Write-Host ''
  Write-Host 'RESULT: PASS - unified SoC RTL parses and elaborates (besm6_soc_complete_top).'
  if (-not $NoLog) { Write-Host "Log: $log" }
} else {
  Write-Host ''
  Write-Host "RESULT: FAIL - iverilog exit code $code"
  if (-not $NoLog -and (Test-Path -LiteralPath $log)) {
    $first = Select-String -LiteralPath $log -Pattern 'error|sorry' |
      Select-Object -First 1
    if ($first) { Write-Host "First diagnostic: $($first.Line.Trim())" }
    Write-Host "Log: $log"
  }
}
exit $code
