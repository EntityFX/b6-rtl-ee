# Compare the Verilator harness against the Icarus reference harness on the
# same program image, then measure wall-clock at a larger bounded retire count.
#
#   powershell -ExecutionPolicy Bypass -File verilator/verify.ps1
#   powershell -ExecutionPolicy Bypass -File verilator/verify.ps1 -TimingRetires 100000
#   powershell -ExecutionPolicy Bypass -File verilator/verify.ps1 -Fast
#
# This is a functional/differential check for a bounded workload.  It does not
# run the full 13-example pipeline regression.
#
# -Fast builds/uses the dev model in verilator/build_fast (see build.ps1); the
# default path still uses verilator/build.

param(
    [int]$Retires = 48,
    [int]$TimingRetires = 0,
    [switch]$SkipBuild,
    [switch]$SkipTiming,
    [switch]$Fast,
    [string]$BuildDir = ""
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent $Here
if ($BuildDir) {
    $Build = $BuildDir
} elseif ($Fast) {
    $Build = Join-Path $Here "build_fast"
} else {
    $Build = Join-Path $Here "build"
}

$Suite = if ($env:OSS_CAD_SUITE) { $env:OSS_CAD_SUITE } else {
    Join-Path $env:TEMP "opencode\oss-cad\oss-cad-suite"
}
$MingwBin = if ($env:MINGW_BIN) { $env:MINGW_BIN } else { "C:\mingw64\bin" }
$env:PATH = "$MingwBin;$Suite\bin;$Suite\lib;$Suite\libexec;$env:PATH"

if (-not $SkipBuild) {
    $buildArgs = @()
    if ($Fast) { $buildArgs += "-Fast" }
    if ($Fast -or $BuildDir) { $buildArgs += @("-Mdir", $Build) }
    & (Join-Path $Here "build.ps1") @buildArgs
    if ($LASTEXITCODE -ne 0) { throw "build.ps1 failed" }
}

$Exe = Join-Path $Build "Vbesm6_core_pipe.exe"
if (-not (Test-Path $Exe)) { throw "missing $Exe; run build.ps1" }

function Find-Tool([string]$Name) {
    $candidates = @()
    if ($env:IVERILOG_BIN) { $candidates += $env:IVERILOG_BIN }
    # Prefer the portable Icarus 12 tree: the OSS CAD Suite 14 vvp on this host
    # intermittently faults (0xC0000005) when stdout is redirected.  The
    # portable tree is the same one tools/rtl_sim.py uses here.
    $candidates += @(
        (Join-Path $env:TEMP "iverilog-portable\app\bin"),
        "C:\iverilog\bin"
    )
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += (Split-Path -Parent $cmd.Source) }
    $candidates += @(Join-Path $Suite "bin")
    foreach ($dir in $candidates) {
        $p = Join-Path $dir "$Name.exe"
        if (Test-Path $p) { return $p }
    }
    return $null
}

$Iverilog = Find-Tool "iverilog"
$Vvp = Find-Tool "vvp"
if (-not $Iverilog -or -not $Vvp) {
    throw "iverilog/vvp not found (set IVERILOG_BIN)"
}

$Core = Join-Path $Repo "sv\rtl\cpu\besm6_core_pipe.sv"
$RefTb = Join-Path $Here "ref_tb.sv"
$RefVvp = Join-Path $Build "ref_pipe.vvp"

Write-Host "iverilog: $(& $Iverilog -V 2>&1 | Select-Object -First 1)"
Write-Host "vvp:      $Vvp"
Write-Host "compiling reference..."

# On this host Icarus 14's vvp crashes with a PowerShell-native stdout
# redirection (0xC0000005); cmd.exe redirection works.  Run every child through
# a temporary .cmd file so quoting and redirection are identical under
# Windows PowerShell 5.1 and PowerShell 7.
function Invoke-Native([string]$Exe, [string[]]$ArgList, [string]$Out, [string]$Err) {
    $bat = Join-Path $Build ("cmd_" + [guid]::NewGuid().ToString("N") + ".cmd")
    $cmd = '"' + $Exe + '" ' +
           (($ArgList | ForEach-Object { '"' + $_ + '"' }) -join ' ')
    $text = @(
        "@echo off",
        "cd /d `"$Here`"",
        "$cmd 1> `"$Out`" 2> `"$Err`"",
        "exit /b %ERRORLEVEL%"
    )
    Set-Content -Path $bat -Value $text -Encoding ASCII
    & cmd /c $bat
    $code = $LASTEXITCODE
    Remove-Item $bat -Force
    return $code
}

$compileLog = Join-Path $Build "iverilog.log"
$compileErr = Join-Path $Build "iverilog.err"
$compileCode = Invoke-Native $Iverilog @(
    "-g2012", "-I", (Join-Path $Repo "sv\rtl"), "-o", $RefVvp, $Core, $RefTb
) $compileLog $compileErr
if ($compileCode -ne 0) {
    Get-Content $compileErr | Select-Object -Last 20 | Write-Host
    throw "reference compile failed"
}

function Run-Ref([string]$Mem, [int]$Limit) {
    $out = Join-Path $Build "ref_out.txt"
    $err = Join-Path $Build "ref_err.txt"
    $code = Invoke-Native $Vvp @($RefVvp, "+MEM=$Mem", "+RETIRES=$Limit") $out $err
    if ($code -ne 0) { throw "vvp failed (exit $code)" }
    # Icarus prints a $finish diagnostic on stdout; it is not RTL state.
    return (Get-Content $out | Where-Object { $_ -notmatch '\$finish called at' })
}

function Run-Verilator([string]$Mem, [int]$Limit, [string]$Err) {
    $out = Join-Path $Build "vl_out.txt"
    $code = Invoke-Native $Exe @("--mem", $Mem, "--retires", "$Limit") $out $Err
    if ($code -ne 0) { throw "verilator harness failed (exit $code)" }
    return (Get-Content $out)
}

function Compare-Lines([string[]]$A, [string[]]$B, [string]$Label) {
    $n = [Math]::Max($A.Count, $B.Count)
    for ($i = 0; $i -lt $n; $i++) {
        # Do not use $a/$b here: PowerShell variable names are case-insensitive
        # and would clobber the $A/$B parameters.
        $lineA = if ($i -lt $A.Count) { $A[$i] } else { "<missing>" }
        $lineB = if ($i -lt $B.Count) { $B[$i] } else { "<missing>" }
        if ($lineA -ne $lineB) {
            Write-Host "FAIL $Label first_diff_line=$($i + 1)"
            Write-Host "  icarus:     $lineA"
            Write-Host "  verilator:  $lineB"
            return $false
        }
    }
    Write-Host "PASS $Label lines=$($A.Count)"
    return $true
}

$allOk = $true
$functionalPrograms = @(
    "prog_mem.mem",
    "prog_alu.mem",
    "prog_fpu_div.mem",
    "prog_fpu_pack.mem",
    "prog_fpu_count.mem",
    "prog_fpu_back2back.mem",
    "prog_fpu_dependent.mem",
    "prog_fpu_busy_mem.mem"
)
foreach ($prog in $functionalPrograms) {
    $ref = Run-Ref $prog $Retires
    $vl = Run-Verilator $prog $Retires (Join-Path $Build "vl_$prog.err")
    $state = $vl | Where-Object { $_ -like "STATE *" } | Select-Object -First 1
    Write-Host "$prog $state"
    if (-not (Compare-Lines -A $ref -B $vl -Label $prog)) { $allOk = $false }
}

if (-not $SkipTiming -and $TimingRetires -gt 0) {
    $prog = "prog_mem.mem"
    Write-Host ""
    Write-Host "timing: $prog retires=$TimingRetires (process wall-clock, one run)"

    $sw = [Diagnostics.Stopwatch]::StartNew()
    $ref = Run-Ref $prog $TimingRetires
    $sw.Stop()
    $refWall = $sw.Elapsed.TotalSeconds
    $refState = $ref | Where-Object { $_ -like "STATE *" } | Select-Object -First 1
    $refCycles = if ($refState -match 'cycles=(\d+)') { [int]$Matches[1] } else { 0 }

    $sw = [Diagnostics.Stopwatch]::StartNew()
    $vl = Run-Verilator $prog $TimingRetires (Join-Path $Build "vl_timing.err")
    $sw.Stop()
    $vlWall = $sw.Elapsed.TotalSeconds
    $vlState = $vl | Where-Object { $_ -like "STATE *" } | Select-Object -First 1
    $vlCycles = if ($vlState -match 'cycles=(\d+)') { [int]$Matches[1] } else { 0 }

    $refRate = if ($refWall -gt 0) { $refCycles / $refWall } else { 0 }
    $vlRate = if ($vlWall -gt 0) { $vlCycles / $vlWall } else { 0 }
    Write-Host ("icarus     wall={0:N3}s cycles={1} cycles/s={2:N0}" -f $refWall, $refCycles, $refRate)
    Write-Host ("verilator  wall={0:N3}s cycles={1} cycles/s={2:N0}" -f $vlWall, $vlCycles, $vlRate)
    if ($vlWall -gt 0) {
        Write-Host ("wall-clock ratio (icarus/verilator) = {0:N2}x" -f ($refWall / $vlWall))
    }
    Write-Host "verilator stderr:"
    Get-Content (Join-Path $Build "vl_timing.err") | Write-Host
}

if (-not $allOk) { throw "state comparison failed" }
Write-Host "ALL COMPARISONS PASS"
