// Synthesizable source list for besm6_a200t_top.
//
// Paths are relative to the repository root.  The list is additive: it reuses
// the complete SoC RTL and adds the A200T BRAM, SD SPI and SD media store.
// `besm6_fpu.sv` is included by besm6_pkg.sv and `besm6_extracode.sv` by
// besm6_core.sv; both have include guards, so +incdir+sv/rtl must stay.
+incdir+sv/rtl

sv/rtl/besm6_pkg.sv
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
sv/rtl/besm6_math.sv
sv/rtl/besm6_print.sv
sv/rtl/besm6_media.sv
sv/rtl/besm6_xc_wrapper.sv
sv/rtl/besm6_periph_bridge.sv
sv/rtl/besm6_uart.sv
sv/rtl/besm6_timer.sv
sv/rtl/besm6_mmu_paged.sv
sv/rtl/besm6_paging_csr.sv
sv/rtl/besm6_soc_complete_top.sv

// A200T profile additions.
sv/rtl/besm6_a200t_mem.sv
sv/rtl/besm6_sd_spi.sv
sv/rtl/besm6_sd_zone_store.sv
sv/rtl/besm6_sd_catalog.sv
fpga/a200t/besm6_a200t_top.sv
