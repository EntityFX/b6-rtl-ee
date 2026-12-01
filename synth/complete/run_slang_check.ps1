# Full-top word-level elaboration/check using the Yosys slang plugin.
# No technology mapping, area or timing claim follows from this command.
[CmdletBinding()]
param([string]$Yosys = '', [int]$UnrollLimit = 16000)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root
if ($UnrollLimit -lt 1) { throw 'UnrollLimit must be positive.' }
if (-not $Yosys) {
  $command = Get-Command yosys -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($command) { $Yosys = $command.Source }
  else { $Yosys = Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe' }
}
if (-not (Test-Path -LiteralPath $Yosys -PathType Leaf)) {
  Write-Host 'BLOCKED: Yosys not found; pass -Yosys <path>.'
  exit 127
}
$suiteRoot = Split-Path -Parent (Split-Path -Parent $Yosys)
if (-not (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1'))) {
  $suiteRoot = Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite'
}
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}
$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "slang_check_$(Get-Date -Format 'yyyyMMdd-HHmmss').log"
$script = "read_slang -j 1 --unroll-limit $UnrollLimit --single-unit -f synth/complete/besm6_complete.f --top besm6_soc_complete_top; hierarchy -check -top besm6_soc_complete_top; check -assert; stat"
Write-Host "Yosys: $Yosys"
Write-Host "Log: $log"
& $Yosys -Q -m slang -l $log -p $script 2>&1 | Out-Null
$code = $LASTEXITCODE
if ($code -eq 0) {
  Write-Host 'PASS: full-top word-level hierarchy/check/stat; inspect warnings in the log.'
  Write-Host 'Not technology mapped; no area or timing claim.'
} else {
  Write-Host "FAIL: Yosys exit $code; see $log."
}
exit $code
