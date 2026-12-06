# Build the Verilator harness for besm6_core_pipe with the OSS CAD Suite
# Verilator and the MinGW-w64 g++ available on this machine.
#
#   powershell -ExecutionPolicy Bypass -File verilator/build.ps1
#
# Environment overrides:
#   OSS_CAD_SUITE  path to the oss-cad-suite directory
#   MINGW_BIN      directory containing g++.exe (default C:\mingw64\bin)
#   VERILATOR_JOBS make parallelism (default 4)

param(
    [switch]$Clean
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent $Here
$Build = Join-Path $Here "build"

$Suite = if ($env:OSS_CAD_SUITE) { $env:OSS_CAD_SUITE } else {
    Join-Path $env:TEMP "opencode\oss-cad\oss-cad-suite"
}
$Verilator = Join-Path $Suite "bin\verilator_bin.exe"
if (-not (Test-Path $Verilator)) {
    throw "verilator_bin.exe not found under $Suite (set OSS_CAD_SUITE)"
}

$MingwBin = if ($env:MINGW_BIN) { $env:MINGW_BIN } else { "C:\mingw64\bin" }
$Cxx = Join-Path $MingwBin "g++.exe"
$Make = Join-Path $MingwBin "mingw32-make.exe"
foreach ($tool in @($Cxx, $Make)) {
    if (-not (Test-Path $tool)) {
        throw "$tool not found (set MINGW_BIN)"
    }
}

# verilated.mk archives with POSIX sh/coreutils.  Git for Windows provides
# them; cmd.exe cannot run the archive recipe.
$ShCandidates = @(
    "C:\Program Files\Git\usr\bin\sh.exe",
    "C:\Program Files\Git\bin\sh.exe",
    "C:\msys64\usr\bin\sh.exe"
)
$Sh = $ShCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Sh) {
    throw "POSIX sh.exe not found; install Git for Windows or MSYS2"
}

# GNU make/ld are happier with a space-free shell path.
$ShShort = (& cmd /c "for %A in (`"$Sh`") do @echo %~sA").Trim()
if (-not $ShShort) { $ShShort = $Sh.Replace("\", "/") }

$Jobs = if ($env:VERILATOR_JOBS) { [int]$env:VERILATOR_JOBS } else { 4 }
# C++ optimization level for the generated model.  O1 is the best measured
# build-time/RAM compromise (build ~15 s vs ~25 s at Os/O2; runtime within a
# few percent of O2).  Override with VERILATOR_OPT=2 or VERILATOR_OPT=s.
$OptLevel = if ($env:VERILATOR_OPT) { $env:VERILATOR_OPT } else { "1" }

# verilator_bin.exe needs DLLs from <suite>\lib; make needs sh/coreutils.
$env:PATH = "$MingwBin;$(Split-Path -Parent $Sh);$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
# Forward slashes matter: the generated makefile is executed by sh, which
# treats backslashes in -I paths as escapes.
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

if ($Clean -and (Test-Path $Build)) {
    Remove-Item -Recurse -Force $Build
}
New-Item -ItemType Directory -Force $Build | Out-Null

Push-Location $Repo
try {
    Write-Host "verilator: $(& $Verilator --version)"
    Write-Host "c++:       $(& $Cxx --version | Select-Object -First 1)"

    $BuildFwd = $Build.Replace('\', '/')
    $SimFwd = (Join-Path $Here "sim_main.cpp").Replace('\', '/')
    $CoreFwd = (Join-Path $Repo "sv\rtl\cpu\besm6_core_pipe.sv").Replace('\', '/')

    & $Verilator --cc --exe -Wno-fatal -Isv/rtl `
        --top-module besm6_core_pipe --Mdir $BuildFwd `
        -CFLAGS "-D_GLIBCXX_USE_CXX11_ABI=0" `
        $SimFwd $CoreFwd
    if ($LASTEXITCODE -ne 0) { throw "verilator generation failed" }

    $MakeArgs = @(
        "-C", $BuildFwd,
        "-f", "Vbesm6_core_pipe.mk",
        "CXX=$($Cxx.Replace('\', '/'))",
        "LINK=$($Cxx.Replace('\', '/'))",
        "SHELL=$ShShort",
        "OPT_FAST=-O$OptLevel", "OPT_GLOBAL=-O$OptLevel", "OPT_SLOW=-O$OptLevel",
        "-j$Jobs"
    )
    & $Make @MakeArgs
    if ($LASTEXITCODE -ne 0) { throw "make failed" }

    $Exe = Join-Path $Build "Vbesm6_core_pipe.exe"
    if (-not (Test-Path $Exe)) { throw "expected $Exe" }
    Write-Host "built: $Exe"
} finally {
    Pop-Location
}
