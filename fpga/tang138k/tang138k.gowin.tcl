# Gowin EDA project template for the Tang Mega 138K BESM-6 PL design.
#
# This is a TEMPLATE, not a signed-off project.  Gowin EDA is not installed in
# the development environment, so the commands below have not been executed and
# no fit, fmax, timing or bitstream claim follows from this file.
#
# The CST is tang138k_dock.cst: real Dock pin locations from Sipeed's 138K
# all-pin CST, but not fitted or board-tested here.  The old
# tang138k_placeholder.cst (fake pins) is no longer used by this template.
#
# The Dock oscillator on V22 is 50 MHz.  The shared top generates its clocks
# with `besm6_tang_clock`: PLL_IMPL=0 uses integer dividers
# (clk_pix = 50/2 = 25 MHz, clk_soc = 50/SOC_CLK_DIV).  For the recommended
# first bitstream use the `besm6_tang138k_full_8m33_top` wrapper
# (SOC_CLK_DIV=6 -> 8.33 MHz SoC, 25 MHz pixel).  The intermediate 16.667 MHz
# profile is `besm6_tang138k_full_16m67_top` (SOC_CLK_DIV=3, no PLL).  The
# optional 20 MHz performance profile is
# `besm6_tang138k_full_20m_pll_top` (PLL_IMPL=1,
# IDIV=2/MDIV=32/ODIV=40 -> 20.000 MHz, 25.175 MHz pixel).  PLL_IMPL=1 uses
# the generated PLLA instead.  See docs/tang138k-clocking.md and tang138k.sdc.
#
# Usage (Gowin EDA Tcl console, from this directory):
#   source tang138k.gowin.tcl
#
# Select the memory profile with one of:
#   set MEM_PROFILE 0   ;# 32K B-SRAM (default)
#   set MEM_PROFILE 1   ;# 64K B-SRAM
#   set MEM_PROFILE 2   ;# 128K: external SRAM (default) or DDR3 seam

set DEVICE "GW5AST-LV138PG484A"
set MEM_PROFILE 0
set MEM_128K_BACKEND 1
set TOP "besm6_tang138k_top"

set_device $DEVICE
set_option -top_module $TOP
set_option -verilog_std sysv2017
set_option -output_base_name "besm6_tang138k"
set_option -use_sspi_as_gpio 0

# Add RTL in filelist order.  Paths are relative to the repository root, so run
# this script from the repository root (or prepend the correct root below).
set root [file normalize "../.."]
set fh [open [file join $root "fpga/tang138k/besm6_tang138k.f"] r]
while {[gets $fh line] >= 0} {
  set line [string trim $line]
  if {$line eq "" || [string match "//*" $line]} { continue }
  if {[string match "+incdir+*" $line]} {
    set inc [string range $line 8 end]
    set_option -include_path [file join $root $inc]
  } else {
    add_file -type verilog [file join $root $line]
  }
}
close $fh

add_file -type cst [file join $root "fpga/tang138k/tang138k_dock.cst"]
add_file -type sdc [file join $root "fpga/tang138k/tang138k.sdc"]

# If the optional HDMI wrapper is used, add its fragment instead of
# uncommenting the HDMI block in tang138k_dock.cst:
# add_file -type cst [file join $root "fpga/tang60k/tang60k_hdmi.cst"]

# Top-level parameter propagation.  If the Gowin project flow cannot pass
# module parameters, create a small wrapper module for the desired profile
# (see check_wrappers.sv) and set TOP to that wrapper.
# project set "MEM_PROFILE" $MEM_PROFILE
# project set "MEM_128K_BACKEND" $MEM_128K_BACKEND

# Synthesis/place-and-route are intentionally not run here:
#   run syn
#   run pnr
#   run bitstream
#
# Before enabling them:
#   * review tang138k_dock.cst against the actual Dock revision (UART RX
#     V14 vs Y14, key polarity/inversion, CD/WP tie-offs);
#   * set the clock profile: use `besm6_tang138k_full_8m33_top` for the
#     recommended 8.33 MHz SoC / 25 MHz pixel build (or set SOC_CLK_DIV and
#     CLK_HZ consistently; see docs/tang138k-clocking.md);
#   * generate the Gowin DDR3 Memory Controller IP and complete
#     besm6_gowin_ddr3_word_bridge.sv for the DDR3 backend;
#   * verify the SD SPI pin map and card-detect polarity.
puts "Tang 138K template loaded: $TOP on $DEVICE; dock pins are real but not board-tested; DDR3 IP still required."
