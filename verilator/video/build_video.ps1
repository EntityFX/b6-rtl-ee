# Build the Verilator video-capture harness.
#
#   powershell -ExecutionPolicy Bypass -File verilator/video/build_video.ps1
#   powershell -ExecutionPolicy Bypass -File verilator/video/build_video.ps1 -Variant full
#   powershell -ExecutionPolicy Bypass -File verilator/video/build_video.ps1 -Clean
#
# Two models are built from the same sources:
#   full  640x480 real sync/DE frame (acceptance test)
#   short 350x250 visible area (MENU/scroll directed tests)
#
# The pixel counters of the short model are still real; only the visible window
# and the total frame length are reduced for wall-clock time.  No DUT cycle is
# skipped in either model.
#
# Environment overrides: OSS_CAD_SUITE, MINGW_BIN, VERILATOR_JOBS,
# VERILATOR_OPT (default 1).
#
# FAST/DEV mode (opt-in; the default/signoff path is unchanged):
#   -Fast   -O1, --output-split 1000/100, memory-aware make -j, no trace, and
#           stable build_full_fast / build_short_fast directories.
#   -Jobs N / -Opt LEVEL override the dev defaults.
# The default invocation still writes build_full and build_short.
# Verilator --trace is deliberately not offered here: the harness writes PPM
# frames, not VCD/FST, so a tracing model would only cost build time.

param(
    [ValidateSet("all", "full", "short")]
    [string]$Variant = "all",
    [switch]$Clean,
    [switch]$Fast,
    [int]$Jobs = 0,
    [string]$Opt = ""
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
$BuildRoot = Join-Path $Here "build"

. (Join-Path $Repo "verilator\dev_mode.ps1")

if ($Fast) { Write-Besm6HeavyLockNotice }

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
    if (-not (Test-Path $tool)) { throw "$tool not found (set MINGW_BIN)" }
}

$ShCandidates = @(
    "C:\Program Files\Git\usr\bin\sh.exe",
    "C:\Program Files\Git\bin\sh.exe",
    "C:\msys64\usr\bin\sh.exe"
)
$Sh = $ShCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Sh) { throw "POSIX sh.exe not found; install Git for Windows or MSYS2" }
$ShShort = (& cmd /c "for %A in (`"$Sh`") do @echo %~sA").Trim()
if (-not $ShShort) { $ShShort = $Sh.Replace("\", "/") }

if ($Jobs -le 0) {
    if ($env:VERILATOR_JOBS) {
        $Jobs = [int]$env:VERILATOR_JOBS
    } elseif ($Fast) {
        $Jobs = Get-Besm6DevJobs -GBPerJob 1.5
    } else {
        $Jobs = 4
    }
}
$OptLevel = if ($Opt) { $Opt } elseif ($env:VERILATOR_OPT) { $env:VERILATOR_OPT } else { "1" }
$SplitArgs = if ($Fast) { Get-Besm6DevSplitArgs } else { @() }
$BuildSuffix = if ($Fast) { "_fast" } else { "" }

$env:PATH = "$MingwBin;$(Split-Path -Parent $Sh);$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

# Compile order for the video/UI path (same RTL set as the Icarus capture).
$Sources = @(
    "sv\rtl\common\besm6_pkg.sv",
    "sv\rtl\video\besm6_video_pkg.sv",
    "sv\rtl\soc\besm6_uart.sv",
    "sv\rtl\video\besm6_font8x16.sv",
    "sv\rtl\video\besm6_font5x10.sv",
    "sv\rtl\video\besm6_video_text.sv",
    "sv\rtl\soc\besm6_debug_mem.sv",
    "sv\rtl\common\besm6_cdc_word_fifo.sv",
    "sv\rtl\input\besm6_ps2_rx.sv",
    "sv\rtl\input\besm6_ui_keys.sv",
    "sv\rtl\input\besm6_uart_key.sv",
    "sv\rtl\common\besm6_cdc_char_fifo.sv",
    "sv\rtl\common\besm6_cdc_bundle.sv",
    "sv\rtl\input\besm6_tang_input.sv",
    "sv\rtl\input\besm6_input_frontend.sv",
    "sv\rtl\video\besm6_tang_video_ui.sv",
    "verilator\video\video_scene.sv",
    "verilator\video\video_capture_top.sv"
) | ForEach-Object { (Join-Path $Repo $_).Replace("\", "/") }

$MainCpp = (Join-Path $Here "sim_video_main.cpp").Replace("\", "/")
$VideoInc = (Join-Path $Here ".").Replace("\", "/")
$RtlInc = (Join-Path $Repo "sv\rtl").Replace("\", "/")

$Configs = @(
    @{
        Name = "full"; Build = "build_full"
        HVisible = 640; VVisible = 480
        HFront = 16; HSync = 96; HBack = 48
        VFront = 10; VSync = 2; VBack = 33
    },
    @{
        Name = "short"; Build = "build_short"
        HVisible = 350; VVisible = 250
        HFront = 16; HSync = 96; HBack = 48
        VFront = 10; VSync = 2; VBack = 33
    }
)

if ($Variant -ne "all") {
    $Configs = $Configs | Where-Object { $_.Name -eq $Variant }
}
if (-not $Configs) { throw "no build configuration selected" }

Push-Location $Repo
try {
    Write-Host "verilator: $(& $Verilator --version)"
    Write-Host "c++:       $(& $Cxx --version | Select-Object -First 1)"

    foreach ($cfg in $Configs) {
        $Build = Join-Path $Here ($cfg.Build + $BuildSuffix)
        if ($Clean -and (Test-Path $Build)) { Remove-Item -Recurse -Force $Build }
        New-Item -ItemType Directory -Force $Build | Out-Null
        $BuildFwd = $Build.Replace("\", "/")
        if ($Fast) {
            Write-Host ("mode: dev (opt=-O{0}, jobs={1}, split=1000/100, mdir={2})" -f
                $OptLevel, $Jobs, $Build)
        }

        $Defs = @(
            "-DVIDEO_H_VISIBLE=$($cfg.HVisible)",
            "-DVIDEO_H_FRONT=$($cfg.HFront)",
            "-DVIDEO_H_SYNC=$($cfg.HSync)",
            "-DVIDEO_H_BACK=$($cfg.HBack)",
            "-DVIDEO_V_VISIBLE=$($cfg.VVisible)",
            "-DVIDEO_V_FRONT=$($cfg.VFront)",
            "-DVIDEO_V_SYNC=$($cfg.VSync)",
            "-DVIDEO_V_BACK=$($cfg.VBack)",
            "-D_GLIBCXX_USE_CXX11_ABI=0"
        ) -join " "

        $GOverrides = @(
            "-GWIDE128=1",
            "-GH_VISIBLE=$($cfg.HVisible)",
            "-GH_FRONT=$($cfg.HFront)",
            "-GH_SYNC=$($cfg.HSync)",
            "-GH_BACK=$($cfg.HBack)",
            "-GV_VISIBLE=$($cfg.VVisible)",
            "-GV_FRONT=$($cfg.VFront)",
            "-GV_SYNC=$($cfg.VSync)",
            "-GV_BACK=$($cfg.VBack)",
            "-GCLK_HZ=10000000",
            "-GVID_CLK_HZ=1000000",
            "-GUART_BAUD=1000000",
            "-GKEY_DEBOUNCE=8"
        )

        Write-Host "--- building $($cfg.Name) ($($cfg.HVisible)x$($cfg.VVisible)) ---"
        $sw = [Diagnostics.Stopwatch]::StartNew()
        & $Verilator --cc --exe -Wno-fatal `
            -I$RtlInc -I$VideoInc `
            --top-module video_capture_top --Mdir $BuildFwd `
            -CFLAGS "$Defs" -LDFLAGS "-lpsapi" `
            @SplitArgs `
            @GOverrides `
            $MainCpp @Sources
        if ($LASTEXITCODE -ne 0) { throw "verilator generation failed for $($cfg.Name)" }

        $MakeArgs = @(
            "-C", $BuildFwd,
            "-f", "Vvideo_capture_top.mk",
            "CXX=$($Cxx.Replace('\', '/'))",
            "LINK=$($Cxx.Replace('\', '/'))",
            "SHELL=$ShShort",
            "OPT_FAST=-O$OptLevel", "OPT_GLOBAL=-O$OptLevel", "OPT_SLOW=-O$OptLevel",
            "-j$Jobs"
        )
        & $Make @MakeArgs
        if ($LASTEXITCODE -ne 0) { throw "make failed for $($cfg.Name)" }

        $Exe = Join-Path $Build "Vvideo_capture_top.exe"
        if (-not (Test-Path $Exe)) { throw "expected $Exe" }
        $sw.Stop()
        Write-Host ("built: {0} ({1:N1} s)" -f $Exe, $sw.Elapsed.TotalSeconds)
    }
} finally {
    Pop-Location
}
