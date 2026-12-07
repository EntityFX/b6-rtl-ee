#requires -Version 7.0
<#
.SYNOPSIS
    Fast Tang 138K iteration wrapper: cache synthesis JSON, then run only P&R.

.DESCRIPTION
    Full synthesis + P&R is too slow for every experiment.  This wrapper:
      1. hashes the profile recipe, filelist and all active RTL sources;
      2. reuses a cached synthesis JSON when that hash is unchanged;
      3. runs only the requested next stage (place / route / all).

    The cache is kept outside the build/log directory, so the normal
    "delete reproducible synth JSON" cleanup in run_138k_full.ps1 cannot
    remove it.  A cache miss falls back to the existing, validated
    run_138k_full.ps1 -Stage Synth path; P&R is delegated to the same
    harness so CST/SDC/profile handling stays canonical.

.PARAMETER Profile
    Existing runner profile.  Defaults to 8m33_vga (math-off, SoC 8.333 MHz,
    pixel 25 MHz), the recommended fast board candidate.

.PARAMETER Stage
    Auto   = reuse cache if present, otherwise synth; then place-only.
    Synth  = ensure the synthesis JSON cache exists (no P&R).
    Place  = place only (-NoRoute, no bitstream).
    Route  = place + route, no bitstream.
    All    = full P&R + bitstream (use sparingly).

.PARAMETER Beta
    Placer beta values, e.g. 0.5 or 0.5,0.8.  Default is one value (0.5) to
    avoid an accidental multi-run sweep.

.PARAMETER Seed
    nextpnr seed.  Default 1.

.PARAMETER Threads
    nextpnr threads.  0 uses the normal runner default (logical CPUs); set
    this to the number of physical cores for best results.

.PARAMETER ForceSynth
    Ignore an existing cache entry and rebuild it.

.PARAMETER Plan
    Print the cache key and commands without running synthesis or P&R.
    Useful while another heavy job holds the lock.

.EXAMPLE
    pwsh -NoProfile -File tools/fast_pnr.ps1 -Profile 8m33_vga -Stage Place -Plan

.EXAMPLE
    pwsh -NoProfile -File tools/fast_pnr.ps1 -Profile 8m33_vga -Stage Place -Beta 0.5 -Threads 8

.EXAMPLE
    pwsh -NoProfile -File tools/fast_pnr.ps1 -Profile 8m33_32k -Stage Route -Beta 0.8
#>
[CmdletBinding()]
param(
  [ValidateSet('full', 'nomath', '8m33', '8m33_32k', '8m33_vga', '6m25', '5m')]
  [string]$Profile = '8m33_vga',

  [ValidateSet('Auto', 'Synth', 'Place', 'Route', 'All')]
  [string]$Stage = 'Place',

  [string[]]$Beta = @('0.5'),
  [int]$Seed = 1,
  [int]$Threads = 0,

  [switch]$ForceSynth,
  [switch]$KeepRoutedJson,
  [switch]$RequireTimingGate,
  [switch]$Plan,

  [string]$CacheDir = '',
  [string]$OutDir = '',

  [string]$Suite = 'C:\tools\b6-toolchain\oss-cad-suite',
  [int]$MinFreeGB = 8
)

$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent $PSScriptRoot
$fullRunner = Join-Path $repo 'fpga\tang138k\run_138k_full.ps1'
if (-not (Test-Path -LiteralPath $fullRunner -PathType Leaf)) {
  throw "run_138k_full.ps1 not found: $fullRunner"
}

# Profile metadata mirrors run_138k_full.ps1.  Keep the JSON/outdir names in
# sync with that harness; it is the only source of the actual synth output.
$profiles = @{
  '8m33_vga' = @{
    Recipe  = 'fpga/tang138k/besm6_tang138k_vga_board_8m33.ys'
    Filelist = 'fpga/tang138k/besm6_tang138k.f'
    OutDir  = 'fpga/tang138k/logs/138k-8m33-vga-board'
    Json    = 'besm6_tang138k_vga_board_8m33.json'
  }
  '8m33' = @{
    Recipe  = 'fpga/tang138k/besm6_tang138k_full_meas_8m33.ys'
    Filelist = 'fpga/tang138k/besm6_tang138k.f'
    OutDir  = 'fpga/tang138k/logs/138k-8m33'
    Json    = 'besm6_tang138k_full_meas_8m33.json'
  }
  '8m33_32k' = @{
    Recipe  = 'fpga/tang138k/besm6_tang138k_full_meas_8m33_32k.ys'
    Filelist = 'fpga/tang138k/besm6_tang138k.f'
    OutDir  = 'fpga/tang138k/logs/138k-8m33-32k'
    Json    = 'besm6_tang138k_full_meas_8m33_32k.json'
  }
  'full' = @{
    Recipe  = 'fpga/tang138k/besm6_tang138k_full_meas.ys'
    Filelist = 'fpga/tang138k/besm6_tang138k_full_meas.f'
    OutDir  = 'fpga/tang138k/logs/138k-full'
    Json    = 'besm6_tang138k_full_meas.json'
  }
  'nomath' = @{
    Recipe  = 'fpga/tang138k/besm6_tang138k_full_meas_nomath.ys'
    Filelist = 'fpga/tang138k/besm6_tang138k_full_meas.f'
    OutDir  = 'fpga/tang138k/logs/138k-full'
    Json    = 'besm6_tang138k_full_meas_nomath.json'
  }
  '6m25' = @{
    Recipe  = 'fpga/tang138k/besm6_tang138k_full_meas_6m25.ys'
    Filelist = 'fpga/tang138k/besm6_tang138k_full_meas.f'
    OutDir  = 'fpga/tang138k/logs/138k-6m25'
    Json    = 'besm6_tang138k_full_meas_6m25.json'
  }
  '5m' = @{
    Recipe  = 'fpga/tang138k/besm6_tang138k_full_meas_5m.ys'
    Filelist = 'fpga/tang138k/besm6_tang138k_full_meas.f'
    OutDir  = 'fpga/tang138k/logs/138k-5m'
    Json    = 'besm6_tang138k_full_meas_5m.json'
  }
}

$meta = $profiles[$Profile]
if (-not $OutDir) { $OutDir = Join-Path $repo $meta.OutDir }
if (-not $CacheDir) { $CacheDir = Join-Path $repo 'tools\.cache\fast_pnr' }
if (-not $Plan) { New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null }
$OutDir = [IO.Path]::GetFullPath($OutDir)

function Get-FileListEntry([string]$Path) {
  $text = Get-Content -LiteralPath $Path
  foreach ($line in $text) {
    $trimmed = $line.Trim()
    if (-not $trimmed) { continue }
    if ($trimmed.StartsWith('//') -or $trimmed.StartsWith('#')) { continue }
    if ($trimmed.StartsWith('+incdir+')) { continue }
    $trimmed
  }
}

function Get-RtlHash {
  $files = New-Object System.Collections.Generic.List[string]
  $files.Add((Join-Path $repo $meta.Recipe)) | Out-Null
  $filelistPath = Join-Path $repo $meta.Filelist
  $files.Add($filelistPath) | Out-Null
  foreach ($entry in Get-FileListEntry $filelistPath) {
    $candidate = Join-Path $repo $entry
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
      throw "filelist entry does not exist: $entry"
    }
    $files.Add($candidate) | Out-Null
  }
  # Include fragments and the machine simulation wrapper even when the board
  # filelist lists only owners.  Over-invalidating is safe; a stale JSON is not.
  foreach ($dir in @('sv\rtl', 'sv\tb\system')) {
    $root = Join-Path $repo $dir
    if (Test-Path -LiteralPath $root) {
      Get-ChildItem -LiteralPath $root -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Extension -in @('.sv', '.svh') } |
        ForEach-Object { $files.Add($_.FullName) | Out-Null }
    }
  }

  $builder = [System.Text.StringBuilder]::new()
  foreach ($file in ($files | Sort-Object -Unique)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
      throw "source does not exist: $file"
    }
    $relative = [IO.Path]::GetRelativePath($repo, $file).Replace('\', '/')
    $digest = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
    [void]$builder.AppendLine("$relative $digest")
  }
  $bytes = [Text.Encoding]::UTF8.GetBytes($builder.ToString())
  $stream = [IO.MemoryStream]::new($bytes)
  try {
    (Get-FileHash -InputStream $stream -Algorithm SHA256).Hash
  } finally {
    $stream.Dispose()
  }
}

if (-not $Plan) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }

$hash = Get-RtlHash
$cacheJson = Join-Path $CacheDir "$Profile-$hash.json"
$synthJson = Join-Path $OutDir $meta.Json

Write-Host "profile:   $Profile"
Write-Host "stage:     $Stage"
Write-Host "cache key: $hash"
Write-Host "cache json:$cacheJson"
Write-Host "synth json:$synthJson"

$haveCache = Test-Path -LiteralPath $cacheJson -PathType Leaf
if ($haveCache -and -not $ForceSynth) {
  Write-Host 'synth:     cache hit (no synthesis)'
} elseif ($Plan) {
  Write-Host 'synth:     cache miss or -ForceSynth; would run run_138k_full.ps1 -Stage Synth'
} else {
  Write-Host 'synth:     cache miss or -ForceSynth; running synthesis'
  $synthArgs = @(
    '-NoProfile', '-File', $fullRunner,
    '-Profile', $Profile,
    '-Stage', 'Synth',
    '-OutDir', $OutDir,
    '-Suite', $Suite,
    '-MinFreeGB', "$MinFreeGB",
    '-KeepSynthJson'
  )
  $timer = [Diagnostics.Stopwatch]::StartNew()
  & pwsh @synthArgs
  $timer.Stop()
  if ($LASTEXITCODE -ne 0) { throw "synthesis failed (exit $LASTEXITCODE)" }
  if (-not (Test-Path -LiteralPath $synthJson -PathType Leaf)) {
    throw "synthesis JSON missing after run: $synthJson"
  }
  Copy-Item -LiteralPath $synthJson -Destination $cacheJson -Force
  Write-Host ("synth:     OK in {0:n1} s; cache written" -f $timer.Elapsed.TotalSeconds)
}

if ($Stage -eq 'Synth') {
  Write-Host 'done:      synthesis cache only'
  return
}

$betaText = ($Beta -join ',')
$pnrArgs = @(
  '-NoProfile', '-File', $fullRunner,
  '-Profile', $Profile,
  '-Stage', 'Pnr',
  '-Json', $cacheJson,
  '-OutDir', $OutDir,
  '-Beta', $betaText,
  '-Seed', "$Seed",
  '-Suite', $Suite,
  '-MinFreeGB', "$MinFreeGB",
  '-KeepSynthJson'
)
if ($Threads -gt 0) { $pnrArgs += @('-Threads', "$Threads") }
if ($KeepRoutedJson) { $pnrArgs += '-KeepRoutedJson' }
if ($RequireTimingGate) { $pnrArgs += '-RequireTimingGate' }

switch ($Stage) {
  'Auto'  { $pnrArgs += @('-NoRoute', '-NoBitstream') }
  'Place' { $pnrArgs += @('-NoRoute', '-NoBitstream') }
  'Route' { $pnrArgs += '-NoBitstream' }
  'All'   { }
  default { throw "unsupported stage: $Stage" }
}

if ($Plan) {
  Write-Host 'pnr:       would run:'
  Write-Host ("  pwsh " + ($pnrArgs -join ' '))
  return
}

Write-Host ("pnr:       beta=$betaText seed=$Seed threads=$Threads")
$pnrTimer = [Diagnostics.Stopwatch]::StartNew()
& pwsh @pnrArgs
$pnrTimer.Stop()
if ($LASTEXITCODE -ne 0) { throw "P&R failed (exit $LASTEXITCODE)" }
Write-Host ("done:      P&R OK in {0:n1} s" -f $pnrTimer.Elapsed.TotalSeconds)
Write-Host "out:       $OutDir"
