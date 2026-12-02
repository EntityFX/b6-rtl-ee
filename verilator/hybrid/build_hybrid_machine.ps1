# Build the hybrid machine harness: full RTL CPU/bus/MMU/print/math with
# besm6_media replaced by the DPI-C model in hybrid/media_dpi.cpp.
#
#   powershell -NoProfile -ExecutionPolicy Bypass `
#     -File verilator/hybrid/build_hybrid_machine.ps1
#
# This is a speed harness, NOT full-RTL media signoff.  The RTL besm6_media
# path on Icarus remains the reference.
#
# The build uses Verilator --binary --timing.  On Windows the generated make
# recipes need a `make` on PATH and a POSIX sh; we provide both here.

param(
    [string]$BuildRoot = "$env:TEMP\opencode\vlmachine\hybrid",
    [int]$Jobs = 4,
    [string]$Opt = "1",
    [switch]$Force,
    [switch]$SkipBuild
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

# Verilator --binary invokes the literal command `make`.  Use a private copy of
# mingw32-make so we do not depend on a globally installed make.
$Tools = Join-Path $BuildRoot "tools"
New-Item -ItemType Directory -Force $Tools | Out-Null
$MakeWrap = Join-Path $Tools "make.exe"
Copy-Item $Make $MakeWrap -Force

$env:PATH = "$Tools;$MingwBin;$(Split-Path -Parent $Sh);$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$Out = Join-Path $BuildRoot "build"
if ($Force -and (Test-Path $Out)) { Remove-Item -Recurse -Force $Out }
New-Item -ItemType Directory -Force $Out | Out-Null
$OutFwd = $Out.Replace('\', '/')
$RepoFwd = $Repo.Replace('\', '/')
$Exe = Join-Path $Out "Vbesm6_machine_tb.exe"

function Invoke-Watched {
    param(
        [string]$Exe,
        [string[]]$Arguments,
        [string]$Log,
        [int]$LimitMB = 8000
    )
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath $Exe -ArgumentList $Arguments -NoNewWindow -PassThru `
        -WorkingDirectory $Repo -RedirectStandardOutput $Log `
        -RedirectStandardError "$Log.err"
    $peak = 0
    $killed = $false
    while (-not $proc.HasExited) {
        $procs = Get-Process -Name g++,cc1plus,as,ld,make,sh,verilator_bin -ErrorAction SilentlyContinue
        $sum = ($procs | Measure-Object WorkingSet64 -Sum).Sum
        if ($sum -gt $peak) { $peak = $sum }
        if ($peak / 1MB -gt $LimitMB) {
            $procs | Stop-Process -Force -ErrorAction SilentlyContinue
            $proc | Stop-Process -Force -ErrorAction SilentlyContinue
            $killed = $true
            break
        }
        Start-Sleep -Milliseconds 200
    }
    if (-not $killed) { $proc.WaitForExit(); $proc.Refresh() }
    $sw.Stop()
    $code = $proc.ExitCode
    return [pscustomobject]@{
        Exit   = if ($killed) { "KILLED" } else { $code }
        Sec    = [math]::Round($sw.Elapsed.TotalSeconds, 1)
        PeakMB = [math]::Round($peak / 1MB, 0)
    }
}

if (-not $SkipBuild -or -not (Test-Path $Exe)) {
    $rtl = Get-Content (Join-Path $Repo "sv\rtl\besm6_rtl.f") |
        Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("//") } |
        ForEach-Object { (Join-Path $Repo ("sv\rtl\" + $_.Trim())).Replace('\', '/') }
    # Replace the RTL media block with the DPI shim, keeping compile order so
    # the shim's BESM6_MEDIA_PRINT_FLUSH macro is visible to the wrapper.
    $rtl = $rtl | ForEach-Object {
        if ($_ -match '/besm6_media\.sv$') {
            (Join-Path $Repo "sv\rtl\besm6_media_dpi.sv").Replace('\', '/')
        } else {
            $_
        }
    }
    $tb = @("besm6_ram.sv", "besm6_machine_tb.sv") |
        ForEach-Object { (Join-Path $Repo ("sv\tb\" + $_)).Replace('\', '/') }
    $cpp = @(
        "hybrid\media_dpi.cpp",
        "hybrid\vendor\media_model.cpp",
        "hybrid\vendor\media_capi.cpp"
    ) | ForEach-Object { (Join-Path $Repo $_).Replace('\', '/') }

    $genArgs = @(
        "--binary", "--timing", "--build-jobs", "$Jobs",
        "-Wno-fatal", "-I$RepoFwd/sv/rtl",
        "-DBESM6_HYBRID_MEDIA", "-DBESM6_TB_NO_MEDIA_PROBES",
        "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
        "-LDFLAGS", "-static",
        "-O$Opt",
        "--top-module", "besm6_machine_tb", "--Mdir", $OutFwd
    ) + $rtl + $tb + $cpp
    $r = Invoke-Watched $Verilator $genArgs (Join-Path $Out "build.log")
    $exitText = if ($null -eq $r.Exit) { "n/a" } else { $r.Exit }
    "build:      exit=$exitText sec=$($r.Sec) peakMB=$($r.PeakMB)"
    $errLog = if (Test-Path "$Out\build.log.err") {
        Get-Content "$Out\build.log.err" -Raw
    } else { "" }
    $outLog = if (Test-Path "$Out\build.log") {
        Get-Content "$Out\build.log" -Raw
    } else { "" }
    if ($r.Exit -eq "KILLED" -or
        ($null -ne $r.Exit -and $r.Exit -ne 0) -or
        $errLog -match '%Error' -or $outLog -match '%Error') {
        throw "hybrid build failed; see $Out\build.log"
    }
    if (-not (Test-Path $Exe)) {
        throw "expected executable missing: $Exe (see $Out\build.log)"
    }
}

$cpp = Get-ChildItem $Out -Recurse -File | Where-Object { $_.Extension -in ".cpp", ".h" }
$largest = $cpp | Sort-Object Length -Descending | Select-Object -First 1
"generated C++: $([math]::Round(($cpp | Measure-Object Length -Sum).Sum / 1MB, 2)) MB " +
    "in $($cpp.Count) files"
if ($largest) {
    "largest TU:    $($largest.Name) = $([math]::Round($largest.Length / 1MB, 2)) MB"
}
"executable:    $Exe ($([math]::Round((Get-Item $Exe).Length / 1MB, 2)) MB)"
