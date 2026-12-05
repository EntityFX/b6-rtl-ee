#requires -Version 7.0
<#
.SYNOPSIS
    EXPERIMENTAL: pack one Gowin GW5AT-60B synth JSON with nextpnr-himbaechel
    and report the packed LUT4 / ALU / MUX2 counts.  No placement or routing.

.DESCRIPTION
    This is a measurement helper for docs/flow-optimization.md.  It runs
    `nextpnr-himbaechel --pack-only` with the experimental clk/rst CST in this
    directory, one thread, below-normal priority.  Packing is cheap (seconds)
    but the count is a packed-netlist count: it is NOT the routed-fit LUT4
    number.  For comparison, the recorded routed baseline of the same
    besm6_core_pipe_ooc netlist is 24,967 LUT4 while its pack-only count is
    26,313 LUT4; use a single metric per table.

.EXAMPLE
    pwsh -NoProfile -File synth/experimental/pack_only.ps1 `
      -Json $env:TEMP\opencode\flow-opt\core-module-abc-json2\besm6_core_pipe_ooc.json `
      -Tag module-abc
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$Json,
  [string]$Tag = '',
  [string]$OutDir = '',
  [string]$Cst = '',
  [string]$Suite = 'C:\tools\b6-toolchain\oss-cad-suite',
  [string]$Device = 'GW5AT-LV60PG484AC1/I0',
  [string]$Top = 'besm6_core_pipe_ooc',
  [double]$Freq = 25.0,
  [int]$TimeoutSec = 300
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repo

if (-not (Test-Path -LiteralPath $Json -PathType Leaf)) {
  throw "JSON not found: $Json"
}
$Json = (Resolve-Path -LiteralPath $Json).Path
if (-not $Tag) { $Tag = [IO.Path]::GetFileNameWithoutExtension($Json) }
if (-not $Cst) { $Cst = Join-Path $PSScriptRoot 'core_ooc_experimental.cst' }
if (-not (Test-Path -LiteralPath $Cst -PathType Leaf)) {
  throw "CST not found: $Cst"
}
$Cst = (Resolve-Path -LiteralPath $Cst).Path
if (-not $OutDir) {
  $OutDir = Join-Path $env:TEMP "opencode\flow-opt\pack-$Tag"
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path

$nextpnr = Join-Path $Suite 'bin\nextpnr-himbaechel.exe'
$chipdb = Join-Path $Suite 'share\nextpnr\himbaechel\gowin\chipdb-GW5AT-60B.bin'
if (-not (Test-Path -LiteralPath $nextpnr -PathType Leaf)) { throw "nextpnr not found: $nextpnr" }
if (-not (Test-Path -LiteralPath $chipdb -PathType Leaf)) { throw "chipdb not found: $chipdb" }
$env:YOSYSHQ_ROOT = $Suite
$env:PATH = "$Suite\bin;$Suite\lib;$env:PATH"

$report = Join-Path $OutDir "$Tag-report.json"
$log = Join-Path $OutDir "$Tag-pack.log"
$args = @(
  '--device', $Device,
  '--chipdb', $chipdb,
  '--json', $Json,
  '--vopt', "cst=$Cst",
  '--freq', ([string]::Format([Globalization.CultureInfo]::InvariantCulture, '{0:0.0###}', $Freq)),
  '--timing-allow-fail',
  '--pack-only',
  '--report', $report,
  '--log', $log,
  '--seed', '1',
  '--threads', '1',
  '--placer', 'heap',
  '--placer-heap-beta', '0.8',
  '--top', $Top
)

Write-Host "=== pack_only: $Json"
Write-Host "    cst=$Cst out=$OutDir"
$sw = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $nextpnr -ArgumentList $args -PassThru -NoNewWindow `
  -RedirectStandardOutput (Join-Path $OutDir "$Tag.out") `
  -RedirectStandardError (Join-Path $OutDir "$Tag.err")
try { $p.PriorityClass = 'BelowNormal' } catch { }
$p.WaitForExit($TimeoutSec * 1000) | Out-Null
if (-not $p.HasExited) {
  Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
  throw "pack-only timed out after $TimeoutSec s"
}
$sw.Stop()

if (-not (Test-Path -LiteralPath $report)) {
  Get-Content -LiteralPath (Join-Path $OutDir "$Tag.err") -Tail 20
  throw "no report written (exit $($p.ExitCode)); see $log"
}
$j = Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
$u = $j.utilization
function Get-Used([string]$Name) {
  $prop = $u.PSObject.Properties[$Name]
  if ($prop -and $null -ne $prop.Value.used) { return [int]$prop.Value.used }
  return $null
}
$result = [ordered]@{
  tag       = $Tag
  json      = $Json
  status    = if ($p.ExitCode -eq 0) { 'OK' } else { "EXIT_$($p.ExitCode)" }
  wall_s    = [math]::Round($sw.Elapsed.TotalSeconds, 1)
  lut4      = Get-Used 'LUT4'
  alu       = Get-Used 'ALU'
  dff       = Get-Used 'DFF'
  mux2_lut5 = Get-Used 'MUX2_LUT5'
  mux2_lut6 = Get-Used 'MUX2_LUT6'
  mux2_lut7 = Get-Used 'MUX2_LUT7'
  mux2_lut8 = Get-Used 'MUX2_LUT8'
  report    = $report
  log       = $log
}
$result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $OutDir "$Tag-result.json") -Encoding utf8
$result | ConvertTo-Json -Depth 4
