// VGA-only Tang board source list for `besm6_tang_vga_board`.
// Paths are relative to the repository root.  This is the shared Tang SoC
// plus the VGA-only board wrapper; the board top itself selects the compact
// (60B) or full (138K) video parameterisation.  The DDR3 bridge remains a
// documented integration placeholder, not a controller.
+incdir+sv/rtl

sv/rtl/common/besm6_pkg.sv
sv/rtl/video/besm6_video_pkg.sv
sv/rtl/cpu/besm6_decoder.sv
sv/rtl/cpu/besm6_alu.sv
sv/rtl/cpu/besm6_address_unit.sv
sv/rtl/cpu/besm6_memory_if.sv
sv/rtl/cpu/besm6_control.sv
sv/rtl/cpu/besm6_arch_regs.sv
sv/rtl/services/besm6_extracode.sv
sv/rtl/cpu/besm6_core.sv
sv/rtl/cpu/besm6_cpu_top.sv
sv/rtl/soc/besm6_boot_rom.sv
sv/rtl/soc/besm6_boot_copy.sv
sv/rtl/soc/besm6_bus.sv
sv/rtl/soc/besm6_mem_controller.sv
sv/rtl/soc/besm6_irq_ctrl.sv
sv/rtl/soc/besm6_supervisor.sv
sv/rtl/soc/besm6_mmu.sv
sv/rtl/soc/besm6_mmu_paged.sv
sv/rtl/services/besm6_math.sv
sv/rtl/services/besm6_print.sv
sv/rtl/services/besm6_media.sv
sv/rtl/soc/besm6_rtc.sv
sv/rtl/services/besm6_xc_wrapper.sv
sv/rtl/soc/besm6_periph_bridge.sv
sv/rtl/soc/besm6_uart.sv
sv/rtl/input/besm6_uart_key.sv
sv/rtl/input/besm6_ps2_rx.sv
sv/rtl/input/besm6_ui_keys.sv
sv/rtl/soc/besm6_timer.sv
sv/rtl/cpu/besm6_cpu_top_pipe.sv
sv/rtl/soc/besm6_soc_complete_top.sv

// Tang memory profiles and media.
sv/rtl/soc/besm6_mem_debug_mux.sv
sv/rtl/soc/besm6_mem_bsram.sv
sv/rtl/soc/besm6_mem_extsram.sv
sv/rtl/soc/besm6_mem_ddr3.sv
sv/rtl/soc/besm6_gowin_ddr3_word_bridge.sv
sv/rtl/storage/besm6_sd_spi.sv
sv/rtl/storage/besm6_sd_sector_buf.sv
sv/rtl/storage/besm6_media_sd_store.sv
sv/rtl/services/besm6_media_router.sv
sv/rtl/storage/besm6_drum_store.sv

// FAT/.JOB SD menu loader (SD_MENU=1 board path).
sv/rtl/storage/besm6_sd_arbiter.sv
sv/rtl/storage/besm6_fat_dir_reader.sv
sv/rtl/storage/besm6_fat_file_stream.sv
sv/rtl/storage/besm6_job_image_loader.sv
sv/rtl/storage/besm6_file_list.sv
sv/rtl/storage/besm6_dub_menu.sv
sv/rtl/storage/besm6_sd_loader_top.sv
sv/rtl/platform/besm6_tang_sd_menu.sv

// Text video/UI, keyboard and clock-domain crossing.
sv/rtl/video/besm6_font8x16.sv
sv/rtl/video/besm6_font5x10.sv
sv/rtl/video/besm6_video_text.sv
sv/rtl/video/besm6_tmds_encoder.sv
sv/rtl/video/besm6_hdmi_tx.sv
sv/rtl/common/besm6_cdc_char_fifo.sv
sv/rtl/common/besm6_cdc_word_fifo.sv
sv/rtl/common/besm6_cdc_bundle.sv
sv/rtl/soc/besm6_debug_mem.sv
sv/rtl/platform/besm6_tang_clock.sv
sv/rtl/input/besm6_tang_input.sv
sv/rtl/input/besm6_input_frontend.sv
sv/rtl/video/besm6_tang_video_ui.sv

sv/rtl/platform/besm6_tang138k_top.sv


sv/rtl/video/besm6_vga_444.sv
sv/rtl/video/besm6_tang_vga_video.sv
sv/rtl/platform/besm6_tang_vga_board.sv
