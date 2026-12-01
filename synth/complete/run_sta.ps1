# Fail-closed STA gate for besm6_soc_complete_top.
#
# Usage:
#   pwsh -NoProfile -File synth/complete/run_sta.ps1 `
#     -TargetSpec synth/complete/targets/my-target.json
#
#   pwsh -NoProfile -File synth/complete/run_sta.ps1 `
#     -TargetSpec synth/complete/targets/my-target.json -PreflightOnly
#
# The default path requires a target manifest because the first mapped-netlist
# gate needs recorded technology, black-box and memory-mapping policy.  The
# legacy explicit-input path is still available for a probe, but only with
# -AllowUnrecordedPolicy, and it never fabricates timing numbers.
#
# Without OpenSTA, a liberty file, a mapped netlist and a non-placeholder SDC
# this script prints RESULT: BLOCKED and exits 127.  It does not fall back to
# the placeholder SDC, generic Yosys cells or a simulation result.

[CmdletBinding()]
param(
  [string]$TargetSpec = '',
  [string]$Sta = '',
  [string]$Liberty = '',
  [string]$Netlist = '',
  [string]$Sdc = '',
  [string]$Top = '',
  [switch]$PreflightOnly,
  [switch]$AllowUnrecordedPolicy,
  [switch]$NoLog
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

function Resolve-RepoPath {
  param([string]$Path)
  if ([string]::IsNullOrWhiteSpace($Path)) { return $null }
  if ([IO.Path]::IsPathRooted($Path)) { return $Path }
  return (Join-Path $root $Path)
}

function Test-Blank {
  param($Value)
  return ($null -eq $Value) -or ($Value -is [string] -and [string]::IsNullOrWhiteSpace($Value))
}

function Test-PositiveNumber {
  param($Value)
  if (Test-Blank $Value) { return $false }
  $number = 0.0
  return ([double]::TryParse([string]$Value, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$number) -and $number -gt 0)
}

function Test-NonNegativeNumber {
  param($Value)
  if (Test-Blank $Value) { return $false }
  $number = 0.0
  return ([double]::TryParse([string]$Value, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$number) -and $number -ge 0)
}

function Resolve-Sta {
  param([string]$Explicit, [string]$FromManifest)
  # An explicit path wins.  If it is present but wrong, report it rather than
  # silently substituting the manifest or PATH.
  if (-not (Test-Blank $Explicit)) {
    $explicitPath = Resolve-RepoPath $Explicit
    if (Test-Path -LiteralPath $explicitPath -PathType Leaf) {
      return (Resolve-Path -LiteralPath $explicitPath).Path
    }
    return $null
  }
  # A manifest path is also authoritative when present.
  if (-not (Test-Blank $FromManifest)) {
    $manifestPath = Resolve-RepoPath $FromManifest
    if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
      return (Resolve-Path -LiteralPath $manifestPath).Path
    }
    return $null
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
$log = Join-Path $logDir "sta_$stamp.log"

$missing = [System.Collections.Generic.List[string]]::new()
function Add-Missing {
  param([string]$Item)
  if (-not $missing.Contains($Item)) { $missing.Add($Item) }
}

$spec = $null
$specPath = $null
if (-not (Test-Blank $TargetSpec)) {
  $specPath = Resolve-RepoPath $TargetSpec
  if (-not (Test-Path -LiteralPath $specPath -PathType Leaf)) {
    Add-Missing "target manifest not found: $specPath"
  } else {
    try {
      $spec = Get-Content -LiteralPath $specPath -Raw | ConvertFrom-Json
    } catch {
      Add-Missing "target manifest is not valid JSON: $($_.Exception.Message)"
    }
  }
}

$manifestLibs = @()
if ($spec) {
  if (Test-Blank $spec.targetName) { Add-Missing 'targetName' }
  if (Test-Blank $spec.kind) {
    Add-Missing 'kind (asic|fpga)'
  } elseif ($spec.kind -notin @('asic', 'fpga')) {
    Add-Missing "kind (must be asic|fpga, got '$($spec.kind)')"
  }
  if (Test-Blank $spec.top) { Add-Missing 'top' }
  if (Test-Blank $spec.technology.libraryId) { Add-Missing 'technology.libraryId' }
  if (Test-Blank $spec.technology.corner) { Add-Missing 'technology.corner' }
  if ($spec.kind -eq 'asic') {
    if (Test-Blank $spec.technology.voltageV) { Add-Missing 'technology.voltageV (asic)' }
    if (Test-Blank $spec.technology.temperatureC) { Add-Missing 'technology.temperatureC (asic)' }
  }
  if ($spec.kind -eq 'fpga') {
    if (Test-Blank $spec.technology.device) { Add-Missing 'technology.device (fpga)' }
    if (Test-Blank $spec.technology.package) { Add-Missing 'technology.package (fpga)' }
    if (Test-Blank $spec.technology.speedGrade) { Add-Missing 'technology.speedGrade (fpga)' }
  }
  $manifestLibs = @($spec.technology.libertyFiles | Where-Object { -not (Test-Blank $_) })
  if ($manifestLibs.Count -eq 0) { Add-Missing 'technology.libertyFiles' }
  if (Test-Blank $spec.netlist.path) { Add-Missing 'netlist.path' }
  if (Test-Blank $spec.netlist.producer) { Add-Missing 'netlist.producer' }
  if (($spec.netlist.mapped -isnot [bool]) -or (-not $spec.netlist.mapped)) { Add-Missing 'netlist.mapped=true (boolean)' }
  if (Test-Blank $spec.netlist.topModule) { Add-Missing 'netlist.topModule' }
  if ((-not (Test-Blank $spec.top)) -and (-not (Test-Blank $spec.netlist.topModule)) -and ($spec.top -ne $spec.netlist.topModule)) {
    Add-Missing "netlist.topModule ('$($spec.netlist.topModule)') must match top ('$($spec.top)')"
  }
  if (Test-Blank $spec.constraints.sdc) { Add-Missing 'constraints.sdc' }
  foreach ($field in @('clockName', 'clockSource', 'resetPort', 'resetStyle', 'resetSynchronizer')) {
    if (Test-Blank $spec.constraints.$field) { Add-Missing "constraints.$field" }
  }
  foreach ($field in @('clockPeriodNs', 'clockTransitionNs', 'inputTransitionNs', 'outputLoadPf')) {
    if (-not (Test-PositiveNumber $spec.constraints.$field)) { Add-Missing "constraints.$field (numeric > 0)" }
  }
  foreach ($field in @('clockUncertaintyNs', 'inputDelayNs', 'outputDelayNs')) {
    if (-not (Test-NonNegativeNumber $spec.constraints.$field)) { Add-Missing "constraints.$field (numeric >= 0)" }
  }
  if (($null -eq $spec.constraints.resetFalsePath) -or ($spec.constraints.resetFalsePath -isnot [bool])) {
    Add-Missing 'constraints.resetFalsePath (boolean true/false)'
  }
  if (Test-Blank $spec.blackBoxPolicy.mode) {
    Add-Missing 'blackBoxPolicy.mode (synthesize-all|hosted-services|explicit-module-list)'
  } elseif ($spec.blackBoxPolicy.mode -notin @('synthesize-all', 'hosted-services', 'explicit-module-list')) {
    Add-Missing "blackBoxPolicy.mode (unknown '$($spec.blackBoxPolicy.mode)')"
  } elseif ($spec.blackBoxPolicy.mode -ne 'synthesize-all') {
    $bbModules = @($spec.blackBoxPolicy.modules | Where-Object { -not (Test-Blank $_) })
    if ($bbModules.Count -eq 0) { Add-Missing 'blackBoxPolicy.modules (required for a black-box mode)' }
    if (Test-Blank $spec.blackBoxPolicy.justification) { Add-Missing 'blackBoxPolicy.justification' }
  }
  foreach ($field in @('sram', 'bootRom', 'mediaImage', 'scratchArrays')) {
    if (Test-Blank $spec.memoryPolicy.$field) { Add-Missing "memoryPolicy.$field" }
  }
}

$staExe = Resolve-Sta -Explicit $Sta -FromManifest $(if ($spec) { $spec.tool.opensta } else { $null })
if (-not $staExe) {
  if (-not (Test-Blank $Sta) -or ($spec -and -not (Test-Blank $spec.tool.opensta))) {
    Add-Missing "OpenSTA executable (manifest/path: $(if ($spec.tool.opensta) { $spec.tool.opensta } else { $Sta }))"
  } else {
    Add-Missing 'OpenSTA (sta.exe)'
  }
}

$libInputs = @()
if (-not (Test-Blank $Liberty)) { $libInputs = @($Liberty) } elseif ($manifestLibs.Count -gt 0) { $libInputs = $manifestLibs }
$resolvedLibs = @()
if ($libInputs.Count -eq 0) {
  Add-Missing 'timing liberty file (-Liberty <cells.lib>)'
} else {
  foreach ($lib in $libInputs) {
    $libPath = Resolve-RepoPath $lib
    if (Test-Path -LiteralPath $libPath -PathType Leaf) {
      $full = (Resolve-Path -LiteralPath $libPath).Path
      if ($full -notmatch '\.gz$') {
        $head = Get-Content -LiteralPath $full -TotalCount 200 -ErrorAction SilentlyContinue
        if (-not ($head -match '^\s*library\s*\(')) {
          Add-Missing "liberty file does not look like Liberty (library (...)): $full"
        }
      }
      $resolvedLibs += $full
    } else {
      Add-Missing "liberty file not found: $libPath"
    }
  }
}

$netlistInput = if (-not (Test-Blank $Netlist)) { $Netlist } elseif ($spec) { $spec.netlist.path } else { '' }
$netlistPath = Resolve-RepoPath $netlistInput
$netlistOk = $false
if (Test-Blank $netlistInput) {
  Add-Missing 'mapped gate-level netlist (-Netlist <netlist.v>)'
} elseif (-not (Test-Path -LiteralPath $netlistPath -PathType Leaf)) {
  Add-Missing "mapped netlist not found: $netlistPath"
} else {
  $netlistPath = (Resolve-Path -LiteralPath $netlistPath).Path
  $topName = if (-not (Test-Blank $Top)) { $Top } elseif ($spec -and -not (Test-Blank $spec.top)) { $spec.top } else { 'besm6_soc_complete_top' }
  $escapedTop = [regex]::Escape($topName)
  # Stream the netlist instead of reading a potentially very large file whole.
  $topHit = Select-String -LiteralPath $netlistPath -Pattern "(?m)^\s*module\s+\\?$escapedTop\b" -CaseSensitive -List
  $genericHit = Select-String -LiteralPath $netlistPath -Pattern '\$_(AND|DFF|MUX|NOT|OR|XOR)_' -List
  if (-not $topHit) {
    Add-Missing "netlist does not declare top module '$topName'"
  } elseif ($genericHit) {
    Add-Missing "mapped netlist (contains generic Yosys $($genericHit.Matches[0].Value) cells; run abc -liberty first)"
  } else {
    $netlistOk = $true
  }
}

$sdcInput = if (-not (Test-Blank $Sdc)) { $Sdc } elseif ($spec) { $spec.constraints.sdc } else { '' }
$sdcPath = Resolve-RepoPath $sdcInput
$sdcOk = $false
if (Test-Blank $sdcInput) {
  Add-Missing 'target SDC (-Sdc <target.sdc>); the old placeholder SDC is not accepted'
} elseif (-not (Test-Path -LiteralPath $sdcPath -PathType Leaf)) {
  Add-Missing "target SDC not found: $sdcPath"
} else {
  $sdcPath = (Resolve-Path -LiteralPath $sdcPath).Path
  $sdcText = Get-Content -LiteralPath $sdcPath -Raw
  if ($sdcText -match '(?i)PLACEHOLDER|TODO|TBD|@[A-Z0-9_]+@') {
    Add-Missing "target SDC contains unfinished marker/token: $sdcPath"
  } elseif ($sdcText -notmatch '(?m)^\s*create_clock\b') {
    Add-Missing "target SDC has no create_clock: $sdcPath"
  } else {
    $sdcOk = $true
  }
}

if ((Test-Blank $TargetSpec) -and (-not $AllowUnrecordedPolicy)) {
  Add-Missing 'target manifest required by default; pass -AllowUnrecordedPolicy only for an unrecorded probe'
}

$topName = if (-not (Test-Blank $Top)) { $Top } elseif ($spec -and -not (Test-Blank $spec.top)) { $spec.top } else { 'besm6_soc_complete_top' }

if ($missing.Count -gt 0) {
  $lines = @(
    "STA gate attempt $(Get-Date -Format o)",
    "targetSpec: $(if ($specPath) { $specPath } else { 'MISSING' })",
    "sta: $(if ($staExe) { $staExe } else { 'MISSING' })",
    "liberty: $(if ($resolvedLibs.Count) { $resolvedLibs -join '; ' } else { 'MISSING' })",
    "netlist: $(if ($netlistOk) { $netlistPath } else { 'MISSING/INVALID' })",
    "sdc: $(if ($sdcOk) { $sdcPath } else { 'MISSING/INVALID' })",
    "top: $topName",
    ''
  )
  $lines += 'RESULT: BLOCKED'
  foreach ($item in $missing) { $lines += "MISSING: $item" }
  $lines += 'timingStatus=unknown; no timing/area/fmax numbers produced.'
  $lines | ForEach-Object { Write-Host $_ }
  if (-not $NoLog) {
    $lines | Set-Content -LiteralPath $log
    Write-Host "Log: $log"
  }
  exit 127
}

if ($PreflightOnly) {
  Write-Host "RESULT: READY (preflight only; STA not run)"
  Write-Host "Top: $topName"
  Write-Host "STA: $staExe"
  Write-Host "Liberty: $($resolvedLibs -join '; ')"
  Write-Host "Netlist: $netlistPath"
  Write-Host "SDC: $sdcPath"
  Write-Host 'timingStatus=unknown; inputs are present, no timing result was produced.'
  exit 0
}

$tcl = Join-Path $logDir "sta_$stamp.tcl"
$tclLines = @('set_units -time ns')
foreach ($lib in $resolvedLibs) { $tclLines += "read_liberty {$lib}" }
$tclLines += @(
  "read_verilog {$netlistPath}",
  "link_design {$topName}",
  "read_sdc {$sdcPath}",
  'check_setup -verbose',
  'report_clock_properties',
  'report_checks -path_delay max -format full_clock_expanded',
  'report_checks -path_delay min -format full_clock_expanded',
  'report_checks -unconstrained',
  'report_tns',
  'report_wns',
  'report_worst_slack -max',
  'report_worst_slack -min',
  'report_design_area',
  'exit'
)
[IO.File]::WriteAllText($tcl, (($tclLines -join "`n") + "`n"), [Text.UTF8Encoding]::new($false))

$header = @(
  "STA run $(Get-Date -Format o)",
  "HEAD: $(git rev-parse --short HEAD 2>$null)",
  "Target spec: $(if ($specPath) { $specPath } else { 'unrecorded' })",
  "Command: sta -no_init -exit $tcl",
  "Top: $topName",
  "Liberty: $($resolvedLibs -join '; ')",
  "Netlist: $netlistPath",
  "SDC: $sdcPath",
  ''
)
$header | ForEach-Object { Write-Host $_ }
if (-not $NoLog) { $header | Set-Content -LiteralPath $log }

$staOutput = @(& $staExe -no_init -exit $tcl 2>&1 | ForEach-Object { $_.ToString() })
$code = $LASTEXITCODE
if ($null -eq $code) { $code = 127 }
$staOutput | ForEach-Object { Write-Host $_ }
if (-not $NoLog) { $staOutput | Add-Content -LiteralPath $log -Encoding utf8 }

$staText = $staOutput -join "`n"
$hasSlack = $staText -match '(?im)\bslack\b'

if ($code -eq 0 -and $hasSlack) {
  Write-Host ''
  Write-Host 'RESULT: STA completed; timing report contains slack values.'
  Write-Host 'timingStatus=reported (not signoff; review corners, black boxes, unconstrained paths).'
  Write-Host "Log: $log"
  exit 0
}
if ($code -eq 0 -and -not $hasSlack) {
  Write-Host ''
  Write-Host 'RESULT: STA exited 0 but produced no slack report; refusing a timing claim.'
  Write-Host 'timingStatus=unknown'
  Write-Host "Log: $log"
  exit 3
}

Write-Host ''
Write-Host "RESULT: FAIL - OpenSTA exit code $code"
Write-Host 'timingStatus=unknown; no timing/area/fmax claim.'
Write-Host "Log: $log"
exit $code
