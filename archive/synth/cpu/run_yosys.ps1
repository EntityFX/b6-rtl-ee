# Yosys CPU-only elaboration / RTL-check / generic-stat flow.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File archive/synth/cpu/run_yosys.ps1
#   pwsh -NoProfile -File archive/synth/cpu/run_yosys.ps1 -Yosys C:\path\yosys.exe
#
# This runs archive/synth/cpu/yosys_cpu.ys:
#   read_verilog -sv -> hierarchy -check -top besm6_core -> proc -> opt ->
#   check -> stat
# It is not a technology-mapped synthesis run: no area, cell-count or fmax
# claim can be made from its output.
#
# Logs are written to archive/synth/cpu/logs/ (ignored by the repo's *.log rule).

[CmdletBinding()]
param(
  [string]$Yosys = '',
  [switch]$NoLog
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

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
  if ($cmd) { return $cmd.Source }

  $fallbacks = @(
    (Join-Path $env:TEMP 'oss-cad-suite\bin\yosys.exe'),
    (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe'),
    'C:\tools\oss-cad-suite\bin\yosys.exe',
    'C:\msys64\mingw64\bin\yosys.exe',
    'C:\Program Files\Yosys\bin\yosys.exe'
  )
  foreach ($candidate in $fallbacks) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

$exe = Resolve-Yosys -Explicit $Yosys
if (-not $exe) {
  Write-Host 'BLOCKED: yosys not found on PATH or in known locations.'
  Write-Host '         Install Yosys (for example oss-cad-suite) or pass -Yosys <path>.'
  Write-Host '         No synthesis/check/stat results were produced.'
  exit 127
}

$suiteRoot = Split-Path -Parent (Split-Path -Parent $exe)
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}

# Keep the .f list and the .ys list from silently diverging.
$fileList = Join-Path $PSScriptRoot 'besm6_cpu.f'
$scriptFile = Join-Path $PSScriptRoot 'yosys_cpu.ys'

$fSources = Get-Content -LiteralPath $fileList |
  ForEach-Object { $_.Trim() } |
  Where-Object { $_ -match '\.sv$' } |
  Sort-Object -Unique

$ysText = Get-Content -LiteralPath $scriptFile -Raw
$ysSources = [regex]::Matches($ysText, 'sv/rtl/[A-Za-z0-9_./-]+\.sv') |
  ForEach-Object { $_.Value } |
  Sort-Object -Unique

$drift = Compare-Object -ReferenceObject $fSources -DifferenceObject $ysSources
if ($drift) {
  Write-Host 'ERROR: archive/synth/cpu/besm6_cpu.f and archive/synth/cpu/yosys_cpu.ys list different sources.'
  $drift | Format-Table -AutoSize | Out-String -Width 200 | Write-Host
  exit 2
}

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "yosys_cpu_$stamp.log"

$yosysArgs = @()
if (-not $NoLog) { $yosysArgs += @('-l', $log) }
$yosysArgs += @('-s', 'archive/synth/cpu/yosys_cpu.ys')

Write-Host "Yosys: $exe"
Write-Host "Sources: $($fSources.Count) files from archive/synth/cpu/besm6_cpu.f"
Write-Host "Command: yosys $($yosysArgs -join ' ')"

& $exe @yosysArgs 2>&1 | ForEach-Object { Write-Host $_ }
$code = $LASTEXITCODE

if ($code -eq 0) {
  Write-Host ''
  Write-Host 'RESULT: yosys flow completed (proc/opt/check/stat).'
  Write-Host '        This is not a mapped synthesis run: no area/fmax claim.'
  if (-not $NoLog) { Write-Host "Log: $log" }
} else {
  Write-Host ''
  Write-Host "RESULT: FAIL - yosys exit code $code"
  if (-not $NoLog -and (Test-Path -LiteralPath $log)) {
    $first = Select-String -LiteralPath $log -Pattern 'ERROR:|error:' |
      Select-Object -First 1
    if ($first) { Write-Host "First error: $($first.Line.Trim())" }
    Write-Host "Log: $log"
  }
}
exit $code
