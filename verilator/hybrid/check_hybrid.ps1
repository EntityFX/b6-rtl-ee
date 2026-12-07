# Compare the hybrid DPI machine against the Icarus full-RTL machine for the
# smoke/hello fixtures: state line, character stream and all 32768 RAM words.
#
#   powershell -NoProfile -ExecutionPolicy Bypass `
#     -File verilator/hybrid/check_hybrid.ps1
#
# Icarus remains the reference.  Only the media service is replaced; CPU, bus,
# MMU, print and math are the same RTL.

param(
    [string]$BuildRoot = "$env:TEMP\opencode\vlmachine\hybrid",
    [string]$WorkRoot = "$env:TEMP\opencode\vlmachine\hybrid-check",
    [switch]$NoBuild
)

$ErrorActionPreference = "Continue"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
$Exe = Join-Path $BuildRoot "build\Vbesm6_machine_tb.exe"
New-Item -ItemType Directory -Force $WorkRoot | Out-Null

if (-not $NoBuild) {
    & powershell -NoProfile -ExecutionPolicy Bypass `
        -File (Join-Path $Here "build_hybrid_machine.ps1") -BuildRoot $BuildRoot
    if ($LASTEXITCODE -ne 0) { throw "hybrid build failed" }
}
if (-not (Test-Path $Exe)) { throw "hybrid executable missing: $Exe" }

$Fixtures = @(
    @{ Name = "smoke"; Mem = "sv/tb/fixtures/smoke.mem"; Expect = 2 },
    @{ Name = "hello"; Mem = "sv/tb/fixtures/hello.mem"; Expect = 1 }
)

function Get-LastLine([string]$path, [string]$pattern) {
    $m = Select-String -Path $path -Pattern $pattern | Select-Object -Last 1
    if (-not $m) { return "" }
    return $m.Line
}

$fail = 0
$rows = @()
foreach ($f in $Fixtures) {
    $name = $f.Name
    $icarMem = Join-Path $WorkRoot "icar-$name.mem"
    $hybMem = Join-Path $WorkRoot "hyb-$name.mem"
    $icarChars = Join-Path $WorkRoot "icar-$name.txt"
    $hybChars = Join-Path $WorkRoot "hyb-$name.txt"
    $icarLog = Join-Path $WorkRoot "icar-$name.log"
    $hybLog = Join-Path $WorkRoot "hyb-$name.log"
    $vvp = Join-Path $WorkRoot "icar-$name.vvp"

    # Icarus full-RTL compile + run.
    $icarArgs = @(
        "-X", "utf8", (Join-Path $Repo "tools\rtl_sim.py"), "--top", "besm6_machine",
        "--mem", $f.Mem, "--expect", "$($f.Expect)", "--out", $vvp
    )
    # rtl_sim's --plusarg values must be separate argv entries.
    $icarArgs += @("--plusarg", "+DUMPMEM=$icarMem",
                   "--plusarg", "+CHAROUT=$icarChars")
    $icarOut = & python @icarArgs 2>&1
    $icarOut | Set-Content -Encoding utf8 $icarLog
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ICARUS $name FAILED (exit $LASTEXITCODE); see $icarLog"
        $fail = 1
        continue
    }

    # Hybrid DPI machine.
    $hybOut = & $Exe "+MEM=$Repo/$($f.Mem)" "+EXPECT=$($f.Expect)" `
        "+DUMPMEM=$hybMem" "+CHAROUT=$hybChars" 2>&1
    $hybOut | Set-Content -Encoding utf8 $hybLog
    if ($LASTEXITCODE -ne 0) {
        Write-Host "HYBRID $name FAILED (exit $LASTEXITCODE); see $hybLog"
        $fail = 1
        continue
    }

    $memOk = (& python -X utf8 (Join-Path $Here "compare_mem_dumps.py") `
        $icarMem $hybMem 2>&1) -join "`n"
    $memExact = $LASTEXITCODE -eq 0
    $charA = (Get-FileHash -Algorithm SHA256 $icarChars).Hash
    $charB = (Get-FileHash -Algorithm SHA256 $hybChars).Hash
    $charsExact = $charA -eq $charB

    $sa = Get-LastLine $icarLog '^MACHINE_HALT '
    $sb = Get-LastLine $hybLog '^MACHINE_HALT '
    $stateExact = (($sa -replace 'cycles=\d+ ', '') -eq ($sb -replace 'cycles=\d+ ', ''))
    $ca = Get-LastLine $icarLog '^MACHINE_CHARS '
    $cb = Get-LastLine $hybLog '^MACHINE_CHARS '
    $charsLineExact = $ca -eq $cb

    $icyc = if ($sa -match 'cycles=(\d+)') { [int]$Matches[1] } else { -1 }
    $hcyc = if ($sb -match 'cycles=(\d+)') { [int]$Matches[1] } else { -1 }

    $ok = $memExact -and $charsExact -and $charsLineExact -and $stateExact
    if (-not $ok) { $fail = 1 }
    $rows += [pscustomobject]@{
        Fixture = $name
        State = if ($stateExact) { "exact" } else { "DIFF" }
        Memory = if ($memExact) { "32768/32768" } else { "DIFF" }
        Chars = if ($charsExact -and $charsLineExact) { $ca } else { "DIFF" }
        IcarusCycles = $icyc
        HybridCycles = $hcyc
        Result = if ($ok) { "PASS" } else { "FAIL" }
    }
}

$rows | Format-Table -AutoSize
if ($fail -ne 0) {
    Write-Host "HYBRID_CHECK FAIL"
    exit 1
}
Write-Host "HYBRID_CHECK PASS (state, 32768-word memory and char stream exact; cycle counts differ by the known TB artifact)"
