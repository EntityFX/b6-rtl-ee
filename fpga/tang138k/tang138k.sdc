# Tang Mega 138K Dock timing template (REAL board clock; still not signed off).
#
# Gowin EDA is not installed here; this file has not been timed and no fmax or
# timing-closure claim follows from it.
#
# BOARD CLOCK
#   The Dock oscillator on V22 is 50 MHz.  The top port is clk_50m_i and the
#   internal besm6_tang_clock wrapper generates the SoC and pixel clocks.
#
# PLL_IMPL=0 (default, OSS-buildable stub)
#   50 MHz / 2 = 25 MHz for both clk_soc and clk_pix.  This is not a PLL and
#   not a monitor-certified VGA clock; see docs/tang-video-ui.md.
#
# PLL_IMPL=1 (Gowin EDA)
#   Replace the stub branch with the generated PLLA wrapper.  Suggested
#   50 -> 33 MHz settings (verify in the Gowin IP Core Generator):
#     IDIV=2, MDIV=33, ODIV=25 -> 33.0 MHz
#   The pixel PLL needs 25.175 MHz, and 125.875 MHz if the TMDS PHY is used.
#   The exact instance/pin names must match the generated IP, e.g.:
#     create_generated_clock -name clk_soc -source [get_ports {clk_50m_i}] \
#       -divide_by 50 -multiply_by 33 [get_pins {pll/CLKOUT0}]
#     create_generated_clock -name clk_pix -source [get_ports {clk_50m_i}] \
#       -divide_by 200 -multiply_by 1007 [get_pins {pll/CLKOUT1}]
#
# The active constraints below cover the 50 MHz input and the current stub.

create_clock -name clk_50m -period 20.000 -waveform {0 10.000} [get_ports {clk_50m_i}]

# Stub generated clocks (PLL_IMPL=0).  Comment out for a real PLL and use the
# generated-clock form above.
create_generated_clock -name clk_soc_stub -source [get_ports {clk_50m_i}] \
  -divide_by 2 [get_pins {u_clock/div2_q}]
create_generated_clock -name clk_pix_stub -source [get_ports {clk_50m_i}] \
  -divide_by 2 [get_pins {u_clock/div2_q}]

# Reset and keyboard/PS2 inputs are asynchronous and synchronised inside the
# top or the keyboard blocks.
set_false_path -from [get_ports {dock_rst_n_i}]
set_false_path -from [get_ports {uart_rx_i key_i[*] ps2_clk_i ps2_data_i}]

# Board outputs.
set_false_path -to [get_ports {uart_tx_o sd_sclk_o sd_mosi_o sd_cs_n_o}]
set_false_path -to [get_ports {led_o[*]}]
set_false_path -to [get_ports {pclk_o hsync_o vsync_o de_o rgb_o[*]}]
set_false_path -to [get_ports {tmds_d_p_o[*] tmds_d_n_o[*] tmds_clk_p_o tmds_clk_n_o hpd_en_o}]

# Optional external-SRAM / DDR3 pins are not part of the default 32K profile.
# Add generated DDR3 clock/PHY constraints only after the Gowin DDR3 IP is
# generated; this template does not pretend the DDR3 timing is closed.
