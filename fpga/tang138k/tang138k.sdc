# Tang Mega 138K Dock timing template (REAL board clock; still not signed off).
#
# Gowin EDA is not installed here; this file has not been timed and no fmax or
# timing-closure claim follows from it.
#
# BOARD CLOCK
#   The Dock oscillator on V22 is 50 MHz.  The top port is clk_50m_i and the
#   internal besm6_tang_clock wrapper generates the SoC and pixel clocks.
#
# PLL_IMPL=0 (default, OSS-buildable integer dividers)
#   clk_pix = 50 MHz / 2        = 25.000 MHz   (always)
#   clk_soc = 50 MHz / SOC_CLK_DIV
#
#   Profile table (see docs/tang138k-clocking.md):
#     SOC_CLK_DIV=2 -> 25.000 MHz   legacy stub (clk_soc == clk_pix)
#     SOC_CLK_DIV=3 -> 16.667 MHz   intermediate (60 ns, no PLL)
#     SOC_CLK_DIV=4 -> 12.500 MHz
#     SOC_CLK_DIV=5 -> 10.000 MHz
#     SOC_CLK_DIV=6 ->  8.333 MHz   recommended first-bitstream profile
#
#   The generated-clock lines below match the DEFAULT profile (div 2).  For a
#   lower SoC clock change `-divide_by` on clk_soc_stub to SOC_CLK_DIV and use
#   the g_soc_div pin.  Examples:
#     # 16.667 MHz intermediate profile:
#     create_generated_clock -name clk_soc_stub -source [get_ports {clk_50m_i}] \
#       -divide_by 3 [get_pins {u_clock/g_soc_div.soc_clk_q}]
#     # recommended 8.33 MHz profile:
#     create_generated_clock -name clk_soc_stub -source [get_ports {clk_50m_i}] \
#       -divide_by 6 [get_pins {u_clock/g_soc_div.soc_clk_q}]
#
# PLL_IMPL=1 (Gowin EDA)
#   Replace the stub branch with the generated PLLA wrapper.  Suggested
#   50 -> 33 MHz settings (verify in the Gowin IP Core Generator):
#     IDIV=2, MDIV=33, ODIV=25 -> 33.0 MHz
#   Optional 20 MHz performance profile (exact SoC output):
#     IDIV=2, MDIV=32, ODIV=40 -> 20.000 MHz (VCO 800 MHz)
#   The pixel PLL needs 25.175 MHz, and 125.875 MHz if the TMDS PHY is used.
#   The exact instance/pin names must match the generated IP, e.g.:
#     create_generated_clock -name clk_soc -source [get_ports {clk_50m_i}] \
#       -divide_by 50 -multiply_by 33 [get_pins {pll/CLKOUT0}]
#     # 20 MHz profile: -divide_by 5 -multiply_by 2
#     create_generated_clock -name clk_pix -source [get_ports {clk_50m_i}] \
#       -divide_by 200 -multiply_by 1007 [get_pins {pll/CLKOUT1}]
#
# The active constraints below cover the 50 MHz input and the default stub.

create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]

# Stub generated clocks (PLL_IMPL=0, SOC_CLK_DIV=2).  Replace the clk_soc line
# for another divider as shown above.  At div 2 both domains share pix_clk_q.
create_generated_clock -name clk_soc_stub -source [get_ports {clk_50m_i}] \
  -divide_by 2 [get_pins {u_clock/pix_clk_q}]
create_generated_clock -name clk_pix_stub -source [get_ports {clk_50m_i}] \
  -divide_by 2 [get_pins {u_clock/pix_clk_q}]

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
