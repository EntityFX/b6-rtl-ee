# Tang 138K VGA/RGB666 BOARD-TOP timing, 8.333 MHz SoC / 25.000 MHz pixel.
#
# This is the BUFG-aware variant used by the 8m33_vga profile.  The board
# recipe defines BESM6_GOWIN_BUFG and drives the divided SoC clock through an
# explicit BUFG cell (the GW5AST-138C OSS chipdb exposes exactly one placeable
# global buffer).  The constraint must therefore name the BUFG output, not the
# fabric divider register, or nextpnr leaves clk_soc on the --freq fallback.
#
# nextpnr-himbaechel's SDC parser supports only create_clock and set_false_path
# (create_generated_clock is unsupported and errors out), so each divided clock
# is declared as an independent primary clock on its source pin.
#
# Cell names are for the flattened board top
# (besm6_tang138k_vga_board_top -> dut -> dut).  tools/check_sdc_pins.py must
# pass for the exact JSON before P&R; its failure is fatal, not a fallback to
# --freq.  This nextpnr supports only exact cell/pin names (no wildcards).
#
# clk_50m targets the input buffer output, not the top port: a create_clock on
# the port does not cross the IBUF, so the internal net stayed on --freq.

create_clock -name clk_50m -period 20.000 [get_pins {dut.dut.clk_50m_i_IBUF_O/O}]
create_clock -name clk_pix -period  40.000 [get_pins {dut.dut.u_clock.g_stub.pix_clk_q_DFF_Q/Q}]
create_clock -name clk_soc -period 120.000 [get_pins {dut.dut.u_clock.g_stub.g_soc_div.u_soc_bufg/O}]
