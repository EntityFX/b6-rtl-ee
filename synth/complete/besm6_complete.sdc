# Minimal single-clock SDC for besm6_soc_complete_top.
#
# STATUS: PLACEHOLDER CONSTRAINTS.  No target technology, board, package or
# clock source has been selected for this SoC.  The period, uncertainties and
# I/O delays below are explicit placeholders so an OpenSTA run can be
# reproduced; they are NOT a timing specification and no fmax may be claimed
# from them.  Replace every "PLACEHOLDER" value with board/technology data.
#
# The design has one clock input (`clk`) and one asynchronous reset input
# (`rst`).

# ---------------------------------------------------------------------------
# Clock
# ---------------------------------------------------------------------------
# PLACEHOLDER: 10.000 ns == 100 MHz.  No oscillator/board clock is defined.
create_clock -name clk -period 10.000 [get_ports clk]

# PLACEHOLDER: 0.250 ns (2.5% of the period) for jitter + skew; 0.100 ns transition.
set_clock_uncertainty 0.250 [get_clocks clk]
set_clock_transition  0.100 [get_clocks clk]

# ---------------------------------------------------------------------------
# Input / output delays (placeholders; external device timing is unknown)
# ---------------------------------------------------------------------------
# 20% of the period for both directions.  The clock port itself is excluded.
set non_clock_inputs [remove_from_collection [all_inputs] [get_ports clk]]
set_input_delay  2.000 -clock clk $non_clock_inputs
set_input_transition 0.100 $non_clock_inputs

set_output_delay 2.000 -clock clk [all_outputs]
set_load 0.010 [all_outputs]

# ---------------------------------------------------------------------------
# False paths
# ---------------------------------------------------------------------------
# `rst` is an asynchronous, level-sensitive reset. This RTL does not include
# a reset synchronizer and no board-level synchronizer has been established.
# The placeholder false path omits recovery/removal checks; it must not be
# treated as reset-domain signoff. This is the only false path declared.
set_false_path -from [get_ports rst]

# No other false paths are declared: UART pins, SRAM pins, IRQ inputs and
# debug/observability outputs are all treated as timed I/O.
