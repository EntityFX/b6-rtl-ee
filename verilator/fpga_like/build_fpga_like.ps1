#requires -Version 7.0
<#
.SYNOPSIS
    Build the FPGA-like board-top Verilator executable.

.DESCRIPTION
    Instantiates the real besm6_tang138k_full_top, a behavioural SPI SD card,
    a 115200 UART key driver and a VGA PPM frame capture.  This is the
    simulation counterpart of the FPGA board: menu -> SD/FAT loader -> job ->
    machine -> display, with keyboard keys sent over the board UART.

    Simulation only: no board, monitor, SD-card or timing claim.

.EXAMPLE
    pwsh -NoProfile -File verilator/fpga_like/build_fpga_like.ps1
    $exe = "$env:TEMP\opencode\vfpga_like\Vtb_besm6_fpga_like.exe"
    & $exe "+IMAGE=$env:TEMP\opencode\card\card.hex" "+SECTORS=65536" `
        "+SELECT=1" "+NOENTER=1" "+FRAME_MS=120" "+SIMTIME_MS=400" `
        "+FRAMEOUT=$env:TEMP\opencode\menu.ppm" "+TRANSCRIPT=$env:TEMP\opencode\menu.uart"
#>
[CmdletBinding()]
param(
    [string]$OutDir = "$env:TEMP\opencode\vfpga_like",
    [int]$Jobs = 4,
    [int]$Opt = 1,
    [switch]$Force,
    [switch]$Interactive,
    [switch]$NoVideo,
    [switch]$Perf,
    [string]$Suite = "C:\tools\b6-toolchain\oss-cad-suite",
    [string]$MingwBin = "C:\mingw64\bin"
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
$Verilator = Join-Path $Suite "bin\verilator_bin.exe"
if (-not (Test-Path -LiteralPath $Verilator)) {
    throw "verilator_bin.exe not found: $Verilator"
}
$Cxx = Join-Path $MingwBin "g++.exe"
$Make = Join-Path $MingwBin "mingw32-make.exe"
if (-not (Test-Path -LiteralPath $Cxx)) { throw "g++ not found: $Cxx" }
if (-not (Test-Path -LiteralPath $Make)) { throw "mingw32-make not found: $Make" }

$ShDir = @(
    "C:\Program Files\Git\usr\bin",
    "C:\Program Files\Git\bin",
    "C:\msys64\usr\bin"
) | Where-Object { Test-Path (Join-Path $_ "sh.exe") } | Select-Object -First 1
if (-not $ShDir) { throw "sh.exe not found" }

if ($Force -and (Test-Path -LiteralPath $OutDir)) {
    Remove-Item -Recurse -Force -LiteralPath $OutDir
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$Tools = Join-Path $OutDir "tools"
New-Item -ItemType Directory -Force -Path $Tools | Out-Null
Copy-Item -LiteralPath $Make -Destination (Join-Path $Tools "make.exe") -Force

$OutFwd = $OutDir.Replace("\", "/")
$RepoFwd = $Repo.Replace("\", "/")
$env:PATH = "$Tools;$MingwBin;$ShDir;$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$tb = Join-Path $Repo "verilator\fpga_like\tb_besm6_fpga_like.sv"
$filelist = Join-Path $Repo "fpga\tang138k\besm6_tang138k.f"
foreach ($p in @($tb, $filelist)) {
    if (-not (Test-Path -LiteralPath $p)) { throw "missing $p" }
}

if ($Perf -and -not $PSBoundParameters.ContainsKey("Opt")) { $Opt = 3 }
$cxxOpt = if ($Perf) { "-O3" } else { "-O1" }
$extra = @()
if ($NoVideo) { $extra += "-GVIDEO_ON=0" }
if ($Perf) { $extra += "--x-assign", "fast" }

if ($Interactive) {
    $cpp = Join-Path $Repo "verilator\fpga_like\sim_fpga_like_main.cpp"
    if (-not (Test-Path -LiteralPath $cpp)) { throw "missing $cpp" }
    $cppFwd = $cpp.Replace("\", "/")
    $args = @(
        "--cc", "--exe", $cppFwd, "--timing", "-Wno-fatal",
        "-DBESM6_FPGA_LIKE_INTERACTIVE",
        "-I$RepoFwd/sv/rtl",
        "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
        "-LDFLAGS", "-static -lgdi32 -luser32",
        "-O$Opt",
        "--Mdir", $OutFwd,
        "--top-module", "tb_besm6_fpga_like",
        "-f", $filelist,
        $tb
    ) + $extra
    & $Verilator @args
    if ($LASTEXITCODE -ne 0) {
        throw "Verilator FPGA-like generation failed (exit $LASTEXITCODE)"
    }
    $mkArgs = @("-C", $OutDir, "-f", "Vtb_besm6_fpga_like.mk",
                "-j", "$Jobs",
                "OPT_FAST=$cxxOpt", "OPT_SLOW=$cxxOpt",
                "OPT_GLOBAL=$cxxOpt")
    & $Make @mkArgs
    if ($LASTEXITCODE -ne 0) {
        throw "FPGA-like make failed (exit $LASTEXITCODE)"
    }
} else {
    $args = @(
        "--binary", "--timing", "-Wno-fatal",
        "-I$RepoFwd/sv/rtl",
        "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
        "-LDFLAGS", "-static",
        "-O$Opt", "--build-jobs", "$Jobs",
        "--Mdir", $OutFwd,
        "--top-module", "tb_besm6_fpga_like",
        "-f", $filelist,
        $tb
    ) + $extra
}

$timer = [Diagnostics.Stopwatch]::StartNew()
& $Verilator @args
$timer.Stop()
if ($LASTEXITCODE -ne 0) {
    throw "Verilator FPGA-like build failed (exit $LASTEXITCODE)"
}
$Exe = Join-Path $OutDir "Vtb_besm6_fpga_like.exe"
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "expected executable missing: $Exe"
}
"build:  OK in {0:n1} s" -f $timer.Elapsed.TotalSeconds
"exe:    $Exe"
