# Tang 138K 66.667 MHz ("2x native" BESM-6) profile -- VENDOR PLLA ONLY.
#
# 66.667 MHz = 50 MHz * 4/3; not an integer division of the 50 MHz oscillator,
# so the portable stub cannot produce it.  Vendor Gowin EDA with a generated
# PLLA:
#
#   IDIV=2, MDIV=32, ODIV=12 -> CLKOUT0 66.667 MHz (SoC)
#   IDIV=2, MDIV=32, ODIV=32 -> CLKOUT1 25.000 MHz (pixel)
#
# The PLLA instance/pin names must match the generated IP; `pll/CLKOUT0` and
# `pll/CLKOUT1` are placeholders.  NOT used by the OSS nextpnr flow (apycula
# has no GW5AST-138C PLLA fuse map).
#
# Do not claim closure from this file: it records intended constraints, not a
# routed/vendor timing result.  See docs/roadmap-33mhz.md and
# docs/domain-split-66mhz.md.

create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]

create_generated_clock -name clk_soc -source [get_ports {clk_50m_i}] \
  -divide_by 2 -multiply_by 32 [get_pins {pll/CLKOUT0}]
create_generated_clock -name clk_pix -source [get_ports {clk_50m_i}] \
  -divide_by 2 -multiply_by 32 [get_pins {pll/CLKOUT1}]

# Target period: 15.000 ns (66.667 MHz) for clk_soc; clk_pix is 40 ns.
# The generated-clock settings above let the tool derive the periods from the
# input clock; adjust the -multiply_by/-divide_by pair if the generated PLLA
# reports a different ratio.

# Asynchronous board inputs / slow outputs (same policy as tang138k.sdc).
set_false_path -from [get_ports {dock_rst_n_i}]
set_false_path -from [get_ports {uart_rx_i key_i[*] ps2_clk_i ps2_data_i}]
set_false_path -to [get_ports {uart_tx_o sd_sclk_o sd_mosi_o sd_cs_n_o}]
set_false_path -to [get_ports {led_o[*]}]
set_false_path -to [get_ports {pclk_o hsync_o vsync_o de_o rgb_o[*]}]
set_false_path -to [get_ports {tmds_d_p_o[*] tmds_d_n_o[*] tmds_clk_p_o tmds_clk_n_o hpd_en_o}]
