#requires -Version 7.0
<#
.SYNOPSIS
    Measured Tang 138K FULL-machine build: mapped synthesis + GW5AST-138C P&R.

.DESCRIPTION
    FULL profile = 64K main + PIPE_CORE=1 + SD_MENU=1 + DRUM_ON_SD=1 +
    VIDEO_ENABLE=1 / VIDEO_COMPACT=0 / VIDEO_WIDE128=1 + the default hosted
    services (real besm6_math, real besm6_print, real besm6_media).

    The DUT is the shared `besm6_tang138k_top`; the measurement wrapper
    `besm6_tang138k_full_meas_top` only trims board I/O that has no verified
    Dock pin map (24-bit RGB, pclk, page_sel, TMDS).  See the wrapper header.

    Synthesis recipe: fpga/tang138k/besm6_tang138k_full_meas.ys (the same
    Gowin-mapped ABC9 prefix as the measured 60K MIN/console baselines).

    Heavy jobs are serialized with %TEMP%\opencode\heavy-job.lock, the same
    lock used by `fpga/tang60k/run_60k_min.ps1`.  A live yosys / yosys-abc /
    nextpnr process, or a live lock owner, makes this script WAIT (default up
    to -LockWaitSeconds).  Orphaned yosys-abc children are reported but do not
    block unless -StrictHeavy is set.

.EXAMPLE
    # Full run: synthesis + beta 1.0 seed 1 P&R + bitstream + SHA-256.
    pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Stage All

.EXAMPLE
    # Synthesis only (keep the JSON for a later P&R).
    pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Stage Synth
#>
[CmdletBinding()]
param(
  [ValidateSet('All', 'Synth', 'Pnr')]
  [string]$Stage = 'All',

  [string]$OutDir = (Join-Path $PSScriptRoot 'logs\138k-full'),

  [string[]]$Beta = @('1.0'),
  [int]$Seed = 1,
  [int]$Threads = 0,
  [double]$Freq = 25.0,

  # Placer knobs for dense designs (passed through to run_pnr.ps1).
  [ValidateSet('heap', 'sa', 'static')]
  [string]$Placer = 'heap',
  [switch]$PlacerNoCtrlSet,
  [int]$PlacerCellTimeout = -1,

  [string]$Json = '',
  [switch]$NoBitstream,
  # Per-profile timing SDC.  Empty selects the profile default.  The SDC is
  # mandatory for the full-machine profiles: a missing clock target fails the
  # run rather than falling back to --freq.  -RequireTimingGate makes a
  # missing/ambiguous domain or a silent --freq fallback fatal.
  [string]$Sdc = '',
  [switch]$RequireTimingGate,
  # Build profile: full = 25 MHz math-on; nomath = 25 MHz math-off;
  # 8m33 = 8.33 MHz SoC / 25 MHz pixel math-off (measurement top);
  # 8m33_32k = same clocks with MEM_PROFILE=0 (32K routing/fmax experiment);
  # 8m33_vga = the same clocks on the full 40-pin VGA/RGB666 board top;
  # 8m33_vga_native = the same board/clocks with native extracode routing and
  #          hosted math/print/media tied off (BESM6_NATIVE_XC +
  #          BESM6_EXTERNAL_SERVICES); an additional profile, hosted stays the
  #          default;
  # 16m67 = 16.667 MHz SoC (SOC_CLK_DIV=3, 60 ns) / 25 MHz pixel math-off
  #          measurement top -- the next timing step above 8.33 MHz;
  # 6m25 / 5m = lower SoC-clock fallbacks with the same 25 MHz pixel clock.
  [ValidateSet('full', 'nomath', '8m33', '8m33_32k', '8m33_vga', '8m33_vga_native', '8m33_vga_sqrt', '8m33_vga_mathfull', '16m67', '6m25', '5m')]
  [string]$Profile = 'full',
  # Board-top selector.  -Top vga_board is an alias for -Profile 8m33_vga and
  # selects besm6_tang138k_vga_board_8m33.ys plus the merged 40-pin CST.  The
  # default keeps the trimmed measurement top.
  [ValidateSet('meas', 'vga_board')]
  [string]$Top = 'meas',
  # Diagnostic logging: --debug dumps the final placement, --debug-placer logs
  # placer internals.  Use only for investigations; logs get large.
  [switch]$PnrDebug,
  [switch]$DebugPlacer,
  # Placement-only timing probe: stop before routing and still write the
  # nextpnr report (critical paths + pre-route fmax).  Used when the router
  # aborts in create_passthrough_luts on the full design.
  [switch]$NoRoute,
  # Disk hygiene: after P&R keep summary.md, the report JSON, the .fs + SHA.
  # The multi-hundred-MB routed JSON and the synth JSON are reproducible and
  # are deleted unless these switches are set.
  [switch]$KeepRoutedJson,
  [switch]$KeepSynthJson,
  # Tie off the hosted math service (BESM6_NO_HOSTED_MATH) so the 192-bit
  # combinatorial formatter in besm6_math does not reach techmap.  Print and
  # media stay real; this is the "full machine minus math" measurement.
  [switch]$NoMath,
  [switch]$Force,
  [switch]$StrictHeavy,
  [int]$LockWaitSeconds = 7200,

  [string]$Suite = 'C:\tools\b6-toolchain\oss-cad-suite',
  [int]$MinFreeGB = 8
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repo

$ys = if ($NoMath) {
  Join-Path $PSScriptRoot 'besm6_tang138k_full_meas_nomath.ys'
} else {
  Join-Path $PSScriptRoot 'besm6_tang138k_full_meas.ys'
}
$statName = if ($NoMath) { 'stat-nomath.json' } else { 'stat.json' }
$synthLogName = if ($NoMath) { 'synth-nomath.log' } else { 'synth.log' }
$suffix = if ($NoMath) { '-nomath' } else { '' }
$cst = Join-Path $PSScriptRoot 'tang138k_full_meas_vga.cst'
$pnr = Join-Path $PSScriptRoot 'run_pnr.ps1'
$topModule = 'besm6_tang138k_full_meas_top'

if ($NoMath -and $Profile -eq 'full') { $Profile = 'nomath' }
# -Top vga_board is an alias for -Profile 8m33_vga.  Do not silently mix the
# board top with a measurement profile.
if ($Top -eq 'vga_board') {
  if ($Profile -eq 'full') {
    $Profile = '8m33_vga'
  } elseif ($Profile -ne '8m33_vga' -and $Profile -ne '8m33_vga_native' -and
            $Profile -ne '8m33_vga_sqrt' -and $Profile -ne '8m33_vga_mathfull') {
    throw "-Top vga_board requires a VGA board profile (got '$Profile')."
  }
}
if ($Profile -in @('8m33_vga', '8m33_vga_native', '8m33_vga_sqrt',
                   '8m33_vga_mathfull')) { $Top = 'vga_board' }

if (-not $Sdc) {
  $Sdc = switch ($Profile) {
    '8m33'     { Join-Path $PSScriptRoot 'tang138k_8m33.sdc' }
    '8m33_32k' { Join-Path $PSScriptRoot 'tang138k_8m33.sdc' }
    '8m33_vga' { Join-Path $PSScriptRoot 'tang138k_8m33_vga.sdc' }
    '8m33_vga_native' { Join-Path $PSScriptRoot 'tang138k_8m33_vga.sdc' }
    '8m33_vga_sqrt' { Join-Path $PSScriptRoot 'tang138k_8m33_vga.sdc' }
    '8m33_vga_mathfull' { Join-Path $PSScriptRoot 'tang138k_8m33_vga.sdc' }
    '16m67'    { Join-Path $PSScriptRoot 'tang138k_16m67.sdc' }
    '6m25'     { Join-Path $PSScriptRoot 'tang138k_6m25.sdc' }
    '5m'       { Join-Path $PSScriptRoot 'tang138k_5m.sdc' }
    default    { Join-Path $PSScriptRoot 'tang138k_25m.sdc' }
  }
}
switch ($Profile) {
  '8m33' {
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_full_meas_8m33.ys'
    $statName = 'stat-8m33.json'
    $synthLogName = 'synth-8m33.log'
    $suffix = '-8m33'
    $topModule = 'besm6_tang138k_full_meas_8m33_top'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-8m33'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 8.333 }
  }
  '8m33_32k' {
    # Same clocks/SDC as 8m33; the recipe chparams MEM_PROFILE=0.
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_full_meas_8m33_32k.ys'
    $statName = 'stat-8m33-32k.json'
    $synthLogName = 'synth-8m33-32k.log'
    $suffix = '-8m33-32k'
    $topModule = 'besm6_tang138k_full_meas_8m33_top'
    # This profile is a routing/fmax experiment: fail closed on the per-domain
    # timing gate and keep the routed JSON for analysis by default.  An
    # explicit -RequireTimingGate:$false / -KeepRoutedJson:$false still wins.
    if (-not $PSBoundParameters.ContainsKey('RequireTimingGate')) {
      $RequireTimingGate = $true
    }
    if (-not $PSBoundParameters.ContainsKey('KeepRoutedJson')) {
      $KeepRoutedJson = $true
    }
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-8m33-32k'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 8.333 }
  }
  '8m33_vga' {
    # First board-top artifact candidate: full machine, 40-pin VGA/RGB666
    # wrapper, merged standard+RGB666 CST, 8.333 MHz SoC / 25 MHz pixel.
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_vga_board_8m33.ys'
    $statName = 'stat-8m33-vga-board.json'
    $synthLogName = 'synth-8m33-vga-board.log'
    $suffix = '-8m33-vga-board'
    $topModule = 'besm6_tang138k_vga_board_top'
    $cst = Join-Path $PSScriptRoot 'tang138k_dock_vga_rgb666.cst'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-8m33-vga-board'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 8.333 }
  }
  '8m33_vga_native' {
    # Native extracode baseline: same full machine, 40-pin VGA/RGB666 board
    # wrapper and 8.333 MHz SoC / 25 MHz pixel clocks as 8m33_vga, but the
    # board top elaborates with NATIVE_XC=1 and the recipe defines
    # BESM6_EXTERNAL_SERVICES so math/print/media are tied off.  This measures
    # the real area/timing cost of the hosted service fabric.
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_vga_board_8m33_native.ys'
    $statName = 'stat-8m33-vga-native.json'
    $synthLogName = 'synth-8m33-vga-native.log'
    $suffix = '-8m33-vga-native'
    $topModule = 'besm6_tang138k_vga_board_top'
    $cst = Join-Path $PSScriptRoot 'tang138k_dock_vga_rgb666.cst'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-8m33-vga-native'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 8.333 }
  }
  '8m33_vga_sqrt' {
    # Faithful native math target: sqrt + RTC in hardware, everything else
    # vectors to the guest handler.  Hosted print/media are tied off by the
    # recipe so the three-config math table is comparable.
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_vga_board_8m33_sqrt.ys'
    $statName = 'stat-8m33-vga-sqrt.json'
    $synthLogName = 'synth-8m33-vga-sqrt.log'
    $suffix = '-8m33-vga-sqrt'
    $topModule = 'besm6_tang138k_vga_board_top'
    $cst = Join-Path $PSScriptRoot 'tang138k_dock_vga_rgb666.cst'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-8m33-vga-sqrt'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 8.333 }
  }
  '8m33_vga_mathfull' {
    # Hosted full-math upper bound: every E50..E56 engine built; print/media
    # off.  Same board/clocks as the sqrt and all-off configs.
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_vga_board_8m33_mathfull.ys'
    $statName = 'stat-8m33-vga-mathfull.json'
    $synthLogName = 'synth-8m33-vga-mathfull.log'
    $suffix = '-8m33-vga-mathfull'
    $topModule = 'besm6_tang138k_vga_board_top'
    $cst = Join-Path $PSScriptRoot 'tang138k_dock_vga_rgb666.cst'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-8m33-vga-mathfull'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 8.333 }
  }
  '16m67' {
    # 16.667 MHz SoC (50/3) / 25 MHz pixel, math-off measurement top.  The
    # recipe elaborates besm6_tang138k_full_meas_top with slang
    # `-G SOC_CLK_DIV=3 -G CLK_HZ=16666666`; it does not compile the board
    # wrapper besm6_tang138k_full_16m67_top, which has 24-bit RGB/TMDS ports
    # with no verified Dock CST.  P&R therefore uses the measurement top from
    # the JSON (not the wrapper).
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_full_16m67.ys'
    $statName = 'stat-16m67.json'
    $synthLogName = 'synth-16m67.log'
    $suffix = '-16m67'
    $topModule = 'besm6_tang138k_full_meas_top'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-16m67'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 16.666 }
  }
  'nomath' {
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_full_meas_nomath.ys'
    $statName = 'stat-nomath.json'
    $synthLogName = 'synth-nomath.log'
    $suffix = '-nomath'
    $topModule = 'besm6_tang138k_full_meas_top'
  }
  '6m25' {
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_full_meas_6m25.ys'
    $statName = 'stat-6m25.json'
    $synthLogName = 'synth-6m25.log'
    $suffix = '-6m25'
    $topModule = 'besm6_tang138k_full_meas_8m33_top'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-6m25'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 6.25 }
  }
  '5m' {
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_full_meas_5m.ys'
    $statName = 'stat-5m.json'
    $synthLogName = 'synth-5m.log'
    $suffix = '-5m'
    $topModule = 'besm6_tang138k_full_meas_8m33_top'
    if (-not $PSBoundParameters.ContainsKey('OutDir')) {
      $OutDir = Join-Path $PSScriptRoot 'logs\138k-5m'
    }
    if (-not $PSBoundParameters.ContainsKey('Freq')) { $Freq = 5.0 }
  }
  default {
    $ys = Join-Path $PSScriptRoot 'besm6_tang138k_full_meas.ys'
    $statName = 'stat.json'
    $synthLogName = 'synth.log'
    $suffix = ''
    $topModule = 'besm6_tang138k_full_meas_top'
  }
}

$yosys = Join-Path $Suite 'bin\yosys.exe'
$abc = Join-Path $Suite 'bin\yosys-abc.exe'
$pythonExe = (Get-Command python -CommandType Application -ErrorAction SilentlyContinue |
  Select-Object -First 1).Source
if (-not (Test-Path -LiteralPath $yosys -PathType Leaf)) {
  throw "yosys not found at $yosys (pass -Suite)"
}
$env:YOSYSHQ_ROOT = $Suite
$env:PATH = "$Suite\bin;$Suite\lib;$env:PATH"

if (-not $OutDir) { $OutDir = Join-Path $PSScriptRoot 'logs\138k-full' }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
if (-not $Json) {
  # The synthesis scripts name the JSON with an underscore suffix
  # (besm6_tang138k_full_meas_nomath.json), while the log/stats use a hyphen.
  $jsonName = switch ($Profile) {
    '8m33'     { 'besm6_tang138k_full_meas_8m33.json' }
    '8m33_32k' { 'besm6_tang138k_full_meas_8m33_32k.json' }
    '8m33_vga' { 'besm6_tang138k_vga_board_8m33.json' }
    '8m33_vga_native' { 'besm6_tang138k_vga_board_8m33_native.json' }
    '8m33_vga_sqrt' { 'besm6_tang138k_vga_board_8m33_sqrt.json' }
    '8m33_vga_mathfull' { 'besm6_tang138k_vga_board_8m33_mathfull.json' }
    '16m67'    { 'besm6_tang138k_full_16m67.json' }
    '6m25'     { 'besm6_tang138k_full_meas_6m25.json' }
    '5m'       { 'besm6_tang138k_full_meas_5m.json' }
    'nomath'   { 'besm6_tang138k_full_meas_nomath.json' }
    default    { 'besm6_tang138k_full_meas.json' }
  }
  $Json = Join-Path $OutDir $jsonName
}

$lockPath = Join-Path $env:TEMP 'opencode\heavy-job.lock'
New-Item -ItemType Directory -Force -Path (Split-Path -Parent $lockPath) | Out-Null

function Get-HeavyProcesses {
  # A heavy job is a live yosys, yosys-abc or nextpnr process.  Orphaned ABC
  # children (no live yosys ancestor) are returned separately.
  $procs = Get-CimInstance Win32_Process |
    Where-Object { $_.Name -match '^(yosys|yosys-abc|nextpnr-himbaechel|gowin_pack)(\.exe)?$' }
  $active = @()
  $orphans = @()
  foreach ($p in $procs) {
    $isOrphanAbc = $false
    if ($p.Name -match '^yosys-abc') {
      $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ParentProcessId)" -ErrorAction SilentlyContinue
      $grand = if ($parent) { Get-CimInstance Win32_Process -Filter "ProcessId=$($parent.ParentProcessId)" -ErrorAction SilentlyContinue } else { $null }
      $isOrphanAbc = -not (($parent -and $parent.Name -match 'yosys') -or ($grand -and $grand.Name -match 'yosys'))
    }
    $item = [pscustomobject]@{ pid = [int]$p.ProcessId; name = $p.Name; parent = [int]$p.ParentProcessId; command = $p.CommandLine }
    if ($isOrphanAbc) { $orphans += $item } else { $active += $item }
  }
  [pscustomobject]@{ active = $active; orphans = $orphans }
}

function Acquire-Lock {
  $deadline = (Get-Date).AddSeconds([Math]::Max(0, $LockWaitSeconds))
  while ($true) {
    $heavy = Get-HeavyProcesses
    $blocking = @($heavy.active)
    if ($StrictHeavy) { $blocking += @($heavy.orphans) }

    if ($blocking.Count -gt 0) {
      Write-Host 'HEAVY JOB LOCK HELD: another synthesis/P&R is running.'
      $blocking | Format-Table pid, name, parent -AutoSize | Out-String -Width 200 | Write-Host
      if (-not $Force) {
        if ((Get-Date) -lt $deadline) {
          Write-Host "Waiting up to $LockWaitSeconds s for the heavy job to finish ..."
          Start-Sleep -Seconds 15
          continue
        }
        Write-Host ''
        Write-Host 'RESULT: PENDING - no synthesis/P&R was started.'
        Write-Host 'Re-run when the heavy job is gone, or pass -Force if you have'
        Write-Host 'confirmed the remaining process is not a live job.'
        exit 75
      }
      Write-Host 'WARNING: -Force set; starting despite an active heavy process.'
    }

    if ($heavy.orphans.Count -gt 0) {
      Write-Host 'NOTE: leaked/orphaned yosys-abc process(es) found (not a live job):'
      $heavy.orphans | Format-Table pid, name, parent -AutoSize | Out-String -Width 200 | Write-Host
    }

    try {
      $stream = [System.IO.File]::Open($lockPath, [System.IO.FileMode]::CreateNew,
                                       [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
      $writer = New-Object System.IO.StreamWriter($stream)
      $writer.WriteLine(([ordered]@{
        owner = 'meas/138k-full'
        pid = $PID
        started = (Get-Date).ToString('o')
        stage = $Stage
        out = $OutDir
      } | ConvertTo-Json -Compress))
      $writer.Flush(); $writer.Dispose(); $stream.Dispose()
      Write-Host "HEAVY JOB LOCK acquired: $lockPath"
      return $true
    } catch {
      try {
        $owner = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
        $alive = Get-Process -Id ([int]$owner.pid) -ErrorAction SilentlyContinue
      } catch { $owner = $null; $alive = $null }
      Write-Host "HEAVY JOB LOCK file exists: $lockPath"
      if ($owner) {
        Write-Host ("  owner={0} pid={1} started={2}" -f $owner.owner, $owner.pid, $owner.started)
      }
      if ($alive) {
        if (-not $Force) {
          if ((Get-Date) -lt $deadline) { Start-Sleep -Seconds 15; continue }
          Write-Host 'RESULT: PENDING - lock owner is still alive; nothing was started.'
          exit 75
        }
      } else {
        Write-Host '  lock owner is not alive; removing stale lock.'
        Remove-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue
        continue
      }
    }
  }
}

function Release-Lock {
  if (Test-Path -LiteralPath $lockPath) {
    try {
      $owner = Get-Content -LiteralPath $lockPath -Raw | ConvertFrom-Json
      if ([int]$owner.pid -eq $PID) {
        Remove-Item -LiteralPath $lockPath -Force
        Write-Host 'HEAVY JOB LOCK released.'
      }
    } catch { }
  }
}

function Show-MappedCounts([string]$statJson) {
  if (-not (Test-Path -LiteralPath $statJson)) {
    Write-Host "WARN: stat JSON not found: $statJson"
    return
  }
  $types = (Get-Content -LiteralPath $statJson -Raw | ConvertFrom-Json).design.num_cells_by_type
  $get = { param($n) if ($types.PSObject.Properties.Name -contains $n) { [int]$types.$n } else { 0 } }
  $lut1 = & $get 'LUT1'; $lut2 = & $get 'LUT2'; $lut3 = & $get 'LUT3'; $lut4 = & $get 'LUT4'
  $alu = & $get 'ALU'
  $dff = 0
  foreach ($p in $types.PSObject.Properties) { if ($p.Name -like 'DFF*') { $dff += [int]$p.Value } }
  $mux = 0
  foreach ($n in 5..8) { $mux += & $get "MUX2_LUT$n" }

  $bsramNames = @('SP', 'SPX9', 'DPX9B', 'SDPX9B', 'DPX16', 'SPX16', 'DPX9', 'SPX9B')
  $bsram = 0
  $bsramParts = @()
  foreach ($p in $types.PSObject.Properties) {
    if ($bsramNames -contains $p.Name -or $p.Name -match '^(SP|DP|SDP)X?[0-9]') {
      $bsram += [int]$p.Value
      $bsramParts += ("{0}={1}" -f $p.Name, $p.Value)
    }
  }
  $lutTotal = $lut1 + $lut2 + $lut3 + $lut4

  $out = [ordered]@{
    top = $topModule
    stat_json = $statJson
    lut1 = $lut1; lut2 = $lut2; lut3 = $lut3; lut4 = $lut4
    lut1_4_cells = $lutTotal
    alu = $alu
    dff = $dff
    mux2_lut5_8 = $mux
    bsram = $bsram
    bsram_parts = $bsramParts
  }
  $out | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $OutDir 'synth-counts.json') -Encoding utf8
  Write-Host ''
  Write-Host '=== Mapped co-synthesis counts (Yosys cells, before nextpnr packing)'
  Write-Host ("LUT1-4 cells : {0:N0}  (LUT1 {1:N0} + LUT2 {2:N0} + LUT3 {3:N0} + LUT4 {4:N0})" -f $lutTotal, $lut1, $lut2, $lut3, $lut4)
  Write-Host ("ALU          : {0:N0}" -f $alu)
  Write-Host ("DFF          : {0:N0}" -f $dff)
  Write-Host ("BSRAM        : {0:N0}  ({1})" -f $bsram, ($bsramParts -join ', '))
  Write-Host ("MUX2_LUT5..8 : {0:N0}" -f $mux)
  Write-Host ''
}

$ownLock = $false
$pnrOut = ''
# Fail-closed default: -RequireTimingGate only clears this after a routed
# report passes the per-domain checker.
$timingGateFailed = $true
try {
  $ownLock = Acquire-Lock

  if ($Stage -in @('All', 'Synth')) {
    $synthLog = Join-Path $OutDir $synthLogName
    $freeGB = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 2)
    if ($freeGB -lt $MinFreeGB) {
      throw "Not enough free RAM for synthesis: ${freeGB} GB < ${MinFreeGB} GB."
    }
    Write-Host "=== Synthesis: $ys"
    Write-Host "    out=$OutDir  free=${freeGB}GB"
    $stdout = Join-Path $OutDir ("synth{0}.stdout.txt" -f $suffix)
    $stderr = Join-Path $OutDir ("synth{0}.stderr.txt" -f $suffix)
    $proc = Start-Process -FilePath $yosys `
      -ArgumentList @('-Q', '-m', 'slang', '-l', $synthLog, '-s', $ys) `
      -PassThru -NoNewWindow -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    try { $proc.PriorityClass = [Diagnostics.ProcessPriorityClass]::BelowNormal } catch { }
    $proc.WaitForExit()
    $synthExit = $proc.ExitCode
    if ($synthExit -ne 0 -or -not (Test-Path -LiteralPath $Json -PathType Leaf)) {
      throw "mapped synthesis failed (exit $synthExit); see $synthLog"
    }
    Write-Host ("synthesis OK: {0} ({1:N0} bytes)" -f $Json, (Get-Item -LiteralPath $Json).Length)
    Show-MappedCounts (Join-Path $OutDir $statName)
  }

  if ($Stage -in @('All', 'Pnr')) {
    if (-not (Test-Path -LiteralPath $Json -PathType Leaf)) {
      throw "P&R needs a synthesis JSON: $Json"
    }
    if (-not (Test-Path -LiteralPath $cst -PathType Leaf)) {
      throw "CST not found: $cst"
    }
    if ($Profile -in @('8m33_vga', '8m33_vga_native', '8m33_vga_sqrt', '8m33_vga_mathfull')) {
      # The profile SDC binds exact flattened cell/pin names.  A renamed
      # divider silently drops the clock and leaves nextpnr on --freq, so
      # refuse to continue unless every create_clock target exists.
      $checkS = Join-Path $repo 'tools\check_sdc_pins.py'
      if (-not $pythonExe) {
        throw 'Python not found; cannot run the SDC pin check.'
      }
      if (-not (Test-Path -LiteralPath $checkS -PathType Leaf)) {
        throw "SDC pin checker not found: $checkS"
      }
      Write-Host ''
      Write-Host '=== SDC pin check (exact create_clock targets)'
      & $pythonExe $checkS --json $Json --sdc $Sdc 2>&1 | ForEach-Object { Write-Host $_ }
      if ($LASTEXITCODE -ne 0) {
        throw 'SDC pin check failed; refusing the --freq fallback.'
      }
    }
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $pnrOut = Join-Path $OutDir "pnr-$stamp"
    New-Item -ItemType Directory -Force -Path $pnrOut | Out-Null
    # Fail-closed: every create_clock target must exist in this exact JSON.
    if (-not (Test-Path -LiteralPath $Sdc -PathType Leaf)) {
      throw "profile SDC not found: $Sdc"
    }
    $pythonExe = Join-Path $Suite 'bin\python.exe'
    if (-not (Test-Path -LiteralPath $pythonExe -PathType Leaf)) { $pythonExe = 'python' }
    $sdcCheck = Join-Path $repo 'tools\check_sdc_pins.py'
    if (Test-Path -LiteralPath $sdcCheck -PathType Leaf) {
      Write-Host ''
      Write-Host "=== SDC clock-binding check: $Sdc"
      & $pythonExe $sdcCheck --json $Json --sdc $Sdc
      if ($LASTEXITCODE -ne 0) {
        throw "SDC create_clock target not bound for this netlist; refusing to fall back to --freq"
      }
    }
    $pnrArgs = @(
      '-NoProfile', '-File', $pnr,
      '-Mode', 'Full',
      '-Json', $Json,
      '-Top', $topModule,
      '-Cst', $cst,
      '-OutDir', $pnrOut,
      '-Sdc', $Sdc,
      '-Beta', ($Beta -join ','),
      '-Seed', "$Seed",
      '-Freq', "$Freq",
      '-Placer', $Placer
    )
    # The board-top recipe instantiates an explicit BUFG for clk_soc; the
    # GW5AST-138C chipdb has only one placeable global buffer, so stop nextpnr
    # from auto-promoting the 50 MHz input into it.
    if ($Profile -in @('8m33_vga', '8m33_vga_native', '8m33_vga_sqrt', '8m33_vga_mathfull')) { $pnrArgs += '-DisableGpClockRouting' }
    if ($Threads -gt 0) { $pnrArgs += @('-Threads', "$Threads") }
    if ($PlacerNoCtrlSet) { $pnrArgs += '-PlacerNoCtrlSet' }
    if ($PlacerCellTimeout -ge 0) { $pnrArgs += @('-PlacerCellTimeout', "$PlacerCellTimeout") }
    if ($NoBitstream) { $pnrArgs += '-NoBitstream' }
    if ($PnrDebug) { $pnrArgs += '-PnrDebug' }
    if ($DebugPlacer) { $pnrArgs += '-DebugPlacer' }
    if ($NoRoute) { $pnrArgs += '-NoRoute' }
    Write-Host ''
    Write-Host '=== P&R: GW5AST-138C'
    Write-Host ("pwsh " + ($pnrArgs -join ' '))
    & pwsh @pnrArgs
    if ($LASTEXITCODE -ne 0) {
      throw "P&R failed (exit $LASTEXITCODE); see $pnrOut"
    }
    Set-Content -LiteralPath (Join-Path $OutDir 'last-pnr-dir.txt') -Value $pnrOut

    $bit = Get-ChildItem -LiteralPath $pnrOut -Filter '*.fs' -File | Select-Object -First 1
    if ($bit) {
      $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $bit.FullName).Hash
      $line = "$hash  $($bit.Name)"
      Set-Content -LiteralPath (Join-Path $pnrOut "$($bit.Name).sha256") -Value $line
      Write-Host ''
      Write-Host "=== Bitstream: $($bit.FullName)  ($($bit.Length) bytes)"
      Write-Host "SHA256: $hash"
    }

    # Accept/reject gate: per-domain constraints from the profile SDC.  The
    # checker fails on a missing/ambiguous domain, a wrong applied period, or a
    # silent --freq fallback.  It is recorded even when the route succeeds.
    if ($RequireTimingGate) {
      $timingGateFailed = $true
      $report = Get-ChildItem -LiteralPath $pnrOut -Filter '*-report-*.json' -File | Select-Object -First 1
      $log = Get-ChildItem -LiteralPath $pnrOut -Filter '*-pnr-*.log' -File | Select-Object -First 1
      # 8m33_vga and 8m33_32k use the same 8.333 MHz SoC / 25 MHz pixel
      # domain table as 8m33; the full/nomath profiles use the 25m table;
      # 16m67 has its own 20/40/60 ns table (clk_soc 60 ns).
      $gateProfile = if ($Profile -eq '8m33_vga' -or $Profile -eq '8m33_32k') { '8m33' }
                     elseif ($Profile -eq '8m33_vga_native') { '8m33' }
                     elseif ($Profile -eq '8m33_vga_sqrt') { '8m33' }
                     elseif ($Profile -eq '8m33_vga_mathfull') { '8m33' }
                     elseif ($Profile -in @('full', 'nomath')) { '25m' }
                     elseif ($Profile -eq '16m67') { '16m67' }
                     else { $Profile }
      $checkT = Join-Path $repo 'tools\check_timing_domains.py'
      if ($NoRoute) {
        Write-Host 'ERROR: -RequireTimingGate needs a routed result; -NoRoute was set.'
      } elseif (-not $pythonExe) {
        Write-Host 'ERROR: Python not found; cannot run -RequireTimingGate.'
      } elseif (-not (Test-Path -LiteralPath $checkT -PathType Leaf)) {
        Write-Host "ERROR: timing gate tool not found: $checkT"
      } elseif (-not $report -or -not $log) {
        Write-Host "ERROR: timing gate report/log not found under $pnrOut"
      } else {
        Write-Host ''
        Write-Host "=== Timing-domain gate ($gateProfile)"
        $gateOut = & $pythonExe $checkT --report $report.FullName --log $log.FullName --profile $gateProfile --freq $Freq 2>&1
        $gateOut | ForEach-Object { Write-Host $_ }
        $gateOut | Set-Content -LiteralPath (Join-Path $pnrOut 'timing-gate.txt') -Encoding utf8
        if ($LASTEXITCODE -eq 0) { $timingGateFailed = $false }
      }
    }

    # ------------------------------------------------------------------
    # Disk hygiene.  Measure the peak footprint *before* deleting anything,
    # then drop the routed JSON and other reproducible bulk.  Keep summary.md,
    # every *-report-*.json, the .fs and its .sha256.
    # ------------------------------------------------------------------
    $allBefore = @(Get-ChildItem -LiteralPath $OutDir -File -Recurse -ErrorAction SilentlyContinue)
    $peakBytes = ($allBefore | Measure-Object -Property Length -Sum).Sum
    $routedFiles = @($allBefore | Where-Object { $_.Name -like '*-routed-*.json' })
    $routedBytes = ($routedFiles | Measure-Object -Property Length -Sum).Sum
    $removed = New-Object System.Collections.Generic.List[object]

    if (-not $KeepRoutedJson) {
      foreach ($f in $routedFiles) {
        $removed.Add([pscustomobject]@{ name = $f.Name; bytes = $f.Length; why = 'routed JSON' })
        Remove-Item -LiteralPath $f.FullName -Force
      }
    }

    foreach ($f in @($allBefore | Where-Object { $_.Extension -in @('.vcd', '.fst', '.vvp') })) {
      $removed.Add([pscustomobject]@{ name = $f.Name; bytes = $f.Length; why = 'temp waveform/sim' })
      Remove-Item -LiteralPath $f.FullName -Force -ErrorAction SilentlyContinue
    }

    foreach ($name in @("synth$suffix.stdout.txt", "synth$suffix.stderr.txt")) {
      $f = Join-Path $OutDir $name
      if (Test-Path -LiteralPath $f -PathType Leaf) {
        $len = (Get-Item -LiteralPath $f).Length
        $removed.Add([pscustomobject]@{ name = $name; bytes = $len; why = 'synthesis console dump' })
        Remove-Item -LiteralPath $f -Force
      }
    }

    if (-not $KeepSynthJson -and (Test-Path -LiteralPath $Json -PathType Leaf) -and
        ($Json.StartsWith($OutDir, [System.StringComparison]::OrdinalIgnoreCase))) {
      $len = (Get-Item -LiteralPath $Json).Length
      $removed.Add([pscustomobject]@{ name = (Split-Path -Leaf $Json); bytes = $len; why = 'synth JSON (reproducible)' })
      Remove-Item -LiteralPath $Json -Force
    }

    $allAfter = @(Get-ChildItem -LiteralPath $OutDir -File -Recurse -ErrorAction SilentlyContinue)
    $afterBytes = ($allAfter | Measure-Object -Property Length -Sum).Sum
    $removedBytes = ($removed | Measure-Object -Property bytes -Sum).Sum

    $cleanup = @(
      '# Disk hygiene after 138K full-machine P&R',
      '',
      ('Peak footprint under {0}: **{1:N0} bytes ({2:N1} MiB)**' -f $OutDir, $peakBytes, ($peakBytes / 1MB)),
      ('Routed JSON: {0:N0} bytes ({1:N1} MiB)' -f $routedBytes, ($routedBytes / 1MB)),
      ('Removed total: {0:N0} bytes ({1:N1} MiB)' -f $removedBytes, ($removedBytes / 1MB)),
      ('Remaining: {0:N0} bytes ({1:N1} MiB)' -f $afterBytes, ($afterBytes / 1MB)),
      '',
      '## Removed',
      '',
      '| File | Size | Why |',
      '|---|---:|---|'
    ) + @($removed | ForEach-Object { '| `{0}` | {1:N0} | {2} |' -f $_.name, $_.bytes, $_.why }) + @(
      '',
      '## Kept',
      '',
      '- `summary.md`',
      '- `*-report-*.json` (nextpnr utilisation/timing report)',
      '- `*.fs` and `*.fs.sha256` (bitstream + SHA-256)',
      '- `*-pnr-*.log` (small raw tool log)',
      '- `synth.log`, `stat.json`, `synth-counts.json` (small mapped-count evidence)'
    )
    Set-Content -LiteralPath (Join-Path $OutDir 'cleanup.md') -Value $cleanup
    Write-Host ''
    Write-Host ("=== Disk: peak {0:N1} MiB, removed {1:N1} MiB, kept {2:N1} MiB" -f ($peakBytes / 1MB), ($removedBytes / 1MB), ($afterBytes / 1MB))
  }

  if ($RequireTimingGate) {
    if ($Stage -eq 'Synth') {
      throw '-RequireTimingGate needs the P&R stage (use -Stage All or -Stage Pnr).'
    }
    if ($timingGateFailed) {
      throw "timing gate failed; see $pnrOut\timing-gate.txt"
    }
  }
  Write-Host ''
  Write-Host 'RESULT: OK'
} finally {
  if ($ownLock) { Release-Lock }
}
