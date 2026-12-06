# Tang 138K measurement timing, 6.25 MHz SoC / 25.000 MHz pixel profile.
# See tang138k_8m33.sdc for the create_clock-only rationale.

create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]
create_clock -name clk_pix -period  40.000 [get_pins {dut.dut.u_clock.g_stub.pix_clk_q_DFF_Q/Q}]
create_clock -name clk_soc -period 160.000 [get_pins {dut.dut.u_clock.g_stub.g_soc_div.soc_clk_q_DFF_Q/Q}]
