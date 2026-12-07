# Compare the hybrid DPI machine against Icarus on the assem.dub fixture.
#
# The fixture directory must contain the RTL hex images produced by the
# existing export_rtl_fixture.py/dub_regression.py flow:
#   memory.hex, drum-1.hex, disk-24.hex
#
#   powershell -NoProfile -ExecutionPolicy Bypass `
#     -File verilator/hybrid/check_assem_hybrid.ps1 `
#     -FixtureDir "$env:TEMP\opencode\assem-hybrid\run1\assem\rtl-fixture"
#
# Icarus is the reference.  This is a functional/state/memory/output check, not
# media signoff; cycle counts differ because the DPI service is not
# cycle-accurate.

param(
    [string]$FixtureDir = "$env:TEMP\opencode\assem-hybrid\run1\assem\rtl-fixture",
    [string]$BuildRoot = "$env:TEMP\opencode\vlmachine\hybrid",
    [string]$WorkRoot = "$env:TEMP\opencode\vlmachine\assem-check",
    [switch]$NoIcarus,
    [switch]$NoBuild
)

$ErrorActionPreference = "Continue"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Repo = Split-Path -Parent (Split-Path -Parent $Here)
$Exe = Join-Path $BuildRoot "build\Vbesm6_machine_tb.exe"
New-Item -ItemType Directory -Force $WorkRoot | Out-Null

$mem = Join-Path $FixtureDir "memory.hex"
$drum = Join-Path $FixtureDir "drum-1.hex"
$disk = Join-Path $FixtureDir "disk-24.hex"
foreach ($p in @($mem, $drum, $disk)) {
    if (-not (Test-Path $p)) { throw "fixture image missing: $p" }
}
if (-not $NoBuild) {
    & powershell -NoProfile -ExecutionPolicy Bypass `
        -File (Join-Path $Here "build_hybrid_machine.ps1") -BuildRoot $BuildRoot
    if ($LASTEXITCODE -ne 0) { throw "hybrid build failed" }
}
if (-not (Test-Path $Exe)) { throw "hybrid executable missing: $Exe" }

$icarMem = Join-Path $WorkRoot "icar-assem.mem"
$hybMem = Join-Path $WorkRoot "hyb-assem.mem"
$icarChr = Join-Path $WorkRoot "icar-assem.chr"
$hybChr = Join-Path $WorkRoot "hyb-assem.chr"
$icarLog = Join-Path $WorkRoot "icar-assem.log"
$hybLog = Join-Path $WorkRoot "hyb-assem.log"
$vvp = Join-Path $WorkRoot "icar-assem.vvp"

$plusargs = @(
    "+BOOTK=1032", "+MAXC=40000000", "+PRINT_DEFERRED=1",
    "+CHAROUT=$icarChr", "+DUMPMEM=$icarMem",
    "+DRUM1=$drum", "+DISK=$disk", "+TAPE_ID=B6FBB3E73009", "+DISK_RW=0"
)

if (-not $NoIcarus) {
    $icarArgs = @(
        "-X", "utf8", (Join-Path $Repo "tools\rtl_sim.py"), "--top", "besm6_machine",
        "--mem", $mem, "--expect", "3", "--out", $vvp
    )
    foreach ($p in $plusargs) { $icarArgs += @("--plusarg", $p) }
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $icarOut = & python @icarArgs 2>&1
    $icarOut | Set-Content -Encoding utf8 $icarLog
    $sw.Stop()
    if ($LASTEXITCODE -ne 0) {
        Write-Host "ICARUS assem FAILED (exit $LASTEXITCODE); see $icarLog"
        exit 1
    }
    "icarus: $([math]::Round($sw.Elapsed.TotalSeconds, 2)) s"
}

$sw = [Diagnostics.Stopwatch]::StartNew()
$hybOut = & $Exe "+MEM=$mem" "+EXPECT=3" "+BOOTK=1032" "+MAXC=40000000" `
    "+PRINT_DEFERRED=1" "+CHAROUT=$hybChr" "+DUMPMEM=$hybMem" `
    "+DRUM1=$drum" "+DISK=$disk" "+TAPE_ID=B6FBB3E73009" "+DISK_RW=0" 2>&1
$hybOut | Set-Content -Encoding utf8 $hybLog
$sw.Stop()
$hybSec = [math]::Round($sw.Elapsed.TotalSeconds, 2)
if ($LASTEXITCODE -ne 0) {
    Write-Host "HYBRID assem FAILED (exit $LASTEXITCODE); see $hybLog"
    exit 1
}
"hybrid: $hybSec s"

$memOk = (& python -X utf8 (Join-Path $Here "compare_mem_dumps.py") `
    $icarMem $hybMem 2>&1) -join "`n"
$memExact = $LASTEXITCODE -eq 0
$charExact = ((Get-FileHash -Algorithm SHA256 $icarChr).Hash -eq (Get-FileHash -Algorithm SHA256 $hybChr).Hash)

$ia = (Select-String -Path $icarLog -Pattern '^DHRYSTONE_HALT ' |
       Select-Object -Last 1).Line
$ha = (Select-String -Path $hybLog -Pattern '^DHRYSTONE_HALT ' |
       Select-Object -Last 1).Line
$stateExact = (($ia -replace 'cycles=\d+ ', '') -eq
               ($ha -replace 'cycles=\d+ ', ''))
$icyc = if ($ia -match 'cycles=(\d+)') { [int]$Matches[1] } else { -1 }
$hcyc = if ($ha -match 'cycles=(\d+)') { [int]$Matches[1] } else { -1 }

"state:  " + $(if ($stateExact) { "exact" } else { "DIFF" })
"memory: " + $(if ($memExact) { "32768/32768 exact" } else { "DIFF" })
"chars:  " + $(if ($charExact) { "SHA256 exact" } else { "DIFF" })
"cycles: icarus=$icyc hybrid=$hcyc delta=$($hcyc - $icyc)"
"$memOk"

if ($stateExact -and $memExact -and $charExact) {
    Write-Host "ASSEM_HYBRID PASS (state, 32768-word memory and output exact)"
    exit 0
}
Write-Host "ASSEM_HYBRID FAIL"
exit 1
