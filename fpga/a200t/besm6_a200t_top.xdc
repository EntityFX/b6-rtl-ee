# besm6_a200t_top.xdc - PLACEHOLDER constraints for an Artix-7 XC7A200T board.
#
# !!! ALL PACKAGE_PIN VALUES BELOW ARE PLACEHOLDERS !!!
# They follow the common Nexys A7-200T pinout as a starting point, but this
# repository does not define a board, a schematics net, or a verified 33 MHz
# oscillator.  Replace every PACKAGE_PIN and confirm I/O bank voltage before
# building a bitstream.  No timing closure, fit or fmax is claimed.
#
# Clock: the RTL assumes a 33 MHz input clock directly on `clk` (no MMCM/PLL).
# If the board only provides 100 MHz, add a clocking primitive and update both
# this constraint and the UART divider parameters.

create_clock -name clk -period 30.303 [get_ports clk]
set_clock_uncertainty 0.500 [get_clocks clk]
set_input_delay  -clock clk 5.000 [get_ports {uart_rx_i sd_miso_i sd_cd_i flush_i rst_n_i}]
set_output_delay -clock clk 5.000 [get_ports {uart_tx_o console_tx_o sd_cs_o sd_clk_o sd_mosi_o led_o[*]}]

# Asynchronous board reset; the top synchronizes it before use.
set_false_path -from [get_ports rst_n_i]

# ---------------------------------------------------------------------------
# Clock / reset / controls (PLACEHOLDER pins)
# ---------------------------------------------------------------------------
set_property -dict {PACKAGE_PIN E3  IOSTANDARD LVCMOS33} [get_ports clk]
set_property -dict {PACKAGE_PIN C12 IOSTANDARD LVCMOS33} [get_ports rst_n_i]
set_property -dict {PACKAGE_PIN D9  IOSTANDARD LVCMOS33} [get_ports flush_i]

# ---------------------------------------------------------------------------
# UART (PLACEHOLDER pins).  console_tx_o carries the hosted *64/*71 stream and
# should normally go to the board USB-UART TX pin.  uart_tx_o is the SoC CSR
# UART and is left on a spare/debug pin here.
# ---------------------------------------------------------------------------
set_property -dict {PACKAGE_PIN D4  IOSTANDARD LVCMOS33} [get_ports console_tx_o]
set_property -dict {PACKAGE_PIN C4  IOSTANDARD LVCMOS33} [get_ports uart_rx_i]
set_property -dict {PACKAGE_PIN J15 IOSTANDARD LVCMOS33} [get_ports uart_tx_o]

# ---------------------------------------------------------------------------
# SD card, SPI mode (PLACEHOLDER pins)
#   sd_cs_o   -> DAT3/CS
#   sd_clk_o  -> CLK
#   sd_mosi_o -> CMD
#   sd_miso_i -> DAT0
#   sd_cd_i   -> card detect (active high by default; set SD_CD_INVERT=1 if the
#               board's detect switch is active low)
# ---------------------------------------------------------------------------
set_property -dict {PACKAGE_PIN D2  IOSTANDARD LVCMOS33} [get_ports sd_cs_o]
set_property -dict {PACKAGE_PIN B1  IOSTANDARD LVCMOS33} [get_ports sd_clk_o]
set_property -dict {PACKAGE_PIN C1  IOSTANDARD LVCMOS33} [get_ports sd_mosi_o]
set_property -dict {PACKAGE_PIN C2  IOSTANDARD LVCMOS33} [get_ports sd_miso_i]
set_property -dict {PACKAGE_PIN A1  IOSTANDARD LVCMOS33} [get_ports sd_cd_i]

# ---------------------------------------------------------------------------
# LEDs: [0] boot_done, [1] SD init ready, [2] error, [3] media cache dirty.
# ---------------------------------------------------------------------------
set_property -dict {PACKAGE_PIN H17 IOSTANDARD LVCMOS33} [get_ports {led_o[0]}]
set_property -dict {PACKAGE_PIN K15 IOSTANDARD LVCMOS33} [get_ports {led_o[1]}]
set_property -dict {PACKAGE_PIN J13 IOSTANDARD LVCMOS33} [get_ports {led_o[2]}]
set_property -dict {PACKAGE_PIN N14 IOSTANDARD LVCMOS33} [get_ports {led_o[3]}]
