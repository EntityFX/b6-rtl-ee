// besm6_zynq_top -- Zynq-7020 profile of the BESM-6 SoC.
//
// Split of responsibilities:
//
//   PL (this top)
//     BESM-6 CPU/SoC, main memory, MMU (direct or paged), print/math/media
//     controller, peripheral bridge, UART, AXI plumbing and the PS control
//     register block.
//
//   PS (ARM, fpga/zynq/ps/)
//     SD card, FAT, file catalogue, media image store (drums/disks), page
//     swap policy and the service daemon that answers the PL registers.
//
// Reused shared layer (merged from main):
//   * besm6_soc_complete_top with MEM_WORDS/PHYS_ADDR_W/PAGED_MMU;
//   * besm6_mem_bsram (32K/64K) and besm6_mem_extsram (128K);
//   * besm6_mmu (PADDR_W) and besm6_mmu_paged (present/modified/referenced,
//     page faults, RP/RZ import).
// Zynq-specific additions:
//   * besm6_zynq_mem: second (PS) word port and arbiter over the shared store;
//   * besm6_zynq_axil_ctrl: PS control/catalog/mailbox/swap register block;
//   * besm6_zynq_media_axi: media store AXI-Lite master to PS DDR.
//
// Memory configurations (MEM_WORDS / PHYS_ADDR_W):
//
//   32K x 48  (1.5 Mib)  MEM_WORDS=32768  PHYS_ADDR_W=15  BRAM  (default)
//   64K x 48  (3.0 Mib)  MEM_WORDS=65536  PHYS_ADDR_W=16  BRAM
//   128K x 48 (6.0 Mib)  MEM_WORDS=131072 PHYS_ADDR_W=17  EXTERNAL SRAM
//
// 32K and 64K fit the 7020 4.9 Mb BRAM array budget on paper (the 64K array
// alone is ~61%); 128K is 6.29 Mb and cannot fit, so it uses the external-SRAM
// backend (or, alternatively, a PS DDR service).  These are configuration
// choices, not fit or timing claims.
//
// Paging is opt-in: PAGED_MMU=0 keeps the historical direct MMU and the
// default 32K behaviour.  PAGED_MMU=1 selects besm6_mmu_paged; the PS sets
// paging_enable_i/assignment_blocked_i and the PTE/RP/RZ table through the
// control block.  The MMU bypass bit resets to 1 and paging_enable resets to
// 0, so a cold boot is still direct.
`ifndef BESM6_ZYNQ_TOP_SV
`define BESM6_ZYNQ_TOP_SV

module besm6_zynq_top #(
  parameter int unsigned MEM_WORDS     = 32768,
  parameter int unsigned PHYS_ADDR_W   = (MEM_WORDS <= 32768) ? 15 :
                                         (MEM_WORDS <= 65536) ? 16 : 17,
  parameter bit          EXTERNAL_SRAM = (MEM_WORDS > 65536),
  parameter bit          PAGED_MMU     = 1'b0,
  parameter int unsigned AXI_ADDR_W    = 12,
  parameter int unsigned AXI_DATA_W    = 64,
  // Reserved PS DDR byte base for the media image (see block design).
  parameter logic [31:0] MEDIA_AXI_BASE = 32'h0000_0000
) (
  input  logic                       pl_clk,
  input  logic                       pl_resetn,      // active-low PS reset

  // Console.
  output logic                       uart_tx,
  input  logic                       uart_rx,

  // PS -> PL AXI4-Lite control slave.
  input  logic [AXI_ADDR_W-1:0]      s_axi_awaddr,
  input  logic                       s_axi_awvalid,
  output logic                       s_axi_awready,
  input  logic [AXI_DATA_W-1:0]      s_axi_wdata,
  input  logic [(AXI_DATA_W/8)-1:0]  s_axi_wstrb,
  input  logic                       s_axi_wvalid,
  output logic                       s_axi_wready,
  output logic [1:0]                 s_axi_bresp,
  output logic                       s_axi_bvalid,
  input  logic                       s_axi_bready,
  input  logic [AXI_ADDR_W-1:0]      s_axi_araddr,
  input  logic                       s_axi_arvalid,
  output logic                       s_axi_arready,
  output logic [AXI_DATA_W-1:0]      s_axi_rdata,
  output logic [1:0]                 s_axi_rresp,
  output logic                       s_axi_rvalid,
  input  logic                       s_axi_rready,

  // PL -> PS AXI4-Lite media master.
  output logic [31:0]                m_axi_media_awaddr,
  output logic                       m_axi_media_awvalid,
  input  logic                       m_axi_media_awready,
  output logic [AXI_DATA_W-1:0]      m_axi_media_wdata,
  output logic [(AXI_DATA_W/8)-1:0]  m_axi_media_wstrb,
  output logic                       m_axi_media_wvalid,
  input  logic                       m_axi_media_wready,
  input  logic [1:0]                 m_axi_media_bresp,
  input  logic                       m_axi_media_bvalid,
  output logic                       m_axi_media_bready,
  output logic [31:0]                m_axi_media_araddr,
  output logic                       m_axi_media_arvalid,
  input  logic                       m_axi_media_arready,
  input  logic [AXI_DATA_W-1:0]      m_axi_media_rdata,
  input  logic [1:0]                 m_axi_media_rresp,
  input  logic                       m_axi_media_rvalid,
  output logic                       m_axi_media_rready,

  // External 48-bit word SRAM (besm6_mem_extsram pin set; used when
  // EXTERNAL_SRAM=1).  The board top drives the physical inout DQ bus.
  output logic [PHYS_ADDR_W-1:0]     ext_sram_addr,
  output logic [47:0]                ext_sram_dq_o,
  input  logic [47:0]                ext_sram_dq_i,
  output logic                       ext_sram_dq_oe,
  output logic [5:0]                 ext_sram_be_n,
  output logic                       ext_sram_cs_n,
  output logic                       ext_sram_oe_n,
  output logic                       ext_sram_we_n,

  // Paged-MMU / swap seam (CSRs are in the control block; the fault/status
  // outputs come from besm6_soc_complete_top's paged integration).
  output logic                       paged_enable,
  output logic                       paged_assignment_blocked,
  output logic                       paged_protection_blocked,
  output logic                       paged_pte_we,
  output logic [4:0]                 paged_pte_index,
  output logic [15:0]                paged_pte_wdata,
  output logic [15:0]                paged_pte_rdata,
  output logic                       paged_rp_we,
  output logic [2:0]                 paged_rp_group,
  output logic [47:0]                paged_rp_wdata,
  output logic                       paged_rz_we,
  output logic [1:0]                 paged_rz_group,
  output logic [47:0]                paged_rz_wdata,
  output logic                       paged_page_fault,
  output logic [2:0]                 paged_fault_cause,
  output logic [14:0]                paged_fault_addr,
  output logic                       paged_dirty,

  // Interrupt to the PS (level; file mailbox, E57/E70/E71 doorbell or swap).
  output logic                       pl_irq
);
  // ---------------------------------------------------------------------
  // Reset: asynchronous assert, two-stage synchronous release.
  // ---------------------------------------------------------------------
  logic [1:0] rst_sync_q;
  logic       rst;

  always_ff @(posedge pl_clk or negedge pl_resetn) begin
    if (!pl_resetn)
      rst_sync_q <= 2'b00;
    else
      rst_sync_q <= {rst_sync_q[0], 1'b1};
  end
  assign rst = ~rst_sync_q[1];

  // ---------------------------------------------------------------------
  // Control block signals.
  // ---------------------------------------------------------------------
  logic        pl_clear;
  logic        pl_boot_enable;
  logic        pl_privileged;
  logic [14:0] pl_boot_k;
  logic        pl_boot_h;
  logic        pl_boot_load_pulse;
  logic [7:0]  pl_irq_mask;

  logic        sock_boot_done;
  logic        sock_boot_error;
  logic        sock_halt;
  logic        sock_trap;
  logic        sock_unsupported;
  logic        sock_periph_busy;
  logic        sock_service_boot_mode;
  logic        sock_page_fault;
  logic        sock_write_error;
  logic [63:0] sock_retired;
  logic [14:0] sock_k;
  logic        sock_h;
  logic [47:0] sock_a;
  logic [7:0]  sock_irq_pending;
  logic [2:0]  sock_irq_index;
  logic        sock_irq_valid;

  // Existing direct/paged MMU fault observation.
  logic        sock_mmu_fault;
  logic [2:0]  sock_mmu_fault_code;
  logic [PHYS_ADDR_W-1:0] sock_mmu_data_paddr;

  logic [7:0]  char_data;
  logic        char_we;

  logic        xc_req;
  logic [6:0]  xc_opcode;
  logic [14:0] xc_ea;
  logic [47:0] xc_a;
  logic        xc_service;
  logic        xc_vector_valid;
  logic [8:0]  xc_vector;

  logic        volume_query_req;
  logic [1:0]  volume_query_index;
  logic        volume_query_ack;
  logic [47:0] volume_query_id;
  logic        volume_query_present;
  logic        volume_query_writable;

  logic        media_config_we;
  logic [5:0]  media_unit;
  logic [47:0] media_tape_id;
  logic        media_present;
  logic        media_writable;

  logic        file_req;
  logic [1:0]  file_op;
  logic [47:0] file_disc;
  logic [47:0] file_name;
  logic [5:0]  file_unit;
  logic [28:0] file_index;
  logic [13:0] file_zones;
  logic        file_write;
  logic        file_ack;
  logic [28:0] file_offset;
  logic [5:0]  file_error;
  logic [1:0]  file_slot;
  logic        file_slot_valid;
  logic [8:0]  file_slot_zones;

  logic        mmu_bypass;
  logic        mmu_supervisor;
  logic        mmu_csr_we;
  logic [5:0]  mmu_csr_addr;
  logic [12:0] mmu_csr_wdata;
  logic        mmu_rom_en;
  logic [5:0]  mmu_rom_base;
  logic [5:0]  mmu_rom_end;

  // ---------------------------------------------------------------------
  // Memory ports.
  // ---------------------------------------------------------------------
  logic        sram_req;
  logic        sram_write;
  logic [PHYS_ADDR_W-1:0] sram_addr;
  logic [47:0] sram_wdata;
  logic [5:0]  sram_be;
  logic        sram_ready;
  logic [47:0] sram_rdata;
  logic        sram_error;

  logic        mem_win_req;
  logic        mem_win_write;
  logic [PHYS_ADDR_W-1:0] mem_win_addr;
  logic [47:0] mem_win_wdata;
  logic [5:0]  mem_win_be;
  logic        mem_win_ready;
  logic [47:0] mem_win_rdata;
  logic        mem_win_error;

  // ---------------------------------------------------------------------
  // Media storage ports.
  // ---------------------------------------------------------------------
  logic        media_mem_rd_req;
  logic [20:0] media_mem_rd_addr;
  logic        media_mem_rd_ready;
  logic [47:0] media_mem_rd_rdata;
  logic        media_mem_rd_error;
  logic        media_mem_wr_req;
  logic [20:0] media_mem_wr_addr;
  logic [47:0] media_mem_wr_wdata;
  logic        media_mem_wr_ready;
  logic        media_mem_wr_error;

  logic        mw_req;
  logic        mw_write;
  logic [20:0] mw_addr;
  logic [47:0] mw_wdata;
  logic        mw_ready;
  logic [47:0] mw_rdata;
  logic        mw_error;

  // ---------------------------------------------------------------------
  // Main SoC (shared parameterized top).
  // ---------------------------------------------------------------------
  besm6_soc_complete_top #(
    .MEM_WORDS(MEM_WORDS),
    .PHYS_ADDR_W(PHYS_ADDR_W),
    .PAGED_MMU(PAGED_MMU)
  ) u_soc (
    .clk(pl_clk),
    .rst(rst),
    .clear_i(pl_clear),
    .privileged_i(pl_privileged),

    .boot_enable_i(pl_boot_enable),
    .boot_load_i(pl_boot_load_pulse),
    .boot_k_i(pl_boot_k),
    .boot_h_i(pl_boot_h),
    .boot_done_o(sock_boot_done),
    .boot_error_o(sock_boot_error),
    .boot_copy_busy_o(),
    .boot_copy_done_o(),
    .boot_reset_k_o(),
    .boot_reset_h_o(),
    .boot_overlay_en_o(),
    .boot_ov_hit_o(),
    .boot_ov_rdata_o(),
    .service_boot_mode_o(sock_service_boot_mode),

    .ext_service_req(1'b0),
    .ext_service_write(1'b0),
    .ext_service_addr(24'd0),
    .ext_service_wdata(48'd0),
    .ext_service_be(6'h3F),
    .ext_service_size(2'd0),
    .ext_service_ready_o(),
    .ext_service_rdata_o(),
    .ext_service_error_o(),
    .ext_service_owner_o(),
    .ext_service_busy_o(),
    .ext_service_grant_o(),

    .refresh_req_i(1'b0),
    .refresh_ack_o(),

    .sram_req_o(sram_req),
    .sram_write_o(sram_write),
    .sram_addr_o(sram_addr),
    .sram_wdata_o(sram_wdata),
    .sram_be_o(sram_be),
    .sram_ready_i(sram_ready),
    .sram_rdata_i(sram_rdata),
    .sram_error_i(sram_error),

    .dram_refresh_busy_i(1'b0),
    .page_index_o(),
    .page_fault_o(sock_page_fault),
    .write_error_o(sock_write_error),

    .sys_req_i(1'b0),
    .sys_write_i(1'b0),
    .sys_addr_i(24'd0),
    .sys_wdata_i(48'd0),
    .sys_be_i(6'd0),
    .sys_size_i(2'd0),
    .sys_ready_o(),
    .sys_rdata_o(),
    .sys_error_o(),

    .uart_tx_o(uart_tx),
    .uart_rx_i(uart_rx),

    .irq_mask_i(pl_irq_mask),
    .irq_ack_o(),
    .irq_pending_o(sock_irq_pending),
    .irq_index_o(sock_irq_index),
    .irq_valid_o(sock_irq_valid),
    .irq_vector_o(),
    .irq_supervisor_o(),
    .irq_return_k_o(),
    .irq_return_h_o(),
    .periph_irq_o(),
    .periph_irq_vector_o(),
    .periph_sel_o(),
    .periph_busy_o(sock_periph_busy),

    .sup_profile_hosted_i(1'b1),
    .sup_service_present_i({80{1'b1}}),
    .sup_profile_hosted_o(),
    .sup_privileged_o(),
    .sup_saved_privileged_o(),
    .sup_mode_o(),
    .sup_saved_flags_o(),
    .sup_m26_o(),
    .sup_m27_o(),
    .sup_status_o(),
    .sup_ret_o(),
    .sup_xc_vector_valid_o(),
    .sup_xc_vector_o(),
    .sup_service_select_o(),
    .sup_xc_trap_o(),
    .sup_service_present_o(),
    .sup_fault_count_o(),
    .sup_fault_overflow_o(),
    .sup_fault_last_code_o(),

    .mmu_bypass_i(mmu_bypass),
    .mmu_supervisor_i(mmu_supervisor),
    .mmu_csr_we_i(mmu_csr_we),
    .mmu_csr_addr_i(mmu_csr_addr),
    .mmu_csr_wdata_i(mmu_csr_wdata),
    .mmu_rom_en_i(mmu_rom_en),
    .mmu_rom_base_i(mmu_rom_base),
    .mmu_rom_end_i(mmu_rom_end),
    .mmu_fetch_paddr_o(),
    .mmu_fetch_sys_addr_o(),
    .mmu_fetch_fault_o(),
    .mmu_fetch_fault_code_o(),
    .mmu_data_paddr_o(sock_mmu_data_paddr),
    .mmu_data_sys_addr_o(),
    .mmu_data_fault_o(),
    .mmu_data_fault_code_o(),
    .mmu_fault_o(sock_mmu_fault),
    .mmu_fault_code_o(sock_mmu_fault_code),
    .mmu_last_fault_o(),
    .mmu_last_fault_code_o(),
    .mmu_fetch_active_o(),
    .mmu_data_active_o(),
    .mmu_active_o(),

    .paging_enable_i(paged_enable),
    .assignment_blocked_i(paged_assignment_blocked),
    .protection_blocked_i(paged_protection_blocked),
    .pte_we_i(paged_pte_we),
    .pte_index_i(paged_pte_index),
    .pte_wdata_i(paged_pte_wdata),
    .pte_rdata_o(paged_pte_rdata),
    .rp_we_i(paged_rp_we),
    .rp_group_i(paged_rp_group),
    .rp_wdata_i(paged_rp_wdata),
    .rz_we_i(paged_rz_we),
    .rz_group_i(paged_rz_group),
    .rz_wdata_i(paged_rz_wdata),
    .mmu_page_fault_o(paged_page_fault),
    .mmu_page_fault_cause_o(paged_fault_cause),
    .mmu_page_fault_addr_o(paged_fault_addr),

    .profile_hosted_i(1'b1),
    .service_present_i({80{1'b1}}),

    .print_deferred_i(1'b0),
    .print_finish_now_i(1'b0),
    .print_finished_o(),

    .char_o(char_data),
    .char_we_o(char_we),

    .media_config_we_i(media_config_we),
    .media_unit_i(media_unit),
    .media_tape_id_i(media_tape_id),
    .media_present_i(media_present),
    .media_writable_i(media_writable),

    .volume_query_req_o(volume_query_req),
    .volume_query_index_o(volume_query_index),
    .volume_query_ack_i(volume_query_ack),
    .volume_query_id_i(volume_query_id),
    .volume_query_present_i(volume_query_present),
    .volume_query_writable_i(volume_query_writable),
    .volume_attach_index_o(),
    .volume_attach_unit_o(),
    .volume_attach_writable_o(),

    .file_req_o(file_req),
    .file_op_o(file_op),
    .file_disc_o(file_disc),
    .file_name_o(file_name),
    .file_unit_o(file_unit),
    .file_index_o(file_index),
    .file_zones_o(file_zones),
    .file_write_o(file_write),
    .file_ack_i(file_ack),
    .file_offset_i(file_offset),
    .file_error_i(file_error),
    .file_slot_i(file_slot),
    .file_slot_valid_i(file_slot_valid),
    .file_slot_zones_i(file_slot_zones),
    .release_pulse_o(),
    .release_mask_o(),
    .attach_pulse_o(),
    .attach_mask_o(),
    .attach_unit_o(),
    .attach_slot_o(),
    .attach_writable_o(),
    .attach_kind_o(),
    .attach_zero_o(),

    .media_mem_rd_req_o(media_mem_rd_req),
    .media_mem_rd_addr_o(media_mem_rd_addr),
    .media_mem_rd_ready_i(media_mem_rd_ready),
    .media_mem_rd_rdata_i(media_mem_rd_rdata),
    .media_mem_rd_error_i(media_mem_rd_error),
    .media_mem_wr_req_o(media_mem_wr_req),
    .media_mem_wr_addr_o(media_mem_wr_addr),
    .media_mem_wr_wdata_o(media_mem_wr_wdata),
    .media_mem_wr_ready_i(media_mem_wr_ready),
    .media_mem_wr_error_i(media_mem_wr_error),

    .dbg_arm_valid_o(),
    .dbg_arm_xfer_o(),
    .dbg_arm_mode_o(),
    .dbg_arm_watch_o(),
    .dbg_arm_cont_o(),
    .dbg_arm_print_o(),
    .dbg_prev_abort_o(),
    .dbg_fetch_armed_o(),
    .dbg_mem_armed_o(),
    .dbg_mode_o(),
    .dbg_watch_addr_o(),
    .dbg_hit_o(),
    .dbg_hit_cont_o(),

    .xc_req_o(xc_req),
    .xc_opcode_o(xc_opcode),
    .xc_ea_o(xc_ea),
    .xc_m14_o(),
    .xc_a_o(xc_a),
    .xc_r_o(),
    .xc_return_k_o(),
    .xc_return_h_o(),
    .xc_supervisor_o(),
    .xc_privileged_o(),
    .xc_service_o(xc_service),
    .xc_vector_valid_o(xc_vector_valid),
    .xc_vector_o(xc_vector),

    .commit_o(),
    .halt_o(sock_halt),
    .trap_o(sock_trap),
    .unsupported_o(sock_unsupported),
    .valid_o(),
    .hold_o(),
    .retired_o(sock_retired),
    .opcode_o(),
    .stage_o(),
    .a_o(sock_a),
    .y_o(),
    .r_o(),
    .k_o(sock_k),
    .h_o(sock_h),
    .c_o(),
    .c_active_o(),
    .ea_o(),
    .effective_addr_o(),
    .m_flat_o()
  );

  // Swap/status view.  In paged mode `mmu_page_fault_o` is the present/PTE
  // fault; in direct mode it is inactive and the direct MMU fault is used for
  // observability.  The dirty bit is a PS/software concern after write-back;
  // the PL exposes 0 until the swap engine owns it.
  assign paged_dirty = 1'b0;

  // ---------------------------------------------------------------------
  // PL main memory: shared backend plus the PS host window.
  // ---------------------------------------------------------------------
  besm6_zynq_mem #(
    .MEM_WORDS(MEM_WORDS),
    .PHYS_ADDR_W(PHYS_ADDR_W),
    .EXTERNAL_SRAM(EXTERNAL_SRAM)
  ) u_mem (
    .clk(pl_clk),
    .rst(rst),

    .cpu_req(sram_req),
    .cpu_write(sram_write),
    .cpu_addr(sram_addr),
    .cpu_wdata(sram_wdata),
    .cpu_be(sram_be),
    .cpu_ready(sram_ready),
    .cpu_rdata(sram_rdata),
    .cpu_error(sram_error),

    .host_req(mem_win_req),
    .host_write(mem_win_write),
    .host_addr(mem_win_addr),
    .host_wdata(mem_win_wdata),
    .host_be(mem_win_be),
    .host_ready(mem_win_ready),
    .host_rdata(mem_win_rdata),
    .host_error(mem_win_error),

    .ext_sram_addr(ext_sram_addr),
    .ext_sram_dq_o(ext_sram_dq_o),
    .ext_sram_dq_i(ext_sram_dq_i),
    .ext_sram_dq_oe(ext_sram_dq_oe),
    .ext_sram_be_n(ext_sram_be_n),
    .ext_sram_cs_n(ext_sram_cs_n),
    .ext_sram_oe_n(ext_sram_oe_n),
    .ext_sram_we_n(ext_sram_we_n)
  );

  // ---------------------------------------------------------------------
  // PS control/status/catalog/mailbox.
  // ---------------------------------------------------------------------
  besm6_zynq_axil_ctrl #(
    .AXI_ADDR_W(AXI_ADDR_W),
    .AXI_DATA_W(AXI_DATA_W),
    .PHYS_ADDR_W(PHYS_ADDR_W),
    .VOL_SLOTS(4),
    .PAGED(PAGED_MMU)
  ) u_ctrl (
    .clk(pl_clk),
    .rst(rst),

    .s_axi_awaddr(s_axi_awaddr),
    .s_axi_awvalid(s_axi_awvalid),
    .s_axi_awready(s_axi_awready),
    .s_axi_wdata(s_axi_wdata),
    .s_axi_wstrb(s_axi_wstrb),
    .s_axi_wvalid(s_axi_wvalid),
    .s_axi_wready(s_axi_wready),
    .s_axi_bresp(s_axi_bresp),
    .s_axi_bvalid(s_axi_bvalid),
    .s_axi_bready(s_axi_bready),
    .s_axi_araddr(s_axi_araddr),
    .s_axi_arvalid(s_axi_arvalid),
    .s_axi_arready(s_axi_arready),
    .s_axi_rdata(s_axi_rdata),
    .s_axi_rresp(s_axi_rresp),
    .s_axi_rvalid(s_axi_rvalid),
    .s_axi_rready(s_axi_rready),

    .pl_clear(pl_clear),
    .pl_boot_enable(pl_boot_enable),
    .pl_privileged(pl_privileged),
    .pl_boot_k(pl_boot_k),
    .pl_boot_h(pl_boot_h),
    .pl_boot_load_pulse(pl_boot_load_pulse),
    .pl_irq_mask(pl_irq_mask),

    .boot_done(sock_boot_done),
    .boot_error(sock_boot_error),
    .halt(sock_halt),
    .trap(sock_trap),
    .unsupported(sock_unsupported),
    .periph_busy(sock_periph_busy),
    .service_boot_mode(sock_service_boot_mode),
    .page_fault(sock_page_fault),
    .write_error(sock_write_error),
    .retired(sock_retired),
    .cpu_k(sock_k),
    .cpu_h(sock_h),
    .cpu_a(sock_a),
    .irq_pending(sock_irq_pending),
    .irq_index(sock_irq_index),
    .irq_valid(sock_irq_valid),

    .char_data(char_data),
    .char_we(char_we),

    .xc_req(xc_req),
    .xc_opcode(xc_opcode),
    .xc_ea(xc_ea),
    .xc_a(xc_a),
    .xc_service(xc_service),
    .xc_vector_valid(xc_vector_valid),
    .xc_vector(xc_vector),
    .pl_irq(pl_irq),

    .volume_query_req(volume_query_req),
    .volume_query_index(volume_query_index),
    .volume_query_ack(volume_query_ack),
    .volume_query_id(volume_query_id),
    .volume_query_present(volume_query_present),
    .volume_query_writable(volume_query_writable),

    .media_config_we(media_config_we),
    .media_unit(media_unit),
    .media_tape_id(media_tape_id),
    .media_present(media_present),
    .media_writable(media_writable),

    .file_req(file_req),
    .file_op(file_op),
    .file_disc(file_disc),
    .file_name(file_name),
    .file_unit(file_unit),
    .file_index(file_index),
    .file_zones(file_zones),
    .file_write(file_write),
    .file_ack(file_ack),
    .file_offset(file_offset),
    .file_error(file_error),
    .file_slot(file_slot),
    .file_slot_valid(file_slot_valid),
    .file_slot_zones(file_slot_zones),

    .mmu_bypass(mmu_bypass),
    .mmu_supervisor(mmu_supervisor),
    .mmu_csr_we(mmu_csr_we),
    .mmu_csr_addr(mmu_csr_addr),
    .mmu_csr_wdata(mmu_csr_wdata),
    .mmu_rom_en(mmu_rom_en),
    .mmu_rom_base(mmu_rom_base),
    .mmu_rom_end(mmu_rom_end),

    .paged_enable(paged_enable),
    .paged_assignment_blocked(paged_assignment_blocked),
    .paged_protection_blocked(paged_protection_blocked),
    .paged_pte_we(paged_pte_we),
    .paged_pte_index(paged_pte_index),
    .paged_pte_wdata(paged_pte_wdata),
    .paged_rp_we(paged_rp_we),
    .paged_rp_group(paged_rp_group),
    .paged_rp_wdata(paged_rp_wdata),
    .paged_rz_we(paged_rz_we),
    .paged_rz_group(paged_rz_group),
    .paged_rz_wdata(paged_rz_wdata),
    .pte_rdata_i(paged_pte_rdata),

    .fault_in(paged_page_fault | sock_mmu_fault),
    .fault_cause_in(paged_page_fault ? paged_fault_cause
                                     : sock_mmu_fault_code),
    .fault_addr_in(paged_page_fault ? paged_fault_addr
                                    : sock_mmu_data_paddr[14:0]),
    .pte_present_in(1'b0),
    .pte_modified_in(paged_dirty),
    .pte_referenced_in(1'b0),

    .mem_req(mem_win_req),
    .mem_write(mem_win_write),
    .mem_addr(mem_win_addr),
    .mem_wdata(mem_win_wdata),
    .mem_be(mem_win_be),
    .mem_ready(mem_win_ready),
    .mem_rdata(mem_win_rdata),
    .mem_error(mem_win_error),

    .mw_req(mw_req),
    .mw_write(mw_write),
    .mw_addr(mw_addr),
    .mw_wdata(mw_wdata),
    .mw_ready(mw_ready),
    .mw_rdata(mw_rdata),
    .mw_error(mw_error)
  );

  // ---------------------------------------------------------------------
  // Media backing-store AXI-Lite master.
  // ---------------------------------------------------------------------
  besm6_zynq_media_axi #(
    .MEDIA_ADDR_W(21),
    .AXI_ADDR_W(32),
    .AXI_DATA_W(AXI_DATA_W),
    .BASE_ADDR(MEDIA_AXI_BASE)
  ) u_media_axi (
    .clk(pl_clk),
    .rst(rst),

    .media_rd_req(media_mem_rd_req),
    .media_rd_addr(media_mem_rd_addr),
    .media_rd_ready(media_mem_rd_ready),
    .media_rd_rdata(media_mem_rd_rdata),
    .media_rd_error(media_mem_rd_error),

    .media_wr_req(media_mem_wr_req),
    .media_wr_addr(media_mem_wr_addr),
    .media_wr_wdata(media_mem_wr_wdata),
    .media_wr_ready(media_mem_wr_ready),
    .media_wr_error(media_mem_wr_error),

    .win_req(mw_req),
    .win_write(mw_write),
    .win_addr(mw_addr),
    .win_wdata(mw_wdata),
    .win_ready(mw_ready),
    .win_rdata(mw_rdata),
    .win_error(mw_error),

    .m_axi_awaddr(m_axi_media_awaddr),
    .m_axi_awvalid(m_axi_media_awvalid),
    .m_axi_awready(m_axi_media_awready),
    .m_axi_wdata(m_axi_media_wdata),
    .m_axi_wstrb(m_axi_media_wstrb),
    .m_axi_wvalid(m_axi_media_wvalid),
    .m_axi_wready(m_axi_media_wready),
    .m_axi_bresp(m_axi_media_bresp),
    .m_axi_bvalid(m_axi_media_bvalid),
    .m_axi_bready(m_axi_media_bready),
    .m_axi_araddr(m_axi_media_araddr),
    .m_axi_arvalid(m_axi_media_arvalid),
    .m_axi_arready(m_axi_media_arready),
    .m_axi_rdata(m_axi_media_rdata),
    .m_axi_rresp(m_axi_media_rresp),
    .m_axi_rvalid(m_axi_media_rvalid),
    .m_axi_rready(m_axi_media_rready)
  );

endmodule

`endif  // BESM6_ZYNQ_TOP_SV
