#requires -Version 7.0
<#
.SYNOPSIS
    Build the full menu/job testbench (tb_besm6_menu_job_run) with Verilator.

.DESCRIPTION
    This is the Verilator counterpart of the Icarus compile inside
    tools/prove_menu_job_run.py.  It builds the same source set with
    Verilator --binary --timing, so the already-built executable can be passed
    to:

        python -X utf8 tools/prove_menu_job_run.py --verilator-exe <exe> ...

    Measured on 2026-12-07: the Verilator menu/job build is ~33 s (4 jobs) and
    assem.dub runs end-to-end in ~45 s versus ~7-9 min under Icarus.

    This is a speed path, not a signoff replacement: the Icarus run remains the
    reference for media/SD/menu signoff.

.PARAMETER OutDir
    Verilator --Mdir and executable directory.  Default:
    %TEMP%\opencode\vmenu-tb.

.PARAMETER Jobs
    Parallel C++ build jobs.

.PARAMETER Opt
    Verilator optimization level.

.PARAMETER NoHostedMath
    Compile with -DBESM6_NO_HOSTED_MATH (R1-FAST math-off).

.PARAMETER Force
    Remove OutDir before building.

.EXAMPLE
    pwsh -NoProfile -File verilator/menu/build_menu_job.ps1
    python -X utf8 tools/prove_menu_job_run.py `
      --job examples/assem.dub --out "$env:TEMP\opencode\assem-vl" `
      --verilator-exe "$env:TEMP\opencode\vmenu-tb\Vtb_besm6_menu_job_run.exe" `
      --reference "$env:TEMP\opencode\r0-assem-ref"
#>
[CmdletBinding()]
param(
    [string]$OutDir = "$env:TEMP\opencode\vmenu-tb",
    [int]$Jobs = 4,
    [int]$Opt = 1,
    [switch]$NoHostedMath,
    [switch]$Force,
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
# Forward slashes: the generated makefile is driven by a POSIX sh, which treats
# backslashes as escapes and mangles C:\... paths.
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$sources = Join-Path $OutDir "menu_tb_sources.f"
$gen = @"
import sys
sys.path[:0] = [r'$Repo', r'$Repo\tools']
import prove_menu_job_run as p
files = (p.complete_sources() + p.loader_sources() +
         [p.RTL / 'soc' / 'besm6_soc_monsys_top.sv',
          p.TB / 'besm6_media_mem_sim.sv',
          p.TB / 'tb_besm6_menu_job_run.sv'])
print('+incdir+' + str(p.RTL).replace(chr(92), '/'))
print('\n'.join(str(x).replace(chr(92), '/') for x in files))
"@
& python -X utf8 -c $gen *> $sources
if ($LASTEXITCODE -ne 0) { throw "source-list generation failed" }

$verilatorArgs = @(
    "--binary", "--timing", "-Wno-fatal",
    "-I$RepoFwd/sv/rtl",
    "-CFLAGS", "-D_GLIBCXX_USE_CXX11_ABI=0",
    "-LDFLAGS", "-static",
    "-O$Opt", "--build-jobs", "$Jobs",
    "--Mdir", $OutFwd,
    "--top-module", "tb_besm6_menu_job_run",
    "-f", $sources
)
if ($NoHostedMath) { $verilatorArgs += "-DBESM6_NO_HOSTED_MATH" }

$timer = [Diagnostics.Stopwatch]::StartNew()
& $Verilator @verilatorArgs
$timer.Stop()
if ($LASTEXITCODE -ne 0) {
    throw "Verilator menu/job build failed (exit $LASTEXITCODE)"
}
$Exe = Join-Path $OutDir "Vtb_besm6_menu_job_run.exe"
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "expected executable missing: $Exe"
}
"build:  OK in {0:n1} s" -f $timer.Elapsed.TotalSeconds
"exe:    $Exe"
"run:    python -X utf8 tools/prove_menu_job_run.py --job examples/assem.dub --out <new-dir> --verilator-exe `"$Exe`""
