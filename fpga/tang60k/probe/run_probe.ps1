# HDMI/TMDS OSS-flow probe (throw-away, GW5AT-60B)
#
# These are the exact commands used for docs/hdmi-oss-probe.md.  They are
# deliberately tiny and are NOT a board build.  Do not run them while a large
# synthesis job is using the host's RAM.
#
# Usage:
#   pwsh -NoProfile -File fpga/tang60k/probe/run_probe.ps1
#   pwsh -NoProfile -File fpga/tang60k/probe/run_probe.ps1 -Toolchain C:\tools\b6-toolchain\env.ps1

[CmdletBinding()]
param(
  [string]$Toolchain = 'C:\tools\b6-toolchain\env.ps1'
)

$ErrorActionPreference = 'Stop'
if (Test-Path -LiteralPath $Toolchain) {
  . $Toolchain | Out-Null
}

$here = $PSScriptRoot
Set-Location -LiteralPath $here

$dev = 'GW5AT-LV60PG484AC1/I0'
$chipdb = 'C:\tools\b6-toolchain\oss-cad-suite\share\nextpnr\himbaechel\gowin\chipdb-GW5AT-60B.bin'
# `family=GW5A` makes nextpnr look for chipdb-GW5A.bin.  Either omit the
# option (the device string is auto-detected) or use family=GW5AT-60B.
$family = 'GW5AT-60B'

# 1. Synthesize the two PLL probes and the two controls.
yosys -p "read_verilog -sv tmds_pll_probe.sv; synth_gowin -family gw5a -top tmds_pll_probe -json tmds_pll_probe.json"
yosys -p "read_verilog -sv tmds_pll_probe_tlvds.sv; synth_gowin -family gw5a -top tmds_pll_probe -json tmds_pll_probe_tlvds.json"
yosys -p "read_verilog -sv tmds_clk_probe.sv; synth_gowin -family gw5a -top tmds_clk_probe -json tmds_clk_probe.json"
yosys -p "read_verilog -sv tmds_clkonly_probe.sv; synth_gowin -family gw5a -top tmds_clkonly_probe -json tmds_clkonly_probe.json"

# 2. Pack-only succeeds: PLLA 1/3, IOLOGICO 1/306.
nextpnr-himbaechel --device $dev --chipdb $chipdb --json tmds_pll_probe.json `
  --vopt family=$family --vopt cst=tmds_probe.cst `
  --pack-only --write tmds_pll_packed.json -l tmds_pll_pack.log

# 3. Placement-only succeeds: PLL at X144Y37/PLL, OSER10 at X146Y25/IOLOGICAO.
nextpnr-himbaechel --device $dev --chipdb $chipdb --json tmds_pll_probe.json `
  --vopt family=$family --vopt cst=tmds_probe.cst `
  --no-route --write tmds_pll_placed.json -l tmds_pll_noroute.log

# 4. THE SMALLEST FAILING STEP: full route fails on clk_5x -> FCLKA.
nextpnr-himbaechel --device $dev --chipdb $chipdb --json tmds_pll_probe.json `
  --vopt family=$family --vopt cst=tmds_probe.cst `
  --write tmds_pll_routed.json -l tmds_pll_route.log

# 5. gowin_pack cannot consume an unrouted design (expected failure).
gowin_pack -d GW5AT-60B -o tmds_pll.fs tmds_pll_placed.json

# 6. Controls.
nextpnr-himbaechel --device $dev --chipdb $chipdb --json tmds_clk_probe.json `
  --vopt family=$family --vopt cst=tmds_clk_probe.cst `
  --write tmds_clk_routed.json -l tmds_clk_route.log

nextpnr-himbaechel --device $dev --chipdb $chipdb --json tmds_clkonly_probe.json `
  --vopt family=$family --vopt cst=tmds_clkonly_probe.cst `
  --write tmds_clkonly_routed.json -l tmds_clkonly_route.log
gowin_pack -d GW5AT-60B -o tmds_clkonly.fs tmds_clkonly_routed.json

Write-Host 'Probe complete.  Expect step 4 to fail at clk_5x -> FCLKA.'
Write-Host 'See docs/hdmi-oss-probe.md for the recorded logs and conclusion.'
