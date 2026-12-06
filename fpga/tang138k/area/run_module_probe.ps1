#requires -Version 7.0
<#
.SYNOPSIS
    Module-level area probe with the same Gowin mapped flow as the full machine.

.DESCRIPTION
    Generates a Yosys script from fpga/tang138k/besm6_tang138k_full_meas.ys,
    replacing the top and the read_slang argument list, then runs it and prints
    the final `stat` block.  Used for the 138K area/BSRAM matrix: video_text,
    video_ui, SD menu, print, media, etc.  Light enough to run outside the
    heavy-job lock (it never writes a bitstream and does not route).

.EXAMPLE
    pwsh -NoProfile -File fpga/tang138k/area/run_module_probe.ps1 `
      -Name video_ui_w1_c0 -Top besm6_tang_video_ui `
      -FileList fpga/tang138k/besm6_tang138k_full_meas.f `
      -Params '-G WIDE128=1 -G COMPACT_PAGES=0 -G MEM_WORDS=65536 -G MEM_ADDR_W=16'
#>
[CmdletBinding()]
param(
  [Parameter(Mandatory)] [string]$Name,
  [Parameter(Mandatory)] [string]$Top,
  [string]$FileList = 'fpga/tang138k/besm6_tang138k_full_meas.f',
  [string]$Params = '',
  [string]$OutDir = (Join-Path $env:TEMP 'opencode\area-probes'),
  [string]$Suite = 'C:\tools\b6-toolchain\oss-cad-suite',
  [switch]$KeepIopads
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
Set-Location -LiteralPath $repo
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$ys = Join-Path $OutDir "$Name.ys"
$log = Join-Path $OutDir "$Name.log"
$out = Join-Path $OutDir "$Name.stdout.txt"
$err = Join-Path $OutDir "$Name.stderr.txt"

$lines = Get-Content -LiteralPath 'fpga/tang138k/besm6_tang138k_full_meas.ys'
$slang = @(
  "read_slang --single-unit --unroll-limit 16000 -f $FileList --top $Top $Params",
  'read_verilog -specify -DTIMING=1 -lib +/gowin/cells_sim.v',
  'read_verilog -specify -DTIMING=1 -lib +/gowin/cells_xtra_gw5a.v'
)
$body = New-Object System.Collections.Generic.List[string]
$i = 0
while ($i -lt $lines.Count) {
  $l = $lines[$i]
  if ($l -match '^read_slang') {
    # Skip the multi-line read_slang block and the two Gowin library reads.
    while ($i -lt $lines.Count -and $lines[$i] -notmatch '^read_verilog -specify') { $i++ }
    foreach ($s in $slang) { $body.Add($s) }
    continue
  }
  if ($l -match '^hierarchy -check -top ') { $body.Add("hierarchy -check -top $Top"); $i++; continue }
  if (-not $KeepIopads -and $l -match '^iopadmap ') { $i++; continue }
  if ($l -match '^(tee|write_json|stat)\b') { $i++; continue }
  $body.Add($l)
  $i++
}
$body.Add('stat')
Set-Content -LiteralPath $ys -Value $body -Encoding ascii

$env:YOSYSHQ_ROOT = $Suite
$env:PATH = "$Suite\bin;$Suite\lib;$env:PATH"
$proc = Start-Process -FilePath (Join-Path $Suite 'bin\yosys.exe') `
  -ArgumentList @('-Q', '-m', 'slang', '-l', $log, '-s', $ys) `
  -PassThru -NoNewWindow -RedirectStandardOutput $out -RedirectStandardError $err
try { $proc.PriorityClass = [Diagnostics.ProcessPriorityClass]::BelowNormal } catch { }
$proc.WaitForExit()
if ($proc.ExitCode -ne 0) {
  Write-Host "FAILED exit=$($proc.ExitCode); see $log"
  Get-Content -LiteralPath $err -Tail 40 -ErrorAction SilentlyContinue
  exit $proc.ExitCode
}
Write-Host "=== $Name ($Top) ==="
# Print the last stat block.
$text = Get-Content -LiteralPath $out
$start = 0
for ($k = 0; $k -lt $text.Count; $k++) {
  if ($text[$k] -match '^=== design hierarchy ===' -or $text[$k] -match '^=== .* ===$') { $start = $k }
}
$text[$start..($text.Count - 1)] |
  Where-Object { $_ -match '^\s*\d+\s+\S+\s*$|^\s*Number of cells|^=== ' }
