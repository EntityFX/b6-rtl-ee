# Run the whole unified-SoC synthesis-facing baseline in order.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/run_all.ps1
#
# Stages:
#   1. detect tools
#   2. Verilator lint (collect all warnings)
#   3. Yosys read_verilog/hierarchy/proc/opt/check/stat
#   4. Icarus RTL elaboration
#   5. Icarus directed testbench sanity check
#   6. OpenSTA (only if both a liberty cell library and an SDC exist)
#
# This is not technology mapping and produces no area/fmax numbers.

[CmdletBinding()]
param()

$ErrorActionPreference = 'Continue'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

$results = [ordered]@{}

Write-Host '=== Stage 0: detect tools ==='
& pwsh -NoProfile -File synth/complete/detect_tools.ps1
$results['detect'] = $LASTEXITCODE

Write-Host ''
Write-Host '=== Stage 1: Verilator lint ==='
& pwsh -NoProfile -File synth/complete/run_verilator_lint.ps1
$results['verilator_lint'] = $LASTEXITCODE

Write-Host ''
Write-Host '=== Stage 2: Yosys read/proc/opt/check/stat ==='
& pwsh -NoProfile -File synth/complete/run_yosys.ps1
$results['yosys'] = $LASTEXITCODE

Write-Host ''
Write-Host '=== Stage 3: Icarus RTL elaboration ==='
& pwsh -NoProfile -File synth/complete/run_iverilog_elab.ps1
$results['iverilog_elab'] = $LASTEXITCODE

Write-Host ''
Write-Host '=== Stage 4: Icarus directed testbench ==='
& pwsh -NoProfile -File synth/complete/run_iverilog_tb.ps1
$results['iverilog_tb'] = $LASTEXITCODE

Write-Host ''
Write-Host '=== Stage 5: OpenSTA (first attempt) ==='
$lib = Get-ChildItem -Path synth,chips,chip_specs -Recurse -Include *.lib,*.liberty -File -ErrorAction SilentlyContinue |
  Select-Object -First 1
$netlist = Get-ChildItem -Path synth -Recurse -Include *netlist*.v -File -ErrorAction SilentlyContinue |
  Select-Object -First 1
$staArgs = @()
if ($lib) { $staArgs += @('-Liberty', $lib.FullName) }
if ($netlist) { $staArgs += @('-Netlist', $netlist.FullName) }
& pwsh -NoProfile -File synth/complete/run_opensta.ps1 @staArgs
$results['opensta'] = $LASTEXITCODE

Write-Host ''
Write-Host '=== Summary ==='
foreach ($key in $results.Keys) {
  $state = if ($results[$key] -eq 0) { 'PASS' } elseif ($results[$key] -eq 127) { 'BLOCKED' } else { "FAIL($($results[$key]))" }
  Write-Host ("{0,-16} {1}" -f $key, $state)
}
Write-Host 'No area/fmax claim: this flow stops before technology mapping.'
