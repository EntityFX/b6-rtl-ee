#requires -Version 7.0
<#
.SYNOPSIS
    Yosys synthesis front-end for the complete SoC via sv2v.

.DESCRIPTION
    Yosys 0.71 cannot parse SystemVerilog package ``import`` (even a trivial
    ``import pkg::*;`` fails), so ``run_yosys.ps1`` stops on besm6_decoder.sv.
    This script bridges the gap with the standard sv2v (SV -> Verilog) route:

      1. sv2v converts the ``besm6_complete.f`` source list to plain Verilog;
      2. tools/sv2v_postprocess.py normalises two Yosys-hostile but legal SV
         by-products (``input reg`` ports and whole-memory event lists);
      3. Yosys reads the Verilog and runs hierarchy/proc/opt/check/stat.

    This is a synthesis-facing elaboration (word-level cells, no technology
    mapping, no area/fmax).  It produces no board bitstream.

.PARAMETER OutDir
    Working/build directory.  Default: %TEMP%\opencode\sv2v-synth.

.PARAMETER Sv2v
    Path to sv2v.exe.  Default: C:\electronics\sv2v\sv2v-Windows\sv2v.exe.

.PARAMETER Yosys
    Path to yosys.exe.  Default: first of oss-cad-suite / PATH.

.EXAMPLE
    pwsh -NoProfile -File synth/complete/run_sv2v_yosys.ps1
#>
[CmdletBinding()]
param(
    [string]$OutDir = "$env:TEMP\opencode\sv2v-synth",
    [string]$Sv2v = "C:\electronics\sv2v\sv2v-Windows\sv2v.exe",
    [string]$Yosys = ""
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
Set-Location -LiteralPath $Repo

if (-not (Test-Path -LiteralPath $Sv2v)) {
    throw "sv2v not found: $Sv2v (download sv2v-Windows.zip from the sv2v releases)"
}
if (-not $Yosys) {
    $candidates = @(
        "C:\electronics\oss-cad-suite\bin\yosys.exe",
        "C:\tools\b6-toolchain\oss-cad-suite\bin\yosys.exe"
    )
    $Yosys = $candidates | Where-Object { Test-Path -LiteralPath $_ } |
        Select-Object -First 1
    if (-not $Yosys) {
        $cmd = Get-Command yosys -ErrorAction SilentlyContinue
        if ($cmd) { $Yosys = $cmd.Source }
    }
}
if (-not $Yosys -or -not (Test-Path -LiteralPath $Yosys)) {
    throw "yosys not found; pass -Yosys <path>"
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$sv = Join-Path $OutDir "complete.v"
$y = Join-Path $OutDir "complete_yosys.v"
$ysScript = Join-Path $OutDir "synth.ys"
$log = Join-Path $OutDir "yosys.log"

# File list from besm6_complete.f (strip comments / +incdir+).
$files = Get-Content "synth/complete/besm6_complete.f" |
    Where-Object { $_ -and ($_ -notmatch '^\s*//') -and ($_ -notmatch '^\+incdir\+') } |
    ForEach-Object { $_.Trim() } |
    Where-Object { $_ -match '\.sv$' }

Write-Host "=== sv2v: $($files.Count) files ==="
& $Sv2v -I sv/rtl @files -w $sv 2> (Join-Path $OutDir "sv2v.err")
if ($LASTEXITCODE -ne 0) {
    Get-Content (Join-Path $OutDir "sv2v.err") -Tail 20
    throw "sv2v failed (exit $LASTEXITCODE)"
}

Write-Host "=== postprocess ==="
& python -X utf8 tools/sv2v_postprocess.py $sv $y
if ($LASTEXITCODE -ne 0) { throw "sv2v postprocess failed" }

$yFwd = $y.Replace("\", "/")
@"
read_verilog $yFwd
hierarchy -check -top besm6_soc_complete_top
proc
opt
check
stat
"@ | Set-Content -LiteralPath $ysScript -Encoding ascii

Write-Host "=== yosys ==="
& $Yosys -s $ysScript *> $log
$rc = $LASTEXITCODE
Get-Content $log -Tail 6
if ($rc -ne 0) {
    throw "Yosys failed (exit $rc); see $log"
}
"RESULT: PASS - besm6_soc_complete_top read/elaborated/proc/opt/check/stat"
"log: $log"
