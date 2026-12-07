# Build the full-machine Verilator harness with hierarchical Verilation.
#
# Why hierarchical: the flattened media model is a single ~287 MB translation
# unit.  Marking besm6_media as a `verilator hier_block` emits it as a separate
# model.  At Verilator/C++ -O0 that model is still one ~130 MB function, but it
# is isolated from the rest of the machine, which then builds normally.
#
#   powershell -ExecutionPolicy Bypass -File verilator/hier/build_hier_machine.ps1
#   powershell ... -SkipGenerate -SkipMedia       # reuse existing objects
#
# Defaults: -O0, one compile job for the media model, ONE for the top.
# This is a simulation harness; it is not synthesis or timing signoff.
#
# Memory: the generated top TU is huge.  With output splitting and one job the
# peak is ~4-5 GB; with -Jobs 4 it was measured near 14 GB and will thrash swap
# on a 24 GB machine.  Use the hybrid path for the normal dev loop; run this
# full-RTL build only for exact-equivalence checks, with nothing else running.
#
# FAST/DEV mode (opt-in; default/signoff behaviour unchanged):
#   -Fast   stable build root %TEMP%\opencode\vlmachine\hier_fast, finer
#           output splitting (500/100), and a memory-aware -Jobs default
#           (capped by free RAM because each cc1plus can need ~3.5 GB).
#           -O0 stays the default; -Trace is never enabled by -Fast.
# The default invocation remains one top job, split 1000/200, in hier/build.

param(
    [string]$BuildRoot = "$env:TEMP\opencode\vlmachine\hier",
    [int]$Jobs = 1,
    [string]$Opt = "0",
    [switch]$Force,
    [switch]$SkipGenerate,
    [switch]$SkipMedia,
    [switch]$SkipTop,
    [switch]$Fast,
    [switch]$Trace
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
. (Join-Path $Here "..\dev_mode.ps1")

# DEV defaults only; the default/signoff invocation keeps -Jobs 1 and
# %TEMP%\opencode\vlmachine\hier.
$SplitLines = 1000
$SplitCfuncs = 200
if ($Fast) {
    Write-Besm6HeavyLockNotice
    if (-not $PSBoundParameters.ContainsKey("BuildRoot")) {
        $BuildRoot = Join-Path $env:TEMP "opencode\vlmachine\hier_fast"
    }
    if (-not $PSBoundParameters.ContainsKey("Jobs") -or $Jobs -le 0) {
        # The hierarchical top is memory-hungry: use the same ~3.5 GB/job
        # estimate as the guard below so the automatic default is safe.
        $Jobs = Get-Besm6DevJobs -GBPerJob 3.5 -ReserveGB 4.0
    }
    $SplitLines = 500
    $SplitCfuncs = 100
}
$TraceArgs = if ($Trace) { @("--trace") } else { @() }

# Memory guard: the generated top is huge.  ~2 GB base + ~3.5 GB per parallel
# cc1plus; on a 24 GB machine -Jobs 4 was measured near 14 GB and thrashes.
$freeGB = [math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB, 1)
$needGB = [math]::Round(2.0 + 3.5 * $Jobs, 1)
if ($freeGB -lt $needGB) {
    Write-Warning (("free RAM {0} GB < estimated need {1} GB for -Jobs {2}; " +
                    "close other heavy jobs or use -Jobs 1 (hybrid path is the normal dev loop)") -f $freeGB, $needGB, $Jobs)
}

$Suite = if ($env:OSS_CAD_SUITE) { $env:OSS_CAD_SUITE } else {
    Join-Path $env:TEMP "opencode\oss-cad\oss-cad-suite"
}
$Verilator = Join-Path $Suite "bin\verilator_bin.exe"
$MingwBin = if ($env:MINGW_BIN) { $env:MINGW_BIN } else { "C:\mingw64\bin" }
$Cxx = Join-Path $MingwBin "g++.exe"
$Make = Join-Path $MingwBin "mingw32-make.exe"
$Gcc = Join-Path $MingwBin "gcc.exe"
$Sh = @(
    "C:\Program Files\Git\usr\bin\sh.exe",
    "C:\Program Files\Git\bin\sh.exe",
    "C:\msys64\usr\bin\sh.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not (Test-Path $Verilator)) { throw "verilator_bin.exe not found under $Suite" }
if (-not (Test-Path $Cxx)) { throw "$Cxx not found (set MINGW_BIN)" }
if (-not $Sh) { throw "POSIX sh.exe not found (Git for Windows or MSYS2)" }
$ShShort = (& cmd /c "for %A in (`"$Sh`") do @echo %~sA").Trim()
if (-not $ShShort) { $ShShort = $Sh.Replace("\", "/") }

# Build the make wrapper once.  Verilator's hierarchical flow emits Windows
# paths into make recipes; see makewrap.c.
$Tools = Join-Path $BuildRoot "tools"
New-Item -ItemType Directory -Force $Tools | Out-Null
$MakeWrap = Join-Path $Tools "make.exe"
& $Gcc -O2 -o $MakeWrap (Join-Path $Here "makewrap.c")
if ($LASTEXITCODE -ne 0) { throw "failed to build makewrap.c" }

$env:PATH = "$Tools;$MingwBin;$(Split-Path -Parent $Sh);$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$Out = Join-Path $BuildRoot "build"
if ($Force -and (Test-Path $Out)) { Remove-Item -Recurse -Force $Out }
New-Item -ItemType Directory -Force $Out | Out-Null
if ($Fast -or $Trace) {
    "mode:       dev fast=$Fast trace=$Trace jobs=$Jobs opt=-O$Opt split=$SplitLines/$SplitCfuncs"
    "mdir:       $Out"
}
$OutFwd = $Out.Replace('\', '/')
$RepoFwd = $Repo.Replace('\', '/')

function Invoke-Watched {
    param(
        [string]$Exe,
        [string[]]$Arguments,
        [string]$Log,
        [int]$LimitMB = 19000
    )
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath $Exe -ArgumentList $Arguments -NoNewWindow -PassThru `
        -WorkingDirectory $Repo -RedirectStandardOutput $Log `
        -RedirectStandardError "$Log.err"
    $peak = 0
    $killed = $false
    while (-not $proc.HasExited) {
        $procs = Get-Process -Name g++,cc1plus,as,verilator_bin -ErrorAction SilentlyContinue
        $sum = ($procs | Measure-Object WorkingSet64 -Sum).Sum
        if ($sum -gt $peak) { $peak = $sum }
        if ($peak / 1MB -gt $LimitMB) {
            $procs | Stop-Process -Force -ErrorAction SilentlyContinue
            $proc | Stop-Process -Force -ErrorAction SilentlyContinue
            $killed = $true
            break
        }
        Start-Sleep -Milliseconds 300
    }
    if (-not $killed) { $proc.WaitForExit(); $proc.Refresh() }
    $sw.Stop()
    $code = $proc.ExitCode
    return [pscustomobject]@{
        Exit   = if ($killed) { "KILLED" } elseif ($null -eq $code) { "ok" } else { $code }
        Sec    = [math]::Round($sw.Elapsed.TotalSeconds, 1)
        PeakMB = [math]::Round($peak / 1MB, 0)
    }
}

if (-not $SkipGenerate) {
    $rtl = Get-Content (Join-Path $Repo "sv\rtl\besm6_rtl.f") |
        Where-Object { $_.Trim() -and -not $_.Trim().StartsWith("//") } |
        ForEach-Object { (Join-Path $Repo ("sv\rtl\" + $_.Trim())).Replace('\', '/') }
    $tb = @("besm6_ram.sv", "besm6_media_mem_sim.sv", "besm6_machine_tb.sv") |
        ForEach-Object { (Join-Path $Repo ("sv\tb\" + $_)).Replace('\', '/') }
    $genArgs = @(
        "--cc", "--exe", "--main", "--timing", "--hierarchical",
        "-Wno-fatal", "-I$RepoFwd/sv/rtl",
        "-DBESM6_SIM_PRELOAD", "-DBESM6_TB_NO_MEDIA_PROBES",
        "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
        "-O$Opt",
        "--output-split", "$SplitLines",
        "--output-split-cfuncs", "$SplitCfuncs"
    ) + $TraceArgs + @(
        "--top-module", "besm6_machine_tb", "--Mdir", $OutFwd
    ) + $rtl + $tb
    $r = Invoke-Watched $Verilator $genArgs (Join-Path $Out "generate.log")
    "generation: exit=$($r.Exit) sec=$($r.Sec) peakMB=$($r.PeakMB)"
    if ($r.Exit -notin @(0, "ok")) {
        throw "Verilator generation failed; see $Out\generate.log"
    }
    if (-not (Test-Path (Join-Path $Out "Vbesm6_machine_tb.mk"))) {
        throw "Verilator generation produced no Vbesm6_machine_tb.mk; see $Out\generate.log"
    }
}

# Locate the generated media hierarch block (currently Vbesm6_media_N).
$mediaDir = Get-ChildItem $Out -Directory |
    Where-Object { $_.Name -match '^Vbesm6_media(_\d+)?$' } |
    Select-Object -First 1
if (-not $mediaDir) { throw "no Vbesm6_media_* hierarch block under $Out" }
$mediaName = $mediaDir.Name
$mediaLib = Join-Path $mediaDir.FullName "lib$mediaName.a"

if (-not $SkipMedia -and -not (Test-Path $mediaLib)) {
    $mediaArgs = @(
        "-C", $mediaDir.FullName.Replace('\', '/'),
        "-f", "$mediaName.mk",
        "CXX=$($Cxx.Replace('\','/'))", "LINK=$($Cxx.Replace('\','/'))",
        "SHELL=$ShShort",
        "OPT_FAST=-O$Opt", "OPT_GLOBAL=-O$Opt", "OPT_SLOW=-O$Opt",
        "-j1"
    )
    $r = Invoke-Watched $Make $mediaArgs (Join-Path $Out "media-build.log")
    "media:      exit=$($r.Exit) sec=$($r.Sec) peakMB=$($r.PeakMB)"
    if (-not (Test-Path $mediaLib)) {
        throw "media model build failed; see $Out\media-build.log"
    }
}

if (-not $SkipTop) {
    $topArgs = @(
        "-C", $OutFwd,
        "-f", "Vbesm6_machine_tb_hier.mk", "hier_build",
        "CXX=$($Cxx.Replace('\','/'))", "LINK=$($Cxx.Replace('\','/'))",
        "SHELL=$ShShort",
        "OPT_FAST=-O$Opt", "OPT_GLOBAL=-O$Opt", "OPT_SLOW=-O$Opt",
        "LDFLAGS=-Wl,--stack,1073741824",
        "-j$Jobs"
    )
    $r = Invoke-Watched $Make $topArgs (Join-Path $Out "top-build.log")
    "top:        exit=$($r.Exit) sec=$($r.Sec) peakMB=$($r.PeakMB)"
    if (-not (Test-Path (Join-Path $Out "Vbesm6_machine_tb.exe"))) {
        throw "top model build failed; see $Out\top-build.log"
    }
}

$cpp = Get-ChildItem $Out -Recurse -File | Where-Object { $_.Extension -in ".cpp", ".h" }
$largest = $cpp | Sort-Object Length -Descending | Select-Object -First 1
$exe = Join-Path $Out "Vbesm6_machine_tb.exe"
"generated C++: $([math]::Round(($cpp | Measure-Object Length -Sum).Sum / 1MB, 2)) MB " +
    "in $($cpp.Count) files"
"largest TU:    $($largest.Name) = $([math]::Round($largest.Length / 1MB, 2)) MB"
"executable:    $exe"
if (-not $SkipTop -and -not (Test-Path $exe)) {
    throw "expected executable missing: $exe"
}
