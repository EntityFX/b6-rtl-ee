# Detect the EDA tools used by the unified-SoC synthesis/lint/STA baseline.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File synth/complete/detect_tools.ps1
#   pwsh -NoProfile -File synth/complete/detect_tools.ps1 -Json
#
# This script only looks for existing installations.  It never installs or
# downloads anything.  The portable OSS CAD Suite used by this baseline lives
# under the user's TEMP directory (not system-wide).

[CmdletBinding()]
param(
  [switch]$Json
)

$ErrorActionPreference = 'SilentlyContinue'

# Make the portable OSS CAD Suite usable for `-V`/`--version` calls: its DLLs
# and data live next to bin/.  No system-wide change.
$suiteBin = Join-Path $env:TEMP 'oss-cad-suite\bin'
$tempCad  = 'C:\Users\sysadm\AppData\Local\Temp\opencode\oss-cad\oss-cad-suite\bin'
foreach ($candidate in @($suiteBin, $tempCad)) {
  $suiteRoot = Split-Path -Parent $candidate
  if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
    $env:YOSYSHQ_ROOT = $suiteRoot
    $env:VERILATOR_ROOT = Join-Path $suiteRoot 'share\verilator'
    # Only lib/ is added: it holds the suite DLLs, while keeping suite bin/
    # off PATH avoids shadowing the separately installed Icarus.
    $env:PATH = "$suiteRoot\lib;$env:PATH"
    break
  }
}

function Resolve-Tool {
  param(
    [Parameter(Mandatory)][string]$Name,
    [string[]]$Fallbacks = @()
  )

  $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
  # On Windows, prefer a real .exe: the OSS CAD Suite also ships a
  # Perl/sh wrapper named `verilator` without an extension that Get-Command
  # finds but PowerShell cannot execute.
  if ($cmd -and $cmd.Source -match '\.exe$') { return $cmd.Source }

  foreach ($candidate in $Fallbacks) {
    if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
      return (Resolve-Path -LiteralPath $candidate).Path
    }
  }
  return $null
}

function Get-FirstLine {
  param(
    [Parameter(Mandatory)][string]$Exe,
    [string[]]$Arguments
  )
  try {
    $output = & $Exe @Arguments 2>&1 | Out-String
    $line = ($output -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 1)
    if ($line) { return $line.Trim() }
  } catch {
    return $_.Exception.Message
  }
  return ''
}

$fallbacks = @{
  yosys = @(
    (Join-Path $suiteBin 'yosys.exe'),
    (Join-Path $tempCad 'yosys.exe'),
    'C:\tools\oss-cad-suite\bin\yosys.exe',
    'C:\msys64\mingw64\bin\yosys.exe',
    'C:\Program Files\Yosys\bin\yosys.exe'
  )
  verilator = @(
    (Join-Path $suiteBin 'verilator_bin.exe'),
    (Join-Path $tempCad 'verilator_bin.exe'),
    (Join-Path $suiteBin 'verilator.exe'),
    (Join-Path $tempCad 'verilator.exe'),
    'C:\tools\oss-cad-suite\bin\verilator.exe',
    'C:\msys64\mingw64\bin\verilator.exe',
    'C:\Program Files\Verilator\bin\verilator.exe'
  )
  sv2v = @(
    (Join-Path $suiteBin 'sv2v.exe'),
    (Join-Path $tempCad 'sv2v.exe'),
    'C:\Users\sysadm\AppData\Local\Temp\opencode\sv2v\sv2v-Windows\sv2v.exe',
    (Join-Path $env:USERPROFILE 'go\bin\sv2v.exe'),
    'C:\tools\sv2v\sv2v.exe',
    (Join-Path $env:TEMP 'sv2v\sv2v.exe')
  )
  sta = @(
    (Join-Path $suiteBin 'sta.exe'),
    (Join-Path $tempCad 'sta.exe'),
    'C:\tools\opensta\sta.exe',
    'C:\OpenSTA\sta.exe'
  )
  nextpnr = @(
    (Join-Path $suiteBin 'nextpnr-xilinx.exe'),
    (Join-Path $suiteBin 'nextpnr-ice40.exe'),
    (Join-Path $tempCad 'nextpnr-xilinx.exe'),
    (Join-Path $tempCad 'nextpnr-ice40.exe'),
    'C:\tools\oss-cad-suite\bin\nextpnr-xilinx.exe'
  )
  iverilog = @(
    $(if ($env:IVERILOG_BIN) { Join-Path $env:IVERILOG_BIN 'iverilog.exe' }),
    (Join-Path $env:TEMP 'iverilog-portable\app\bin\iverilog.exe'),
    'C:\iverilog\bin\iverilog.exe',
    'C:\Program Files\iverilog\bin\iverilog.exe'
  )
}

$versionArgs = @{
  yosys     = @('-V')
  verilator = @('--version')
  sv2v      = @('--version')
  sta       = @('-version')
  nextpnr   = @('--version')
  iverilog  = @('-V')
}

$rows = foreach ($name in @('yosys', 'verilator', 'sv2v', 'sta', 'nextpnr', 'iverilog')) {
  $path = Resolve-Tool -Name $name -Fallbacks $fallbacks[$name]
  if ($path) {
    [pscustomobject]@{
      Tool    = $name
      Status  = 'available'
      Version = (Get-FirstLine -Exe $path -Arguments $versionArgs[$name])
      Path    = $path
    }
  } else {
    [pscustomobject]@{
      Tool    = $name
      Status  = 'MISSING'
      Version = ''
      Path    = ''
    }
  }
}

if ($Json) {
  $rows | ConvertTo-Json -Depth 3
  return
}

$rows | Format-Table Tool, Status, Version, Path -AutoSize -Wrap |
  Out-String -Width 240 |
  Write-Output
