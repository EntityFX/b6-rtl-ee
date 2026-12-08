// besm6_soc_complete_top -- one SoC top combining the four proven slices.
//
// This top is deliberately built from the same leaf blocks as the four slice
// tops rather than instantiating those slice tops (which own overlapping and
// incompatible bus/service wiring):
//
//   CPU + bus + memory controller + two MMUs
//       besm6_cpu_top, besm6_mmu x2, besm6_bus, besm6_mem_controller
//       (same address path and registered fault response as
//        besm6_soc_mmu_top);
//   cold boot
//       besm6_boot_rom (one instance, overlay + copy stream + reset vector)
//       and besm6_boot_copy;
//   hosted services
//       besm6_xc_wrapper (print/math/media + supervisor/service dispatch seam);
//   interrupts and supervisor
//       besm6_irq_ctrl and besm6_supervisor;
//   peripherals
//       besm6_periph_bridge, besm6_uart, besm6_timer.
//
// ---------------------------------------------------------------------------
// Address / data path
// ---------------------------------------------------------------------------
//   CPU fetch_addr (K)  -> u_mmu_fetch -> bus fetch_addr_i
//   CPU mem_addr        -> u_mmu_data  -> bus data_addr_i
//   bus -> memory controller -> single-port SRAM
//
// Both page tables receive the same CSR write, so software sees one map.
// `mmu_bypass_i` defaults high (identity).  `mmu_supervisor_i` is ORed with
// the SoC privileged input and the CPU interrupt supervisor state, so any of
// the three can enter a supervisor-only page.
//
// A faulted fetch/operand request is answered locally with a *registered*
// ready+error response and is not issued on the bus.  The `_now` qualifiers
// are combinational request qualifiers; the `_seen_q` bits turn them into a
// one-shot ready+error response.  Feeding the level directly into the CPU
// fault input would create a combinational loop through the control unit
// (fault -> mem_req -> fault).  This is the fixed pattern from
// besm6_soc_mmu_top and is intentionally copied, not re-invented.
//
// The boot ROM overlay is applied to the CPU read data only while the boot
// sequencer holds the CPU; it is disabled before the CPU is released so the
// first instruction fetch is served from the copied SRAM words.
//
// ---------------------------------------------------------------------------
// Service/DMA bus ownership
// ---------------------------------------------------------------------------
// There is exactly one service master port on besm6_bus.  It is driven by
// besm6_service_arbiter, which owns the single outstanding transaction:
//
//   CPU held / cold boot:  besm6_boot_copy has exclusive ownership;
//   after boot_done:       besm6_xc_wrapper has priority, and an external
//                          DMA/service master (ext_service_*) shares the bus.
//
// Policy: boot copy is highest while boot_active (nothing else may interleave
// with the 21-word bootstrap), the wrapper has static priority over external
// DMA post-boot, and a saturating age counter promotes an external request
// after STARVE_LIMIT cycles (starvation escape).  Every master uses a stable
// payload and a one-cycle ready pulse; the arbiter blocks a master after
// completion until it drops req, so a held request can never be completed
// twice.  `service_boot_mode_o` exposes which owner is selected.
//
// The historical note that an external DMA engine is future work is now
// superseded by the ext_service_* port family, which exposes that master
// without changing the default (no external master) hosted behavior.  Service/DMA traffic is
// physical (bus address) traffic and bypasses the CPU MMU, exactly as in
// besm6_soc_full_top.  The timer/UART CSR path (sys_*) is separate and does
// not use the service bus.
//
// ---------------------------------------------------------------------------
// Interrupts
// ---------------------------------------------------------------------------
//   real timer irq -> bridge.irq_src_i[0] -> bridge aggregate
//                  -> SoC irq_ctrl source 0 -> CPU
//
// The bridge owns per-source mask/pending/vector CSRs.  The SoC controller
// owns synchronization, latching, priority and the CPU acknowledge.  The
// exposed `irq_mask_i` is the SoC-level per-source mask; `irq_*` outputs are
// the CPU-facing status.  The real timer and real UART are attached to the
// bridge's 0xFF0B00/0xFF0C00 request windows, as in besm6_soc_periph_top.
//
// ---------------------------------------------------------------------------
// Peripheral bridge / system-bus CSR master
// ---------------------------------------------------------------------------
// `sys_*` is a 24-bit system-bus CSR/MMIO master wired to the bridge's
// single-outstanding slave through besm6_guest_mmio.  That block arbitrates
// the external sys_* CSR agent against the guest/supervisor MMIO path from
// the hosted wrapper's *77 service ABI.  The CPU only has 15-bit
// operand/fetch addresses; guest MMIO therefore uses *77 MMIO_SET_ADDR /
// MMIO_WRITE / MMIO_READ rather than an invented 24-bit CPU load.  The guest
// path completes through the normal extracode done/a handshake and traps on a
// bridge error (unmapped address).  With no guest request the external sys_*
// agent behaves exactly as before.
//
// Bridge CSR windows (24-bit word addresses): 0xFF0000 supervisor,
// 0xFF0100 IRQ, 0xFF0200 MMU, 0xFF0300 timer CSR model, 0xFF0400 UART CSR
// model, 0xFF0500 debug, 0xFF0800/0900/0A00 math/print/media (reserved and
// not attached here), 0xFF0B00 real UART, 0xFF0C00 real timer.
//
// This module is structural RTL: no simulation task, no host call, no DPI and
// no file I/O.
`ifndef BESM6_SOC_COMPLETE_TOP_SV
`define BESM6_SOC_COMPLETE_TOP_SV

// Service-fabric helpers are included by guarded include so the existing
// besm6_rtl.f / test source lists keep compiling without adding files there.
`include "services/besm6_service_arbiter.sv"
`include "soc/besm6_guest_mmio.sv"

module besm6_soc_complete_top #(
  // Board memory profile.  MEM_WORDS selects the physical word capacity and
  // PHYS_ADDR_W is its address width (32768/15, 65536/16, 131072/17).  The
  // defaults preserve the original 32K-word SoC and all existing harnesses.
  // The CPU virtual address stays 15 bits; the MMU page map composes the
  // wider physical address from its 9-bit PPN field.
  parameter int MEM_WORDS   = 32768,
  parameter int PHYS_ADDR_W = 15,
  // 0 = historical besm6_mmu pair (default, 13/13 path).
  // 1 = besm6_mmu_paged pair with PTE/RP/RZ CSR and page faults.
  parameter bit PAGED_MMU   = 1'b0,
  // 0 = golden four-phase besm6_cpu_top (default).
  // 1 = pipeline besm6_cpu_top_pipe (lower CPI; some SoC observability pins
  //     are still tied off by the M4b2 integration wrapper).
  parameter bit PIPE_CORE   = 1'b0,
  // Actual SoC clock frequency.  Propagated to the hosted time-of-day RTC
  // (10 Hz tick) and available to any other clock-derived service timing.
  parameter int CLK_HZ      = 25_000_000,
  // Hosted services are independent elaboration-time options. Legacy defines
  // in besm6_xc_wrapper still override these settings when present.
  parameter bit ENABLE_MATH  = 1'b1,
  parameter bit ENABLE_PRINT = 1'b1,
  parameter bit ENABLE_MEDIA = 1'b1
) (
  input  logic        clk,
  input  logic        rst,
  // Optional replicated reset copies.  The Tang top drives one synchronized
  // copy per submodule group; other integrations tie all four bits to rst so
  // the OR below collapses back to the original single reset.
  input  logic [3:0]  rst_repl_i,

  // Machine/CPU control.
  input  logic        clear_i,
  input  logic        privileged_i,

  // Boot strap.  boot_enable_i = 1 runs the internal ROM cold-start sequencer
  // and releases the CPU at K=1032/H=0.  boot_enable_i = 0 selects the
  // external direct-entry ports (boot_load_i/boot_k_i/boot_h_i) and leaves the
  // boot copy idle; this is the integration/test entry used when a preloaded
  // SRAM image must run.
  input  logic        boot_enable_i = 1'b1,
  input  logic        boot_load_i = 1'b0,
  input  logic [14:0] boot_k_i = 15'd0,
  input  logic        boot_h_i = 1'b0,
  output logic        boot_done_o,
  output logic        boot_error_o,
  output logic        boot_copy_busy_o,
  output logic        boot_copy_done_o,
  output logic [14:0] boot_reset_k_o,
  output logic        boot_reset_h_o,
  output logic        boot_overlay_en_o,
  output logic        boot_ov_hit_o,
  output logic [47:0] boot_ov_rdata_o,
  output logic        service_boot_mode_o,

  // External DMA/service master.  Post-boot it shares the service bus with
  // the hosted wrapper through besm6_service_arbiter; during boot the copy
  // engine has exclusive ownership and these requests wait.  The input family
  // is named ext_service_req/write/addr/wdata/be/size (no _i suffix on the
  // request-side inputs); outputs use _o.  Inputs have defaults so existing
  // harnesses that do not attach a DMA engine compile and behave as before.
  input  logic        ext_service_req = 1'b0,
  input  logic        ext_service_write = 1'b0,
  input  logic [23:0] ext_service_addr = 24'd0,
  input  logic [47:0] ext_service_wdata = 48'd0,
  input  logic [5:0]  ext_service_be = 6'h3F,
  input  logic [1:0]  ext_service_size = 2'd0,
  output logic        ext_service_ready_o,
  output logic [47:0] ext_service_rdata_o,
  output logic        ext_service_error_o,
  output logic [1:0]  ext_service_owner_o,
  output logic        ext_service_busy_o,
  output logic        ext_service_grant_o,

  // Refresh hook into the shared bus.
  input  logic        refresh_req_i,
  output logic        refresh_ack_o,

  // Single-port SRAM adapter.
  output logic        sram_req_o,
  output logic        sram_write_o,
  output logic [PHYS_ADDR_W-1:0] sram_addr_o,
  output logic [47:0] sram_wdata_o,
  output logic [5:0]  sram_be_o,
  input  logic        sram_ready_i,
  input  logic [47:0] sram_rdata_i,
  input  logic        sram_error_i,

  // Memory-controller status hooks.
  input  logic        dram_refresh_busy_i = 1'b0,
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o,

  // System-bus CSR/MMIO master (bridge slave).
  input  logic        sys_req_i = 1'b0,
  input  logic        sys_write_i = 1'b0,
  input  logic [23:0] sys_addr_i = 24'd0,
  input  logic [47:0] sys_wdata_i = 48'd0,
  input  logic [5:0]  sys_be_i = 6'd0,
  input  logic [1:0]  sys_size_i = 2'd0,
  output logic        sys_ready_o,
  output logic [47:0] sys_rdata_o,
  output logic        sys_error_o,

  // Real UART pins.
  output logic        uart_tx_o,
  input  logic        uart_rx_i,

  // CPU-facing IRQ boundary and bridge observation.
  input  logic [7:0]  irq_mask_i = 8'hFF,
  output logic        irq_ack_o,
  output logic [7:0]  irq_pending_o,
  output logic [2:0]  irq_index_o,
  output logic        irq_valid_o,
  output logic [8:0]  irq_vector_o,
  output logic        irq_supervisor_o,
  output logic [14:0] irq_return_k_o,
  output logic        irq_return_h_o,
  output logic        periph_irq_o,
  output logic [8:0]  periph_irq_vector_o,
  output logic [3:0]  periph_sel_o,
  output logic        periph_busy_o,

  // Supervisor CSR boundary and status.
  input  logic        sup_profile_hosted_i = 1'b1,
  input  logic [79:0] sup_service_present_i = {80{1'b1}},
  output logic        sup_profile_hosted_o,
  output logic        sup_privileged_o,
  output logic        sup_saved_privileged_o,
  // Native supervisor return ABI observability (C# SupervisorControl).
  output logic [1:0]  sup_mode_o,
  output logic [14:0] sup_saved_flags_o,
  output logic [14:0] sup_m26_o,
  output logic [14:0] sup_m27_o,
  output logic [14:0] sup_status_o,
  output logic        sup_ret_o,
  output logic        sup_xc_vector_valid_o,
  output logic [8:0]  sup_xc_vector_o,
  output logic        sup_service_select_o,
  output logic        sup_xc_trap_o,
  output logic [79:0] sup_service_present_o,
  output logic [2:0]  sup_fault_count_o,
  output logic        sup_fault_overflow_o,
  output logic [3:0]  sup_fault_last_code_o,

  // MMU CSR/control and observability.
  input  logic        mmu_bypass_i = 1'b1,
  input  logic        mmu_supervisor_i = 1'b0,
  input  logic        mmu_csr_we_i = 1'b0,
  input  logic [5:0]  mmu_csr_addr_i = 6'd0,
  input  logic [12:0] mmu_csr_wdata_i = 13'd0,
  input  logic        mmu_rom_en_i = 1'b0,
  input  logic [5:0]  mmu_rom_base_i = 6'd0,
  input  logic [5:0]  mmu_rom_end_i = 6'd0,
  output logic [PHYS_ADDR_W-1:0] mmu_fetch_paddr_o,
  output logic [23:0] mmu_fetch_sys_addr_o,
  output logic        mmu_fetch_fault_o,
  output logic [2:0]  mmu_fetch_fault_code_o,
  output logic [PHYS_ADDR_W-1:0] mmu_data_paddr_o,
  output logic [23:0] mmu_data_sys_addr_o,
  output logic        mmu_data_fault_o,
  output logic [2:0]  mmu_data_fault_code_o,
  output logic        mmu_fault_o,
  output logic [2:0]  mmu_fault_code_o,
  output logic        mmu_last_fault_o,
  output logic [2:0]  mmu_last_fault_code_o,
  output logic        mmu_fetch_active_o,
  output logic        mmu_data_active_o,
  output logic        mmu_active_o,

  // Paged-MMU / swap CSR bundle.  PAGED_MMU=0 (default) keeps the historical
  // besm6_mmu pair and ties these outputs inactive.  PAGED_MMU=1 instantiates
  // besm6_mmu_paged twice and drives the PTE/RP/RZ write ports from here.
  // The register layout follows docs/paging-swap.md §9: PTE
  // {present,modified,referenced,super,x,w,r,ppn}, RP0..RP7 groups and RZ0..RZ3
  // protection groups.  The page-fault latch is sticky until clear_i.
  input  logic        paging_enable_i = 1'b0,
  input  logic        assignment_blocked_i = 1'b0,
  input  logic        protection_blocked_i = 1'b0,
  input  logic        pte_we_i = 1'b0,
  input  logic [4:0]  pte_index_i = 5'd0,
  input  logic [15:0] pte_wdata_i = 16'd0,
  output logic [15:0] pte_rdata_o,
  input  logic        rp_we_i = 1'b0,
  input  logic [2:0]  rp_group_i = 3'd0,
  input  logic [47:0] rp_wdata_i = 48'd0,
  input  logic        rz_we_i = 1'b0,
  input  logic [1:0]  rz_group_i = 2'd0,
  input  logic [47:0] rz_wdata_i = 48'd0,
  output logic        mmu_page_fault_o,
  output logic [2:0]  mmu_page_fault_cause_o,
  output logic [14:0] mmu_page_fault_addr_o,

  // Hosted-service policy (preserves the wrapper's hosted/all-present set).
  input  logic        profile_hosted_i = 1'b1,
  input  logic [79:0] service_present_i = {80{1'b1}},
  // Hardware-backed device map (bit N = canonical opcode N).  A set bit is a
  // real external device (BESM-6 *57/*64/*70/*71), serviced in either profile.
  // Zero preserves every existing machine.  A native MONSYS machine sets *70
  // (and the other device opcodes) instead of letting E70 trap to 0x178/0o570.
  input  logic [79:0] hardware_service_mask_i = 80'd0,
  // Runtime E50..E56 sub-op mask.  Defaults to "no write", so the wrapper's
  // build-time mask (BESM6_MATH_HW_MASK) is the reset value.  A board CSR or
  // menu can write it to disable a compiled-in engine (e.g. sqrt) at runtime.
  input  logic [5:0]  math_hw_mask_i = 6'h3F,
  input  logic        math_hw_mask_we_i = 1'b0,
  output logic [5:0]  math_hw_mask_o,

  // Deferred print lifecycle.
  input  logic        print_deferred_i = 1'b0,
  input  logic        print_finish_now_i = 1'b0,
  output logic        print_finished_o,

  // GOST character stream from *64 and *71.
  output logic [7:0]  char_o,
  output logic        char_we_o,

  // Media attachment configuration and external media image memory.
  input  logic        media_config_we_i = 1'b0,
  input  logic [5:0]  media_unit_i = 6'd0,
  input  logic [47:0] media_tape_id_i = 48'd0,
  input  logic        media_present_i = 1'b0,
  input  logic        media_writable_i = 1'b1,

  // External volume catalog for E57 ASSIGN (one-cycle query handshake).
  output logic        volume_query_req_o,
  output logic [1:0]  volume_query_index_o,
  input  logic        volume_query_ack_i = 1'b0,
  input  logic [47:0] volume_query_id_i = 48'd0,
  input  logic        volume_query_present_i = 1'b0,
  input  logic        volume_query_writable_i = 1'b0,
  output logic [1:0]  volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,

  // External E57 file catalog for FILE_SEARCH/FILE_OPEN/SCRATCH_OPEN.
  output logic        file_req_o,
  output logic [1:0]  file_op_o,
  output logic [47:0] file_disc_o,
  output logic [47:0] file_name_o,
  output logic [5:0]  file_unit_o,
  output logic [28:0] file_index_o,
  output logic [13:0] file_zones_o,
  output logic        file_write_o,
  input  logic        file_ack_i = 1'b0,
  input  logic [28:0] file_offset_i = 29'd0,
  input  logic [5:0]  file_error_i = 6'd0,
  input  logic [1:0]  file_slot_i = 2'd0,
  input  logic        file_slot_valid_i = 1'b0,
  input  logic [8:0]  file_slot_zones_i = 9'd288,
  output logic        release_pulse_o,
  output logic [47:0] release_mask_o,
  output logic        attach_pulse_o,
  output logic [47:0] attach_mask_o,
  output logic [5:0]  attach_unit_o,
  output logic [1:0]  attach_slot_o,
  output logic        attach_writable_o,
  output logic [1:0]  attach_kind_o,
  output logic        attach_zero_o,

  output logic        media_mem_rd_req_o,
  output logic [20:0] media_mem_rd_addr_o,
  input  logic        media_mem_rd_ready_i = 1'b1,
  input  logic [47:0] media_mem_rd_rdata_i = 48'd0,
  input  logic        media_mem_rd_error_i = 1'b0,
  output logic        media_mem_wr_req_o,
  output logic [20:0] media_mem_wr_addr_o,
  output logic [47:0] media_mem_wr_wdata_o,
  input  logic        media_mem_wr_ready_i = 1'b1,
  input  logic        media_mem_wr_error_i = 1'b0,

  // E67 debug-watch observability.
  output logic        dbg_arm_valid_o,
  output logic [14:0] dbg_arm_xfer_o,
  output logic [1:0]  dbg_arm_mode_o,
  output logic [14:0] dbg_arm_watch_o,
  output logic [14:0] dbg_arm_cont_o,
  output logic        dbg_arm_print_o,
  output logic [14:0] dbg_prev_abort_o,
  output logic        dbg_fetch_armed_o,
  output logic        dbg_mem_armed_o,
  output logic [1:0]  dbg_mode_o,
  output logic [14:0] dbg_watch_addr_o,
  output logic        dbg_hit_o,
  output logic [14:0] dbg_hit_cont_o,

  // CPU extracode bus / hosted-wrapper route observability.
  output logic        xc_req_o,
  output logic [6:0]  xc_opcode_o,
  output logic [14:0] xc_ea_o,
  output logic [14:0] xc_m14_o,
  output logic [47:0] xc_a_o,
  output logic [5:0]  xc_r_o,
  output logic [14:0] xc_return_k_o,
  output logic        xc_return_h_o,
  output logic        xc_supervisor_o,
  output logic        xc_privileged_o,
  output logic        xc_service_o,
  output logic        xc_vector_valid_o,
  output logic [8:0]  xc_vector_o,

  // Commit / terminal / architectural observability.
  output logic        commit_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic        valid_o,
  output logic        hold_o,
  output logic [63:0] retired_o,
  output logic [6:0]  opcode_o,
  output logic [1:0]  stage_o,
  output logic [47:0] a_o,
  output logic [47:0] y_o,
  output logic [5:0]  r_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [14:0] c_o,
  output logic        c_active_o,
  output logic [14:0] ea_o,
  output logic [14:0] effective_addr_o,
  output logic [224:0] m_flat_o
);
  // Reset replication within the SoC.  The four inputs are functionally
  // identical synchronized resets; OR-ing with rst keeps a legacy
  // instantiation (tied to rst) behaviour-identical while letting the Tang
  // top spread the physical fan-out over four nets.
  wire [3:0] rst_use = rst_repl_i | {4{rst}};
  wire rst_cpu  = rst_use[0];
  wire rst_boot = rst_use[1];
  wire rst_mem  = rst_use[2];
  wire rst_io   = rst_use[3];

  localparam logic [1:0] AK_FETCH = 2'd0;
  localparam logic [1:0] AK_READ  = 2'd1;
  localparam logic [1:0] AK_WRITE = 2'd2;

  // 1024-word pages: 32/64/128 physical pages for 15/16/17 address bits.
  localparam int PHYS_PAGES = (1 << (PHYS_ADDR_W - 10));

  localparam logic [1:0] MC_SRC_FETCH = 2'd1;

  localparam logic [2:0] ST_IDLE  = 3'd0;
  localparam logic [2:0] ST_START = 3'd1;
  localparam logic [2:0] ST_WAIT  = 3'd2;
  localparam logic [2:0] ST_DRAIN = 3'd3;
  localparam logic [2:0] ST_PULSE = 3'd4;
  localparam logic [2:0] ST_RUN   = 3'd5;
  localparam logic [2:0] ST_ERROR = 3'd6;

  // CPU fetch port.
  logic [14:0] cpu_fetch_addr;
  logic        cpu_fetch_req;
  logic        cpu_fetch_ready;
  logic [47:0] cpu_fetch_data;
  logic        cpu_fetch_error;

  // CPU operand port.
  logic        cpu_mem_req;
  logic        cpu_mem_write;
  logic [14:0] cpu_mem_addr;
  logic [47:0] cpu_mem_wdata;
  logic [5:0]  cpu_mem_be;
  logic [1:0]  cpu_mem_size;
  logic        cpu_mem_ready;
  logic [47:0] cpu_mem_rdata;
  logic        cpu_mem_error;

  // Per-domain MMU results.
  logic [PHYS_ADDR_W-1:0] fetch_mmu_paddr;
  logic [23:0] fetch_mmu_sys_addr;
  logic        fetch_mmu_fault;
  logic [2:0]  fetch_mmu_fault_code;
  logic [PHYS_ADDR_W-1:0] data_mmu_paddr;
  logic [23:0] data_mmu_sys_addr;
  logic        data_mmu_fault;
  logic [2:0]  data_mmu_fault_code;

  // Request-qualified and registered fault response.
  logic fetch_fault_now;
  logic data_fault_now;
  logic fetch_fault_seen_q;
  logic data_fault_seen_q;
  logic mmu_supervisor;

  // Bus masters.
  logic        bus_fetch_req;
  logic        bus_fetch_ready;
  logic [47:0] bus_fetch_rdata;
  logic        bus_fetch_error;
  logic        bus_data_req;
  logic        bus_data_ready;
  logic [47:0] bus_data_rdata;
  logic        bus_data_error;

  // Boot ROM overlay view.
  logic [14:0] boot_ov_addr;
  logic        boot_ov_hit;
  logic [47:0] boot_ov_rdata;
  logic        boot_fetch_ov_hit;
  logic [47:0] boot_fetch_ov_rdata;

  // Boot sequencer state.
  logic [2:0]  state_q;
  logic        boot_done_q;
  logic [1:0]  drain_q;
  logic        boot_active;
  logic [14:0] cpu_boot_k;
  logic        cpu_boot_h;
  logic        cpu_boot_load;

  // Copy ROM stream and boot-copy master state.
  logic        copy_start;
  logic        rom_copy_busy;
  logic        rom_copy_done;
  logic        rom_copy_valid;
  logic [14:0] rom_copy_addr;
  logic [47:0] rom_copy_wdata;
  logic        boot_busy;
  logic        boot_copy_terminal_done;
  logic        boot_copy_error;
  logic        boot_copy_start;
  logic        boot_copy_ready;

  logic        copy_service_req;
  logic        copy_service_write;
  logic [23:0] copy_service_addr;
  logic [47:0] copy_service_wdata;
  logic [5:0]  copy_service_be;
  logic [1:0]  copy_service_size;
  logic        copy_service_ready;
  logic        copy_service_error;

  // Hosted wrapper / service-bus mux.
  logic        xc_req;
  logic [6:0]  xc_opcode;
  logic [14:0] xc_ea;
  logic [14:0] xc_m14;
  logic [47:0] xc_a;
  logic [5:0]  xc_r;
  logic [14:0] xc_return_k;
  logic        xc_return_h;
  logic        xc_supervisor;
  logic        xc_privileged;

  logic        xc_done;
  logic [47:0] xc_a_result;
  logic        xc_a_we;
  logic [5:0]  xc_r_result;
  logic        xc_r_we;
  logic        xc_halt;
  logic        xc_trap;
  logic        xc_unsupported;
  logic        xc_vector;
  logic        xc_intercept_set;

  logic        xc_mem_req;
  logic        xc_mem_write;
  logic [14:0] xc_mem_addr;
  logic [47:0] xc_mem_wdata;
  logic [47:0] xc_mem_rdata;
  logic        xc_mem_ready;

  // Guest/supervisor *77 MMIO master out of the hosted wrapper.
  logic        xc_mmio_req;
  logic        xc_mmio_write;
  logic [23:0] xc_mmio_addr;
  logic [47:0] xc_mmio_wdata;
  logic [5:0]  xc_mmio_be;
  logic [1:0]  xc_mmio_size;
  logic        xc_mmio_ready;
  logic [47:0] xc_mmio_rdata;
  logic        xc_mmio_error;

  // Service-bus arbiter slave port (the single besm6_bus service master).
  logic        service_req;
  logic        service_write;
  logic [23:0] service_addr;
  logic [47:0] service_wdata;
  logic [5:0]  service_be;
  logic [1:0]  service_size;
  logic        service_ready;
  logic [47:0] service_rdata;
  logic        service_error;

  // Service-bus arbiter master completion/ownership observation.
  logic        svc_boot_ready;
  logic [47:0] svc_boot_rdata;
  logic        svc_boot_error;
  logic        svc_wrap_ready;
  logic [47:0] svc_wrap_rdata;
  logic        svc_wrap_error;
  logic        svc_ext_ready;
  logic [47:0] svc_ext_rdata;
  logic        svc_ext_error;
  logic [1:0]  svc_owner;
  logic [2:0]  svc_grant;
  logic        svc_busy;
  logic        svc_complete;
  logic [2:0]  svc_blocked;

  // Peripheral-bridge sys_* arbiter port.
  logic        bridge_req;
  logic        bridge_write;
  logic [23:0] bridge_addr;
  logic [47:0] bridge_wdata;
  logic [5:0]  bridge_be;
  logic [1:0]  bridge_size;
  logic        bridge_ready;
  logic [47:0] bridge_rdata;
  logic        bridge_error;
  logic [1:0]  bridge_owner;
  logic        bridge_busy;
  logic [1:0]  bridge_grant;

  // Wrapper E67 debug-watch fields.
  logic        wr_dbg_arm_valid;
  logic [14:0] wr_dbg_arm_xfer;
  logic [1:0]  wr_dbg_arm_mode;
  logic [14:0] wr_dbg_arm_watch;
  logic [14:0] wr_dbg_arm_cont;

  // Bus -> memory-controller port.
  logic        mc_req;
  logic        mc_write;
  logic [23:0] mc_addr;
  logic [47:0] mc_wdata;
  logic [5:0]  mc_be;
  logic [1:0]  mc_size;
  logic [1:0]  mc_src;
  logic        mc_ready;
  logic [47:0] mc_rdata;
  logic        mc_error;
  logic        mc_fetch_req;
  logic        mc_fetch_ready;
  logic [47:0] mc_fetch_rdata;
  logic        mc_fetch_error;
  logic        mc_data_req;
  logic        mc_data_ready;
  logic [47:0] mc_data_rdata;
  logic        mc_data_error;

  // Interrupt / supervisor / bridge.
  logic        cpu_irq;
  logic [8:0]  cpu_irq_vector;
  logic        sup_ret_pulse;
  logic        current_privileged;
  logic        bridge_irq;
  logic [8:0]  bridge_irq_vector;

  // Real UART/timer signals.
  logic [7:0]  uart_rx_data;
  logic        uart_rx_valid;
  logic        timer_irq;
  logic        uart_req;
  logic        uart_wr;
  logic [7:0]  uart_addr;
  logic [47:0] uart_wdata;
  logic        uart_done;
  logic [47:0] uart_rdata;
  logic        timer_req;
  logic        timer_wr;
  logic [7:0]  timer_addr;
  logic [47:0] timer_wdata;
  logic        timer_done;
  logic [47:0] timer_rdata;

  // ---------------------------------------------------------------------
  // Two page tables, same CSR write, independent fetch/data lookups.
  //
  // PAGED_MMU=0 keeps the historical besm6_mmu pair (default, 13/13 path).
  // PAGED_MMU=1 instantiates besm6_mmu_paged twice.  The two instances share
  // one broadcast PTE/RP/RZ write port; PTE CSR reads are OR-combined so the
  // fetch copy's referenced bit and the data copy's modified bit are both
  // visible to software (avoids the half-status two-copy hazard).
  // ---------------------------------------------------------------------
  logic [15:0] fetch_pte_rdata;
  logic [15:0] data_pte_rdata;
  logic [2:0]  fetch_fault_cause;
  logic [2:0]  data_fault_cause;
  logic [14:0] fetch_fault_addr;
  logic [14:0] data_fault_addr;
  logic        page_fault_q;
  logic [2:0]  page_fault_cause_q;
  logic [14:0] page_fault_addr_q;
  logic        paged_assignment_blocked;
  logic        paged_protection_blocked;

  assign mmu_supervisor = mmu_supervisor_i | privileged_i | irq_supervisor_o;

  // Runtime paging enable is ANDed with the M17/CSR compatibility bit.
  // paging_enable_i=0 or mmu_bypass_i=1 means direct physical addressing.
  //
  // PIPE_CORE=1 selects the pipeline core, which now contains the real
  // BESM-6 РП/РЗ MMU itself (see besm6_core_pipe_mmu.svh).  Its fetch/data
  // ports already carry the physical address, so the external generic MMU
  // pair is forced to identity: a second translation would be wrong and would
  // also hide the architectural faults/traps the core now handles.
  assign paged_assignment_blocked = mmu_bypass_i | ~paging_enable_i |
                                    assignment_blocked_i | PIPE_CORE;
  assign paged_protection_blocked = protection_blocked_i | PIPE_CORE;

  `include "soc/besm6_soc_paged_mmu.svh"

  assign fetch_fault_now = cpu_fetch_req & fetch_mmu_fault;
  assign data_fault_now  = cpu_mem_req  & data_mmu_fault;

  assign mmu_fetch_paddr_o      = fetch_mmu_paddr;
  assign mmu_fetch_sys_addr_o   = fetch_mmu_sys_addr;
  assign mmu_fetch_fault_o      = fetch_fault_now | fetch_fault_seen_q;
  assign mmu_fetch_fault_code_o = fetch_fault_now ? fetch_mmu_fault_code :
                                  fetch_fault_seen_q ? fetch_mmu_fault_code : 3'd0;
  assign mmu_data_paddr_o       = data_mmu_paddr;
  assign mmu_data_sys_addr_o    = data_mmu_sys_addr;
  assign mmu_data_fault_o       = data_fault_now | data_fault_seen_q;
  assign mmu_data_fault_code_o  = data_fault_now ? data_mmu_fault_code :
                                  data_fault_seen_q ? data_mmu_fault_code : 3'd0;
  assign mmu_fault_o            = fetch_fault_now | data_fault_now;
  assign mmu_fault_code_o       = data_fault_now ? data_mmu_fault_code :
                                  fetch_fault_now ? fetch_mmu_fault_code : 3'd0;
  assign mmu_fetch_active_o     = cpu_fetch_req;
  assign mmu_data_active_o      = cpu_mem_req;
  assign mmu_active_o           = PIPE_CORE | ~mmu_bypass_i;

  // Page-fault latch for a swap handler.  It is sticky until clear_i so a
  // handler cannot miss a one-cycle fault pulse.  In the direct-MMU build the
  // cause/address stay zero because no paged fault exists.
  assign mmu_page_fault_o       = page_fault_q;
  assign mmu_page_fault_cause_o = page_fault_cause_q;
  assign mmu_page_fault_addr_o  = page_fault_addr_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      fetch_fault_seen_q    <= 1'b0;
      data_fault_seen_q     <= 1'b0;
      mmu_last_fault_o      <= 1'b0;
      mmu_last_fault_code_o <= 3'd0;
      page_fault_q          <= 1'b0;
      page_fault_cause_q    <= 3'd0;
      page_fault_addr_q     <= 15'd0;
    end else if (clear_i) begin
      fetch_fault_seen_q    <= 1'b0;
      data_fault_seen_q     <= 1'b0;
      mmu_last_fault_o      <= 1'b0;
      mmu_last_fault_code_o <= 3'd0;
      page_fault_q          <= 1'b0;
      page_fault_cause_q    <= 3'd0;
      page_fault_addr_q     <= 15'd0;
    end else begin
      if (fetch_fault_now)
        fetch_fault_seen_q <= 1'b1;
      else if (!cpu_fetch_req)
        fetch_fault_seen_q <= 1'b0;

      if (data_fault_now)
        data_fault_seen_q <= 1'b1;
      else if (!cpu_mem_req)
        data_fault_seen_q <= 1'b0;

      if (mmu_fault_o) begin
        mmu_last_fault_o      <= 1'b1;
        mmu_last_fault_code_o <= mmu_fault_code_o;
      end

      if (PAGED_MMU && (fetch_fault_now || data_fault_now)) begin
        page_fault_q <= 1'b1;
        if (data_fault_now) begin
          page_fault_cause_q <= data_fault_cause;
          page_fault_addr_q  <= data_fault_addr;
        end else begin
          page_fault_cause_q <= fetch_fault_cause;
          page_fault_addr_q  <= fetch_fault_addr;
        end
      end
    end
  end

  // Faulted requests are answered locally and never reach the bus.
  assign bus_fetch_req = cpu_fetch_req & ~fetch_fault_now &
                         ~fetch_fault_seen_q;
  assign bus_data_req  = cpu_mem_req   & ~data_fault_now &
                         ~data_fault_seen_q;

  `include "soc/besm6_soc_boot.svh"
  `include "soc/besm6_soc_bus.svh"
  `include "soc/besm6_soc_irq.svh"
  `include "soc/besm6_soc_supervisor.svh"
  `include "soc/besm6_soc_services.svh"
  `include "soc/besm6_soc_periph.svh"
  `include "soc/besm6_soc_uart.svh"
  `include "soc/besm6_soc_timer.svh"
endmodule

`endif  // BESM6_SOC_COMPLETE_TOP_SV
