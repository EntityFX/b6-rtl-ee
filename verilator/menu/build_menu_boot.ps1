#requires -Version 7.0
<#
.SYNOPSIS
    Build the L3 menu-boot testbench (tb_besm6_menu_boot) with Verilator.

.DESCRIPTION
    Verilator counterpart of the Icarus compile inside tools/prove_menu_boot.py.
    Builds the same source set with Verilator --binary --timing so the produced
    executable can be passed to:

        python -X utf8 tools/prove_menu_boot.py all --verilator-exe <exe> --out <dir>

    This is a speed path; Icarus remains the signoff reference.

.EXAMPLE
    pwsh -NoProfile -File verilator/menu/build_menu_boot.ps1
#>
[CmdletBinding()]
param(
    [string]$OutDir = "$env:TEMP\opencode\vmenu-boot",
    [int]$Jobs = 4,
    [int]$Opt = 1,
    [switch]$Force,
    [string]$Suite = "C:\electronics\oss-cad-suite",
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
$env:VERILATOR_ROOT = (Join-Path $Suite "share\verilator").Replace("\", "/")

$sources = Join-Path $OutDir "menu_boot_sources.f"
$gen = @"
import sys
sys.path[:0] = [r'$Repo', r'$Repo\tools']
import prove_menu_boot as p
files = list(p.rtl_sources()) + [
    p.RTL / 'soc' / 'besm6_uart.sv',
    p.RTL / 'input' / 'besm6_uart_key.sv',
    p.RTL / 'storage' / 'besm6_sd_spi.sv',
    p.RTL / 'storage' / 'besm6_sd_sector_buf.sv',
    p.RTL / 'storage' / 'besm6_sd_arbiter.sv',
    p.RTL / 'storage' / 'besm6_fat_dir_reader.sv',
    p.RTL / 'storage' / 'besm6_fat_file_stream.sv',
    p.RTL / 'storage' / 'besm6_job_image_loader.sv',
    p.RTL / 'storage' / 'besm6_media_sd_store.sv',
    p.RTL / 'storage' / 'besm6_file_list.sv',
    p.RTL / 'storage' / 'besm6_dub_menu.sv',
    p.RTL / 'storage' / 'besm6_sd_loader_top.sv',
    p.RTL / 'platform' / 'besm6_tang_sd_menu.sv',
    p.TB / 'besm6_ram.sv',
    p.TB / 'tb_besm6_menu_boot.sv',
]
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
    "--top-module", "tb_besm6_menu_boot",
    "-f", $sources
)

$timer = [Diagnostics.Stopwatch]::StartNew()
& $Verilator @verilatorArgs
$timer.Stop()
if ($LASTEXITCODE -ne 0) {
    throw "Verilator menu/boot build failed (exit $LASTEXITCODE)"
}
$Exe = Join-Path $OutDir "Vtb_besm6_menu_boot.exe"
if (-not (Test-Path -LiteralPath $Exe)) {
    throw "expected executable missing: $Exe"
}
"build:  OK in {0:n1} s" -f $timer.Elapsed.TotalSeconds
"exe:    $Exe"
"run:    python -X utf8 tools/prove_menu_boot.py all --verilator-exe `"$Exe`" --out <new-dir>"
