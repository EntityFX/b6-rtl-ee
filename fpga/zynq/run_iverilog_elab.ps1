# Icarus elaboration sanity check for one Zynq-7020 memory profile.
#
#   pwsh -NoProfile -File fpga/zynq/run_iverilog_elab.ps1 -Profile 32k
#   pwsh -NoProfile -File fpga/zynq/run_iverilog_elab.ps1 -Profile 128k -Paged
#
# Icarus is a simulator, not a synthesizer: PASS means the RTL parses and
# elaborates.  It makes no fit, timing or bitstream claim.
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

$iverilog = Join-Path $env:IVERILOG_BIN 'iverilog.exe'
if (-not (Test-Path -LiteralPath $iverilog)) {
  $cmd = Get-Command iverilog -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if (-not $cmd) { Write-Host 'BLOCKED: iverilog not found.'; exit 127 }
  $iverilog = $cmd.Source
}

$sources = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'besm6_zynq.f') |
  ForEach-Object { $_.Trim() } |
  Where-Object {
    $_ -and -not $_.StartsWith('//') -and
    -not $_.StartsWith('#') -and -not $_.StartsWith('+incdir+')
  }

$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $logDir "iverilog_${Profile}_paged${pagedBit}_$stamp.log"
$vvp = Join-Path $logDir "elab_${Profile}_paged${pagedBit}_$stamp.vvp"

$args = @(
  '-g2012'
  '-I', 'sv/rtl'
  '-s', 'besm6_zynq_top'
  "-Pbesm6_zynq_top.MEM_WORDS=$words"
  "-Pbesm6_zynq_top.PHYS_ADDR_W=$pa"
  "-Pbesm6_zynq_top.EXTERNAL_SRAM=$ext"
  "-Pbesm6_zynq_top.PAGED_MMU=$pagedBit"
  '-o', $vvp
) + $sources

Write-Host "Icarus: profile=$Profile words=$words PHYS_ADDR_W=$pa EXTERNAL_SRAM=$ext PAGED_MMU=$pagedBit"
& $iverilog @args 2>&1 | Tee-Object -FilePath $log
$code = $LASTEXITCODE
if ($code -eq 0) {
  Write-Host "RESULT: PASS - besm6_zynq_top parses/elaborates ($Profile, paged=$pagedBit)."
} else {
  Write-Host "RESULT: FAIL - iverilog exit $code; see $log"
}
exit $code
