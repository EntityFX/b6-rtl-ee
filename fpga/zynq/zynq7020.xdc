# Zynq-7020 BESM-6 profile -- board-agnostic XDC skeleton.
#
# This file constrains only the logic that is independent of a particular
# carrier board.  Pin locations and I/O standards MUST be supplied by the
# board-specific XDC; no package pins are invented here.  There is no Vivado
# run, no implementation, no timing closure and no bitstream in this
# repository, so no fmax is claimed.
#
# Clock names assume the block design exposes FCLK_CLK0 as `pl_clk` and the
# PS peripheral reset as active-low `pl_resetn` (see bd/zynq7020_bd.tcl).
# If the clock is internal to the block design, replace the create_clock
# source with the generated clock pin.

# 100 MHz placeholder for FCLK_CLK0.  Change the period if the BD uses a
# different FCLK frequency; this is a constraint input, not a measured result.
create_clock -period 10.000 -name pl_clk [get_ports pl_clk]

# Asynchronous PS reset: do not try to time it against pl_clk.
set_false_path -from [get_ports pl_resetn]

# PS interrupt input is level/async to the PL clock from the PS view.
set_false_path -to [get_ports pl_irq]

# ---------------------------------------------------------------------------
# UART (PL UART pins).  Board-specific mapping template only:
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports uart_tx]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports uart_rx]
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 128K profile external 48-bit word SRAM.  The top exposes the
# besm6_mem_extsram pin set; the board wrapper drives the physical inout DQ
# bus through IOBUFs.  Mapping template only -- fill in the carrier pins:
#
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_addr[*]]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_dq_o[*]]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_dq_i[*]]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_dq_oe]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_be_n[*]]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_cs_n]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_oe_n]
#   set_property -dict {PACKAGE_PIN <pin> IOSTANDARD LVCMOS33} [get_ports ext_sram_we_n]
#
# For 32K/64K BRAM profiles these pins are driven inactive and may be left
# unconstrained.
# ---------------------------------------------------------------------------

# The AXI interfaces are constrained by the block design / IP integrator.
# No additional AXI timing constraints are asserted here.
