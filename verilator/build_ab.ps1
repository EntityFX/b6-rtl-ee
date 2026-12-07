# A/B build matrix for the core Verilator harness.
#
#   powershell -ExecutionPolicy Bypass -File verilator/build_ab.ps1
#   powershell ... -Levels s,1,2,3 -Jobs 4 -Retires 50000
#
# Builds besm6_core_pipe with different C++ OPT_FAST/OPT_GLOBAL/OPT_SLOW
# levels and reports build time, peak g++/cc1plus RAM and cycles/s.
# This is a local measurement helper, not a CI gate.
#
# The recipe here is intentionally fixed so the table in README.md stays
# comparable; the dev profile (output splitting, auto jobs, separate Mdir)
# lives in build.ps1 -Fast.  See FAST_DEV.md.

param(
    [string[]]$Levels = @("s", "1", "2", "3"),
    [int]$Jobs = 4,
    [int]$Retires = 50000,
    [switch]$KeepBuilds
)

$ErrorActionPreference = "Stop"

# Accept both "-Levels s 1 2 3" and "-Levels s,1,2,3".
$Levels = @($Levels | ForEach-Object { $_ -split ',' } | Where-Object { $_ })

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent $Here

$Suite = if ($env:OSS_CAD_SUITE) { $env:OSS_CAD_SUITE } else {
    Join-Path $env:TEMP "opencode\oss-cad\oss-cad-suite"
}
$Verilator = Join-Path $Suite "bin\verilator_bin.exe"
if (-not (Test-Path $Verilator)) { throw "verilator_bin.exe not found under $Suite" }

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
if (-not $Sh) { throw "POSIX sh.exe not found" }
$ShShort = (& cmd /c "for %A in (`"$Sh`") do @echo %~sA").Trim()
if (-not $ShShort) { $ShShort = $Sh.Replace("\", "/") }

$env:PATH = "$MingwBin;$(Split-Path -Parent $Sh);$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

function Get-CompilerPeakMB {
    $sum = (Get-Process | Where-Object { $_.ProcessName -in @('g++', 'cc1plus') } |
        Measure-Object WorkingSet64 -Sum).Sum
    if (-not $sum) { return 0 }
    return [math]::Round($sum / 1MB, 1)
}

function Run-Harness([string]$Exe, [string]$Mem, [int]$Limit) {
    $out = Join-Path $env:TEMP ("vl_ab_" + [guid]::NewGuid().ToString("N") + ".out")
    $err = Join-Path $env:TEMP ("vl_ab_" + [guid]::NewGuid().ToString("N") + ".err")
    $proc = Start-Process -FilePath $Exe -ArgumentList @("--mem", $Mem, "--retires", "$Limit") `
        -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    $proc.WaitForExit()
    $text = ""
    if (Test-Path $out) { $text += (Get-Content $out -Raw) }
    if (Test-Path $err) { $text += (Get-Content $err -Raw) }
    Remove-Item $out, $err -Force -ErrorAction SilentlyContinue
    $cycles = if ($text -match 'VERILATOR_CYCLES=(\d+)') { [int]$Matches[1] } else { 0 }
    $wall = if ($text -match 'WALL_S=([0-9.]+)') { [double]$Matches[1] } else { 0 }
    $rate = if ($text -match 'CYCLES_PER_S=(\d+)') { [int]$Matches[1] } else {
        if ($wall -gt 0) { [int]($cycles / $wall) } else { 0 }
    }
    return [pscustomobject]@{ Cycles = $cycles; Wall = $wall; Rate = $rate }
}

$results = @()
foreach ($level in $Levels) {
    $tag = "O$level"
    $dir = Join-Path $Here "build-ab-$tag"
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }

    $buildFwd = $dir.Replace('\', '/')
    $simFwd = (Join-Path $Here "sim_main.cpp").Replace('\', '/')
    $coreFwd = (Join-Path $Repo "sv\rtl\cpu\besm6_core_pipe.sv").Replace('\', '/')
    $rtlFwd = (Join-Path $Repo "sv\rtl").Replace('\', '/')

    $genWatch = [Diagnostics.Stopwatch]::StartNew()
    & $Verilator --cc --exe -Wno-fatal "-I$rtlFwd" `
        --top-module besm6_core_pipe --Mdir $buildFwd `
        -CFLAGS "-D_GLIBCXX_USE_CXX11_ABI=0" `
        $simFwd $coreFwd `
        *> "$dir.gen.log"
    if ($LASTEXITCODE -ne 0) { throw "verilator generation failed for $tag" }
    $genWatch.Stop()

    $peak = 0
    $buildWatch = [Diagnostics.Stopwatch]::StartNew()
    $makeArgs = @(
        "-C", $buildFwd,
        "-f", "Vbesm6_core_pipe.mk",
        "OPT_FAST=-O$level", "OPT_GLOBAL=-O$level", "OPT_SLOW=-O$level",
        "CXX=$($Cxx.Replace('\', '/'))", "LINK=$($Cxx.Replace('\', '/'))",
        "SHELL=$ShShort", "-j$Jobs"
    )
    $proc = Start-Process -FilePath $Make -ArgumentList $makeArgs -NoNewWindow -PassThru `
        -RedirectStandardOutput "$dir.make.log" -RedirectStandardError "$dir.make.err"
    while (-not $proc.HasExited) {
        $now = Get-CompilerPeakMB
        if ($now -gt $peak) { $peak = $now }
        Start-Sleep -Milliseconds 150
    }
    $proc.WaitForExit()
    $buildWatch.Stop()

    $exe = Join-Path $dir "Vbesm6_core_pipe.exe"
    if (-not (Test-Path $exe)) {
        throw "make failed for $tag (exit $($proc.ExitCode)); see $dir.make.err"
    }
    $alu = Run-Harness $exe (Join-Path $Here "prog_mem.mem") $Retires
    $fpu = Run-Harness $exe (Join-Path $Here "prog_fpu_div.mem") 2000

    $results += [pscustomobject]@{
        Level       = $tag
        GenSec      = [math]::Round($genWatch.Elapsed.TotalSeconds, 2)
        BuildSec    = [math]::Round($buildWatch.Elapsed.TotalSeconds, 2)
        PeakMB      = $peak
        AluCyclesS  = $alu.Rate
        FpuCyclesS  = $fpu.Rate
    }

    if (-not $KeepBuilds) { Remove-Item -Recurse -Force $dir }
}

$results | Format-Table -AutoSize
