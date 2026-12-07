# run_66m_gowin.tcl -- Gowin EDA project template for the Tang Mega 138K
# BESM-6 full machine at 66.667 MHz (2x native), RGB666 LCD output.
#
# STATUS: TEMPLATE / UNVERIFIED.  Gowin EDA is not installed in the development
# environment.  These commands have not been executed, and no fit, fmax,
# timing, closure or bitstream claim follows from this file.  It is a starting
# point for a machine that has Gowin EDA (commercial >= 1.9.9 or educational
# >= 1.9.11.03 for GW5AST-138C).
#
# Chosen top / CST / SDC (see docs/vendor-gowin-66mhz.md):
#   top : besm6_tang138k_vga_board_66m_top   (66.667 MHz, PLL_IMPL=1)
#   cst : tang138k_dock_vga_rgb666.cst       (40 pins = 18 Dock + 22 RGB666)
#   sdc : tang138k_66m.sdc                   (15 ns SoC / 40 ns pixel)
#
# Why this top: it is the only 66 MHz wrapper whose 40-bit board boundary
# matches a committed, checkable CST (`tools/check_board_cst.py`).  The
# full_top 66 MHz wrapper exposes rgb_o[23:0]/tmds_*/ps2_* which no committed
# Dock CST covers.
#
# 66.667 MHz = 50 MHz * 4/3, so the integer divider stub cannot make it.  This
# build needs the generated vendor PLLA.  Until the seam in `besm6_tang_clock`
# is replaced with the generated wrapper, the clocks stay low (safe: no wrong
# frequency).  See `besm6_gowin_pll_66m_template.sv` for the port seam and the
# IP Core Generator settings (IDIV=2, MDIV=32, ODIV0=12, ODIV1=32).
#
# Usage (Gowin EDA Tcl console, from this directory):
#   source run_66m_gowin.tcl
#
# The synthesis/P&R/bitstream steps are intentionally commented out below.
# Uncomment them only after the PLLA wrapper is supplied and the pin list is
# reviewed against the actual board revision.

set DEVICE "GW5AST-LV138PG484A"
set TOP    "besm6_tang138k_vga_board_66m_top"

set_device $DEVICE
set_option -top_module $TOP
set_option -verilog_std sysv2017
set_option -output_base_name "besm6_tang138k_66m"
set_option -use_sspi_as_gpio 0

# Repository root: this script lives in fpga/tang138k/.
set root [file normalize "../.."]

# Add RTL in filelist order.  The filelist contains the 66 MHz wrapper
# (besm6_tang138k_vga_board_66m_top.sv) and every shared source.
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

# Board constraints: merged standard Dock + RGB666 LCD (do NOT also add
# tang138k_dock.cst or tang138k_dock_rgb666_lcd.cst -- the IO_LOCs would clash).
add_file -type cst [file join $root "fpga/tang138k/tang138k_dock_vga_rgb666.cst"]
add_file -type sdc [file join $root "fpga/tang138k/tang138k_66m.sdc"]

# Synthesis define for the PLL seam.  The exact Tcl spelling is Gowin-version
# dependent -- set the equivalent "Verilog Define" in the project options if
# `-define` is not accepted, and verify it in the synthesis log.  Without the
# define (and without the generated wrapper) the PLL_IMPL=1 branch ties the
# clocks low, which is the intended fail-safe state.
# set_option -define BESM6_GOWIN_PLL

# ---------------------------------------------------------------------------
# Synthesis / place & route / bitstream -- UNVERIFIED, run by hand.
#
#   run syn
#   run pnr
#   run bitstream
#
# Before running them:
#   * generate the PLLA IP (IDIV=2/MDIV=32/ODIV=12 and ODIV=32) and replace
#     the PLL_IMPL=1 seam in sv/rtl/platform/besm6_tang_clock.sv;
#   * define BESM6_GOWIN_PLL in the synthesis options;
#   * review tang138k_dock_vga_rgb666.cst (RGB666 side is a PROPOSAL derived
#     from Sipeed example balls; confirm the 40-pin FPC/panel pinout);
#   * review tang138k_dock.cst details (UART RX V14 vs Y14, key polarity,
#     SD card-detect tie-offs) against the actual Dock revision;
#   * confirm the SD/DDR3 seams if drums/disks on SD are required.
# ---------------------------------------------------------------------------

puts "Tang 138K 66.667 MHz template loaded: $TOP on $DEVICE; PLLA IP and pin review still required; UNVERIFIED."
