# Slang elaboration check for one Zynq-7020 memory profile.
#
#   pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 32k
#   pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 64k -Paged
#   pwsh -NoProfile -File fpga/zynq/run_slang_check.ps1 -Profile 128k -Paged
#
# PASS means the selected parameter set elaborates structurally.  There is no
# mapping, placement, timing, bitstream or fmax claim.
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

switch ($Profile) {
  '32k'  { $words = 32768;  $pa = 15; $ext = 0 }
  '64k'  { $words = 65536;  $pa = 16; $ext = 0 }
  '128k' { $words = 131072; $pa = 17; $ext = 1 }
}
$pagedBit = if ($Paged) { 1 } else { 0 }

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "slang_${Profile}_paged${pagedBit}_$stamp.log"

$args = @(
  '--single-unit'
  '-G', "MEM_WORDS=$words"
  '-G', "PHYS_ADDR_W=$pa"
  '-G', "EXTERNAL_SRAM=$ext"
  '-G', "PAGED_MMU=$pagedBit"
  '-I', 'sv/rtl'
  '-f', 'fpga/zynq/besm6_zynq.f'
  '--top', 'besm6_zynq_top'
)
Write-Host "Slang: profile=$Profile words=$words PHYS_ADDR_W=$pa EXTERNAL_SRAM=$ext PAGED_MMU=$pagedBit"
& slang @args 2>&1 | Tee-Object -FilePath $log
$code = $LASTEXITCODE
if ($code -eq 0) {
  Write-Host "RESULT: PASS - besm6_zynq_top elaborated ($Profile, paged=$pagedBit)."
  Write-Host 'Not mapped; no area/timing/fmax claim.'
} else {
  Write-Host "RESULT: FAIL - slang exit $code; see $log"
}
exit $code
