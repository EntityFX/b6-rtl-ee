# Icarus Verilog CPU-only parse + elaboration baseline.
#
# Icarus is a simulator, not a synthesizer: a PASS here means the CPU-only
# source set parses and elaborates around besm6_core.  It does not report
# latches, multiple drivers, unconstrained nets, cell counts or timing.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File archive/synth/cpu/run_iverilog_elab.ps1
#   pwsh -NoProfile -File archive/synth/cpu/run_iverilog_elab.ps1 -Iverilog C:\path\iverilog.exe
#
# Logs and the elaboration .vvp are written to archive/synth/cpu/logs/.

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
  Write-Host '         Install Icarus Verilog or pass -Iverilog <path>.'
  exit 127
}

$fileList = Join-Path $PSScriptRoot 'besm6_cpu.f'
$sources = Get-Content -LiteralPath $fileList |
  ForEach-Object { $_.Trim() } |
  Where-Object {
    $_ -and
    -not $_.StartsWith('//') -and
    -not $_.StartsWith('#') -and
    -not $_.StartsWith('+incdir+')
  }
if (-not $sources) {
  throw "No sources found in $fileList"
}

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "iverilog_elab_$stamp.log"
$vvp = Join-Path $logDir "besm6_cpu_elab_$stamp.vvp"

$iverilogArgs = @(
  '-g2012'
  '-Wall'
  '-I', 'sv/rtl'
  '-s', 'besm6_core'
  '-o', $vvp
) + $sources

Write-Host "Icarus: $exe"
Write-Host "Sources: $($sources.Count) files from archive/synth/cpu/besm6_cpu.f"
Write-Host "Command: iverilog $($iverilogArgs -join ' ')"

if ($NoLog) {
  & $exe @iverilogArgs 2>&1 | ForEach-Object { Write-Host $_ }
} else {
  & $exe @iverilogArgs 2>&1 | Tee-Object -FilePath $log | ForEach-Object { Write-Host $_ }
}
$code = $LASTEXITCODE

if ($code -eq 0) {
  Write-Host ''
  Write-Host 'RESULT: PASS - CPU-only set parses and elaborates (besm6_core).'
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
