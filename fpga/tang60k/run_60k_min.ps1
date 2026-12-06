#requires -Version 7.0
<#
.SYNOPSIS
    Run the measured Tang 60K MIN profile: mapped synthesis and (optionally)
    GW5AT-60B place-and-route.

.DESCRIPTION
    MIN profile = 32K main + PIPE_CORE=1 + VIDEO_ENABLE=1/VIDEO_COMPACT=1 +
    SD_MENU=1 + print-only services (BESM6_PRINT_ONLY + BESM6_PRINT_NO_REAL).

    The synthesis recipe is fpga/tang60k/besm6_tang60k_min.ys, the same
    ABC9/Gowin mapping prefix used for the measured console-min baseline
    (42,662 LUT4 / 99 BSRAM / 26.47 MHz).  P&R uses the existing
    fpga/tang60k/run_pnr.ps1 harness on GW5AT-LV60PG484AC1/I0 with the real
    Dock CST plus the PLACEHOLDER 4-4-4 VGA pins in tang60k_min_vga.cst.

    Heavy jobs are serialized.  The script refuses to start when another
    heavy synthesis/P&R is active.  It also takes a simple lock file in
    %TEMP%\opencode\heavy-job.lock so two runs of this script cannot overlap.
    A leaked/orphaned yosys-abc process (parent chain has no live yosys) is
    reported but does not block by default; use -StrictHeavy for that.

.EXAMPLE
    # Full run: synthesis + beta 0.8 P&R + bitstream.
    pwsh -NoProfile -File fpga/tang60k/run_60k_min.ps1

.EXAMPLE
    # Synthesis only, keep the JSON for a later P&R.
    pwsh -NoProfile -File fpga/tang60k/run_60k_min.ps1 -Stage Synth

.EXAMPLE
    # P&R an existing JSON with a beta sweep, no bitstream.
    pwsh -NoProfile -File fpga/tang60k/run_60k_min.ps1 -Stage Pnr `
      -Beta 0.5,0.8,1.0 -NoBitstream
#>
[CmdletBinding()]
param(
  [ValidateSet('All', 'Synth', 'Pnr')]
  [string]$Stage = 'All',

  [string]$OutDir = (Join-Path $PSScriptRoot 'logs\60k-min'),

  [string[]]$Beta = @('0.8'),
  [int]$Seed = 1,
  [int]$Threads = 0,
  [double]$Freq = 25.0,

  [string]$Json = '',
  [switch]$NoBitstream,
  [switch]$Force,
  [switch]$StrictHeavy,
  [int]$LockWaitSeconds = 0,

  [string]$Suite = 'C:\tools\b6-toolchain\oss-cad-suite',
  [int]$MinFreeGB = 6
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repo

$ys = Join-Path $PSScriptRoot 'besm6_tang60k_min.ys'
$cst = Join-Path $PSScriptRoot 'tang60k_min_vga.cst'
$pnr = Join-Path $PSScriptRoot 'run_pnr.ps1'
$top = 'besm6_tang60k_min_top'

$yosys = Join-Path $Suite 'bin\yosys.exe'
$abc = Join-Path $Suite 'bin\yosys-abc.exe'
if (-not (Test-Path -LiteralPath $yosys -PathType Leaf)) {
  throw "yosys not found at $yosys (pass -Suite)"
}
$env:YOSYSHQ_ROOT = $Suite
$env:PATH = "$Suite\bin;$Suite\lib;$env:PATH"

if (-not $OutDir) { $OutDir = Join-Path $PSScriptRoot 'logs\60k-min' }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
if (-not $Json) { $Json = Join-Path $OutDir 'besm6_tang60k_min.json' }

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
          Start-Sleep -Seconds 10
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
        owner = 'meas/60k-min'
        pid = $PID
        started = (Get-Date).ToString('o')
        stage = $Stage
        out = $OutDir
      } | ConvertTo-Json -Compress))
      $writer.Flush(); $writer.Dispose(); $stream.Dispose()
      Write-Host "HEAVY JOB LOCK acquired: $lockPath"
      return $true
    } catch {
      # Someone owns the lock file.  Check whether the owner is alive.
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
          if ((Get-Date) -lt $deadline) { Start-Sleep -Seconds 10; continue }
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
    top = $top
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
try {
  $ownLock = Acquire-Lock

  if ($Stage -in @('All', 'Synth')) {
    $synthLog = Join-Path $OutDir 'synth.log'
    $freeGB = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 2)
    if ($freeGB -lt $MinFreeGB) {
      throw "Not enough free RAM for synthesis: ${freeGB} GB < ${MinFreeGB} GB."
    }
    Write-Host "=== Synthesis: $ys"
    Write-Host "    out=$OutDir  free=${freeGB}GB"
    $stdout = Join-Path $OutDir 'synth.stdout.txt'
    $stderr = Join-Path $OutDir 'synth.stderr.txt'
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
    Show-MappedCounts (Join-Path $OutDir 'stat.json')
  }

  if ($Stage -in @('All', 'Pnr')) {
    if (-not (Test-Path -LiteralPath $Json -PathType Leaf)) {
      throw "P&R needs a synthesis JSON: $Json"
    }
    if (-not (Test-Path -LiteralPath $cst -PathType Leaf)) {
      throw "CST not found: $cst"
    }
    $pnrArgs = @(
      '-NoProfile', '-File', $pnr,
      '-Mode', 'Full',
      '-Json', $Json,
      '-Top', $top,
      '-Cst', $cst,
      '-NoSdc',
      '-Beta', ($Beta -join ','),
      '-Seed', "$Seed",
      '-Freq', "$Freq"
    )
    if ($Threads -gt 0) { $pnrArgs += @('-Threads', "$Threads") }
    if ($NoBitstream) { $pnrArgs += '-NoBitstream' }
    Write-Host ''
    Write-Host '=== P&R: GW5AT-60B'
    Write-Host ("pwsh " + ($pnrArgs -join ' '))
    & pwsh @pnrArgs
    if ($LASTEXITCODE -ne 0) {
      throw "P&R failed (exit $LASTEXITCODE); see $OutDir"
    }
  }

  Write-Host ''
  Write-Host 'RESULT: OK'
} finally {
  if ($ownLock) { Release-Lock }
}
