# Audit the installed synthesis/STA toolchain and first-gate inputs.
#
# Usage:
#   pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1
#   pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Json
#   pwsh -NoProfile -File synth/complete/audit_synth_tools.ps1 -Strict
#
# The audit only inspects existing installations.  It never installs,
# downloads or modifies tools.  By default it exits 0 even when the mapped
# gate is not ready; -Strict exits 127 if OpenSTA, liberty, a mapped netlist
# or a non-placeholder SDC is missing.

[CmdletBinding()]
param(
  [switch]$Json,
  [switch]$Strict
)

$ErrorActionPreference = 'SilentlyContinue'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

# Make the portable OSS CAD Suite usable for version calls.  This only sets
# process-local variables; it does not change PATH for other processes.
$suiteCandidates = @(
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite'),
  (Join-Path $env:TEMP 'oss-cad-suite'),
  'C:\tools\oss-cad-suite'
)
$suiteRoot = $null
foreach ($candidate in $suiteCandidates) {
  if (Test-Path -LiteralPath (Join-Path $candidate 'environment.ps1')) {
    $suiteRoot = $candidate
    break
  }
}
if ($suiteRoot) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:VERILATOR_ROOT = Join-Path $suiteRoot 'share\verilator'
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}

function Resolve-Exe {
  param([string]$Name, [string[]]$Fallbacks = @())
  $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd -and $cmd.Source -match '\.exe$') { return $cmd.Source }
  foreach ($candidate in $Fallbacks) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

function Get-FirstLine {
  param([string]$Exe, [string[]]$Arguments)
  if (-not $Exe) { return '' }
  try {
    $output = & $Exe @Arguments 2>&1 | Out-String
    $line = ($output -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 1)
    if ($line) { return $line.Trim() }
  } catch {
    return $_.Exception.Message
  }
  return ''
}

$suiteBin = if ($suiteRoot) { Join-Path $suiteRoot 'bin' } else { '' }
$toolSpecs = [ordered]@{
  yosys       = @{ Args = @('-V');       Fallbacks = @((Join-Path $suiteBin 'yosys.exe'), 'C:\tools\oss-cad-suite\bin\yosys.exe') }
  slang       = @{ Args = @('--version'); Fallbacks = @((Join-Path $suiteBin 'slang.exe'), 'C:\tools\oss-cad-suite\bin\slang.exe') }
  verilator   = @{ Args = @('--version'); Fallbacks = @((Join-Path $suiteBin 'verilator_bin.exe'), (Join-Path $suiteBin 'verilator.exe')) }
  sv2v        = @{ Args = @('--version'); Fallbacks = @((Join-Path $env:TEMP 'opencode\sv2v\sv2v-Windows\sv2v.exe'), (Join-Path $suiteBin 'sv2v.exe')) }
  iverilog    = @{ Args = @('-V');       Fallbacks = @((Join-Path $env:TEMP 'iverilog-portable\app\bin\iverilog.exe'), 'C:\iverilog\bin\iverilog.exe') }
  sby         = @{ Args = @('--version'); Fallbacks = @((Join-Path $suiteBin 'sby.exe')) }
  nextpnr     = @{ Args = @('--version'); Fallbacks = @((Join-Path $suiteBin 'nextpnr-ice40.exe'), (Join-Path $suiteBin 'nextpnr-xilinx.exe')) }
  yosys_abc   = @{ Args = @('-c', 'version'); Fallbacks = @((Join-Path $suiteBin 'yosys-abc.exe')) }
  opensta     = @{ Args = @('-version'); Fallbacks = @((Join-Path $suiteBin 'sta.exe'), 'C:\tools\opensta\sta.exe', 'C:\OpenSTA\sta.exe') }
  vivado      = @{ Args = @('-version'); Fallbacks = @() }
  quartus_sh  = @{ Args = @('--version'); Fallbacks = @() }
}

$tools = foreach ($id in $toolSpecs.Keys) {
  $spec = $toolSpecs[$id]
  $path = Resolve-Exe -Name $id -Fallbacks $spec.Fallbacks
  $version = if ($path) { Get-FirstLine -Exe $path -Arguments $spec.Args } else { '' }
  [pscustomobject]@{
    tool    = $id
    status  = if ($path) { 'available' } else { 'MISSING' }
    version = $version
    path    = if ($path) { $path } else { '' }
  }
}

# The suite also ships Icarus 14.0.  Report the portable 12.0 install used by
# the repository tests separately so the two are not confused.
$portableIverilog = Join-Path $env:TEMP 'iverilog-portable\app\bin\iverilog.exe'
if (Test-Path -LiteralPath $portableIverilog -PathType Leaf) {
  $tools += [pscustomobject]@{
    tool    = 'iverilog_project'
    status  = 'available'
    version = (Get-FirstLine -Exe $portableIverilog -Arguments @('-V'))
    path    = $portableIverilog
  }
}

$abcTool = $tools | Where-Object tool -eq 'yosys_abc' | Select-Object -First 1
if ($abcTool -and $abcTool.status -eq 'available') {
  $abcRaw = & $abcTool.path -c version 2>&1 | Out-String
  $abcLine = ($abcRaw -split "`r?`n" | Where-Object { $_ -match 'UC Berkeley.*ABC|ABC [0-9]' } | Select-Object -First 1)
  if ($abcLine) { $abcTool.version = $abcLine.Trim() }
}

$yosys = ($tools | Where-Object tool -eq 'yosys' | Select-Object -First 1)
$slangPlugin = [pscustomobject]@{ status = 'MISSING'; version = '' }
if ($yosys.status -eq 'available') {
  $out = & $yosys.path -Q -m slang -p 'slang_version' 2>&1 | Out-String
  if ($LASTEXITCODE -eq 0) {
    $rev = ($out -split "`r?`n" | Where-Object { $_ -match '^slang revision ' } | Select-Object -First 1)
    $slangPlugin = [pscustomobject]@{ status = 'available'; version = if ($rev) { $rev.Trim() } else { 'slang plugin loaded' } }
  }
}

$searchRoots = @(
  (Join-Path $root 'synth'),
  (Join-Path $root 'chips'),
  (Join-Path $root 'chip_specs'),
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\share'),
  'C:\tools'
) | Where-Object { Test-Path -LiteralPath $_ }
$liberty = @()
foreach ($searchRoot in $searchRoots) {
  $liberty += Get-ChildItem -LiteralPath $searchRoot -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Extension -in @('.lib', '.liberty') } |
    Select-Object -First 20
}
$liberty = $liberty | Sort-Object FullName -Unique

$netlists = @(Get-ChildItem -LiteralPath (Join-Path $root 'synth') -Recurse -File -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -match 'netlist.*\.v$|\.mapped\.v$' -and $_.FullName -notmatch '\\logs\\' })

$placeholderSdc = Join-Path $root 'synth\complete\besm6_complete.sdc'
$placeholderSdcPresent = (Test-Path -LiteralPath $placeholderSdc -PathType Leaf) -and
  ((Get-Content -LiteralPath $placeholderSdc -Raw) -match '(?i)PLACEHOLDER')

$constraintsDir = Join-Path $root 'synth\complete\constraints'
$generatedSdcs = @()
if (Test-Path -LiteralPath $constraintsDir -PathType Container) {
  $generatedSdcs = @(Get-ChildItem -LiteralPath $constraintsDir -Recurse -File -Filter '*.sdc' -ErrorAction SilentlyContinue |
    Where-Object {
      $text = Get-Content -LiteralPath $_.FullName -Raw
      ($text -match '(?m)^\s*create_clock\b') -and ($text -notmatch '(?i)PLACEHOLDER|TODO|TBD|@[A-Z0-9_]+@')
    })
}

$gate = [ordered]@{
  opensta       = (($tools | Where-Object tool -eq 'opensta' | Select-Object -First 1).status -eq 'available')
  liberty       = ($liberty.Count -gt 0)
  mappedNetlist = ($netlists.Count -gt 0)
  targetSdc     = ($generatedSdcs.Count -gt 0)
  ready         = $false
}
$gate.ready = $gate.opensta -and $gate.liberty -and $gate.mappedNetlist -and $gate.targetSdc

$head = (git rev-parse --short HEAD 2>$null | Select-Object -First 1)
$dirty = @(git status --porcelain 2>$null).Count
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)

$result = [ordered]@{
  generatedAt = (Get-Date -Format o)
  repo        = $root
  head        = $head
  dirtyFiles  = $dirty
  platform    = "$($os.Caption) $($os.Version) $($os.OSArchitecture)"
  cpu         = "$($cpu.Name) ($($cpu.NumberOfCores)C/$($cpu.NumberOfLogicalProcessors)T)"
  ramGb       = $ramGb
  suiteRoot   = $suiteRoot
  tools       = @($tools)
  slangPlugin = $slangPlugin
  gate        = $gate
  liberty     = @($liberty | ForEach-Object { [ordered]@{ path = $_.FullName; bytes = $_.Length } })
  netlists    = @($netlists | ForEach-Object { [ordered]@{ path = $_.FullName; bytes = $_.Length } })
  generatedSdcs = @($generatedSdcs | ForEach-Object { $_.FullName })
  placeholderSdc = [ordered]@{ path = $placeholderSdc; present = (Test-Path -LiteralPath $placeholderSdc); hasPlaceholderMarker = $placeholderSdcPresent }
}

if ($Json) {
  $result | ConvertTo-Json -Depth 8
} else {
  Write-Host '=== Synthesis/STA tool audit ==='
  Write-Host "Repo:      $root"
  Write-Host "HEAD:      $head (dirty files: $dirty)"
  Write-Host "Platform:  $($result.platform)"
  Write-Host "CPU/RAM:   $($result.cpu), $ramGb GB"
  Write-Host "Suite:     $(if ($suiteRoot) { $suiteRoot } else { 'not found' })"
  Write-Host ''
  $tools | Format-Table tool, status, version, path -AutoSize -Wrap |
    Out-String -Width 240 | Write-Host
  Write-Host "Slang plugin: $($slangPlugin.status) $($slangPlugin.version)"
  Write-Host ''
  Write-Host '=== First mapped-netlist gate ==='
  Write-Host "OpenSTA:        $(if ($gate.opensta) { 'available' } else { 'MISSING' })"
  Write-Host "Liberty:        $(if ($gate.liberty) { "$($liberty.Count) file(s)" } else { 'MISSING' })"
  Write-Host "Mapped netlist: $(if ($gate.mappedNetlist) { "$($netlists.Count) file(s)" } else { 'MISSING' })"
  Write-Host "Target SDC:     $(if ($gate.targetSdc) { 'target SDC present' } else { 'MISSING (only the placeholder SDC exists)' })"
  Write-Host "mappedGateReady: $($gate.ready.ToString().ToLowerInvariant())"
  Write-Host ''
  Write-Host 'This audit did not run synthesis, STA or any timing analysis.'
  Write-Host 'No area, fmax, slack or signoff claim follows from it.'
}

if ($Strict -and -not $gate.ready) {
  if (-not $Json) {
    Write-Host ''
    Write-Host 'RESULT: BLOCKED (strict mode: first mapped-netlist gate is not ready).'
  }
  exit 127
}
exit 0
