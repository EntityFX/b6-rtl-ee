# Tang Mega 138K Dock OSS place-and-route harness (nextpnr-himbaechel).
#
# This script is deliberately split into two modes:
#
#   -Mode Smoke  (default)
#       Synthesise fpga/common/pnr_smoke_counter.sv with synth_gowin, then
#       pack/place/route it against the REAL Dock CST and the OSS GW5AST-138C
#       chipdb.  This validates the CST, chipdb, flags and gowin_pack wiring
#       without synthesising the BESM-6 SoC.
#
#   -Mode Full
#       Place and route an existing full-SoC synth JSON (for example the
#       output of synth_gowin -top besm6_tang138k_top).  No synthesis is run
#       here; the JSON must already exist.
#
# Device strings (discovered from docs/dock-pinout.md, the OSS chipdb filename,
# and the apycula/gowin_pack device name: GW5AST-138C):
#   nextpnr-himbaechel --device GW5AST-LV138PG484AC1/I0
#   chipdb file                    chipdb-GW5AST-138C.bin
#   gowin_pack -d                  GW5AST-138C
#
# Do not use the Gowin EDA-style `GW5AST-LV138PG484A` string with nextpnr; the
# OSS chipdb/device string is `GW5AST-LV138PG484AC1/I0`.  Do not pass
# `--vopt family=GW5A`: with nextpnr-0.11.1-134 that writes
# `packer.chipdb=GW5A` into the routed JSON and gowin_pack then rejects the
# netlist as "generated for chip GW5A".  Letting nextpnr infer the family
# writes the exact `GW5AST-138C` string.
#
# Examples:
#   pwsh -NoProfile -File fpga/tang138k/run_pnr.ps1 -Mode Smoke -Beta 0.8
#   pwsh -NoProfile -File fpga/tang138k/run_pnr.ps1 -Mode Full `
#     -Json fpga/tang138k/logs/besm6_tang138k.json -Beta 0.5,0.8,1.0 -Seed 1
#
# A timing failure is not a script failure because nextpnr is always invoked
# with --timing-allow-fail.  Read the generated summary.md (WNS/fmax) before
# making any timing claim.  This is an OSS flow check, not a Gowin EDA
# fit/sign-off and not a board test.

[CmdletBinding()]
param(
  [ValidateSet('Smoke', 'Full')]
  [string]$Mode = 'Smoke',

  [string]$Json = '',
[string]$Top = '',
  [string]$OutDir = '',

  # CST override for measurement/experiment wrappers.  Empty keeps the real
  # Dock CST.  The 60K harness has the same switch.
  [string]$Cst = '',

  # String[] so `pwsh -File ... -Beta 0.5,0.8,1.0` works: -File does not
  # convert a comma-separated token into a Double[] itself.
  [string[]]$Beta = @('0.5', '0.8', '1.0'),
  [int]$Seed = 1,
  [int]$Threads = 0,
  [double]$Freq = 25.0,

  # Placer knobs for dense/high-utilisation experiments: the default heap
  # cell-placement timeout (8) and control-set awareness can fail to legalise
  # an otherwise fitting design.  -1 leaves the timeout at the tool default.
  [ValidateSet('heap', 'sa', 'static')]
  [string]$Placer = 'heap',
  [switch]$PlacerNoCtrlSet,
  [int]$PlacerCellTimeout = -1,

  [string]$Sdc = '',
  [switch]$NoSdc,

  [switch]$PackOnly,
  [switch]$NoRoute,
  [switch]$NoBitstream,

  # Do not let nextpnr auto-promote the input clock to a BUFG.  Needed when the
  # RTL already instantiates an explicit BUFG (BESM6_GOWIN_BUFG) and the chipdb
  # exposes only one placeable global buffer.
  [switch]$DisableGpClockRouting,

  # Diagnostic logging for dense-placement/assertion investigations.  --debug
  # dumps the final placement and the create_passthrough_luts() decisions.
  [switch]$PnrDebug,
  [switch]$DebugPlacer,

  [string]$Device = 'GW5AST-LV138PG484AC1/I0',
  [string]$PackDevice = 'GW5AST-138C',
  [string]$ChipDb = '',

  [string]$Yosys = '',
  [string]$Nextpnr = '',
  [string]$GowinPack = '',
  [string]$Python = ''
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

if ($Threads -le 0) { $Threads = [Environment]::ProcessorCount }

$betaValues = New-Object System.Collections.Generic.List[double]
foreach ($betaItem in $Beta) {
  foreach ($betaPart in ($betaItem -split ',')) {
    $betaTextValue = $betaPart.Trim()
    if (-not $betaTextValue) { continue }
    try {
      $betaNumber = [double]::Parse(
        $betaTextValue,
        [Globalization.NumberStyles]::Float,
        [Globalization.CultureInfo]::InvariantCulture
      )
    } catch {
      throw "Invalid -Beta value '$betaTextValue' (use e.g. -Beta 0.5,0.8,1.0)."
    }
    if ($betaNumber -le 0 -or $betaNumber -gt 1) {
      throw "Invalid -Beta value '$betaTextValue' (expected 0 < beta <= 1)."
    }
    $betaValues.Add($betaNumber) | Out-Null
  }
}
if ($betaValues.Count -eq 0) { throw 'At least one -Beta value is required.' }
$Beta = $betaValues.ToArray()

function Format-BetaValue([double]$Value) {
  $text = [string]::Format(
    [Globalization.CultureInfo]::InvariantCulture, '{0:0.0###}', $Value
  )
  if ($text -notmatch '\.') { $text = "$text.0" }
  return $text
}

$cst = if ($Cst) { $Cst } else { Join-Path $PSScriptRoot 'tang138k_dock.cst' }
$sdcDefault = Join-Path $PSScriptRoot 'tang138k.sdc'
$smokeSv = Join-Path $root 'fpga\common\pnr_smoke_counter.sv'
$parser = Join-Path $root 'tools\pnr_report.py'

if (-not (Test-Path -LiteralPath $cst -PathType Leaf)) {
  throw "Dock CST not found: $cst"
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
if (-not $OutDir) {
  $OutDir = Join-Path $PSScriptRoot "logs\pnr-$Mode-$stamp"
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path

function Resolve-Tool {
  param(
    [string]$Explicit,
    [string]$Name,
    [string[]]$Fallbacks
  )

  if ($Explicit) {
    if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) {
      throw "$Name not found at '$Explicit'"
    }
    return (Resolve-Path -LiteralPath $Explicit).Path
  }

  $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd) { return $cmd.Source }

  foreach ($candidate in $Fallbacks) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

$suiteBin = 'C:\tools\b6-toolchain\oss-cad-suite\bin'
$nextpnrExe = Resolve-Tool -Explicit $Nextpnr -Name 'nextpnr-himbaechel' -Fallbacks @(
  (Join-Path $suiteBin 'nextpnr-himbaechel.exe'),
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\nextpnr-himbaechel.exe'),
  'C:\tools\oss-cad-suite\bin\nextpnr-himbaechel.exe'
)
if (-not $nextpnrExe) {
  Write-Host 'BLOCKED: nextpnr-himbaechel not found.'
  Write-Host '         Install OSS CAD Suite or pass -Nextpnr <path>.'
  exit 127
}

# Portable Windows OSS CAD Suite needs bin/ and lib/ on PATH for DLLs and
# share/ data.  gowin_pack is a Python entry point and needs the same suite.
$suiteRoot = Split-Path -Parent (Split-Path -Parent $nextpnrExe)
$suiteLib = Join-Path $suiteRoot 'lib'
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:PATH = "$suiteRoot\bin;$suiteLib;$env:PATH"
} else {
  $env:PATH = "$(Split-Path -Parent $nextpnrExe);$env:PATH"
}

$gowinPackExe = Resolve-Tool -Explicit $GowinPack -Name 'gowin_pack' -Fallbacks @(
  (Join-Path $suiteBin 'gowin_pack.exe'),
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\gowin_pack.exe'),
  'C:\tools\oss-cad-suite\bin\gowin_pack.exe'
)

$yosysExe = Resolve-Tool -Explicit $Yosys -Name 'yosys' -Fallbacks @(
  (Join-Path $suiteBin 'yosys.exe'),
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe'),
  'C:\tools\oss-cad-suite\bin\yosys.exe'
)

$pythonExe = Resolve-Tool -Explicit $Python -Name 'python' -Fallbacks @(
  (Join-Path $suiteBin 'python.exe'),
  (Join-Path $suiteBin 'python3.exe')
)

if (-not $ChipDb) {
  $ChipDb = Join-Path $suiteRoot 'share\nextpnr\himbaechel\gowin\chipdb-GW5AST-138C.bin'
}
if (-not (Test-Path -LiteralPath $ChipDb -PathType Leaf)) {
  throw "GW5AST-138C chipdb not found: $ChipDb"
}
$ChipDb = (Resolve-Path -LiteralPath $ChipDb).Path

$top = if ($Top) { $Top } elseif ($Mode -eq 'Smoke') { 'pnr_smoke_counter' } else { 'besm6_tang138k_top' }
$routeComplete = -not ($PackOnly -or $NoRoute)
$needBitstream = $routeComplete -and -not $NoBitstream

if ($Mode -eq 'Smoke' -and -not $yosysExe) {
  Write-Host 'BLOCKED: yosys not found (required for -Mode Smoke).'
  exit 127
}
if ($needBitstream -and -not $gowinPackExe) {
  Write-Host 'BLOCKED: gowin_pack not found (required unless -NoBitstream).'
  exit 127
}

$freqText = [string]::Format(
  [Globalization.CultureInfo]::InvariantCulture, '{0:0.0###}', $Freq
)

# ---------------------------------------------------------------------------
# Input netlist
# ---------------------------------------------------------------------------
$defaultJson = Join-Path $PSScriptRoot 'logs\besm6_tang138k.json'
$synthCommand = 'yosys -p "plugin -i slang; read_slang -I sv/rtl --top besm6_tang138k_top ' +
  '-f fpga/tang138k/besm6_tang138k.f; synth_gowin -family gw5a ' +
  '-top besm6_tang138k_top -json ' + $defaultJson + '"'

if ($Mode -eq 'Smoke') {
  $inputJson = Join-Path $OutDir 'pnr_smoke_counter.json'
  $synthLog = Join-Path $OutDir 'synth-gowin.log'
  Write-Host '=== Smoke synthesis (tiny counter, not the BESM-6 SoC)'
  $synthScript = 'read_verilog -sv "{0}"; synth_gowin -family gw5a -top {1} -json "{2}"' -f `
    $smokeSv, $top, $inputJson
  Write-Host "yosys -l `"$synthLog`" -p `"$synthScript`""
  & $yosysExe -l $synthLog -p $synthScript 2>&1 | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $inputJson)) {
    throw "Smoke synthesis failed (exit $LASTEXITCODE); see $synthLog"
  }
} else {
  if (-not $Json) { $Json = $defaultJson }
  if (-not (Test-Path -LiteralPath $Json -PathType Leaf)) {
    Write-Host "BLOCKED: full-SoC JSON not found: $Json"
    Write-Host ''
    Write-Host 'Produce it first (full-SoC synthesis is intentionally not run here):'
    Write-Host "  $synthCommand"
    Write-Host ''
    Write-Host 'Then rerun this script with -Mode Full -Json <path>.'
    exit 127
  }
  $inputJson = (Resolve-Path -LiteralPath $Json).Path
}

# ---------------------------------------------------------------------------
# Timing constraints
# ---------------------------------------------------------------------------
$useSdc = $false
if (-not $NoSdc) {
  if (-not $Sdc -and $Mode -eq 'Full') { $Sdc = $sdcDefault }
  if ($Sdc) {
    if (-not (Test-Path -LiteralPath $Sdc -PathType Leaf)) {
      throw "SDC not found: $Sdc"
    }
    $Sdc = (Resolve-Path -LiteralPath $Sdc).Path
    $useSdc = $true
  }
}
if ($Mode -eq 'Smoke' -and $useSdc) {
  Write-Host 'NOTE: -Sdc was requested for a smoke run; the tiny design may not have every constrained pin.'
}

# ---------------------------------------------------------------------------
# Beta / seed sweep
# ---------------------------------------------------------------------------
$base = [IO.Path]::GetFileNameWithoutExtension($inputJson)
$runs = New-Object System.Collections.Generic.List[object]

Write-Host ''
Write-Host "Device:   $Device"
Write-Host "Chipdb:   $ChipDb"
Write-Host "CST:      $cst"
Write-Host "Input:    $inputJson"
Write-Host "Top:      $top"
Write-Host "Target:   $freqText MHz"
$betaDisplay = ($Beta | ForEach-Object { Format-BetaValue $_ }) -join ', '
Write-Host "Beta:     $betaDisplay"
Write-Host "Seed:     $Seed"
Write-Host "Threads:  $Threads"
Write-Host "OutDir:   $OutDir"

foreach ($betaValue in $Beta) {
  $betaText = Format-BetaValue $betaValue
  $tag = "b$betaText-s$Seed"
  $routed = Join-Path $OutDir "$base-routed-$tag.json"
  $report = Join-Path $OutDir "$base-report-$tag.json"
  $log = Join-Path $OutDir "$base-pnr-$tag.log"
  $bit = Join-Path $OutDir "$base-$tag.fs"

  $pnrArgs = @(
    '--device', $Device,
    '--chipdb', $ChipDb,
    '--json', $inputJson,
    '--vopt', "cst=$cst",
    '--freq', $freqText,
    '--timing-allow-fail',
    '--write', $routed,
    '--report', $report,
    '--log', $log,
    '--seed', "$Seed",
    '--threads', "$Threads",
    '--placer', $Placer,
    '--top', $top
  )
  if ($Placer -eq 'heap') {
    $pnrArgs += @('--placer-heap-beta', $betaText)
    if ($PlacerNoCtrlSet) { $pnrArgs += '--placer-heap-no-ctrl-set' }
    if ($PlacerCellTimeout -ge 0) {
      $pnrArgs += @('--placer-heap-cell-placement-timeout', "$PlacerCellTimeout")
    }
  }
  if ($useSdc) { $pnrArgs += @('--sdc', $Sdc) }
  if ($DisableGpClockRouting) { $pnrArgs += @('--vopt', 'disable_gp_clock_routing') }
  if ($PackOnly) { $pnrArgs += '--pack-only' }
  elseif ($NoRoute) { $pnrArgs += '--no-route' }
  if ($PnrDebug) { $pnrArgs += '--debug' }
  if ($DebugPlacer) { $pnrArgs += '--debug-placer' }

  Write-Host ''
  Write-Host "=== nextpnr-himbaechel beta=$betaText seed=$Seed"
  Write-Host ("nextpnr-himbaechel " + ($pnrArgs -join ' '))
  & $nextpnrExe @pnrArgs 2>&1 | ForEach-Object { Write-Host $_ }
  $pnrExit = $LASTEXITCODE

  # nextpnr only warns when an SDC get_pins target is absent, which silently
  # leaves that domain on the --freq fallback.  Treat it as a hard failure.
  if ($useSdc -and (Test-Path -LiteralPath $log -PathType Leaf)) {
    $pinMiss = @(Select-String -Path $log -Pattern "cell pin '.*' not found")
    if ($pinMiss.Count -gt 0) {
      Write-Host ''
      Write-Host "ERROR: SDC cell pin target(s) not bound; refusing --freq fallback:"
      $pinMiss | ForEach-Object { Write-Host ("  " + $_.Line.Trim()) }
      $pnrExit = 1
    }
  }

  $stepOk = ($pnrExit -eq 0) -and (Test-Path -LiteralPath $routed)

  $packExit = $null
  $bitOk = $false
  if ($needBitstream) {
    if ($stepOk) {
      $packArgs = @('-d', $PackDevice, '-o', $bit, $routed)
      Write-Host ("gowin_pack " + ($packArgs -join ' '))
      & $gowinPackExe @packArgs 2>&1 | ForEach-Object { Write-Host $_ }
      $packExit = $LASTEXITCODE
      $bitOk = ($packExit -eq 0) -and (Test-Path -LiteralPath $bit)
    } else {
      Write-Host "SKIP gowin_pack: nextpnr did not complete (exit $pnrExit)."
    }
  }

  $ok = $stepOk -and (-not $needBitstream -or $bitOk)
  $runs.Add([pscustomobject]@{
    Beta          = $betaText
    Seed          = $Seed
    ExitCode      = $pnrExit
    RouteComplete = ($stepOk -and $routeComplete)
    StepOk        = $stepOk
    PackExit      = $packExit
    Bitstream     = if ($bitOk) { $bit } else { '' }
    Ok            = $ok
    Report        = $report
    Log           = $log
  }) | Out-Null
}

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
Write-Host ''
Write-Host '=== Run summary'
$runs | Format-Table Beta, Seed, ExitCode, RouteComplete, StepOk, PackExit, Ok -AutoSize |
  Out-String -Width 200 | Write-Host

$parseRuns = @($runs | Where-Object { Test-Path -LiteralPath $_.Report })
if ($parseRuns.Count -gt 0 -and $pythonExe -and (Test-Path -LiteralPath $parser)) {
  $pargs = @(
    $parser,
    '--title', "Tang 138K P&R ($Mode)",
    '--device', $Device,
    '--seed', (($parseRuns | ForEach-Object { [string]$_.Seed }) -join ','),
    '--beta', (($parseRuns | ForEach-Object { $_.Beta }) -join ',')
  )
  foreach ($run in $parseRuns) {
    $pargs += @('--report', $run.Report, '--log', $run.Log)
  }
  $summary = Join-Path $OutDir 'summary.md'
  $pargs += @('--out', $summary)
  & $pythonExe @pargs 2>&1 | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $summary)) {
    Write-Host ''
    Get-Content -LiteralPath $summary | ForEach-Object { Write-Host $_ }
  } else {
    Write-Host "WARN: tools/pnr_report.py failed (exit $LASTEXITCODE); raw reports are in $OutDir"
  }
} elseif ($parseRuns.Count -gt 0) {
  Write-Host "WARN: Python or tools/pnr_report.py not found; raw reports are in $OutDir"
}

$okRuns = @($runs | Where-Object { $_.Ok })
if ($okRuns.Count -eq 0) {
  Write-Host ''
  Write-Host 'RESULT: FAIL - no beta/seed run completed the requested steps.'
  exit 1
}

Write-Host ''
Write-Host "RESULT: OK - $($okRuns.Count)/$($runs.Count) run(s) completed."
Write-Host '        --timing-allow-fail means exit 0 does NOT prove timing closure;'
Write-Host '        read summary.md (fmax / target / WNS) before claiming timing.'
exit 0
