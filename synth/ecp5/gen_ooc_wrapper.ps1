# Generate the ECP5 block-level timing harness for besm6_core_pipe.
#
# The bare core has 127 ports / 1672 port bits; an ECP5-85F CABGA381 package
# exposes only 205 user I/O, so nextpnr cannot place it as a pin-level design.
# The generated wrapper keeps the core unchanged and adds:
#   * clk/rst as the only top-level pins,
#   * a 64-bit LFSR driving every core input (no input is constant-folded),
#   * one keep-marked capture register per core output bit (all output cones
#     stay in the netlist).
# It measures block-internal register-to-register timing, not board I/O timing.
#
# Usage (from the repository root):
#   pwsh -NoProfile -File synth/ecp5/gen_ooc_wrapper.ps1
#
# The generated file is synth/ecp5/besm6_core_pipe_ooc.sv.

[CmdletBinding()]
param(
  [string]$CoreRtl = '',
  [string]$OutFile = ''
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $CoreRtl) { $CoreRtl = Join-Path $repoRoot 'sv/rtl/cpu/besm6_core_pipe.sv' }
if (-not $OutFile) { $OutFile = Join-Path $PSScriptRoot 'besm6_core_pipe_ooc.sv' }

$lines = Get-Content -LiteralPath $CoreRtl
$start = ($lines | Select-String '^module besm6_core_pipe\b' | Select-Object -First 1).LineNumber
if (-not $start) { throw "module besm6_core_pipe not found in $CoreRtl" }

# Collect the module header up to the closing ");".
$header = @()
for ($i = $start - 1; $i -lt $lines.Count; $i++) {
  $header += $lines[$i]
  if ($lines[$i] -match '^\s*\)\s*;') { break }
}

$ports = @()
foreach ($l in $header) {
  if ($l -match '^\s*(input|output)\s+logic\s*(?:\[([^\]]+)\])?\s*([A-Za-z_]\w*)\s*(?:=\s*[^,]+)?,?\s*$') {
    $ports += [pscustomobject]@{ Dir = $Matches[1]; Width = $Matches[2]; Name = $Matches[3] }
  }
}
if ($ports.Count -lt 100) { throw "unexpected port count $($ports.Count); header parse failed" }

$sb = [System.Text.StringBuilder]::new()
[void]$sb.AppendLine('// Auto-generated block-level timing harness for besm6_core_pipe (ECP5).')
[void]$sb.AppendLine('// Do not edit by hand; regenerate with synth/ecp5/gen_ooc_wrapper.ps1.')
[void]$sb.AppendLine('//')
[void]$sb.AppendLine('// Why: besm6_core_pipe exposes 1672 top-level port bits (127 ports) but an')
[void]$sb.AppendLine('// ECP5-85F CABGA381 package has only 205 user I/O. nextpnr therefore cannot')
[void]$sb.AppendLine('// place the bare core as a pin-level design.  This harness keeps the core')
[void]$sb.AppendLine('// unchanged inside a wrapper with only clk/rst pins: every core input is')
[void]$sb.AppendLine('// driven by a free-running LFSR (so no logic is constant-folded) and every')
[void]$sb.AppendLine('// core output is captured by a keep-marked register (so all output cones')
[void]$sb.AppendLine('// stay in the netlist).  It measures block-internal register-to-register')
[void]$sb.AppendLine('// timing, not board I/O timing.')
[void]$sb.AppendLine('')
[void]$sb.AppendLine('module besm6_core_pipe_ooc (')
[void]$sb.AppendLine('  input logic clk,')
[void]$sb.AppendLine('  input logic rst')
[void]$sb.AppendLine(');')
[void]$sb.AppendLine('  localparam int ADDR_W = 15;')
[void]$sb.AppendLine('  localparam int WORD_W = 48;')
[void]$sb.AppendLine('  localparam int CNT_W  = 3;')
[void]$sb.AppendLine('')
[void]$sb.AppendLine('  logic [63:0] lfsr;')
[void]$sb.AppendLine('  always_ff @(posedge clk) begin')
[void]$sb.AppendLine("    if (rst) lfsr <= 64'h0123456789ABCDEF;")
[void]$sb.AppendLine('    else     lfsr <= {lfsr[62:0], lfsr[63] ^ lfsr[62] ^ lfsr[60] ^ lfsr[59]};')
[void]$sb.AppendLine('  end')
[void]$sb.AppendLine('')

$i = 0
foreach ($p in $ports) {
  if ($p.Name -in @('clk', 'rst')) { continue }
  $wid = if ($p.Width) { "[$($p.Width)]" } else { '' }
  $k = ($i * 11) % 64
  $i++
  if ($p.Dir -eq 'input') {
    [void]$sb.AppendLine("  logic $wid $($p.Name);")
    [void]$sb.AppendLine("  assign $($p.Name) = ({lfsr, lfsr} >> $k);")
  } else {
    [void]$sb.AppendLine("  (* keep *) logic $wid $($p.Name);")
    [void]$sb.AppendLine("  (* keep *) logic $wid cap_$($p.Name);")
  }
}

[void]$sb.AppendLine('')
[void]$sb.AppendLine('  (* keep *) besm6_core_pipe u_core (')
[void]$sb.AppendLine('    .clk(clk),')
[void]$sb.AppendLine('    .rst(rst)')
foreach ($p in $ports) {
  if ($p.Name -in @('clk', 'rst')) { continue }
  [void]$sb.AppendLine("    ,.$($p.Name)($($p.Name))")
}
[void]$sb.AppendLine('  );')
[void]$sb.AppendLine('')
[void]$sb.AppendLine('  always_ff @(posedge clk) begin')
[void]$sb.AppendLine('    if (rst) begin')
foreach ($p in $ports) {
  if ($p.Dir -eq 'output') { [void]$sb.AppendLine("      cap_$($p.Name) <= '0;") }
}
[void]$sb.AppendLine('    end else begin')
foreach ($p in $ports) {
  if ($p.Dir -eq 'output') { [void]$sb.AppendLine("      cap_$($p.Name) <= $($p.Name);") }
}
[void]$sb.AppendLine('    end')
[void]$sb.AppendLine('  end')
[void]$sb.AppendLine('')
[void]$sb.AppendLine('endmodule')

[System.IO.File]::WriteAllText($OutFile, $sb.ToString())
Write-Host "Wrote $OutFile ($($ports.Count) core ports)"
