# Tang Mega 138K Dock timing template (REAL board clock; still not signed off).
#
# Gowin EDA is not installed here; this file has not been timed and no fmax or
# timing-closure claim follows from it.
#
# BOARD CLOCK
#   The Dock oscillator on V22 is 50 MHz (Sipeed 138K examples name it
#   clk_50M; the shared NEO dockboard uses the same 50 MHz V22 source).
#   The SoC top port is named clk_33m_i and its CLK_HZ parameter defaults to
#   33_000_000.  This constraint matches the current board-driven 50 MHz.
#
# REQUIRED RTL/PARAMETER CHANGE (do not edit the RTL top here):
#   * Direct 50 MHz feed: override CLK_HZ=50_000_000 so the UART divider is
#     50e6/115200 = 434 (not 286).  The SD SPI init divider is a hard-coded
#     parameter DIV_INIT_HALF=41 (33 MHz -> 402 kHz); at 50 MHz it becomes
#     ~610 kHz, above the SD init limit.  Set DIV_INIT_HALF=62 or 63 and
#     plumb it through besm6_media_sd_store, or use the PLL option below.
#   * Preferred: insert a 50 -> 33.0 MHz PLL and feed its output to
#     clk_33m_i; keep CLK_HZ=33_000_000 and the SD divider at 41.  Then
#     constrain the 50 MHz input and the generated 33 MHz output, e.g.:
#       create_clock -name clk_50m -period 20.000 [get_ports {clk_50m_i}]
#       create_generated_clock -name clk_33m -source [get_ports {clk_50m_i}] \
#         -divide_by 50 -multiply_by 33 [get_pins {pll/CLKOUT0}]
#     (The exact PLL instance/pin names must match the generated IP.)
#
# The active constraint below assumes the top is driven directly by V22.

create_clock -name clk_50m -period 20.000 -waveform {0 10.000} [get_ports {clk_33m_i}]

# Reset is asynchronous and synchronised inside the top.
set_false_path -from [get_ports {rst_btn_i}]

# Board I/O is asynchronous to the PL clock.
set_false_path -from [get_ports {uart_rx_i}]
set_false_path -to   [get_ports {uart_tx_o}]
set_false_path -from [get_ports {sd_miso_i}]
set_false_path -to   [get_ports {sd_sclk_o sd_mosi_o sd_cs_n_o}]
set_false_path -to   [get_ports {led_o[*]}]

# Optional ports (uncomment only when the wrapper exposes them):
# set_false_path -from [get_ports {key_i[*] reset_key_i ps2_clk_i ps2_data_i}]
# set_false_path -to   [get_ports {tmds_d_p_o[*] tmds_clk_p_o hpd_en_o}]

# The DDR3 backend needs a generated DDR3 clock/PHY constraint set from the
# Gowin DDR3 Memory Controller IP.  The seam is left asynchronous here so this
# template does not pretend the DDR3 timing is closed.
