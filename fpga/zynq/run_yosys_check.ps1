# Yosys/slang structural check for one Zynq-7020 memory profile.
#
#   pwsh -NoProfile -File fpga/zynq/run_yosys_check.ps1 -Profile 32k
#   pwsh -NoProfile -File fpga/zynq/run_yosys_check.ps1 -Profile 128k -Paged
#
# Runs read_slang + hierarchy -check.  `check -assert` is additionally run on
# the two Zynq combinational/control submodules (the full top's 32K/64K BRAM
# array makes a monolithic check-assert unnecessary and very slow).  No
# mapping, timing or fmax claim follows.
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
$log = Join-Path $logDir "yosys_${Profile}_paged${pagedBit}_$stamp.log"

$read = "read_slang -j 1 --unroll-limit 16000 --single-unit -f fpga/zynq/besm6_zynq.f --top besm6_zynq_top -G MEM_WORDS=$words -G PHYS_ADDR_W=$pa -G EXTERNAL_SRAM=$ext -G PAGED_MMU=$pagedBit"
$script = "$read; hierarchy -check -top besm6_zynq_top"

Write-Host "Yosys: profile=$Profile words=$words PHYS_ADDR_W=$pa EXTERNAL_SRAM=$ext PAGED_MMU=$pagedBit"
& yosys -Q -m slang -p $script 2>&1 | Tee-Object -FilePath $log | Out-Null
$code = $LASTEXITCODE
if ($code -ne 0) {
  Write-Host "RESULT: FAIL - Yosys exit $code; see $log"
  exit $code
}

# Submodule check-assert (fast, no big array).
foreach ($top in @('besm6_zynq_axil_ctrl', 'besm6_zynq_media_axi')) {
  $s = "read_slang -j 1 --unroll-limit 16000 --single-unit -f fpga/zynq/besm6_zynq.f --top $top; hierarchy -check -top $top; check -assert"
  & yosys -Q -m slang -p $s 2>&1 | Out-Null
  if ($LASTEXITCODE -ne 0) {
    Write-Host "RESULT: FAIL - check -assert on $top; see $log"
    exit $LASTEXITCODE
  }
}

Write-Host "RESULT: PASS - hierarchy for besm6_zynq_top ($Profile, paged=$pagedBit);"
Write-Host "check -assert PASS on besm6_zynq_axil_ctrl and besm6_zynq_media_axi."
Write-Host "Not technology mapped; no area/timing/fmax claim."
exit 0
