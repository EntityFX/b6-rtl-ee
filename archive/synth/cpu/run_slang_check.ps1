# CPU word-level elaboration/check using the Yosys slang plugin.
# This does not technology-map the design or establish timing/area.
[CmdletBinding()]
param([string]$Yosys = '')

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root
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
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:PATH = "$suiteRoot\bin;$suiteRoot\lib;$env:PATH"
}
$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "slang_check_$(Get-Date -Format 'yyyyMMdd-HHmmss').log"
$script = 'read_slang --single-unit -f archive/synth/cpu/besm6_cpu.f --top besm6_core; hierarchy -check -top besm6_core; opt; check -assert; stat'
Write-Host "Yosys: $Yosys"
Write-Host "Log: $log"
& $Yosys -Q -m slang -l $log -p $script 2>&1 | Out-Null
$code = $LASTEXITCODE
if ($code -eq 0) {
  Write-Host 'PASS: CPU word-level hierarchy/opt/check/stat; not technology mapped.'
} else {
  Write-Host "FAIL: Yosys exit $code; see $log."
}
exit $code
