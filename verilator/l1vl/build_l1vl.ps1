#requires -Version 7.0
<#
.SYNOPSIS
    Build the fast Verilator L1 harness (besm6_native_soc_top + C++ TB).

.DESCRIPTION
    This is the Verilator counterpart of sv/tb/tb_besm6_os_boot.sv.  It
    elaborates the real SoC with --cc --exe and links sim_l1vl_main.cpp, which
    drives the clock with a raw eval() loop and models the drum/disk media in
    C++.  It does not use --timing, so a 150M-cycle run is practical.

    No RTL behavior is changed.  The only source files compiled are the same
    native blocks as tests/test_besm6_os_boot.py plus the C++ harness.

.EXAMPLE
    pwsh -NoProfile -File verilator/l1vl/build_l1vl.ps1
    pwsh -NoProfile -File verilator/l1vl/build_l1vl.ps1 -Opt 3 -Force
#>
[CmdletBinding()]
param(
    [string]$OutDir = "$env:TEMP\opencode\l1vl-build",
    [int]$Jobs = 4,
    [int]$Opt = 2,
    [switch]$Force,
    [string]$Suite = "C:\tools\b6-toolchain\oss-cad-suite",
    [string]$MingwBin = "C:\mingw64\bin"
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)

$Verilator = Join-Path $Suite "bin\verilator_bin.exe"
if (-not (Test-Path -LiteralPath $Verilator)) {
    $alt = "$env:TEMP\opencode\oss-cad\oss-cad-suite"
    if (Test-Path -LiteralPath (Join-Path $alt "bin\verilator_bin.exe")) {
        $Suite = $alt
        $Verilator = Join-Path $Suite "bin\verilator_bin.exe"
    } else {
        throw "verilator_bin.exe not found: $Verilator"
    }
}

$Cxx = Join-Path $MingwBin "g++.exe"
$Make = Join-Path $MingwBin "mingw32-make.exe"
if (-not (Test-Path -LiteralPath $Cxx)) { throw "g++ not found: $Cxx" }
if (-not (Test-Path -LiteralPath $Make)) { throw "mingw32-make not found: $Make" }

$ShCandidates = @(
    "C:\Program Files\Git\usr\bin",
    "C:\Program Files\Git\bin",
    "C:\msys64\usr\bin"
)
$ShDir = $ShCandidates | Where-Object { Test-Path (Join-Path $_ "sh.exe") } |
    Select-Object -First 1
if (-not $ShDir) { throw "sh.exe not found (install Git for Windows or MSYS2)" }

if ($Force -and (Test-Path -LiteralPath $OutDir)) {
    Remove-Item -Recurse -Force -LiteralPath $OutDir
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$Tools = Join-Path $OutDir "tools"
New-Item -ItemType Directory -Force -Path $Tools | Out-Null
$MakeWrap = Join-Path $Tools "make.exe"
Copy-Item -LiteralPath $Make -Destination $MakeWrap -Force

$OutFwd = $OutDir.Replace("\", "/")
$RepoFwd = $Repo.Replace("\", "/")
$env:PATH = "$Tools;$MingwBin;$ShDir;$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
# Forward slashes: the generated makefile is driven by a POSIX sh.
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$sources = @(
    "$RepoFwd/sv/rtl/common/besm6_pkg.sv",
    "$RepoFwd/sv/rtl/cpu/besm6_core_pipe.sv",
    "$RepoFwd/sv/rtl/cpu/besm6_cpu_top_pipe.sv",
    "$RepoFwd/sv/rtl/soc/besm6_mem_controller.sv",
    "$RepoFwd/sv/rtl/soc/besm6_bus.sv",
    "$RepoFwd/sv/rtl/soc/besm6_mem_bsram.sv",
    "$RepoFwd/sv/rtl/soc/besm6_mem_sim128k.sv",
    "$RepoFwd/sv/rtl/soc/besm6_native_io.sv",
    "$RepoFwd/sv/rtl/platform/besm6_pult.sv",
    "$RepoFwd/sv/rtl/soc/besm6_native_soc_top.sv"
)

$verilatorArgs = @(
    "--cc", "--exe", "--build",
    "-Wno-fatal", "-Wno-PINMISSING", "-Wno-USEBEFOREDECL",
    "-Wno-LATCH", "-Wno-UNOPTFLAT",
    # Same top-level parameter set as tb_besm6_os_boot.sv.  The important one
    # is PULT_SEQUENCER=1: the L1 harness uses the page-load sequencer.
    "-GMEM_PROFILE=2", "-GMEM_WORDS=131072", "-GPHYS_ADDR_W=17",
    "-GEXT32_ENABLE=1", "-GTIMER_RATE_HZ=300", "-GTIMER_DIV=0",
    "-GPULT_SEQUENCER=1",
    "-I$RepoFwd/sv/rtl",
    "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
    "-LDFLAGS", "-static",
    "-O$Opt", "--build-jobs", "$Jobs",
    "--Mdir", $OutFwd,
    "--top-module", "besm6_native_soc_top"
) + $sources + @("$RepoFwd/verilator/l1vl/sim_l1vl_main.cpp")

$timer = [Diagnostics.Stopwatch]::StartNew()
& $Verilator @verilatorArgs
$timer.Stop()
if ($LASTEXITCODE -ne 0) {
    throw "Verilator L1 build failed (exit $LASTEXITCODE)"
}
$Exe = Join-Path $OutDir "Vbesm6_native_soc_top.exe"
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "expected executable missing: $Exe"
}
"build:  OK in {0:n1} s" -f $timer.Elapsed.TotalSeconds
"exe:    $Exe"
