# Tang Mega 138K timing template (PLACEHOLDER).
#
# Gowin EDA is not installed here; this file has not been timed and no fmax or
# timing-closure claim follows from it.  Adjust for the actual board oscillator
# and the generated DDR3/SD clocking.

create_clock -name clk_33m -period 30.303 -waveform {0 15.1515} [get_ports {clk_33m_i}]

# Reset is asynchronous and synchronised inside the top.
set_false_path -from [get_ports {rst_btn_i}]

# Board I/O is asynchronous to the PL clock.
set_false_path -from [get_ports {uart_rx_i}]
set_false_path -to   [get_ports {uart_tx_o}]
set_false_path -from [get_ports {sd_miso_i}]
set_false_path -to   [get_ports {sd_sclk_o sd_mosi_o sd_cs_n_o}]
set_false_path -from [get_ports {sd_cd_n_i sd_wp_i}]
set_false_path -to   [get_ports {led_o[*]}]

# The 128K DDR3 backend needs a generated DDR3 clock/PHY constraint set from
# the Gowin DDR3 Memory Controller IP.  The seam is left asynchronous here so
# this template does not pretend the DDR3 timing is closed.
