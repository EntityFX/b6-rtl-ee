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
`include "besm6_service_arbiter.sv"
`include "besm6_guest_mmio.sv"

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
  assign paged_assignment_blocked = mmu_bypass_i | ~paging_enable_i |
                                    assignment_blocked_i;
  assign paged_protection_blocked = protection_blocked_i;

  generate
    if (PAGED_MMU) begin : g_paged_mmu
      besm6_mmu_paged #(
        .PAGE_SIZE(1024),
        .VIRT_PAGES(32),
        .PHYS_PAGES(PHYS_PAGES),
        .PHYS_ADDR_W(PHYS_ADDR_W)
      ) u_mmu_fetch (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .vaddr_i(cpu_fetch_addr),
        .fetch_i(1'b1),
        .write_i(1'b0),
        .supervisor_i(mmu_supervisor),
        .assignment_blocked_i(paged_assignment_blocked),
        .protection_blocked_i(paged_protection_blocked),
        .paddr_o(fetch_mmu_paddr),
        .fault_o(fetch_mmu_fault),
        .fault_cause_o(fetch_fault_cause),
        .fault_addr_o(fetch_fault_addr),
        .pte_we_i(pte_we_i),
        .pte_index_i(pte_index_i),
        .pte_wdata_i(pte_wdata_i),
        .pte_rdata_o(fetch_pte_rdata),
        .rp_we_i(rp_we_i),
        .rp_group_i(rp_group_i),
        .rp_wdata_i(rp_wdata_i),
        .rz_we_i(rz_we_i),
        .rz_group_i(rz_group_i),
        .rz_wdata_i(rz_wdata_i),
        .rom_en_i(mmu_rom_en_i),
        .rom_base_i(mmu_rom_base_i[4:0]),
        .rom_end_i(mmu_rom_end_i[4:0])
      );

      besm6_mmu_paged #(
        .PAGE_SIZE(1024),
        .VIRT_PAGES(32),
        .PHYS_PAGES(PHYS_PAGES),
        .PHYS_ADDR_W(PHYS_ADDR_W)
      ) u_mmu_data (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .vaddr_i(cpu_mem_addr),
        .fetch_i(1'b0),
        .write_i(cpu_mem_write),
        .supervisor_i(mmu_supervisor),
        .assignment_blocked_i(paged_assignment_blocked),
        .protection_blocked_i(paged_protection_blocked),
        .paddr_o(data_mmu_paddr),
        .fault_o(data_mmu_fault),
        .fault_cause_o(data_fault_cause),
        .fault_addr_o(data_fault_addr),
        .pte_we_i(pte_we_i),
        .pte_index_i(pte_index_i),
        .pte_wdata_i(pte_wdata_i),
        .pte_rdata_o(data_pte_rdata),
        .rp_we_i(rp_we_i),
        .rp_group_i(rp_group_i),
        .rp_wdata_i(rp_wdata_i),
        .rz_we_i(rz_we_i),
        .rz_group_i(rz_group_i),
        .rz_wdata_i(rz_wdata_i),
        .rom_en_i(mmu_rom_en_i),
        .rom_base_i(mmu_rom_base_i[4:0]),
        .rom_end_i(mmu_rom_end_i[4:0])
      );

      assign fetch_mmu_sys_addr = {{(24-PHYS_ADDR_W){1'b0}}, fetch_mmu_paddr};
      assign data_mmu_sys_addr  = {{(24-PHYS_ADDR_W){1'b0}}, data_mmu_paddr};
      assign fetch_mmu_fault_code = fetch_fault_cause;
      assign data_mmu_fault_code  = data_fault_cause;
      // OR merge is safe because PTE/RP writes are broadcast identically; the
      // only intentionally divergent bits are referenced/modified.
      assign pte_rdata_o = fetch_pte_rdata | data_pte_rdata;
    end else begin : g_direct_mmu
      besm6_mmu #(.PADDR_W(PHYS_ADDR_W)) u_mmu_fetch (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .csr_we_i(mmu_csr_we_i),
        .csr_addr_i(mmu_csr_addr_i),
        .csr_wdata_i(mmu_csr_wdata_i),
        .bypass_i(mmu_bypass_i),
        .vaddr_i(cpu_fetch_addr),
        .access_i(AK_FETCH),
        .supervisor_i(mmu_supervisor),
        .rom_en_i(mmu_rom_en_i),
        .rom_base_i(mmu_rom_base_i),
        .rom_end_i(mmu_rom_end_i),
        .paddr_o(fetch_mmu_paddr),
        .sys_addr_o(fetch_mmu_sys_addr),
        .fault_o(fetch_mmu_fault),
        .fault_code_o(fetch_mmu_fault_code)
      );

      besm6_mmu #(.PADDR_W(PHYS_ADDR_W)) u_mmu_data (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .csr_we_i(mmu_csr_we_i),
        .csr_addr_i(mmu_csr_addr_i),
        .csr_wdata_i(mmu_csr_wdata_i),
        .bypass_i(mmu_bypass_i),
        .vaddr_i(cpu_mem_addr),
        .access_i(cpu_mem_write ? AK_WRITE : AK_READ),
        .supervisor_i(mmu_supervisor),
        .rom_en_i(mmu_rom_en_i),
        .rom_base_i(mmu_rom_base_i),
        .rom_end_i(mmu_rom_end_i),
        .paddr_o(data_mmu_paddr),
        .sys_addr_o(data_mmu_sys_addr),
        .fault_o(data_mmu_fault),
        .fault_code_o(data_mmu_fault_code)
      );

      assign fetch_fault_cause = 3'd0;
      assign data_fault_cause  = 3'd0;
      assign fetch_fault_addr  = cpu_fetch_addr;
      assign data_fault_addr   = cpu_mem_addr;
      assign pte_rdata_o       = 16'd0;
    end
  endgenerate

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
  assign mmu_active_o           = !mmu_bypass_i;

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

  // ---------------------------------------------------------------------
  // Boot ROM: one instance supplies reset vector, overlay and copy stream.
  // ---------------------------------------------------------------------
  assign boot_ov_addr = cpu_mem_req ? cpu_mem_addr : cpu_fetch_addr;

  besm6_boot_rom u_boot (
    .clk(clk),
    .rst(rst_boot),
    .rd_req_i(1'b0),
    .rd_addr_i(15'd0),
    .rd_ready_o(),
    .rd_rdata_o(),
    .rd_hit_o(),
    .reset_k_o(boot_reset_k_o),
    .reset_h_o(boot_reset_h_o),
    .ov_addr_i(boot_ov_addr),
    .ov_rdata_o(boot_ov_rdata),
    .ov_hit_o(boot_ov_hit),
    .copy_start_i(boot_copy_start),
    .copy_busy_o(rom_copy_busy),
    .copy_done_o(rom_copy_done),
    .copy_valid_o(rom_copy_valid),
    .copy_addr_o(rom_copy_addr),
    .copy_wdata_o(rom_copy_wdata),
    .copy_ready_i(boot_copy_ready)
  );

  // Separate combinational fetch view prevents the data-address selector from
  // feeding the instruction decoder back through the shared ROM overlay. The
  // CPU issues fetch and operand requests in mutually exclusive phases; the
  // existing u_boot view remains the data/diagnostic port and copy owner.
  besm6_boot_rom u_boot_fetch_view (
    .clk(clk), .rst(rst_boot),
    .rd_req_i(1'b0), .rd_addr_i(15'd0), .rd_ready_o(), .rd_rdata_o(), .rd_hit_o(),
    .reset_k_o(), .reset_h_o(),
    .ov_addr_i(cpu_fetch_addr), .ov_rdata_o(boot_fetch_ov_rdata),
    .ov_hit_o(boot_fetch_ov_hit),
    .copy_start_i(1'b0), .copy_busy_o(), .copy_done_o(), .copy_valid_o(),
    .copy_addr_o(), .copy_wdata_o(), .copy_ready_i(1'b0)
  );

  assign boot_ov_hit_o   = boot_ov_hit;
  assign boot_ov_rdata_o = boot_ov_rdata;

  // ---------------------------------------------------------------------
  // Boot sequencer.  In internal-boot mode the CPU is held until the copy and
  // the posted SRAM write drain complete; the PULSE cycle loads K/H and the
  // overlay is released at the same time.  In direct-entry mode the sequencer
  // stays idle and the external boot ports drive the CPU.
  // ---------------------------------------------------------------------
  assign boot_active        = boot_enable_i && !boot_done_q;
  assign service_boot_mode_o = boot_active;
  assign boot_overlay_en_o  = boot_enable_i ? ~boot_done_q : 1'b0;
  assign boot_done_o        = boot_enable_i ? boot_done_q : 1'b1;
  assign boot_error_o       = boot_enable_i &&
                              (boot_copy_error || (state_q == ST_ERROR));
  assign boot_copy_busy_o   = boot_busy;
  assign boot_copy_done_o   = boot_copy_terminal_done;

  assign cpu_boot_load = boot_enable_i ? ~boot_done_q : boot_load_i;
  assign cpu_boot_k    = boot_enable_i
                         ? ((state_q == ST_PULSE) ? boot_reset_k_o : 15'd0)
                         : boot_k_i;
  assign cpu_boot_h    = boot_enable_i
                         ? ((state_q == ST_PULSE) ? boot_reset_h_o : 1'b0)
                         : boot_h_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q     <= ST_IDLE;
      boot_done_q <= 1'b0;
      drain_q     <= 2'd0;
    end else if (!boot_enable_i) begin
      // Direct-entry strap: no ROM copy ownership.
      state_q     <= ST_IDLE;
      boot_done_q <= 1'b0;
      drain_q     <= 2'd0;
    end else begin
      case (state_q)
        ST_IDLE: state_q <= ST_START;

        ST_START: state_q <= ST_WAIT;  // one-cycle copy start pulse

        ST_WAIT: begin
          if (boot_copy_error)
            state_q <= ST_ERROR;
          else if (boot_copy_terminal_done) begin
            drain_q <= 2'd0;
            state_q <= ST_DRAIN;
          end
        end

        ST_DRAIN: begin
          // Posted stores can leave at most one idle SRAM cycle between
          // writes; four consecutive idle cycles mean the queue has drained.
          // The CPU is still held, so no fetch can compete here.
          if (sram_req_o)
            drain_q <= 2'd0;
          else if (drain_q == 2'd3)
            state_q <= ST_PULSE;
          else
            drain_q <= drain_q + 2'd1;
        end

        ST_PULSE: begin
          boot_done_q <= 1'b1;
          state_q     <= ST_RUN;
        end

        ST_RUN: begin
          boot_done_q <= 1'b1;
          state_q     <= ST_RUN;
        end

        ST_ERROR: state_q <= ST_ERROR;

        default: state_q <= ST_IDLE;
      endcase
    end
  end

  // ---------------------------------------------------------------------
  // Boot copy master and the service-bus ownership mux.
  // ---------------------------------------------------------------------
  besm6_boot_copy u_copy (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(1'b0),
    .start_i(copy_start),
    .busy_o(boot_busy),
    .done_o(boot_copy_terminal_done),
    .error_o(boot_copy_error),
    .copy_start_o(boot_copy_start),
    .copy_busy_i(rom_copy_busy),
    .copy_done_i(rom_copy_done),
    .copy_valid_i(rom_copy_valid),
    .copy_addr_i(rom_copy_addr),
    .copy_wdata_i(rom_copy_wdata),
    .copy_ready_o(boot_copy_ready),
    .service_req_o(copy_service_req),
    .service_write_o(copy_service_write),
    .service_addr_o(copy_service_addr),
    .service_wdata_o(copy_service_wdata),
    .service_be_o(copy_service_be),
    .service_size_o(copy_service_size),
    .service_ready_i(copy_service_ready),
    .service_rdata_i(service_rdata),
    .service_error_i(copy_service_error)
  );

  assign copy_start = boot_enable_i && (state_q == ST_START);

  // ---------------------------------------------------------------------
  // Service-bus ownership.  The arbiter replaces the old two-way mux; the
  // pre-arbiter fallback wiring (documented for comparison) was:
  //   service_req   = boot_active ? copy_service_req   : xc_mem_req;
  //   service_write = boot_active ? copy_service_write : xc_mem_write;
  //   service_addr  = boot_active ? copy_service_addr  : {9'd0, xc_mem_addr};
  //   service_wdata = boot_active ? copy_service_wdata : xc_mem_wdata;
  //   service_be    = boot_active ? copy_service_be    : 6'h3F;
  //   service_size  = boot_active ? copy_service_size  : 2'b00;
  // The copy engine is selected only while boot_active_i is high; the wrapper
  // wins post-boot and external DMA is the starvation-protected third master.
  // ---------------------------------------------------------------------
  assign copy_service_ready = svc_boot_ready;
  assign copy_service_error = svc_boot_error;
  assign xc_mem_ready       = svc_wrap_ready;
  assign xc_mem_rdata       = svc_wrap_rdata;

  besm6_service_arbiter u_service_arb (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),
    .boot_active_i(boot_active),

    .m_boot_req_i(copy_service_req),
    .m_boot_write_i(copy_service_write),
    .m_boot_addr_i(copy_service_addr),
    .m_boot_wdata_i(copy_service_wdata),
    .m_boot_be_i(copy_service_be),
    .m_boot_size_i(copy_service_size),
    .m_boot_ready_o(svc_boot_ready),
    .m_boot_rdata_o(svc_boot_rdata),
    .m_boot_error_o(svc_boot_error),

    .m_wrap_req_i(xc_mem_req),
    .m_wrap_write_i(xc_mem_write),
    .m_wrap_addr_i({9'd0, xc_mem_addr}),
    .m_wrap_wdata_i(xc_mem_wdata),
    .m_wrap_be_i(6'h3F),
    .m_wrap_size_i(2'b00),
    .m_wrap_ready_o(svc_wrap_ready),
    .m_wrap_rdata_o(svc_wrap_rdata),
    .m_wrap_error_o(svc_wrap_error),

    .m_ext_req_i(ext_service_req),
    .m_ext_write_i(ext_service_write),
    .m_ext_addr_i(ext_service_addr),
    .m_ext_wdata_i(ext_service_wdata),
    .m_ext_be_i(ext_service_be),
    .m_ext_size_i(ext_service_size),
    .m_ext_ready_o(svc_ext_ready),
    .m_ext_rdata_o(svc_ext_rdata),
    .m_ext_error_o(svc_ext_error),

    .s_req_o(service_req),
    .s_write_o(service_write),
    .s_addr_o(service_addr),
    .s_wdata_o(service_wdata),
    .s_be_o(service_be),
    .s_size_o(service_size),
    .s_ready_i(service_ready),
    .s_rdata_i(service_rdata),
    .s_error_i(service_error),

    .owner_o(svc_owner),
    .grant_o(svc_grant),
    .busy_o(svc_busy),
    .complete_o(svc_complete),
    .blocked_o(svc_blocked)
  );

  assign ext_service_ready_o  = svc_ext_ready;
  assign ext_service_rdata_o  = svc_ext_rdata;
  assign ext_service_error_o  = svc_ext_error;
  assign ext_service_owner_o  = svc_owner;
  assign ext_service_busy_o   = svc_busy;
  assign ext_service_grant_o  = svc_grant[2];

  // ---------------------------------------------------------------------
  // CPU.  xc boundary -> hosted wrapper; IRQ boundary -> controller.
  // ---------------------------------------------------------------------
  generate
    if (PIPE_CORE) begin : g_pipe_cpu
        besm6_cpu_top_pipe u_cpu (
          .clk(clk),
          .rst(rst_cpu),
          .clear_i(clear_i),
          .privileged_i(privileged_i),
          .boot_load_i(cpu_boot_load),
          .boot_k_i(cpu_boot_k),
          .boot_h_i(cpu_boot_h),

          .fetch_addr_o(cpu_fetch_addr),
          .fetch_req_o(cpu_fetch_req),
          .fetch_ready_i(cpu_fetch_ready),
          .fetch_data_i(cpu_fetch_data),
          .fetch_error_i(cpu_fetch_error),

          .mem_req_o(cpu_mem_req),
          .mem_write_o(cpu_mem_write),
          .mem_addr_o(cpu_mem_addr),
          .mem_wdata_o(cpu_mem_wdata),
          .mem_be_o(cpu_mem_be),
          .mem_size_o(cpu_mem_size),
          .mem_ready_i(cpu_mem_ready),
          .mem_rdata_i(cpu_mem_rdata),
          .mem_error_i(cpu_mem_error),

          .xc_req_o(xc_req),
          .xc_opcode_o(xc_opcode),
          .xc_ea_o(xc_ea),
          .xc_m14_o(xc_m14),
          .xc_a_o(xc_a),
          .xc_r_o(xc_r),
          .xc_return_k_o(xc_return_k),
          .xc_return_h_o(xc_return_h),
          .xc_supervisor_o(xc_supervisor),
          .xc_privileged_o(xc_privileged),
          .xc_done_i(xc_done),
          .xc_a_i(xc_a_result),
          .xc_a_we_i(xc_a_we),
          .xc_r_i(xc_r_result),
          .xc_r_we_i(xc_r_we),
          .xc_halt_i(xc_halt),
          .xc_trap_i(xc_trap),
          .xc_unsupported_i(xc_unsupported),
          .xc_vector_i(xc_vector),
          .xc_intercept_set_i(xc_intercept_set),

          .irq_i(cpu_irq),
          .irq_vector_i(cpu_irq_vector),
          .irq_ack_o(irq_ack_o),
          .irq_return_k_o(irq_return_k_o),
          .irq_return_h_o(irq_return_h_o),
          .irq_supervisor_o(irq_supervisor_o),

          .sup_mode_o(sup_mode_o),
          .sup_saved_flags_o(sup_saved_flags_o),
          .sup_m26_o(sup_m26_o),
          .sup_m27_o(sup_m27_o),
          .sup_status_o(sup_status_o),
          .sup_ret_o(sup_ret_pulse),

          .dbg_arm_valid_i(wr_dbg_arm_valid),
          .dbg_arm_xfer_i(wr_dbg_arm_xfer),
          .dbg_arm_mode_i(wr_dbg_arm_mode),
          .dbg_arm_watch_i(wr_dbg_arm_watch),
          .dbg_arm_cont_i(wr_dbg_arm_cont),
          .dbg_prev_abort_o(dbg_prev_abort_o),
          .dbg_fetch_armed_o(dbg_fetch_armed_o),
          .dbg_mem_armed_o(dbg_mem_armed_o),
          .dbg_mode_o(dbg_mode_o),
          .dbg_watch_addr_o(dbg_watch_addr_o),
          .dbg_hit_o(dbg_hit_o),
          .dbg_hit_cont_o(dbg_hit_cont_o),

          .commit_o(commit_o),
          .halt_o(halt_o),
          .trap_o(trap_o),
          .unsupported_o(unsupported_o),
          .valid_o(valid_o),
          .hold_o(hold_o),
          .retired_o(retired_o),
          .opcode_o(opcode_o),
          .stage_o(stage_o),
          .a_o(a_o),
          .y_o(y_o),
          .r_o(r_o),
          .k_o(k_o),
          .h_o(h_o),
          .c_o(c_o),
          .c_active_o(c_active_o),
          .ea_o(ea_o),
          .effective_addr_o(effective_addr_o),
          .m_flat_o(m_flat_o)
        );
    end else begin : g_golden_cpu
        besm6_cpu_top u_cpu (
          .clk(clk),
          .rst(rst_cpu),
          .clear_i(clear_i),
          .privileged_i(privileged_i),
          .boot_load_i(cpu_boot_load),
          .boot_k_i(cpu_boot_k),
          .boot_h_i(cpu_boot_h),

          .fetch_addr_o(cpu_fetch_addr),
          .fetch_req_o(cpu_fetch_req),
          .fetch_ready_i(cpu_fetch_ready),
          .fetch_data_i(cpu_fetch_data),
          .fetch_error_i(cpu_fetch_error),

          .mem_req_o(cpu_mem_req),
          .mem_write_o(cpu_mem_write),
          .mem_addr_o(cpu_mem_addr),
          .mem_wdata_o(cpu_mem_wdata),
          .mem_be_o(cpu_mem_be),
          .mem_size_o(cpu_mem_size),
          .mem_ready_i(cpu_mem_ready),
          .mem_rdata_i(cpu_mem_rdata),
          .mem_error_i(cpu_mem_error),

          .xc_req_o(xc_req),
          .xc_opcode_o(xc_opcode),
          .xc_ea_o(xc_ea),
          .xc_m14_o(xc_m14),
          .xc_a_o(xc_a),
          .xc_r_o(xc_r),
          .xc_return_k_o(xc_return_k),
          .xc_return_h_o(xc_return_h),
          .xc_supervisor_o(xc_supervisor),
          .xc_privileged_o(xc_privileged),
          .xc_done_i(xc_done),
          .xc_a_i(xc_a_result),
          .xc_a_we_i(xc_a_we),
          .xc_r_i(xc_r_result),
          .xc_r_we_i(xc_r_we),
          .xc_halt_i(xc_halt),
          .xc_trap_i(xc_trap),
          .xc_unsupported_i(xc_unsupported),
          .xc_vector_i(xc_vector),
          .xc_intercept_set_i(xc_intercept_set),

          .irq_i(cpu_irq),
          .irq_vector_i(cpu_irq_vector),
          .irq_ack_o(irq_ack_o),
          .irq_return_k_o(irq_return_k_o),
          .irq_return_h_o(irq_return_h_o),
          .irq_supervisor_o(irq_supervisor_o),

          .sup_mode_o(sup_mode_o),
          .sup_saved_flags_o(sup_saved_flags_o),
          .sup_m26_o(sup_m26_o),
          .sup_m27_o(sup_m27_o),
          .sup_status_o(sup_status_o),
          .sup_ret_o(sup_ret_pulse),

          .dbg_arm_valid_i(wr_dbg_arm_valid),
          .dbg_arm_xfer_i(wr_dbg_arm_xfer),
          .dbg_arm_mode_i(wr_dbg_arm_mode),
          .dbg_arm_watch_i(wr_dbg_arm_watch),
          .dbg_arm_cont_i(wr_dbg_arm_cont),
          .dbg_prev_abort_o(dbg_prev_abort_o),
          .dbg_fetch_armed_o(dbg_fetch_armed_o),
          .dbg_mem_armed_o(dbg_mem_armed_o),
          .dbg_mode_o(dbg_mode_o),
          .dbg_watch_addr_o(dbg_watch_addr_o),
          .dbg_hit_o(dbg_hit_o),
          .dbg_hit_cont_o(dbg_hit_cont_o),

          .commit_o(commit_o),
          .halt_o(halt_o),
          .trap_o(trap_o),
          .unsupported_o(unsupported_o),
          .valid_o(valid_o),
          .hold_o(hold_o),
          .retired_o(retired_o),
          .opcode_o(opcode_o),
          .stage_o(stage_o),
          .a_o(a_o),
          .y_o(y_o),
          .r_o(r_o),
          .k_o(k_o),
          .h_o(h_o),
          .c_o(c_o),
          .c_active_o(c_active_o),
          .ea_o(ea_o),
          .effective_addr_o(effective_addr_o),
          .m_flat_o(m_flat_o)
        );
    end
  endgenerate

  // Derived CPU memory handshake with the registered fault response and the
  // boot overlay mux on the read-data path.
  assign cpu_fetch_ready = fetch_fault_seen_q | bus_fetch_ready;
  assign cpu_fetch_error = fetch_fault_seen_q | bus_fetch_error;
  assign cpu_fetch_data  = fetch_fault_seen_q ? 48'd0 :
                            (boot_overlay_en_o && boot_fetch_ov_hit)
                            ? boot_fetch_ov_rdata : bus_fetch_rdata;

  assign cpu_mem_ready   = data_fault_seen_q | bus_data_ready;
  assign cpu_mem_error   = data_fault_seen_q | bus_data_error;
  assign cpu_mem_rdata   = data_fault_seen_q ? 48'd0 :
                           (boot_overlay_en_o && boot_ov_hit && cpu_mem_req)
                           ? boot_ov_rdata : bus_data_rdata;

  // ---------------------------------------------------------------------
  // Shared bus.  Fetch/data addresses come from the translated MMU paddr.
  // ---------------------------------------------------------------------
  besm6_bus u_bus (
    .clk(clk),
    .rst(rst_cpu),
    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .fetch_req_i(bus_fetch_req),
    .fetch_write_i(1'b0),
    .fetch_addr_i({9'd0, fetch_mmu_paddr}),
    .fetch_wdata_i(48'd0),
    .fetch_be_i(6'h3F),
    .fetch_size_i(2'b00),
    .fetch_ready_o(bus_fetch_ready),
    .fetch_rdata_o(bus_fetch_rdata),
    .fetch_error_o(bus_fetch_error),

    .data_req_i(bus_data_req),
    .data_write_i(cpu_mem_write),
    .data_addr_i({9'd0, data_mmu_paddr}),
    .data_wdata_i(cpu_mem_wdata),
    .data_be_i(cpu_mem_be),
    .data_size_i(cpu_mem_size),
    .data_ready_o(bus_data_ready),
    .data_rdata_o(bus_data_rdata),
    .data_error_o(bus_data_error),

    .service_req_i(service_req),
    .service_write_i(service_write),
    .service_addr_i(service_addr),
    .service_wdata_i(service_wdata),
    .service_be_i(service_be),
    .service_size_i(service_size),
    .service_ready_o(service_ready),
    .service_rdata_o(service_rdata),
    .service_error_o(service_error),

    .mc_req_o(mc_req),
    .mc_write_o(mc_write),
    .mc_addr_o(mc_addr),
    .mc_wdata_o(mc_wdata),
    .mc_be_o(mc_be),
    .mc_size_o(mc_size),
    .mc_src_o(mc_src),
    .mc_ready_i(mc_ready),
    .mc_rdata_i(mc_rdata),
    .mc_error_i(mc_error)
  );

  assign mc_fetch_req = mc_req && (mc_src == MC_SRC_FETCH);
  assign mc_data_req  = mc_req && (mc_src != MC_SRC_FETCH);

  assign mc_ready = (mc_src == MC_SRC_FETCH) ? mc_fetch_ready : mc_data_ready;
  assign mc_rdata = (mc_src == MC_SRC_FETCH) ? mc_fetch_rdata : mc_data_rdata;
  assign mc_error = (mc_src == MC_SRC_FETCH) ? mc_fetch_error : mc_data_error;

  besm6_mem_controller #(.ADDR_W(PHYS_ADDR_W)) u_mc (
    .clk(clk),
    .rst(rst_mem),
    .clear_i(clear_i),

    .data_req_i(mc_data_req),
    .data_write_i(mc_write),
    .data_addr_i(mc_addr),
    .data_wdata_i(mc_wdata),
    .data_be_i(mc_be),
    .data_size_i(mc_size),
    .data_ready_o(mc_data_ready),
    .data_rdata_o(mc_data_rdata),
    .data_error_o(mc_data_error),

    .fetch_req_i(mc_fetch_req),
    .fetch_addr_i(mc_addr),
    .fetch_ready_o(mc_fetch_ready),
    .fetch_rdata_o(mc_fetch_rdata),
    .fetch_error_o(mc_fetch_error),

    .mem_req_o(sram_req_o),
    .mem_write_o(sram_write_o),
    .mem_addr_o(sram_addr_o),
    .mem_wdata_o(sram_wdata_o),
    .mem_be_o(sram_be_o),
    .mem_ready_i(sram_ready_i),
    .mem_rdata_i(sram_rdata_i),
    .mem_error_i(sram_error_i),

    .page_write_protect_i(1'b0),
    .refresh_busy_i(dram_refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o)
  );

  // ---------------------------------------------------------------------
  // Interrupt controller: bridge aggregate is source 0; bridge vector base.
  // ---------------------------------------------------------------------
  besm6_irq_ctrl u_irq (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),
    .irq_src_i({7'd0, bridge_irq}),
    .irq_mask_i(irq_mask_i),
    .irq_ack_i(irq_ack_o),
    .irq_vector_base_i(bridge_irq_vector),
    .irq_o(cpu_irq),
    .irq_vector_o(cpu_irq_vector),
    .pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o)
  );

  assign irq_vector_o = cpu_irq_vector;

  // ---------------------------------------------------------------------
  // Supervisor policy/status.  Decisions are observational, as in
  // besm6_soc_top; the hosted wrapper owns the CPU xc result handshake.
  // ---------------------------------------------------------------------
  assign current_privileged = privileged_i | irq_supervisor_o;

  besm6_supervisor u_sup (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),

    .profile_hosted_i(sup_profile_hosted_i),
    .profile_we_i(1'b1),
    .profile_hosted_o(sup_profile_hosted_o),

    .supervisor_ret_i(sup_ret_pulse),
    .privileged_o(sup_privileged_o),
    .saved_privileged_o(sup_saved_privileged_o),

    .xc_req_i(xc_req),
    .xc_opcode_i(xc_opcode),
    .xc_supervisor_i(xc_supervisor),
    .xc_privileged_i(xc_privileged),

    .xc_vector_valid_o(sup_xc_vector_valid_o),
    .xc_vector_o(sup_xc_vector_o),
    .service_select_o(sup_service_select_o),
    .xc_trap_o(sup_xc_trap_o),

    .service_present_i(sup_service_present_i),
    .service_present_we_i(1'b1),
    .service_present_o(sup_service_present_o),
    .hardware_service_mask_i(hardware_service_mask_i),

    .fault_we_i(1'b0),
    .fault_code_i(4'd0),
    .fault_opcode_i(7'd0),
    .fault_vector_i(9'd0),
    .fault_addr_i(15'd0),
    .fault_privileged_i(1'b0),
    .fault_index_i(2'd0),
    .fault_log_o(),
    .fault_log_valid_o(),
    .fault_count_o(sup_fault_count_o),
    .fault_overflow_o(sup_fault_overflow_o),
    .fault_last_code_o(sup_fault_last_code_o)
  );

  // ---------------------------------------------------------------------
  // Hosted services wrapper.  Service memory uses the service-bus master
  // selected above; media memory, chars and print lifecycle are exposed.
  // ---------------------------------------------------------------------
  besm6_xc_wrapper #(
    // The RTC (E50 067 DATE*, CTIME/STIME) derives its 10 Hz tick from this.
    .CLK_HZ(CLK_HZ),
    .ENABLE_MATH(ENABLE_MATH),
    .ENABLE_PRINT(ENABLE_PRINT),
    .ENABLE_MEDIA(ENABLE_MEDIA)
  ) u_xc (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),

    .profile_hosted_i(profile_hosted_i),
    .profile_we_i(1'b1),
    .profile_hosted_o(),
    .service_present_i(service_present_i),
    .service_present_we_i(1'b1),
    .service_present_o(),
    .hardware_service_mask_i(hardware_service_mask_i),

    // See besm6_soc_full_top: the CPU's xc_supervisor_o is high for every
    // extracode, while the dispatcher's input is the narrower boundary class.
    // The six boundary opcodes never reach the wrapper, so tying this low is
    // the correct integration and keeps hosted *64 printing.
    .xc_supervisor_i(1'b0),
    .xc_privileged_i(xc_privileged),
    .supervisor_ret_i(sup_ret_pulse),
    .xc_vector_valid_o(xc_vector),
    .xc_vector_o(xc_vector_o),
    .xc_service_o(xc_service_o),
    .privileged_o(),
    .saved_privileged_o(),

    .req_i(xc_req),
    .opcode_i(xc_opcode),
    .ea_i(xc_ea),
    .m14_i(xc_m14),
    .a_i(xc_a),
    .r_i(xc_r),
    .m_flat_i(m_flat_o),

    .dbg_arm_valid_o(wr_dbg_arm_valid),
    .dbg_arm_xfer_o(wr_dbg_arm_xfer),
    .dbg_arm_print_o(dbg_arm_print_o),
    .dbg_arm_mode_o(wr_dbg_arm_mode),
    .dbg_arm_watch_o(wr_dbg_arm_watch),
    .dbg_arm_cont_o(wr_dbg_arm_cont),
    .dbg_k_i(k_o),
    .dbg_h_i(h_o),

    .done_o(xc_done),
    .a_o(xc_a_result),
    .a_we_o(xc_a_we),
    .r_o(xc_r_result),
    .r_we_o(xc_r_we),
    .halt_o(xc_halt),
    .trap_o(xc_trap),
    .unsupported_o(xc_unsupported),
    .intercept_set_o(xc_intercept_set),
    .busy_o(),

    .char_o(char_o),
    .char_we_o(char_we_o),

    .print_deferred_i(print_deferred_i),
    .print_finish_now_i(print_finish_now_i),
    .print_finished_o(print_finished_o),

    .mem_req_o(xc_mem_req),
    .mem_write_o(xc_mem_write),
    .mem_addr_o(xc_mem_addr),
    .mem_wdata_o(xc_mem_wdata),
    .mem_rdata_i(xc_mem_rdata),
    .mem_ready_i(xc_mem_ready),

    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i),

    .volume_query_req_o(volume_query_req_o),
    .volume_query_index_o(volume_query_index_o),
    .volume_query_ack_i(volume_query_ack_i),
    .volume_query_id_i(volume_query_id_i),
    .volume_query_present_i(volume_query_present_i),
    .volume_query_writable_i(volume_query_writable_i),
    .volume_attach_index_o(volume_attach_index_o),
    .volume_attach_unit_o(volume_attach_unit_o),
    .volume_attach_writable_o(volume_attach_writable_o),
    .file_req_o(file_req_o),
    .file_op_o(file_op_o),
    .file_disc_o(file_disc_o),
    .file_name_o(file_name_o),
    .file_unit_o(file_unit_o),
    .file_index_o(file_index_o),
    .file_zones_o(file_zones_o),
    .file_write_o(file_write_o),
    .file_ack_i(file_ack_i),
    .file_offset_i(file_offset_i),
    .file_error_i(file_error_i),
    .file_slot_i(file_slot_i),
    .file_slot_valid_i(file_slot_valid_i),
    .file_slot_zones_i(file_slot_zones_i),
    .release_pulse_o(release_pulse_o),
    .release_mask_o(release_mask_o),
    .attach_pulse_o(attach_pulse_o),
    .attach_mask_o(attach_mask_o),
    .attach_unit_o(attach_unit_o),
    .attach_slot_o(attach_slot_o),
    .attach_writable_o(attach_writable_o),
    .attach_kind_o(attach_kind_o),
    .attach_zero_o(attach_zero_o),

    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i),

    .mmio_req_o(xc_mmio_req),
    .mmio_write_o(xc_mmio_write),
    .mmio_addr_o(xc_mmio_addr),
    .mmio_wdata_o(xc_mmio_wdata),
    .mmio_be_o(xc_mmio_be),
    .mmio_size_o(xc_mmio_size),
    .mmio_ready_i(xc_mmio_ready),
    .mmio_rdata_i(xc_mmio_rdata),
    .mmio_error_i(xc_mmio_error)
  );

  assign dbg_arm_valid_o = wr_dbg_arm_valid;
  assign dbg_arm_xfer_o  = wr_dbg_arm_xfer;
  assign dbg_arm_mode_o  = wr_dbg_arm_mode;
  assign dbg_arm_watch_o = wr_dbg_arm_watch;
  assign dbg_arm_cont_o  = wr_dbg_arm_cont;

  assign xc_req_o          = xc_req;
  assign xc_opcode_o       = xc_opcode;
  assign xc_ea_o           = xc_ea;
  assign xc_m14_o          = xc_m14;
  assign xc_a_o            = xc_a;
  assign xc_r_o            = xc_r;
  assign xc_return_k_o     = xc_return_k;
  assign xc_return_h_o     = xc_return_h;
  assign xc_supervisor_o   = xc_supervisor;
  assign xc_privileged_o   = xc_privileged;
  assign xc_vector_valid_o = xc_vector;
  assign sup_ret_o         = sup_ret_pulse;

  // ---------------------------------------------------------------------
  // Peripheral bridge: sys_* CSR master, IRQ aggregate, real UART/timer.
  //
  // The external sys_* agent and the guest/supervisor *77 MMIO path share the
  // bridge's single slave port.  With no guest request the external path is
  // unchanged (static priority); the guest path has a starvation escape.
  // ---------------------------------------------------------------------
  besm6_guest_mmio u_guest_mmio (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),

    .req_i(sys_req_i),
    .write_i(sys_write_i),
    .addr_i(sys_addr_i),
    .wdata_i(sys_wdata_i),
    .be_i(sys_be_i),
    .size_i(sys_size_i),
    .ready_o(sys_ready_o),
    .rdata_o(sys_rdata_o),
    .error_o(sys_error_o),

    .guest_req_i(xc_mmio_req),
    .guest_write_i(xc_mmio_write),
    .guest_addr_i(xc_mmio_addr),
    .guest_wdata_i(xc_mmio_wdata),
    .guest_be_i(xc_mmio_be),
    .guest_size_i(xc_mmio_size),
    .guest_ready_o(xc_mmio_ready),
    .guest_rdata_o(xc_mmio_rdata),
    .guest_error_o(xc_mmio_error),

    .br_req_o(bridge_req),
    .br_write_o(bridge_write),
    .br_addr_o(bridge_addr),
    .br_wdata_o(bridge_wdata),
    .br_be_o(bridge_be),
    .br_size_o(bridge_size),
    .br_ready_i(bridge_ready),
    .br_rdata_i(bridge_rdata),
    .br_error_i(bridge_error),

    .owner_o(bridge_owner),
    .busy_o(bridge_busy),
    .grant_o(bridge_grant)
  );

  besm6_periph_bridge u_bridge (
    .clk(clk),
    .rst(rst_io),

    .req_i(bridge_req),
    .write_i(bridge_write),
    .addr_i(bridge_addr),
    .wdata_i(bridge_wdata),
    .be_i(bridge_be),
    .size_i(bridge_size),
    .ready_o(bridge_ready),
    .rdata_o(bridge_rdata),
    .error_o(bridge_error),

    .irq_src_i({7'd0, timer_irq}),
    .irq_o(bridge_irq),
    .irq_vector_o(bridge_irq_vector),

    .uart_rx_valid_i(uart_rx_valid),
    .uart_rx_data_i(uart_rx_data),

    // Math/print/media request windows are not attached in this top.
    .math_req_o(),
    .math_write_o(),
    .math_addr_o(),
    .math_wdata_o(),
    .math_done_i(1'b0),
    .math_rdata_i(48'd0),

    .print_req_o(),
    .print_write_o(),
    .print_addr_o(),
    .print_wdata_o(),
    .print_done_i(1'b0),
    .print_rdata_i(48'd0),

    .media_req_o(),
    .media_write_o(),
    .media_addr_o(),
    .media_wdata_o(),
    .media_done_i(1'b0),
    .media_rdata_i(48'd0),

    .uart_req_o(uart_req),
    .uart_write_o(uart_wr),
    .uart_addr_o(uart_addr),
    .uart_wdata_o(uart_wdata),
    .uart_done_i(uart_done),
    .uart_rdata_i(uart_rdata),

    .timer_req_o(timer_req),
    .timer_write_o(timer_wr),
    .timer_addr_o(timer_addr),
    .timer_wdata_o(timer_wdata),
    .timer_done_i(timer_done),
    .timer_rdata_i(timer_rdata),

    .periph_sel_o(periph_sel_o),
    .periph_busy_o(periph_busy_o)
  );

  assign periph_irq_o        = bridge_irq;
  assign periph_irq_vector_o = bridge_irq_vector;

  // ---------------------------------------------------------------------
  // Real UART and its 0xFF0B00 request-window adapter.
  // ---------------------------------------------------------------------
  logic [15:0] uart_baud_q;
  logic [7:0]  uart_tx_data_q;
  logic [7:0]  uart_rx_data_q;
  logic        uart_rx_valid_q;

  logic        uart_tx;
  logic        uart_tx_ready;
  logic        uart_tx_busy;
  logic        uart_rx_busy;
  logic        uart_frame_error;
  logic [4:0]  uart_status;

  logic        uart_tx_start;
  logic        uart_clear;

  logic        uart_req_d;
  logic        uart_pulse;
  logic        uart_wr_pulse;
  logic        uart_rd_pulse;

  logic [4:0]  uart_status_csr;
  assign uart_status_csr = {uart_frame_error, uart_rx_busy, uart_rx_valid_q,
                            uart_tx_busy, uart_tx_ready};

  assign uart_pulse    = uart_req && !uart_req_d;
  assign uart_wr_pulse = uart_pulse && uart_wr;
  assign uart_rd_pulse = uart_pulse && !uart_wr;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      uart_req_d <= 1'b0;
    else
      uart_req_d <= uart_req;
  end

  besm6_uart u_uart (
    .clk(clk),
    .rst(rst_io),
    .clear_i(uart_clear),
    .baud_div_i(uart_baud_q),
    .tx_start_i(uart_tx_start),
    .tx_data_i(uart_tx_data_q),
    .tx_o(uart_tx),
    .tx_ready_o(uart_tx_ready),
    .tx_busy_o(uart_tx_busy),
    .rx_i(uart_rx_i),
    .rx_data_o(uart_rx_data),
    .rx_valid_o(uart_rx_valid),
    .rx_busy_o(uart_rx_busy),
    .rx_frame_error_o(uart_frame_error),
    .status_o(uart_status)
  );

  assign uart_tx_o = uart_tx;

  // ---------------------------------------------------------------------
  // Real timer and its 0xFF0C00 request-window adapter.
  // ---------------------------------------------------------------------
  logic [47:0] timer_count;
  logic [47:0] timer_compare_o;
  logic        timer_match;
  logic        timer_enable_q;
  logic        timer_clear_q;
  logic        timer_ack_q;
  logic        timer_cmp_we;
  logic [47:0] timer_compare_wdata;

  logic        timer_req_d;
  logic        timer_pulse;
  logic        timer_wr_pulse;

  assign timer_pulse    = timer_req && !timer_req_d;
  assign timer_wr_pulse = timer_pulse && timer_wr;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      timer_req_d <= 1'b0;
    else
      timer_req_d <= timer_req;
  end

  besm6_timer #(.COUNT_W(48)) u_timer (
    .clk(clk),
    .rst(rst_io),
    .clear_i(timer_clear_q),
    .enable_i(timer_enable_q),
    .compare_we_i(timer_cmp_we),
    .compare_i(timer_compare_wdata),
    .compare_o(timer_compare_o),
    .count_o(timer_count),
    .match_o(timer_match),
    .irq_ack_i(timer_ack_q),
    .irq_o(timer_irq)
  );

  always_comb begin
    uart_done  = uart_req;
    timer_done = timer_req;

    uart_rdata  = 48'd0;
    timer_rdata = 48'd0;

    case (uart_addr)
      8'h00: uart_rdata = {32'd0, uart_baud_q};
      8'h04: uart_rdata = {40'd0, uart_tx_data_q};
      8'h0C: uart_rdata = {43'd0, uart_status_csr};
      8'h10: uart_rdata = {40'd0, uart_rx_data_q};
      default: uart_rdata = 48'd0;
    endcase

    case (timer_addr)
      8'h00: timer_rdata = timer_count;
      8'h08: timer_rdata = timer_compare_o;
      8'h18: timer_rdata = {45'd0, timer_irq, timer_match, timer_enable_q};
      default: timer_rdata = 48'd0;
    endcase

    uart_tx_start       = uart_wr_pulse && (uart_addr == 8'h08) &&
                          uart_wdata[0];
    uart_clear          = uart_wr_pulse && (uart_addr == 8'h14) &&
                          uart_wdata[0];

    timer_cmp_we        = timer_wr_pulse && (timer_addr == 8'h08);
    timer_compare_wdata = timer_wdata;
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      uart_baud_q     <= 16'd16;
      uart_tx_data_q  <= 8'd0;
      uart_rx_data_q  <= 8'd0;
      uart_rx_valid_q <= 1'b0;
      timer_enable_q  <= 1'b0;
      timer_clear_q   <= 1'b0;
      timer_ack_q     <= 1'b0;
    end else begin
      timer_clear_q <= 1'b0;
      timer_ack_q   <= 1'b0;

      if (uart_wr_pulse) begin
        case (uart_addr)
          8'h00: uart_baud_q    <= uart_wdata[15:0];
          8'h04: uart_tx_data_q <= uart_wdata[7:0];
          default: ;
        endcase
      end

      if (uart_clear) begin
        uart_rx_data_q  <= 8'd0;
        uart_rx_valid_q <= 1'b0;
      end else if (uart_rx_valid) begin
        uart_rx_data_q  <= uart_rx_data;
        uart_rx_valid_q <= 1'b1;
      end else if (uart_rd_pulse && (uart_addr == 8'h10)) begin
        uart_rx_valid_q <= 1'b0;
      end

      if (timer_wr_pulse && (timer_addr == 8'h10)) begin
        timer_enable_q <= timer_wdata[0];
        timer_clear_q  <= timer_wdata[1];
        timer_ack_q    <= timer_wdata[2];
      end
    end
  end

endmodule

`endif  // BESM6_SOC_COMPLETE_TOP_SV
