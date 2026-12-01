# Bounded generic synthesis via sv2v + native Yosys (NO technology library).
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/synthesis-attempt/run_bounded_sv2v_synth.ps1 `
#     -Snapshot C:\path\to\frozen\snapshot
#
# This reproduces the bounded artifact in artifacts/:
#   sv2v (SystemVerilog -> Verilog-2005)
#   -> native Yosys read_verilog (hierarchy preserved)
#   -> blackbox besm6_math / besm6_print / besm6_media
#   -> proc / opt / memory_map / techmap / opt / check
#   -> stat -hierarchy, stat -tech cmos
#   -> write_verilog -noexpr (generic $_* gate cells)
#   -> readback check with Yosys share/yosys/simcells.v + generated stubs
#
# WHAT THIS IS NOT
#   No Liberty file is read, no ABC technology mapping is done, no OpenSTA run
#   happens, and no SDC is timed.  The result is a GENERIC gate-level netlist
#   for the CPU + peripherals with three hosted services black-boxed.  It has
#   no library area, no fmax and no slack.  Do not call it mapped or signoff.
#   run_sta.ps1 rejects this netlist on purpose because it contains $_* cells.
#
# Exit codes: 0 all steps incl. readback passed; 2 snapshot/paths; 127 tool
# missing; otherwise the failing tool's exit code.

[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Snapshot,
  [string]$Yosys = '',
  [string]$Sv2v = '',
  [string]$OutDir = '',
  [string[]]$BlackBoxModules = @('besm6_math', 'besm6_print', 'besm6_media')
)

$ErrorActionPreference = 'Stop'

function Resolve-Yosys {
  param([string]$Explicit)
  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) { throw "yosys.exe not found at '$Explicit'" }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }
  $cmd = Get-Command yosys -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd -and $cmd.Source -match '\.exe$') { return $cmd.Source }
  foreach ($candidate in @(
      (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe'),
      (Join-Path $env:TEMP 'oss-cad-suite\bin\yosys.exe'),
      'C:\tools\oss-cad-suite\bin\yosys.exe')) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { return (Resolve-Path -LiteralPath $candidate).Path }
  }
  return $null
}

function Resolve-Sv2v {
  param([string]$Explicit)
  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) { throw "sv2v.exe not found at '$Explicit'" }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }
  $cmd = Get-Command sv2v -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd -and $cmd.Source -match '\.exe$') { return $cmd.Source }
  foreach ($candidate in @(
      (Join-Path $env:TEMP 'opencode\sv2v\sv2v-Windows\sv2v.exe'),
      'C:\tools\sv2v\sv2v.exe')) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { return (Resolve-Path -LiteralPath $candidate).Path }
  }
  return $null
}

if (-not (Test-Path -LiteralPath $Snapshot -PathType Container)) {
  Write-Host "BLOCKED: snapshot not found: $Snapshot"; exit 2
}
$Snapshot = (Resolve-Path -LiteralPath $Snapshot).Path
$fileList = Join-Path $Snapshot 'synth\complete\besm6_complete.f'
if (-not (Test-Path -LiteralPath $fileList -PathType Leaf)) {
  Write-Host "BLOCKED: source list not found: $fileList"; exit 2
}

$yosysExe = Resolve-Yosys -Explicit $Yosys
if (-not $yosysExe) {
  Write-Host 'BLOCKED: yosys not found. Pass -Yosys <path>; nothing is installed here.'; exit 127
}
$sv2vExe = Resolve-Sv2v -Explicit $Sv2v
if (-not $sv2vExe) {
  Write-Host 'BLOCKED: sv2v not found. Pass -Sv2v <path>; nothing is installed here.'; exit 127
}

$suiteRoot = Split-Path -Parent (Split-Path -Parent $yosysExe)
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}

if ([string]::IsNullOrWhiteSpace($OutDir)) { $OutDir = $PSScriptRoot }
New-Item -ItemType Directory -Force -Path (Join-Path $OutDir 'artifacts'), (Join-Path $OutDir 'logs') | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
$artifacts = Join-Path $OutDir 'artifacts'
$logs = Join-Path $OutDir 'logs'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$sv2vOut = Join-Path $artifacts 'all_sv2v.v'
$stubs = Join-Path $artifacts 'blackbox_stubs.v'
$netlist = Join-Path $artifacts 'besm6_soc_complete_generic_bb_gates.v'
$sv2vLog = Join-Path $logs "sv2v_$stamp.log"
$synthLog = Join-Path $logs "generic_bb_sv2v_$stamp.log"
$verifyLog = Join-Path $logs "verify_netlist_$stamp.log"

$files = Get-Content -LiteralPath $fileList |
  ForEach-Object { $_.Trim() } |
  Where-Object { $_ -match '^sv/.*\.sv$' }
if ($files.Count -eq 0) { Write-Host "BLOCKED: no .sv files in $fileList"; exit 2 }

Write-Host '=== Bounded generic synthesis (sv2v + native Yosys) ==='
Write-Host "Snapshot: $Snapshot"
Write-Host "Yosys:    $yosysExe"
Write-Host "sv2v:     $sv2vExe"
Write-Host "Blackbox: $($BlackBoxModules -join ', ')"
Write-Host 'Liberty:  none (generic internal gate cells only)'

Push-Location $Snapshot
try {
  Write-Host ''
  Write-Host "sv2v: $($files.Count) files -> $sv2vOut"
  & $sv2vExe -I sv/rtl @files 2> $sv2vLog | Set-Content -LiteralPath $sv2vOut -Encoding utf8
  $code = $LASTEXITCODE
  if ($code -ne 0) {
    Write-Host "RESULT: FAIL - sv2v exit $code; log: $sv2vLog"
    exit $code
  }

  $bbCommands = ($BlackBoxModules | ForEach-Object { "blackbox $_" }) -join '; '
  $scriptText = @(
    "read_verilog -sv `"$sv2vOut`"",
    'hierarchy -check -top besm6_soc_complete_top',
    $bbCommands,
    "write_verilog -blackboxes -noattr `"$stubs`"",
    'proc',
    'opt -full',
    'memory_map',
    'opt',
    'techmap',
    'opt',
    'check',
    'stat -hierarchy',
    'stat -tech cmos',
    "write_verilog -noexpr -noattr `"$netlist`""
  ) -join '; '

  Write-Host ''
  Write-Host "Yosys: $scriptText"
  & $yosysExe -Q -l $synthLog -p $scriptText 2>&1 | ForEach-Object { Write-Host $_ }
  $code = $LASTEXITCODE
  if ($code -ne 0) {
    Write-Host "RESULT: FAIL - yosys exit $code; log: $synthLog"
    exit $code
  }

  Write-Host ''
  Write-Host 'Readback check with Yosys simcells.v + generated stubs...'
  $readback = @(
    'read_verilog -lib +/simcells.v',
    "read_verilog -sv `"$stubs`"",
    "read_verilog -sv `"$netlist`"",
    'hierarchy -check -top besm6_soc_complete_top',
    'check',
    'stat -hierarchy'
  ) -join '; '
  & $yosysExe -Q -l $verifyLog -p $readback 2>&1 | ForEach-Object { Write-Host $_ }
  $code = $LASTEXITCODE
} finally {
  Pop-Location
}

if ($code -eq 0) {
  $size = (Get-Item -LiteralPath $netlist).Length
  $hash = (Get-FileHash -LiteralPath $netlist -Algorithm SHA256).Hash
  Write-Host ''
  Write-Host 'RESULT: bounded generic gate-level flow completed and read back cleanly.'
  Write-Host '        Hosted services are BLACK BOXES; no library, no area, no fmax.'
  Write-Host "Netlist: $netlist ($size bytes, SHA256 $hash)"
  Write-Host "Logs:    $synthLog ; $verifyLog"
} else {
  Write-Host ''
  Write-Host "RESULT: FAIL - readback/tool exit $code"
}
exit $code
