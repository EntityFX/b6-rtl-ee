# Tang 138K measurement timing, 8.333 MHz SoC / 25.000 MHz pixel profile.
#
# nextpnr-himbaechel's SDC parser supports only create_clock and
# set_false_path (create_generated_clock is unsupported and errors out), so
# each divided clock is declared as an independent primary clock on the divider
# register's Q pin.  The periods make the two domains unrelated; the CDC is the
# explicit toggle/bundled-data handshake, not a phase relationship.
#
# Cell names are for the flattened measurement top
# (besm6_tang138k_full_meas_8m33_top -> dut -> dut).  They are
# snapshot-specific: re-synthesis/legalisation can rename the divider
# registers.  tools/check_sdc_pins.py must pass for the exact JSON before P&R;
# its failure is fatal, not a fallback to --freq.  This nextpnr supports only
# exact cell/pin names (no wildcards).

create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]
create_clock -name clk_pix -period  40.000 [get_pins {dut.dut.u_clock.g_stub.pix_clk_q_DFF_Q/Q}]
create_clock -name clk_soc -period 120.000 [get_pins {dut.dut.u_clock.g_stub.g_soc_div.soc_clk_q_DFF_Q/Q}]
