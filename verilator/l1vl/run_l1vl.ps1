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
    [uint64]$ProgressEvery = 5000000,
    [uint64]$DmaLogLimit = 1024,
    [uint64]$GrpLogLimit = 64,
    [string]$Images = "",
    [switch]$RegenImages,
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
if ($RegenImages -or -not (Test-Path -LiteralPath $Manifest)) {
    New-Item -ItemType Directory -Force -Path $Images | Out-Null
    & $Python -X utf8 (Join-Path $Repo "tools/osdubna_images.py") boot-extract --out $Images
    if ($LASTEXITCODE -ne 0) { throw "boot-extract failed ($LASTEXITCODE)" }
}

$m = Get-Content -Raw -LiteralPath $Manifest | ConvertFrom-Json
$dd = $m.artifacts | Where-Object { $_.role -eq "dd-drum25" } | Select-Object -First 1
if (-not $dd) { throw "manifest has no dd-drum25 artifact" }
$drum2 = $dd.source
$drum1 = Join-Path (Split-Path -Parent $drum2) "dubdrum1.bin"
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
