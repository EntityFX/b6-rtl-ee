# Detect the EDA tools used by the CPU-only synthesis/lint baseline.
#
# Usage (from anywhere):
#   pwsh -NoProfile -File archive/synth/cpu/detect_tools.ps1
#   pwsh -NoProfile -File archive/synth/cpu/detect_tools.ps1 -Json
#
# This script only looks for existing installations.  It never installs or
# downloads anything.

[CmdletBinding()]
param(
  [switch]$Json
)

$ErrorActionPreference = 'SilentlyContinue'

$suiteRoot = Join-Path $env:TEMP 'opencode\oss-cad\oss-cad-suite'
if (Test-Path -LiteralPath (Join-Path $suiteRoot 'environment.ps1')) {
  $env:YOSYSHQ_ROOT = $suiteRoot
  $env:VERILATOR_ROOT = Join-Path $suiteRoot 'share\verilator'
  $env:PATH = "$suiteRoot\lib;$env:PATH"
}

function Resolve-Tool {
  param(
    [Parameter(Mandatory)][string]$Name,
    [string[]]$Fallbacks = @()
  )

  $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
    Select-Object -First 1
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
    (Join-Path $env:TEMP 'oss-cad-suite\bin\yosys.exe'),
    (Join-Path $suiteRoot 'bin\yosys.exe'),
    'C:\tools\oss-cad-suite\bin\yosys.exe',
    'C:\msys64\mingw64\bin\yosys.exe',
    'C:\Program Files\Yosys\bin\yosys.exe'
  )
  verilator = @(
    (Join-Path $env:TEMP 'oss-cad-suite\bin\verilator_bin.exe'),
    (Join-Path $suiteRoot 'bin\verilator_bin.exe'),
    (Join-Path $env:TEMP 'oss-cad-suite\bin\verilator.exe'),
    'C:\tools\oss-cad-suite\bin\verilator.exe',
    'C:\msys64\mingw64\bin\verilator.exe',
    'C:\Program Files\Verilator\bin\verilator.exe'
  )
  iverilog = @(
    $(if ($env:IVERILOG_BIN) { Join-Path $env:IVERILOG_BIN 'iverilog.exe' }),
    (Join-Path $env:TEMP 'iverilog-portable\app\bin\iverilog.exe'),
    'C:\iverilog\bin\iverilog.exe',
    'C:\Program Files\iverilog\bin\iverilog.exe'
  )
  sv2v = @(
    (Join-Path $env:TEMP 'opencode\sv2v\sv2v-Windows\sv2v.exe'),
    (Join-Path $env:USERPROFILE 'go\bin\sv2v.exe'),
    'C:\tools\sv2v\sv2v.exe',
    (Join-Path $env:TEMP 'sv2v\sv2v.exe')
  )
}

$versionArgs = @{
  yosys = @('-V')
  verilator = @('--version')
  iverilog = @('-V')
  sv2v = @('--version')
}

$rows = foreach ($name in @('yosys', 'verilator', 'iverilog', 'sv2v')) {
  $path = Resolve-Tool -Name $name -Fallbacks $fallbacks[$name]
  if ($path) {
    [pscustomobject]@{
      Tool = $name
      Status = 'available'
      Version = (Get-FirstLine -Exe $path -Arguments $versionArgs[$name])
      Path = $path
    }
  } else {
    [pscustomobject]@{
      Tool = $name
      Status = 'MISSING'
      Version = ''
      Path = ''
    }
  }
}

if ($Json) {
  $rows | ConvertTo-Json -Depth 3
  return
}

$rows | Format-Table Tool, Status, Version, Path -AutoSize -Wrap |
  Out-String -Width 220 |
  Write-Output
