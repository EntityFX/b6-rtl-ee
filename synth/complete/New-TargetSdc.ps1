# Fill the target SDC template from a target manifest.
#
# Usage:
#   pwsh -NoProfile -File synth/complete/New-TargetSdc.ps1 `
#     -TargetSpec synth/complete/targets/my-target.json
#
# This script never invents timing values.  Every token must come from a
# non-empty manifest field; otherwise it reports BLOCKED and exits 127.
# It writes a generated file only after all checks pass.

[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$TargetSpec,
  [string]$Template = 'synth/complete/constraints/besm6_soc_complete.sdc.in',
  [string]$OutFile = '',
  [switch]$Force
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $root

function Resolve-RepoPath {
  param([string]$Path)
  if ([string]::IsNullOrWhiteSpace($Path)) { return $null }
  if ([IO.Path]::IsPathRooted($Path)) { return $Path }
  return (Join-Path $root $Path)
}

function Test-Blank {
  param($Value)
  return ($null -eq $Value) -or ($Value -is [string] -and [string]::IsNullOrWhiteSpace($Value))
}

function Format-Num {
  param([double]$Value)
  return $Value.ToString('0.###', [Globalization.CultureInfo]::InvariantCulture)
}

$specPath = Resolve-RepoPath $TargetSpec
if (-not (Test-Path -LiteralPath $specPath -PathType Leaf)) {
  Write-Host 'RESULT: BLOCKED'
  Write-Host "MISSING: target manifest not found: $specPath"
  exit 127
}

$templatePath = Resolve-RepoPath $Template
if (-not (Test-Path -LiteralPath $templatePath -PathType Leaf)) {
  Write-Host 'RESULT: BLOCKED'
  Write-Host "MISSING: SDC template not found: $templatePath"
  exit 127
}

try {
  $spec = Get-Content -LiteralPath $specPath -Raw | ConvertFrom-Json
} catch {
  Write-Host 'RESULT: BLOCKED'
  Write-Host "MISSING: target manifest is not valid JSON: $($_.Exception.Message)"
  exit 127
}

$missing = [System.Collections.Generic.List[string]]::new()

function Require-Field {
  param([string]$Name, $Value)
  if (Test-Blank $Value) { $missing.Add($Name) }
}

function Require-Positive {
  param([string]$Name, $Value)
  if (Test-Blank $Value) {
    $missing.Add("$Name (> 0)")
    return
  }
  $number = 0.0
  if (-not [double]::TryParse([string]$Value, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$number) -or $number -le 0) {
    $missing.Add("$Name (numeric > 0)")
  }
}

function Require-NonNegative {
  param([string]$Name, $Value)
  if (Test-Blank $Value) {
    $missing.Add("$Name (>= 0)")
    return
  }
  $number = 0.0
  if (-not [double]::TryParse([string]$Value, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$number) -or $number -lt 0) {
    $missing.Add("$Name (numeric >= 0)")
  }
}

Require-Field 'targetName' $spec.targetName
Require-Field 'constraints.clockName' $spec.constraints.clockName
Require-Field 'constraints.clockSource' $spec.constraints.clockSource
Require-Field 'constraints.resetPort' $spec.constraints.resetPort
Require-Field 'constraints.resetStyle' $spec.constraints.resetStyle
Require-Field 'constraints.resetSynchronizer' $spec.constraints.resetSynchronizer
Require-Positive 'constraints.clockPeriodNs' $spec.constraints.clockPeriodNs
Require-NonNegative 'constraints.clockUncertaintyNs' $spec.constraints.clockUncertaintyNs
Require-Positive 'constraints.clockTransitionNs' $spec.constraints.clockTransitionNs
Require-NonNegative 'constraints.inputDelayNs' $spec.constraints.inputDelayNs
Require-NonNegative 'constraints.outputDelayNs' $spec.constraints.outputDelayNs
Require-Positive 'constraints.inputTransitionNs' $spec.constraints.inputTransitionNs
Require-Positive 'constraints.outputLoadPf' $spec.constraints.outputLoadPf

if (($null -eq $spec.constraints.resetFalsePath) -or ($spec.constraints.resetFalsePath -isnot [bool])) {
  $missing.Add('constraints.resetFalsePath (boolean true/false)')
}
if ($spec.constraints.resetFalsePath -eq $true -and $spec.constraints.resetStyle -notmatch '(?i)^async') {
  $missing.Add('constraints.resetFalsePath (true requires resetStyle=async)')
}

# Do not generate a file that still contains an unresolved token.
$templateText = Get-Content -LiteralPath $templatePath -Raw

if ($missing.Count -gt 0) {
  Write-Host 'RESULT: BLOCKED'
  Write-Host "Manifest: $specPath"
  foreach ($item in $missing) { Write-Host "MISSING: $item" }
  Write-Host 'No SDC generated.  No timing claim.'
  exit 127
}

$resetPort = [string]$spec.constraints.resetPort
$resetStyle = [string]$spec.constraints.resetStyle
$resetSync = [string]$spec.constraints.resetSynchronizer
$resetFalsePath = [bool]$spec.constraints.resetFalsePath
if ($resetFalsePath) {
  $resetDirective = "set_false_path -from [get_ports $resetPort]"
  $resetComment = "False path declared for asynchronous reset '$resetPort'. Synchronizer: $resetSync"
} else {
  $resetDirective = '# Reset is timed; no false path declared.'
  $resetComment = "Reset '$resetPort' is timed ($resetStyle). Synchronizer/strategy: $resetSync"
}

$values = [ordered]@{
  '@TARGET_NAME@'           = [string]$spec.targetName
  '@CLOCK_NAME@'            = [string]$spec.constraints.clockName
  '@CLOCK_SOURCE@'          = [string]$spec.constraints.clockSource
  '@CLOCK_PERIOD_NS@'       = Format-Num ([double]$spec.constraints.clockPeriodNs)
  '@CLOCK_UNCERTAINTY_NS@'  = Format-Num ([double]$spec.constraints.clockUncertaintyNs)
  '@CLOCK_TRANSITION_NS@'   = Format-Num ([double]$spec.constraints.clockTransitionNs)
  '@INPUT_DELAY_NS@'        = Format-Num ([double]$spec.constraints.inputDelayNs)
  '@OUTPUT_DELAY_NS@'       = Format-Num ([double]$spec.constraints.outputDelayNs)
  '@INPUT_TRANSITION_NS@'   = Format-Num ([double]$spec.constraints.inputTransitionNs)
  '@OUTPUT_LOAD_PF@'        = Format-Num ([double]$spec.constraints.outputLoadPf)
  '@RESET_PORT@'            = $resetPort
  '@RESET_STYLE@'           = $resetStyle
  '@RESET_COMMENT@'         = $resetComment
  '@RESET_DIRECTIVE@'       = $resetDirective
}

$absent = @($values.Keys | Where-Object { -not $templateText.Contains($_) })
if ($absent.Count -gt 0) {
  Write-Host 'RESULT: BLOCKED'
  Write-Host "MISSING: template lacks required tokens: $($absent -join ', ')"
  Write-Host 'No SDC generated.  No timing claim.'
  exit 127
}

$text = $templateText
foreach ($key in $values.Keys) {
  $text = $text.Replace($key, [string]$values[$key])
}

$leftover = [regex]::Matches($text, '@[A-Z0-9_]+@') | ForEach-Object { $_.Value } | Sort-Object -Unique
if ($leftover) {
  Write-Host 'RESULT: BLOCKED'
  Write-Host "MISSING: template tokens without manifest values: $($leftover -join ', ')"
  Write-Host 'No SDC generated.  No timing claim.'
  exit 127
}

if ([string]::IsNullOrWhiteSpace($OutFile)) {
  $safeName = ([string]$spec.targetName) -replace '[^A-Za-z0-9._-]', '_'
  $OutFile = "synth/complete/constraints/generated/$safeName.sdc"
}
$outPath = Resolve-RepoPath $OutFile
if ((Test-Path -LiteralPath $outPath -PathType Leaf) -and -not $Force) {
  Write-Host 'RESULT: BLOCKED'
  Write-Host "MISSING: output exists (pass -Force to replace): $outPath"
  exit 127
}
$outDir = Split-Path -Parent $outPath
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
[IO.File]::WriteAllText($outPath, $text, [Text.UTF8Encoding]::new($false))

Write-Host 'RESULT: SDC generated'
Write-Host "Manifest: $specPath"
Write-Host "Template: $templatePath"
Write-Host "SDC: $outPath"
Write-Host 'This SDC is an STA input, not a timing result.'
exit 0
