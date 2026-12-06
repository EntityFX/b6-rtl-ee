// VGA-only Tang video path source list (simulation and module-level synthesis).
// Paths are relative to the repository root.  This list contains the text
// video core, keyboard/UART input, CDC glue, the 4-4-4 adapter and the
// VGA-only wrapper.  It does NOT contain the SoC or the board top.
+incdir+sv/rtl

sv/rtl/besm6_pkg.sv
sv/rtl/besm6_video_pkg.sv
sv/rtl/besm6_uart.sv
sv/rtl/besm6_font8x16.sv
sv/rtl/besm6_font5x10.sv
sv/rtl/besm6_video_text.sv
sv/rtl/besm6_ps2_rx.sv
sv/rtl/besm6_ui_keys.sv
sv/rtl/besm6_uart_key.sv
sv/rtl/besm6_cdc_char_fifo.sv
sv/rtl/besm6_cdc_word_fifo.sv
sv/rtl/besm6_cdc_bundle.sv
sv/rtl/besm6_debug_mem.sv
sv/rtl/besm6_mem_debug_mux.sv
sv/rtl/besm6_tang_clock.sv
sv/rtl/besm6_tang_input.sv
sv/rtl/besm6_tang_video_ui.sv
sv/rtl/besm6_vga_444.sv
sv/rtl/besm6_tang_vga_video.sv
