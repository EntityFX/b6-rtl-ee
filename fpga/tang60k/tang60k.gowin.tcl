# Gowin EDA project template for the Tang Mega 60K BESM-6 PL design.
#
# This is a TEMPLATE, not a signed-off project.  Gowin EDA is not installed in
# the development environment, so the commands below have not been executed and
# no fit, fmax, timing or bitstream claim follows from this file.  Pin numbers
# in tang60k_placeholder.cst are placeholders; replace them from the Dock
# schematic/constraints before a real build.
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

add_file -type cst [file join $root "fpga/tang60k/tang60k_placeholder.cst"]
add_file -type sdc [file join $root "fpga/tang60k/tang60k.sdc"]

# Synthesis/place-and-route are intentionally not run here:
#   run syn
#   run pnr
#   run bitstream
#
# Before enabling them:
#   * replace every placeholder pin in tang60k_placeholder.cst;
#   * review the 33 MHz clock constraint and all generated clocks;
#   * add the DDR3 drum controller IP/pin plan if drums are required.
puts "Tang 60K template loaded: $TOP on $DEVICE; 32K BSRAM only; pins are placeholders."
