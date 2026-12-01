# Icarus Verilog directed testbench for besm6_soc_complete_top.
#
# This is the functional sanity check (cold boot, hello.mem, MMU, timer IRQ).
# It adds the simulation-only media memory model and the testbench to the
# synthesizable source list; those two files are intentionally NOT in
# synth/complete/besm6_complete.f.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/run_iverilog_tb.ps1
#   pwsh -NoProfile -File synth/complete/run_iverilog_tb.ps1 -Mem sv/tb/fixtures/hello.mem

[CmdletBinding()]
param(
  [string]$Iverilog = '',
  [string]$Mem = 'sv/tb/fixtures/hello.mem',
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
$vvpExe = Join-Path (Split-Path -Parent $exe) 'vvp.exe'
if (-not (Test-Path -LiteralPath $vvpExe)) {
  Write-Host "BLOCKED: vvp.exe not found next to $exe"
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
$sources += @(
  'sv/tb/besm6_media_mem_sim.sv'
  'sv/tb/tb_besm6_soc_complete.sv'
)

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "iverilog_tb_complete_$stamp.log"
$vvp = Join-Path $logDir "tb_besm6_soc_complete_$stamp.vvp"

$iverilogArgs = @(
  '-g2012'
  '-I', 'sv/rtl'
  '-s', 'tb_besm6_soc_complete'
  '-o', $vvp
) + $sources

Write-Host "Icarus: $exe"
Write-Host "Command: iverilog $($iverilogArgs -join ' ')"

$compileLines = & $exe @iverilogArgs 2>&1
$code = $LASTEXITCODE
if (-not $NoLog) { $compileLines | Set-Content -LiteralPath $log }
$compileLines | ForEach-Object { Write-Host $_ }

if ($code -ne 0) {
  Write-Host ''
  Write-Host "RESULT: FAIL - iverilog compile exit code $code"
  if (-not $NoLog) { Write-Host "Log: $log" }
  exit $code
}

$runLines = & $vvpExe $vvp "+MEM=$Mem" 2>&1
$runCode = $LASTEXITCODE
$runLines | ForEach-Object { Write-Host $_ }
if (-not $NoLog) { $runLines | Add-Content -LiteralPath $log }

$text = $runLines -join "`n"
Write-Host ''
if ($runCode -eq 0 -and $text -match 'TB_BESM6_SOC_COMPLETE PASS') {
  Write-Host 'RESULT: PASS - directed testbench passed (cold boot, hello, MMU, timer IRQ).'
  if (-not $NoLog) { Write-Host "Log: $log" }
  exit 0
}
Write-Host "RESULT: FAIL - vvp exit code $runCode or missing PASS marker"
if (-not $NoLog) { Write-Host "Log: $log" }
exit 1
