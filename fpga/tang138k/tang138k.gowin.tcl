# Gowin EDA project template for the Tang Mega 138K BESM-6 PL design.
#
# This is a TEMPLATE, not a signed-off project.  Gowin EDA is not installed in
# the development environment, so the commands below have not been executed and
# no fit, fmax, timing or bitstream claim follows from this file.  Pin numbers
# are placeholders; replace them from the Dock schematic/constraints before a
# real build.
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

add_file -type cst [file join $root "fpga/tang138k/tang138k_placeholder.cst"]
add_file -type sdc [file join $root "fpga/tang138k/tang138k.sdc"]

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
#   * replace every placeholder pin in tang138k_placeholder.cst;
#   * generate the Gowin DDR3 Memory Controller IP and complete
#     besm6_gowin_ddr3_word_bridge.sv for the DDR3 backend;
#   * verify the SD SPI pin map and card-detect polarity;
#   * review the 33 MHz clock constraint and all generated clocks.
puts "Tang 138K template loaded: $TOP on $DEVICE; pins and DDR3 IP are placeholders."
