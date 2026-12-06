// Paged-MMU integration smoke-test file list for the A200T profile.
//
// Uses the shared Tang/SoC RTL and the A200T board wrapper; the testbench
// drives the paging bundle directly (no SD card).
// iverilog -g2012 -s tb_besm6_a200t_paging -f fpga/a200t/besm6_a200t_paging_sim.f
+incdir+sv/rtl

sv/rtl/common/besm6_pkg.sv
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
sv/rtl/soc/besm6_timer.sv
sv/rtl/cpu/besm6_cpu_top_pipe.sv
sv/rtl/soc/besm6_soc_complete_top.sv
sv/rtl/soc/besm6_mem_bsram.sv
sv/rtl/storage/besm6_sd_spi.sv
sv/rtl/storage/besm6_sd_sector_buf.sv
sv/rtl/storage/besm6_media_sd_store.sv
sv/rtl/storage/besm6_sd_catalog.sv
fpga/a200t/besm6_a200t_top.sv
sv/tb/tb_besm6_a200t_paging.sv
