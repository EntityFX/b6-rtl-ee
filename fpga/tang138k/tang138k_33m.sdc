# Tang 138K 33.333 MHz ("native" BESM-6) profile -- VENDOR PLLA ONLY.
#
# 33.333 MHz = 50 MHz * 16/24; it is not an integer division of the 50 MHz
# oscillator, so the portable stub cannot produce it.  This SDC is for the
# vendor Gowin EDA flow with a generated PLLA:
#
#   IDIV=2, MDIV=32, ODIV=24 -> CLKOUT0 33.333 MHz (SoC)
#   IDIV=2, MDIV=32, ODIV=32 -> CLKOUT1 25.000 MHz (pixel)
#
# The PLLA instance/pin names must match the generated IP; the names below are
# the conventional `pll/CLKOUT0` / `pll/CLKOUT1` placeholders.  This file is
# NOT used by the OSS nextpnr flow (apycula has no GW5AST-138C PLLA fuse map).
#
# Do not claim closure from this file: it records the intended constraints, not
# a routed/vendor timing result.

create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]

create_generated_clock -name clk_soc -source [get_ports {clk_50m_i}] \
  -divide_by 2 -multiply_by 32 [get_pins {pll/CLKOUT0}]
create_generated_clock -name clk_pix -source [get_ports {clk_50m_i}] \
  -divide_by 2 -multiply_by 32 [get_pins {pll/CLKOUT1}]

# Asynchronous board inputs / slow outputs (same policy as tang138k.sdc).
set_false_path -from [get_ports {dock_rst_n_i}]
set_false_path -from [get_ports {uart_rx_i key_i[*] ps2_clk_i ps2_data_i}]
set_false_path -to [get_ports {uart_tx_o sd_sclk_o sd_mosi_o sd_cs_n_o}]
set_false_path -to [get_ports {led_o[*]}]
set_false_path -to [get_ports {pclk_o hsync_o vsync_o de_o rgb_o[*]}]
set_false_path -to [get_ports {tmds_d_p_o[*] tmds_d_n_o[*] tmds_clk_p_o tmds_clk_n_o hpd_en_o}]
