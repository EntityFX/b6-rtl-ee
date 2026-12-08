# Tang 138K measurement timing, 16.667 MHz SoC / 25.000 MHz pixel profile.
#
#   clk_50m = 50.000 MHz (20 ns)  -- Dock V22 oscillator
#   clk_pix = 25.000 MHz (40 ns)  -- 50/2 pixel clock (VGA timing unchanged)
#   clk_soc = 16.667 MHz (60 ns)  -- 50/3 SoC clock (SOC_CLK_DIV=3)
#
# Reached through the harness as `run_138k_full.ps1 -Profile 16m67`.  The
# recipe (besm6_tang138k_full_16m67.ys) elaborates the trimmed-I/O measurement
# top besm6_tang138k_full_meas_top with `-G SOC_CLK_DIV=3 -G CLK_HZ=16666666`;
# it does
# NOT compile the board wrapper besm6_tang138k_full_16m67_top (24-bit RGB/TMDS
# ports have no verified Dock CST).  The cell names below are therefore the
# measurement-top hierarchy (top -> dut = besm6_tang138k_top -> u_clock), one
# `dut` level less than tang138k_8m33.sdc (which has top -> dut -> dut).
#
# nextpnr-himbaechel's SDC parser supports only create_clock and
# set_false_path (create_generated_clock is unsupported and errors out), so
# each divided clock is declared as an independent primary clock on the divider
# register's Q pin.  The periods make the two domains unrelated; the CDC is the
# explicit toggle/bundled-data handshake, not a phase relationship.
#
# clk_50m targets the input-buffer output, not the top port: a create_clock on
# the port does not cross the IBUF, so the internal net stayed on the --freq
# fallback in the 8m33 board run (docs/tang138k-clocking.md).  The measurement
# top does not define BESM6_GOWIN_BUFG, so clk_soc is the fabric divider DFF.
#
# Cell names are snapshot-specific: re-synthesis/legalisation can rename the
# divider registers.  tools/check_sdc_pins.py must pass for the exact JSON
# before P&R; its failure is fatal, not a fallback to --freq.  This nextpnr
# supports only exact cell/pin names (no wildcards).

create_clock -name clk_50m -period 20.000 [get_pins {dut.clk_50m_i_IBUF_O/O}]
create_clock -name clk_pix -period  40.000 [get_pins {dut.u_clock.g_stub.pix_clk_q_DFF_Q/Q}]
create_clock -name clk_soc -period  60.000 [get_pins {dut.u_clock.g_stub.g_soc_div.soc_clk_q_DFF_Q/Q}]
