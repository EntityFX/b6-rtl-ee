# Tang 138K measurement timing, legacy 25 MHz SoC == pixel profile
# (SOC_CLK_DIV=2).  Both domains share the pix_clk_q divider, so one clock
# declaration covers them.  See tang138k_8m33.sdc for the create_clock-only
# rationale; create_generated_clock is unsupported by nextpnr-himbaechel.

create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]
create_clock -name clk_pix_soc -period 40.000 [get_pins {dut.dut.u_clock.g_stub.pix_clk_q_DFF_Q/Q}]
