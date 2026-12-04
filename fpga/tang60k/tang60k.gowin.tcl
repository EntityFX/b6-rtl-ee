# Gowin EDA project template for the Tang Mega 60K BESM-6 PL design.
#
# This is a TEMPLATE, not a signed-off project.  Gowin EDA is not installed in
# the development environment, so the commands below have not been executed and
# no fit, fmax, timing or bitstream claim follows from this file.
#
# The CST is tang60k_dock.cst: real Dock pin locations from Sipeed's 60K
# all-pin CST, but not fitted or board-tested here.  The old
# tang60k_placeholder.cst (fake pins) is no longer used by this template.
#
# The Dock oscillator on V22 is 50 MHz, while the top port is named
# clk_33m_i and CLK_HZ defaults to 33_000_000.  Either override
# CLK_HZ=50_000_000 (and fix the SD init divider) or insert a 50 -> 33 MHz
# PLL.  See docs/dock-pinout.md and tang60k.sdc.
#
# Usage (Gowin EDA Tcl console, from this directory):
#   source tang60k.gowin.tcl
#
# The 60K device has 118 BSRAM blocks (~2.12 Mbit).  Only the 32K main-memory
# profile fits; 64K and on-chip drum banks do not.  Drums need the SOM DDR3
# controller (vendor IP) and are not part of this build.

set DEVICE "GW5AT-LV60PG484A"
set MEM_PROFILE 0
set MEM_128K_BACKEND 1
set TOP "besm6_tang60k_top"

set_device $DEVICE
set_option -top_module $TOP
set_option -verilog_std sysv2017
set_option -output_base_name "besm6_tang60k"
set_option -use_sspi_as_gpio 0

set root [file normalize "../.."]
set fh [open [file join $root "fpga/tang60k/besm6_tang60k.f"] r]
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

add_file -type cst [file join $root "fpga/tang60k/tang60k_dock.cst"]
add_file -type sdc [file join $root "fpga/tang60k/tang60k.sdc"]

# If the optional HDMI wrapper is used, add its fragment instead of
# uncommenting the HDMI block in tang60k_dock.cst:
# add_file -type cst [file join $root "fpga/tang60k/tang60k_hdmi.cst"]

# Synthesis/place-and-route are intentionally not run here:
#   run syn
#   run pnr
#   run bitstream
#
# Before enabling them:
#   * review tang60k_dock.cst against the actual Dock revision (UART RX
#     V14 vs Y14, key polarity/inversion, CD/WP tie-offs);
#   * resolve the 50 MHz board clock vs the 33 MHz CLK_HZ default (see
#     tang60k.sdc and docs/dock-pinout.md);
#   * add the DDR3 drum controller IP/pin plan if drums are required.
puts "Tang 60K template loaded: $TOP on $DEVICE; 32K BSRAM only; dock pins are real but not board-tested."
