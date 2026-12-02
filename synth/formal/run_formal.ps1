# Reproducible runner for the bus / arbiter / boot-copy / dispatch / memory /
# pipeline-unit formal harnesses.
#
# Usage (from anywhere):
#   pwsh -File synth/formal/run_formal.ps1
#   pwsh -File synth/formal/run_formal.ps1 -SuiteRoot C:\path\to\oss-cad-suite
#
# It locates the portable OSS CAD Suite, runs every .sby task, writes the
# complete logs under synth/formal/logs/, and prints a PASS/FAIL summary.
# No repository state is modified except that log/work directories are
# (re)created.  This script is test tooling only; it is not part of the RTL.
[CmdletBinding()]
param(
  [string]$SuiteRoot = $env:YOSYSHQ_ROOT,
  [switch]$KeepWork
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$logDir = Join-Path $here 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Find-Suite {
  param([string]$Requested)
  $candidates = @()
  if ($Requested) { $candidates += $Requested }
  if ($env:YOSYSHQ_ROOT) { $candidates += $env:YOSYSHQ_ROOT }
  $candidates += @(
    (Join-Path $env:TEMP 'oss-cad-suite'),
    (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite'),
    'C:\tools\oss-cad-suite',
    'C:\oss-cad-suite'
  )
  foreach ($c in $candidates) {
    if ($c -and (Test-Path -LiteralPath (Join-Path $c 'bin\sby.exe')) -and
        (Test-Path -LiteralPath (Join-Path $c 'bin\yosys.exe'))) {
      return (Resolve-Path -LiteralPath $c).Path
    }
  }
  throw "OSS CAD Suite not found. Pass -SuiteRoot <dir> or set YOSYSHQ_ROOT."
}

$root = Find-Suite $SuiteRoot
$sby = Join-Path $root 'bin\sby.exe'
$yosys = Join-Path $root 'bin\yosys.exe'
$env:YOSYSHQ_ROOT = $root
$env:PATH = "$(Join-Path $root 'lib');$(Join-Path $root 'bin');$env:PATH"

$versionLines = @()
$versionLines += "suite_root=$root"
$versionLines += (& $yosys -V 2>&1 | Out-String).Trim()
$versionLines += (& $sby --version 2>&1 | Out-String).Trim()
$slang = Join-Path $root 'bin\slang.exe'
if (Test-Path -LiteralPath $slang) {
  $versionLines += (& $slang --version 2>&1 | Out-String).Trim()
}
$sv2vCandidates = @(
  (Join-Path $env:TEMP 'opencode\sv2v\sv2v-Windows\sv2v.exe'),
  (Join-Path $root 'bin\sv2v.exe')
)
foreach ($sv2v in $sv2vCandidates) {
  if (Test-Path -LiteralPath $sv2v) {
    $versionLines += (& $sv2v --version 2>&1 | Out-String).Trim()
    break
  }
}
Set-Content -LiteralPath (Join-Path $logDir 'versions.txt') -Value $versionLines -Encoding utf8
Write-Output '--- versions ---'
$versionLines | ForEach-Object { Write-Output $_ }

# Expected status is the SBY "DONE (<STATUS>, rc=<n>)" status word.
$tasks = @(
  @{ Name = 'bus_bmc';                  Expect = 'PASS';    Kind = 'safety-bmc depth 40' },
  @{ Name = 'arb_bmc';                  Expect = 'PASS';    Kind = 'safety-bmc depth 40' },
  @{ Name = 'bus_prove_pdr';            Expect = 'PASS';    Kind = 'unbounded prove (abc pdr)' },
  @{ Name = 'arb_prove_pdr';            Expect = 'PASS';    Kind = 'unbounded prove (abc pdr)' },
  @{ Name = 'bus_cover';                Expect = 'PASS';    Kind = 'cover depth 40' },
  @{ Name = 'arb_cover';                Expect = 'PASS';    Kind = 'cover depth 40' },
  @{ Name = 'bus_prove_smt';            Expect = 'UNKNOWN'; Kind = 'bounded basecase + smt induction' },
  @{ Name = 'arb_prove_smt';            Expect = 'UNKNOWN'; Kind = 'bounded basecase + smt induction' },
  @{ Name = 'bus_double_complete_bug';  Expect = 'FAIL';    Kind = 'negative control (injected bug, bmc)' },
  @{ Name = 'bus_double_complete_bug_pdr'; Expect = 'FAIL'; Kind = 'negative control (injected bug, abc pdr)' },
  @{ Name = 'boot_bmc';                 Expect = 'PASS';    Kind = 'boot copy+ROM safety-bmc depth 60' },
  @{ Name = 'boot_prove_pdr';           Expect = 'PASS';    Kind = 'boot copy+ROM unbounded prove' },
  @{ Name = 'boot_cover';               Expect = 'PASS';    Kind = 'boot copy+ROM cover depth 60' },
  @{ Name = 'boot_addr_bug';            Expect = 'FAIL';    Kind = 'negative control (boot address bug, bmc)' },
  @{ Name = 'xc_dispatch_bmc';          Expect = 'PASS';    Kind = 'dispatch boundary safety-bmc depth 40' },
  @{ Name = 'xc_dispatch_prove_pdr';    Expect = 'PASS';    Kind = 'dispatch boundary unbounded prove' },
  @{ Name = 'xc_dispatch_cover';        Expect = 'PASS';    Kind = 'dispatch boundary cover depth 50' },
  @{ Name = 'mem_queue_bmc';            Expect = 'PASS';    Kind = 'mem-controller queue safety-bmc depth 16 (bounded)' },
  @{ Name = 'mem_queue_cover';          Expect = 'PASS';    Kind = 'mem-controller queue cover depth 30' },
  @{ Name = 'mem_queue_inv_pdr';        Expect = 'PASS';    Kind = 'mem-controller queue refinement invariants unbounded prove' },
  @{ Name = 'mem_queue_prove_pdr';      Expect = 'PASS';    Kind = 'mem-controller queue unbounded prove (invariants as lemmas)' },
  @{ Name = 'mem_queue_order_bug';      Expect = 'FAIL';    Kind = 'negative control (queue order bug, bmc)' },
  @{ Name = 'mem_queue_order_bug_pdr';  Expect = 'FAIL';    Kind = 'negative control (queue order bug, abc pdr under proven invariants)' },
  @{ Name = 'mem_queue_occ_bug';        Expect = 'FAIL';    Kind = 'negative control (queue occupancy bug, bmc)' },
  @{ Name = 'mem_data_bmc';             Expect = 'PASS';    Kind = 'mem-controller directed data/forward bmc depth 60' },
  @{ Name = 'mem_data_cover';           Expect = 'PASS';    Kind = 'mem-controller directed data cover depth 60' },
  @{ Name = 'pipe_fifo_bmc';            Expect = 'PASS';    Kind = 'pipeline fetch FIFO full-property safety-bmc depth 20' },
  @{ Name = 'pipe_fifo_control_pdr';    Expect = 'PASS';    Kind = 'pipeline fetch FIFO control unbounded prove (abc pdr)' },
  @{ Name = 'pipe_fifo_order_pdr';      Expect = 'PASS';    Kind = 'pipeline fetch FIFO head/order unbounded prove (abc pdr)' },
  @{ Name = 'pipe_fifo_slots_pdr';      Expect = 'PASS';    Kind = 'pipeline fetch FIFO cleared-slot unbounded prove (abc pdr)' },
  @{ Name = 'pipe_fifo_cover';          Expect = 'PASS';    Kind = 'pipeline fetch FIFO cover depth 30' },
  @{ Name = 'pipe_fifo_inv_bug';        Expect = 'FAIL';    Kind = 'negative control (FIFO invalidate comparator bug, bmc)' },
  @{ Name = 'pipe_hazard_bmc';          Expect = 'PASS';    Kind = 'pipeline hazard/forwarding safety-bmc depth 12' },
  @{ Name = 'pipe_hazard_prove_pdr';    Expect = 'PASS';    Kind = 'pipeline hazard/forwarding unbounded prove (abc pdr)' },
  @{ Name = 'pipe_hazard_cover';        Expect = 'PASS';    Kind = 'pipeline hazard/forwarding cover depth 16' },
  @{ Name = 'pipe_hazard_ex_load_bug';  Expect = 'FAIL';    Kind = 'negative control (load-like EX forwards stale WB, bmc)' }
)

$summary = @()
$hardFail = $false
Push-Location $here
try {
  foreach ($t in $tasks) {
    $name = $t.Name
    $work = Join-Path $env:TEMP "opencode\b6_formal\$name"
    if (Test-Path -LiteralPath $work) { Remove-Item -Recurse -Force -LiteralPath $work }
    $cmd = "sby -f -d `"$work`" $name.sby"
    Write-Output "--- $name ($($t.Kind)) ---"
    Write-Output "    $cmd"
    $output = & $sby -f -d $work "$name.sby" 2>&1
    $logPath = Join-Path $logDir "$name.log"
    Set-Content -LiteralPath $logPath -Value (@("# $cmd") + ($output | ForEach-Object { "$_" })) -Encoding utf8
    $done = ($output | Select-String -Pattern 'DONE \(([A-Z]+), rc=([0-9]+)\)' | Select-Object -Last 1)
    if ($done) {
      $actual = $done.Matches[0].Groups[1].Value
    } else {
      $actual = 'NO-STATUS'
    }
    $ok = ($actual -eq $t.Expect)
    if (-not $ok) { $hardFail = $true }
    $summary += [pscustomobject]@{
      Task = $name; Kind = $t.Kind; Expected = $t.Expect;
      Actual = $actual; Ok = $ok; Log = $logPath
    }
    Write-Output "    expected=$($t.Expect) actual=$actual ok=$ok"
    if (-not $KeepWork) {
      if (Test-Path -LiteralPath $work) { Remove-Item -Recurse -Force -LiteralPath $work }
    }
  }
} finally {
  Pop-Location
}

$summaryPath = Join-Path $logDir 'summary.txt'
$summary | Format-Table -AutoSize | Out-String -Width 200 |
  Set-Content -LiteralPath $summaryPath -Encoding utf8
Write-Output ''
Write-Output '--- summary ---'
$summary | Format-Table -AutoSize | Out-String -Width 200 | Write-Output

if ($hardFail) {
  Write-Error 'One or more formal tasks did not return the expected status.'
  exit 1
}
Write-Output 'All formal tasks returned their expected status.'
exit 0
