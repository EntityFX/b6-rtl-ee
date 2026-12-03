# OpenSTA script for the mapped BESM-6 core.
# Environment: LIBERTY, NETLIST, TOP.
read_liberty $::env(LIBERTY)
read_verilog $::env(NETLIST)
link_design $::env(TOP)

create_clock -name clk -period 30.303 [get_ports clk]
set inputs [remove_from_collection [all_inputs] [get_ports clk]]
set_input_delay 0 -clock clk $inputs
set_output_delay 0 -clock clk [all_outputs]

report_checks -path_delay max -digits 3
catch { report_worst_slack -max }
catch { report_tns }
catch { report_wns }
exit
