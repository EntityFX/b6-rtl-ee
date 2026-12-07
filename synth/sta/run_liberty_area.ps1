# Bounded Liberty-area run for the pipeline core.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/sta/run_liberty_area.ps1
#   pwsh -NoProfile -File synth/sta/run_liberty_area.ps1 `
#     -Liberty C:\path\sky130_fd_sc_hd__tt_025C_1v80.lib `
#     -Top besm6_core_pipe
#
# This is technology mapping, NOT static timing analysis.  It never prints an
# fmax and it never invents an area: if Yosys, the Liberty file, the top source
# or the final `Chip area` line is missing, it exits non-zero.
#
# ABC script: a reduced, deterministic pass (`read_lib; strash; map`), not the
# default Yosys `abc -liberty` script.  The default script's `&dch -f` area
# recovery did not finish in bounded time on the 82k-cell combinational cloud
# on this host.  The number produced here is therefore a conservative
# (non-area-recovered) mapped area, not an optimized PPA result.
#
# Outputs stay outside the repository, under %TEMP%\opencode\sta\.

[CmdletBinding()]
param(
  [string]$Top = 'besm6_core_pipe',
  [string]$Liberty = '',
  [string]$Yosys = '',
  [switch]$KeepNetlist
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

function Resolve-Yosys {
  param([string]$Explicit)
  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) { return $null }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }
  $cmd = Get-Command yosys -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd) { return $cmd.Source }
  foreach ($candidate in @(
      (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe'),
      (Join-Path $env:TEMP 'oss-cad-suite\bin\yosys.exe'),
      'C:\tools\oss-cad-suite\bin\yosys.exe')) {
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

$yosysExe = Resolve-Yosys -Explicit $Yosys
if (-not $yosysExe) {
  Write-Host 'BLOCKED: yosys.exe not found. Install OSS CAD Suite or pass -Yosys <path>.'
  exit 127
}

if (-not $Liberty) {
  $Liberty = Join-Path $env:TEMP 'opencode\sta\lib\sky130_fd_sc_hd__tt_025C_1v80.lib'
}
if (-not (Test-Path -LiteralPath $Liberty -PathType Leaf)) {
  Write-Host "BLOCKED: Liberty not found: $Liberty"
  Write-Host 'Download sky130_fd_sc_hd__tt_025C_1v80.lib and pass -Liberty <path>.'
  exit 127
}
$Liberty = (Resolve-Path -LiteralPath $Liberty).Path

$topFile = Join-Path $root "sv\rtl\cpu\$Top.sv"
if (-not (Test-Path -LiteralPath $topFile -PathType Leaf)) {
  Write-Host "BLOCKED: top source not found: $topFile"
  exit 127
}

$suiteRoot = Split-Path -Parent (Split-Path -Parent $yosysExe)
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}

$work = Join-Path $env:TEMP 'opencode\sta\work'
New-Item -ItemType Directory -Force -Path $work | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $work "liberty_area_$stamp.log"
$netlist = Join-Path $work "${Top}_sky130_$stamp.v"
$script = Join-Path $work "liberty_area_$stamp.ys"
$abcScript = Join-Path $work "legacy_map_$stamp.abc"

$libFwd = $Liberty -replace '\\', '/'
$netlistFwd = $netlist -replace '\\', '/'
$abcScriptFwd = $abcScript -replace '\\', '/'
# The explicit read_lib inside the script is required: Yosys 0.71's own
# read_lib prefix does not populate the legacy mapper when -script is used.
$abcText = @"
read_lib -w $libFwd
strash
map
"@
Set-Content -LiteralPath $abcScript -Value $abcText -Encoding ascii

$scriptText = @"
read_slang --single-unit -I sv/rtl --top $Top sv/rtl/cpu/$Top.sv
synth -noabc -noshare -top $Top
dfflibmap -liberty $libFwd
abc -liberty $libFwd -script $abcScriptFwd
opt_clean
stat -liberty $libFwd
write_verilog -noattr $netlistFwd
"@
Set-Content -LiteralPath $script -Value $scriptText -Encoding ascii

Write-Host "Yosys    : $yosysExe"
Write-Host "Top      : $Top"
Write-Host "Liberty  : $Liberty"
Write-Host "Log      : $log"
Write-Host 'Running read_slang -> synth -noabc -> dfflibmap -> abc (strash; map) -> stat ...'

& $yosysExe -l $log -s $script
$rc = $LASTEXITCODE

$logText = Get-Content -LiteralPath $log -Raw -ErrorAction SilentlyContinue
if ($rc -ne 0 -or -not $logText) {
  Write-Host "RESULT: BLOCKED (yosys exit $rc; see $log)"
  exit 127
}

# Fail closed if ABC did not map to library cells (a `$lut` result has no area).
$lutCount = ([regex]::Matches($logText, '\$lut')).Count
$areaMatch = [regex]::Match($logText, "Chip area for module '[^']+':\s*([0-9.]+)")
if (-not $areaMatch.Success -or $lutCount -gt 0) {
  Write-Host "RESULT: BLOCKED (no Liberty-mapped Chip area; `$lut mentions=$lutCount)"
  Write-Host "See $log"
  exit 127
}

$area = [double]::Parse($areaMatch.Groups[1].Value, [Globalization.CultureInfo]::InvariantCulture)
Write-Host ''
Write-Host '--- stat (Liberty area) ---'
$statStart = $logText.LastIndexOf('Printing statistics.')
if ($statStart -ge 0) {
  $logText.Substring($statStart) -split "`r?`n" |
    Where-Object { $_ -match 'cells|sky130_fd_sc_hd__|Chip area|sequential' } |
    ForEach-Object { Write-Host $_ }
}
Write-Host ''
Write-Host ("RESULT: MAPPED AREA = {0} um^2 (Sky130 HD, {1})" -f $area, (Split-Path -Leaf $Liberty))
Write-Host 'NOTE: technology mapping only. No timing, no fmax, no wire loads, no placement.'
if ($KeepNetlist) { Write-Host "Netlist: $netlist" } else { Remove-Item -LiteralPath $netlist -ErrorAction SilentlyContinue }
