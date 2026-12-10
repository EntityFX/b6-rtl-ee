#requires -Version 7.0
<#
.SYNOPSIS
    Regenerate the OS Dubna L1 images and run the Verilator L1 harness.

.DESCRIPTION
    This is the reproducible entry point for verilator/l1vl.  It:
      1. runs tools/osdubna_images.py boot-extract (unless the images exist);
      2. reads the manifest to locate dubdrum1/2.bin;
      3. runs Vbesm6_native_soc_top.exe with the same image set as
         sv/tb/tb_besm6_os_boot.sv;
      4. writes the full log and prints the compact L1VL summary.

    The default is a 150M-cycle run, which is the L1 limit.  The harness stops
    early on the first console TX character (or on a newline after it).

.EXAMPLE
    pwsh -NoProfile -File verilator/l1vl/run_l1vl.ps1
    pwsh -NoProfile -File verilator/l1vl/run_l1vl.ps1 -MaxCycles 12000000
    pwsh -NoProfile -File verilator/l1vl/run_l1vl.ps1 -RegenImages -TimerPeriod 4096
#>
[CmdletBinding()]
param(
    [string]$Exe = "$env:TEMP\opencode\l1vl-build\Vbesm6_native_soc_top.exe",
    [string]$OutDir = "$env:TEMP\opencode\l1vl-run",
    [uint64]$MaxCycles = 150000000,
    [uint64]$TimerPeriod = 0,
    [uint64]$TimerInstrPeriod = 4000,
    [int64]$TimerInstrPhase = 0,
    [uint64]$TtyDrainCycles = 0,
    [uint64]$ConsoleDrainCycles = 0,
    [string]$ConsoleIn = "",
    [uint64]$ConsoleInStartCyc = 0,
    [uint64]$ProgressEvery = 5000000,
    [uint64]$DmaLogLimit = 1024,
    [uint64]$GrpLogLimit = 64,
    [string]$Images = "",
    [switch]$RegenImages,
    # Emergency escape hatch for experiments: boot a drum image that does not
    # match the golden SIMH manifest.  This is NOT reproducible and is exactly
    # what silently corrupted earlier L1 runs (see the image-provenance guard
    # below), so it is off by default.
    [switch]$AllowDirtyImages,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
$Python = "python"

if (-not (Test-Path -LiteralPath $Exe)) {
    throw "L1 Verilator exe not found: $Exe (run verilator/l1vl/build_l1vl.ps1 first)"
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
if (-not $Images) { $Images = Join-Path $OutDir "images" }
$Manifest = Join-Path $Images "l1-boot-manifest.json"

# ---------------------------------------------------------------------------
# Image-provenance guard.
#
# The OS Dubna SIMH drum images are attached read/write: every SIMH boot (and
# every DD selftest it runs) writes test patterns into the working copies under
# BUILD/data/base.  A later `boot-extract` then bakes those test patterns into
# dd-drum25.hex, and the L1 harness boots a different machine than the golden
# trace.  The golden hashes are recorded in docs/traces/os-dubna/manifest.json.
# Always derive the boot images from a source whose SHA-256 matches the golden
# manifest; if the working copy is dirty, recover the pristine blob from the
# os-dubna git HEAD instead of silently booting contaminated data.
# ---------------------------------------------------------------------------
$GoldenManifest = Join-Path $Repo "docs/traces/os-dubna/manifest.json"
$GoldenDrum2 = $null
$GoldenDrum1 = $null
if (Test-Path -LiteralPath $GoldenManifest) {
    $g = Get-Content -Raw -LiteralPath $GoldenManifest | ConvertFrom-Json
    $GoldenDrum2 = $g.images.'dubdrum2.bin'.sha256.ToLowerInvariant()
    $GoldenDrum1 = $g.images.'dubdrum1.bin'.sha256.ToLowerInvariant()
}

if (-not $env:OSDUBNA_IMAGES) {
    $SourceImages = "C:\projects\os-dubna\BUILD\data\base"
} else {
    $SourceImages = $env:OSDUBNA_IMAGES
}
$SrcDrum2 = Join-Path $SourceImages "dubdrum2.bin"
$SrcDrum1 = Join-Path $SourceImages "dubdrum1.bin"
$SrcDisk9 = Join-Path $SourceImages "disk9.bin"

function Get-Sha256([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return $null }
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

$SrcDrum2Sha = Get-Sha256 $SrcDrum2
$SrcDrum1Sha = Get-Sha256 $SrcDrum1
$Dirty = $false
if ($GoldenDrum2) {
    if ($SrcDrum2Sha -ne $GoldenDrum2) { $Dirty = $true }
} elseif (-not $SrcDrum2Sha) {
    throw "drum image not found: $SrcDrum2"
}
if ($GoldenDrum1 -and $SrcDrum1Sha -ne $GoldenDrum1) { $Dirty = $true }

$BootDrum2 = $SrcDrum2
$BootDrum1 = $SrcDrum1
$BootDisk9 = $SrcDisk9
if ($Dirty) {
    if ($AllowDirtyImages) {
        Write-Warning "drum SHA-256 $SrcDrum2Sha != golden $GoldenDrum2; using dirty image (-AllowDirtyImages)"
    } else {
        $OsRepo = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $SourceImages))
        $Git = Get-Command git -ErrorAction SilentlyContinue
        if (-not $Git) {
            throw ("drum image is dirty ($SrcDrum2Sha != golden $GoldenDrum2) and git " +
                   "is unavailable to recover the pristine blob from $OsRepo")
        }
        $Pristine = Join-Path $Images "pristine-src"
        New-Item -ItemType Directory -Force -Path $Pristine | Out-Null
        foreach ($f in @("dubdrum1.bin", "dubdrum2.bin")) {
            $dest = Join-Path $Pristine $f
            # cmd redirection is byte-preserving; PowerShell `>` is not.
            & cmd /c "git -C `"$OsRepo`" show HEAD:BUILD/data/base/$f > `"$dest`""
            if ($LASTEXITCODE -ne 0) { throw "git show HEAD:BUILD/data/base/$f failed" }
        }
        $BootDrum2 = Join-Path $Pristine "dubdrum2.bin"
        $BootDrum1 = Join-Path $Pristine "dubdrum1.bin"
        if ((Get-Sha256 $BootDrum2) -ne $GoldenDrum2) {
            throw "recovered drum2 does not match golden SHA-256 $GoldenDrum2"
        }
        if ($GoldenDrum1 -and (Get-Sha256 $BootDrum1) -ne $GoldenDrum1) {
            throw "recovered drum1 does not match golden SHA-256 $GoldenDrum1"
        }
        Write-Host "images: working drum is dirty; using pristine git HEAD blobs"
    }
}

$NeedRegen = $RegenImages -or -not (Test-Path -LiteralPath $Manifest) -or $Dirty
if (-not $NeedRegen -and (Test-Path -LiteralPath $Manifest)) {
    $old = Get-Content -Raw -LiteralPath $Manifest | ConvertFrom-Json
    $odd = $old.artifacts | Where-Object { $_.role -eq "dd-drum25" } | Select-Object -First 1
    if ($GoldenDrum2 -and (-not $odd -or $odd.source_sha256.ToLowerInvariant() -ne $GoldenDrum2)) {
        $NeedRegen = $true
    }
}
if ($NeedRegen) {
    New-Item -ItemType Directory -Force -Path $Images | Out-Null
    & $Python -X utf8 (Join-Path $Repo "tools/osdubna_images.py") boot-extract `
        --drum $BootDrum2 --disk $BootDisk9 --out $Images
    if ($LASTEXITCODE -ne 0) { throw "boot-extract failed ($LASTEXITCODE)" }
}

$m = Get-Content -Raw -LiteralPath $Manifest | ConvertFrom-Json
$dd = $m.artifacts | Where-Object { $_.role -eq "dd-drum25" } | Select-Object -First 1
if (-not $dd) { throw "manifest has no dd-drum25 artifact" }
if ($GoldenDrum2 -and -not $AllowDirtyImages) {
    if ($dd.source_sha256.ToLowerInvariant() -ne $GoldenDrum2) {
        throw "boot-extract used a non-golden drum source_sha256 $($dd.source_sha256)"
    }
}
$drum2 = $dd.source
$drum1 = if (Test-Path -LiteralPath $BootDrum1) { $BootDrum1 } else {
    Join-Path (Split-Path -Parent $drum2) "dubdrum1.bin" }
$ddHex = Join-Path $Images "dd-drum25.hex"
$ms21Hex = Join-Path $Images "ms-drum21.hex"
$ms22Hex = Join-Path $Images "ms-drum22.hex"
$trace = Join-Path $OutDir "l1vl-trace.txt"
$log = Join-Path $OutDir "l1vl.log"

$argsList = @(
    "--dd-hex=$ddHex",
    "--ms21-hex=$ms21Hex",
    "--ms22-hex=$ms22Hex",
    "--drum1-bin=$drum1",
    "--drum2-bin=$drum2",
    "--max-cycles=$MaxCycles",
    "--timer-period=$TimerPeriod",
    "--timer-instr-period=$TimerInstrPeriod",
    "--timer-instr-phase=$TimerInstrPhase",
    "--tty-drain-cycles=$TtyDrainCycles",
    "--console-drain-cycles=$ConsoleDrainCycles",
    "--progress-every=$ProgressEvery",
    "--dma-log-limit=$DmaLogLimit",
    "--grp-log-limit=$GrpLogLimit",
    "--trace=$trace"
)

if ($ConsoleIn -ne "") {
    $argsList += @("--console-in=$ConsoleIn")
}
if ($ConsoleInStartCyc -ne 0) {
    $argsList += @("--console-in-start-cyc=$ConsoleInStartCyc")
}

$timer = [Diagnostics.Stopwatch]::StartNew()
if ($Quiet) {
    & $Exe @argsList *> $log
    $rc = $LASTEXITCODE
} else {
    & $Exe @argsList 2>&1 | Tee-Object -FilePath $log
    $rc = $LASTEXITCODE
}
$timer.Stop()

"--- L1VL summary ---"
Select-String -Path $log -Pattern '^L1VL_(PHASE|FIRST_CONSOLE|FIRST_TTYCHAR|FIRST_033_READ|RESULT|CONSOLE_TEXT|TTY_TEXT|PROGRESS)' |
    ForEach-Object { $_.Line }
"wall: {0:n1} s   log: {1}" -f $timer.Elapsed.TotalSeconds, $log
exit $rc
