// Synthesizable source list for the Zynq-7020 BESM-6 profile.
//
// Paths are relative to the repository root; run the static-check scripts from
// there, or pass -f with an absolute path from another directory.
//
// This list is the RTL half of the Zynq top: it excludes the simulation
// AXI-Lite/media stub and the smoke testbench, which live in fpga/zynq/sim/.
//
// besm6_fpu.sv is `include`d by besm6_pkg.sv and besm6_extracode.sv is
// `include`d by besm6_core.sv; both files have include guards, so the include
// directory must stay visible to the tool.
+incdir+sv/rtl

// Shared BESM-6 SoC (same leaf set as synth/complete/besm6_complete.f).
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
// Opt-in paged MMU (selected by +define+BESM6_PAGED_MMU).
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

// Shared memory backends (Tang profile layer, reused by Zynq).
sv/rtl/soc/besm6_mem_bsram.sv
sv/rtl/soc/besm6_mem_extsram.sv

// Zynq profile.
fpga/zynq/rtl/besm6_zynq_mem.sv
fpga/zynq/rtl/besm6_zynq_media_axi.sv
fpga/zynq/rtl/besm6_zynq_axil_ctrl.sv
fpga/zynq/rtl/besm6_zynq_top.sv
