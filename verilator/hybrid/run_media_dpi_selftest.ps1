# Build and run the standalone hybrid media DPI self-test.
#
#   powershell -NoProfile -ExecutionPolicy Bypass `
#     -File verilator/hybrid/run_media_dpi_selftest.ps1
#
# This checks the DPI handshake and minimal model directly (E71 text bytes,
# E71 flags 0 no-op, E57/E70 explicit traps).  It is a model smoke test, not
# media signoff.

param(
    [string]$BuildRoot = "$env:TEMP\opencode\vlmachine\hybrid-selftest",
    [string]$Opt = "1",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
$Suite = if ($env:OSS_CAD_SUITE) { $env:OSS_CAD_SUITE } else {
    Join-Path $env:TEMP "opencode\oss-cad\oss-cad-suite"
}
$Verilator = Join-Path $Suite "bin\verilator_bin.exe"
$MingwBin = if ($env:MINGW_BIN) { $env:MINGW_BIN } else { "C:\mingw64\bin" }
$Cxx = Join-Path $MingwBin "g++.exe"
$Make = Join-Path $MingwBin "mingw32-make.exe"
$Sh = @(
    "C:\Program Files\Git\usr\bin\sh.exe",
    "C:\Program Files\Git\bin\sh.exe",
    "C:\msys64\usr\bin\sh.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not (Test-Path $Verilator)) { throw "verilator_bin.exe not found under $Suite" }
if (-not (Test-Path $Cxx)) { throw "$Cxx not found (set MINGW_BIN)" }
if (-not (Test-Path $Make)) { throw "$Make not found (set MINGW_BIN)" }
if (-not $Sh) { throw "POSIX sh.exe not found (Git for Windows or MSYS2)" }

$Tools = Join-Path $BuildRoot "tools"
New-Item -ItemType Directory -Force $Tools | Out-Null
Copy-Item $Make (Join-Path $Tools "make.exe") -Force
$env:PATH = "$Tools;$MingwBin;$(Split-Path -Parent $Sh);$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$Out = Join-Path $BuildRoot "build"
if ($Force -and (Test-Path $Out)) { Remove-Item -Recurse -Force $Out }
New-Item -ItemType Directory -Force $Out | Out-Null
$OutFwd = $Out.Replace('\', '/')
$cpp = @(
    "hybrid\media_dpi.cpp",
    "hybrid\vendor\media_model.cpp",
    "hybrid\vendor\media_capi.cpp"
) | ForEach-Object { (Join-Path $Repo $_).Replace('\', '/') }
$tb = (Join-Path $Here "media_dpi_tb.sv").Replace('\', '/')
$dpi = (Join-Path $Repo "sv\rtl\services\besm6_media_dpi.sv").Replace('\', '/')
$Exe = Join-Path $Out "Vmedia_dpi_tb.exe"

$incRoot = "-I" + (Join-Path $Repo "sv\rtl").Replace('\', '/')
$vargs = @(
    "--binary", "--timing", "-Wno-fatal",
    $incRoot,
    "-DBESM6_HYBRID_MEDIA",
    "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
    "-LDFLAGS", "-static",
    "-O$Opt",
    "--top-module", "media_dpi_tb", "--Mdir", $OutFwd,
    $dpi, $tb
) + $cpp
$sw = [Diagnostics.Stopwatch]::StartNew()
& $Verilator @vargs
if ($LASTEXITCODE -ne 0) { throw "media DPI self-test build failed" }
$sw.Stop()
"selftest build: $([math]::Round($sw.Elapsed.TotalSeconds, 1)) s"
if (-not (Test-Path $Exe)) { throw "expected executable missing: $Exe" }
& $Exe
if ($LASTEXITCODE -ne 0) { throw "media DPI self-test failed" }
