# Functional smoke simulation for one Zynq-7020 memory profile.
#
#   pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 32k
#   pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 64k -Paged
#   pwsh -NoProfile -File fpga/zynq/run_smoke.ps1 -Profile 128k
#
# The PS-side AXI master/stub model preloads hello.mem through the main-memory
# window, boots direct at K=0o1000, checks the *64 stream 2D 42 FE, K/H,
# retired, A, the media word window and the catalog/PTE shadow registers.
# For 128K the testbench also models the external SRAM DQ bus.  This is not a
# hardware boot, SD/FAT run, timing closure or bitstream claim.
[CmdletBinding()]
param(
  [ValidateSet('32k', '64k', '128k')]
  [string]$Profile = '32k',
  [switch]$Paged
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root
$envFile = 'C:\tools\b6-toolchain\env.ps1'
if (Test-Path -LiteralPath $envFile) { . $envFile | Out-Null }

$iverilog = Join-Path $env:IVERILOG_BIN 'iverilog.exe'
$vvpExe   = Join-Path $env:IVERILOG_BIN 'vvp.exe'
if (-not (Test-Path -LiteralPath $iverilog)) {
  $cmd = Get-Command iverilog -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if (-not $cmd) { Write-Host 'BLOCKED: iverilog not found.'; exit 127 }
  $iverilog = $cmd.Source
  $vvpExe   = Join-Path (Split-Path -Parent $iverilog) 'vvp.exe'
}

$defs = @()
switch ($Profile) {
  '32k'  { }
  '64k'  { $defs += '-DBESM6_SMOKE_64K' }
  '128k' { $defs += '-DBESM6_SMOKE_128K' }
}
if ($Paged) { $defs += '-DBESM6_SMOKE_PAGED' }
$pagedBit = if ($Paged) { 1 } else { 0 }

$sources = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'besm6_zynq.f') |
  ForEach-Object { $_.Trim() } |
  Where-Object {
    $_ -and -not $_.StartsWith('//') -and
    -not $_.StartsWith('#') -and -not $_.StartsWith('+incdir+')
  }
$sources += @(
  'fpga/zynq/sim/besm6_zynq_media_stub.sv'
  'fpga/zynq/sim/tb_besm6_zynq_smoke.sv'
)

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "smoke_${Profile}_paged${pagedBit}_$stamp.log"
$vvp = Join-Path $logDir "smoke_${Profile}_paged${pagedBit}_$stamp.vvp"

$args = @('-g2012', '-I', 'sv/rtl', '-s', 'tb_besm6_zynq_smoke') +
        $defs + @('-o', $vvp) + $sources

Write-Host "Smoke: profile=$Profile paged=$Paged"
& $iverilog @args 2>&1 | Tee-Object -FilePath $log | Out-Null
if ($LASTEXITCODE -ne 0) {
  Write-Host "RESULT: FAIL - compile exit $LASTEXITCODE; see $log"
  exit $LASTEXITCODE
}

& $vvpExe $vvp 2>&1 | Tee-Object -FilePath $log -Append
$code = $LASTEXITCODE
$text = Get-Content -LiteralPath $log -Raw
if ($code -eq 0 -and $text -match 'ZYNQ_SMOKE PASS') {
  Write-Host "RESULT: PASS - smoke for $Profile, paged=$Paged."
  exit 0
}
Write-Host "RESULT: FAIL - see $log"
exit 1
