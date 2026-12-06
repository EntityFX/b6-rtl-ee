# Tang Mega 138K static checks.
#
# Runs Icarus elaboration for all memory profiles, the BESM6_SIM boot smoke,
# and the paged-MMU integration test.  With -Yosys it also runs the Slang/Yosys
# word-level hierarchy/check/stat pass for the selected profiles.  The VGA
# board path also checks the merged 40-pin CST and elaborates
# besm6_tang138k_vga_board_top directly.  No Gowin EDA is invoked; no fit,
# fmax, timing or bitstream claim is made.
#
# Usage:
#   pwsh -NoProfile -File fpga/tang138k/run_checks.ps1
#   pwsh -NoProfile -File fpga/tang138k/run_checks.ps1 -Yosys -YosysProfiles 32k
[CmdletBinding()]
param(
  [switch]$Yosys,
  [string[]]$YosysProfiles = @('32k', '64k', '128k-sram', '128k-ddr3'),
  [switch]$SkipIcarus
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root
$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

function Find-Exe([string]$name, [string[]]$fallbacks) {
  $cmd = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  if ($cmd) { return $cmd.Source }
  foreach ($candidate in $fallbacks) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
    if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
  }
  return $null
}

$iverilog = Find-Exe 'iverilog' @(
  $(if ($env:IVERILOG_BIN) { Join-Path $env:IVERILOG_BIN 'iverilog.exe' }),
  (Join-Path $env:TEMP 'iverilog-portable\app\bin\iverilog.exe'),
  'C:\iverilog\bin\iverilog.exe'
)
$vvp = Find-Exe 'vvp' @(
  $(if ($env:IVERILOG_BIN) { Join-Path $env:IVERILOG_BIN 'vvp.exe' }),
  (Join-Path $env:TEMP 'iverilog-portable\app\bin\vvp.exe'),
  'C:\iverilog\bin\vvp.exe'
)
$pythonExe = Find-Exe 'python' @(
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\python.exe')
)
$yosysExe = Find-Exe 'yosys' @(
  (Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite\bin\yosys.exe')
)

$sources = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'besm6_tang138k.f') |
  ForEach-Object { $_.Trim() } |
  Where-Object {
    $_ -and -not $_.StartsWith('//') -and -not $_.StartsWith('#') -and
    -not $_.StartsWith('+incdir+')
  }
if (-not $sources) { throw 'No RTL sources in besm6_tang138k.f' }

function Run-Step([string]$name, [scriptblock]$body) {
  $log = Join-Path $logDir "$name-$stamp.log"
  Write-Host "=== $name"
  $output = & $body 2>&1
  $output | Tee-Object -FilePath $log | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -ne 0) {
    throw "$name failed (exit $LASTEXITCODE); see $log"
  }
  Write-Host "PASS: $name"
}

if (-not $SkipIcarus) {
  if (-not $iverilog -or -not $vvp) {
    Write-Host 'BLOCKED: Icarus not found (set IVERILOG_BIN).'
    exit 127
  }

  # Merged 40-pin VGA/RGB666 CST: fail loudly on a duplicate ball or a
  # missing/extra wrapper port before any elaboration or fit.
  $cstChecker = Join-Path $root 'tools/check_board_cst.py'
  if (-not $pythonExe) {
    throw 'BLOCKED: Python not found; cannot verify the merged VGA CST.'
  }
  if (-not (Test-Path -LiteralPath $cstChecker -PathType Leaf)) {
    throw "CST checker not found: $cstChecker"
  }
  $cstLog = Join-Path $logDir "cst-vga-board-$stamp.log"
  Write-Host '=== 138K VGA board CST coverage'
  & $pythonExe $cstChecker 2>&1 | Tee-Object -FilePath $cstLog | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -ne 0) { throw "VGA board CST check failed; see $cstLog" }
  Write-Host 'PASS: 138K VGA board CST (40 pins, no duplicates, all ports covered)'

  $elabTargets = @(
    @{ Name = 'icarus-32k';        Top = 'besm6_tang138k_top';             Extra = @() },
    @{ Name = 'icarus-64k';        Top = 'besm6_tang138k_64k_check';        Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-128k-sram';  Top = 'besm6_tang138k_128k_sram_check';  Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-128k-ddr3';  Top = 'besm6_tang138k_128k_ddr3_check';  Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-full';  Top = 'besm6_tang138k_full_video_check'; Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-full-novideo'; Top = 'besm6_tang138k_full_novideo_check'; Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-vga-board'; Top = 'besm6_tang138k_vga_board_check'; Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-vga-board-top'; Top = 'besm6_tang138k_vga_board_top'; Extra = @() },
    @{ Name = 'icarus-138k-full-8m33'; Top = 'besm6_tang138k_full_8m33_check'; Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-full-8m33-32k'; Top = 'besm6_tang138k_full_8m33_32k_check'; Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-full-16m67'; Top = 'besm6_tang138k_full_16m67_check'; Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-full-20m-pll'; Top = 'besm6_tang138k_full_20m_pll_check'; Extra = @('fpga/tang138k/check_wrappers.sv') },
    @{ Name = 'icarus-138k-clk-profiles'; Top = 'besm6_tang138k_clk_profiles_check'; Extra = @('fpga/tang138k/check_wrappers.sv') }
  )
  foreach ($target in $elabTargets) {
    $log = Join-Path $logDir "$($target.Name)-$stamp.log"
    Write-Host "=== $($target.Name) elaboration"
    $iverilogArgs = @('-g2012', '-s', $target.Top, '-I', 'sv/rtl',
              '-o', (Join-Path $logDir "$($target.Name)-$stamp.vvp")) +
            $sources + $target.Extra
    & $iverilog @iverilogArgs 2>&1 | Tee-Object -FilePath $log | ForEach-Object {
      if ($_ -match 'error:') { Write-Host $_ }
    }
    if ($LASTEXITCODE -ne 0) { throw "$($target.Name) elaboration failed; see $log" }
    Write-Host "PASS: $($target.Name) elaboration"
  }

  $smokeSrc = $sources + @('sv/tb/besm6_media_stub.sv',
                           'sv/tb/tb_besm6_tang138k.sv')
  $smokeVvp = Join-Path $logDir "smoke-$stamp.vvp"
  $smokeLog = Join-Path $logDir "smoke-$stamp.log"
  Write-Host '=== smoke compile'
  $smokeCompile = & $iverilog -g2012 -DBESM6_SIM -s tb_besm6_tang138k `
    -I sv/rtl -o $smokeVvp @smokeSrc 2>&1
  $smokeCompile | Tee-Object -FilePath $smokeLog | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "smoke compile failed; see $smokeLog" }
  Write-Host '=== smoke run'
  & $vvp $smokeVvp 2>&1 | Tee-Object -Append -FilePath $smokeLog | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -ne 0) { throw "smoke run failed; see $smokeLog" }
  Write-Host 'PASS: smoke (25 MHz stub)'

  # Recommended first-bitstream clock profile: SoC 8.33 MHz, pixel 25 MHz.
  $smoke8Vvp = Join-Path $logDir "smoke-8m33-$stamp.vvp"
  $smoke8Log = Join-Path $logDir "smoke-8m33-$stamp.log"
  Write-Host '=== smoke 8.33 MHz compile'
  $smoke8Compile = & $iverilog -g2012 -DBESM6_SIM -DTB_TANG138K_8M33 `
    -s tb_besm6_tang138k -I sv/rtl -o $smoke8Vvp @smokeSrc 2>&1
  $smoke8Compile | Tee-Object -FilePath $smoke8Log | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "8.33 MHz smoke compile failed; see $smoke8Log" }
  Write-Host '=== smoke 8.33 MHz run'
  & $vvp $smoke8Vvp 2>&1 | Tee-Object -Append -FilePath $smoke8Log | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -ne 0) { throw "8.33 MHz smoke run failed; see $smoke8Log" }
  Write-Host 'PASS: smoke (8.33 MHz SoC / 25 MHz pixel)'

  $pagingSrc = $sources + @('sv/tb/tb_besm6_tang138k_paging.sv')
  $pagingVvp = Join-Path $logDir "paging-$stamp.vvp"
  $pagingLog = Join-Path $logDir "paging-$stamp.log"
  Write-Host '=== paging integration compile'
  $pagingCompile = & $iverilog -g2012 -s tb_besm6_tang138k_paging `
    -I sv/rtl -o $pagingVvp @pagingSrc 2>&1
  $pagingCompile | Tee-Object -FilePath $pagingLog | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "paging compile failed; see $pagingLog" }
  Write-Host '=== paging integration run'
  & $vvp $pagingVvp 2>&1 | Tee-Object -Append -FilePath $pagingLog | ForEach-Object { Write-Host $_ }
  if ($LASTEXITCODE -ne 0) { throw "paging run failed; see $pagingLog" }
  Write-Host 'PASS: paging integration'
}

if ($Yosys) {
  if (-not $yosysExe) {
    Write-Host 'BLOCKED: Yosys not found.'
    exit 127
  }
  $profileArgs = @{
    '32k'        = @('-G', 'MEM_PROFILE=0', '-G', 'MEM_128K_BACKEND=1')
    '64k'        = @('-G', 'MEM_PROFILE=1', '-G', 'MEM_128K_BACKEND=1')
    '128k-sram'  = @('-G', 'MEM_PROFILE=2', '-G', 'MEM_128K_BACKEND=1')
    '128k-ddr3'  = @('-G', 'MEM_PROFILE=2', '-G', 'MEM_128K_BACKEND=0')
  }
  foreach ($profile in $YosysProfiles) {
    if (-not $profileArgs.ContainsKey($profile)) {
      throw "unknown Yosys profile '$profile'"
    }
    $log = Join-Path $logDir "slang-$profile-$stamp.log"
    $extra = $profileArgs[$profile] -join ' '
    # --no-proc keeps the board-top pass to hierarchy/elaboration.  A full
    # proc + check -assert run over the whole hosted/media/SD top is extremely
    # memory-hungry; the core SoC check remains available in synth/complete.
    $script = "read_slang -j 1 --unroll-limit 16000 --single-unit --no-proc " +
              "-f fpga/tang138k/besm6_tang138k.f --top besm6_tang138k_top " +
              "$extra; hierarchy -check -top besm6_tang138k_top; stat"
    Write-Host "=== Yosys/Slang $profile (log $log)"
    & $yosysExe -Q -m slang -l $log -p $script 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Yosys $profile failed; see $log" }
    Write-Host "PASS: Yosys/Slang $profile (word-level hierarchy/check; no fit claim)"
  }
}

Write-Host 'ALL REQUESTED TANG CHECKS PASSED'
