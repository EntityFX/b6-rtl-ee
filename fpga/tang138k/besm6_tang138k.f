// Tang Mega 138K PL source list for besm6_tang138k_top.
// Paths are relative to the repository root.  The DDR3 bridge is a documented
// integration placeholder, not a vendor memory controller.
+incdir+sv/rtl

sv/rtl/besm6_pkg.sv
sv/rtl/besm6_video_pkg.sv
sv/rtl/besm6_decoder.sv
sv/rtl/besm6_alu.sv
sv/rtl/besm6_address_unit.sv
sv/rtl/besm6_memory_if.sv
sv/rtl/besm6_control.sv
sv/rtl/besm6_arch_regs.sv
sv/rtl/besm6_extracode.sv
sv/rtl/besm6_core.sv
sv/rtl/besm6_cpu_top.sv
sv/rtl/besm6_boot_rom.sv
sv/rtl/besm6_boot_copy.sv
sv/rtl/besm6_bus.sv
sv/rtl/besm6_mem_controller.sv
sv/rtl/besm6_irq_ctrl.sv
sv/rtl/besm6_supervisor.sv
sv/rtl/besm6_mmu.sv
sv/rtl/besm6_mmu_paged.sv
sv/rtl/besm6_math.sv
sv/rtl/besm6_print.sv
sv/rtl/besm6_media.sv
sv/rtl/besm6_rtc.sv
sv/rtl/besm6_xc_wrapper.sv
sv/rtl/besm6_periph_bridge.sv
sv/rtl/besm6_uart.sv
sv/rtl/besm6_uart_key.sv
sv/rtl/besm6_ps2_rx.sv
sv/rtl/besm6_ui_keys.sv
sv/rtl/besm6_timer.sv
sv/rtl/besm6_cpu_top_pipe.sv
sv/rtl/besm6_soc_complete_top.sv

// Tang memory profiles and media.
sv/rtl/besm6_mem_debug_mux.sv
sv/rtl/besm6_mem_bsram.sv
sv/rtl/besm6_mem_extsram.sv
sv/rtl/besm6_mem_ddr3.sv
sv/rtl/besm6_gowin_ddr3_word_bridge.sv
sv/rtl/besm6_sd_spi.sv
sv/rtl/besm6_sd_sector_buf.sv
sv/rtl/besm6_media_sd_store.sv
sv/rtl/besm6_media_router.sv
sv/rtl/besm6_drum_store.sv

// FAT/.JOB SD menu loader (SD_MENU=1 board path).
sv/rtl/besm6_sd_arbiter.sv
sv/rtl/besm6_fat_dir_reader.sv
sv/rtl/besm6_fat_file_stream.sv
sv/rtl/besm6_job_image_loader.sv
sv/rtl/besm6_file_list.sv
sv/rtl/besm6_dub_menu.sv
sv/rtl/besm6_sd_loader_top.sv
sv/rtl/besm6_tang_sd_menu.sv

// Text video/UI, keyboard and clock-domain crossing.
sv/rtl/besm6_font8x16.sv
sv/rtl/besm6_font5x10.sv
sv/rtl/besm6_video_text.sv
sv/rtl/besm6_tmds_encoder.sv
sv/rtl/besm6_hdmi_tx.sv
sv/rtl/besm6_cdc_char_fifo.sv
sv/rtl/besm6_cdc_word_fifo.sv
sv/rtl/besm6_cdc_bundle.sv
sv/rtl/besm6_debug_mem.sv
sv/rtl/besm6_tang_clock.sv
sv/rtl/besm6_tang_input.sv
sv/rtl/besm6_tang_video_ui.sv

sv/rtl/besm6_tang138k_top.sv

// 138K full-machine board wrapper (MEM_PROFILE=1, SD_MENU=1, full services).
fpga/tang138k/besm6_tang138k_full_top.sv
// 138K VGA board top: full machine with a 6:6:6 RGB LCD path (no HDMI/PS2).
fpga/tang138k/besm6_tang138k_vga_board_top.sv
// Recommended first-bitstream profile: full machine at 8.33 MHz SoC / 25 MHz pix.
fpga/tang138k/besm6_tang138k_full_8m33_top.sv
// 32K main-memory variant of the 8.33 MHz profile (routing/fmax experiment).
fpga/tang138k/besm6_tang138k_full_8m33_32k_top.sv
// Intermediate 16.667 MHz integer profile (50/3), no vendor PLL.
fpga/tang138k/besm6_tang138k_full_16m67_top.sv
// Optional 20 MHz performance profile (vendor PLLA required).
fpga/tang138k/besm6_tang138k_full_20m_pll_top.sv
