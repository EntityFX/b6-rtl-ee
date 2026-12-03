// besm6_zynq_axil_ctrl -- PS control/status and media mailbox for the Zynq
// BESM-6 profile.
//
// The ARM is the AXI4-Lite master of this slave.  It owns:
//   * SoC control (clear, boot strap, privileged, IRQ mask);
//   * boot/execution observability (status, retired, K/H, A);
//   * the external volume catalog served to E57 ASSIGN;
//   * a file-catalog request/response mailbox for E57 FILE_SEARCH/OPEN/
//     SCRATCH_OPEN (the RTL media block holds req until ack);
//   * media configuration (unit/tape id/present/writable) and apply strobe;
//   * an E57/E70/E71 command doorbell + last-command snapshot;
//   * two 48-bit word windows: main memory (host port of besm6_zynq_mem) and
//     media storage (window port of besm6_zynq_media_axi), both with optional
//     auto-increment.
//
// The volume catalog is combinational (ack mirrors req) because besm6_media
// explicitly allows a combinational reply; file responses are registered
// because the PS is a slow agent and the media FSM holds its request.
//
// Register map (byte offsets, 64-bit AXI-Lite data):
//
//   0x000 SYS_CTRL        RW  [0] clear, [1] boot_enable, [2] privileged
//   0x008 SYS_STATUS      RO  [0] boot_done, [1] boot_error, [2] halt,
//                             [3] trap, [4] unsupported, [5] periph_busy,
//                             [6] service_boot_mode, [7] file_pending,
//                             [8] cmd_doorbell, [9] irq_valid,
//                             [10] page_fault, [11] write_error,
//                             [12] char_empty, [13] char_full,
//                             [14] char_overflow, [15] heartbeat
//   0x010 IRQ_MASK        RW  [7:0]
//   0x018 IRQ_STATUS      RO  [7:0] pending, [10:8] index, [11] valid
//   0x020 RETIRED         RO  [63:0]
//   0x028 CPU_KH          RO  {h, k[14:0]}
//   0x030 CPU_A           RO  [47:0]
//   0x038 BOOT_K          RW  [14:0]
//   0x040 BOOT_H          RW  [0]
//   0x048 BOOT_LOAD       W1P [0] one-cycle boot_load pulse
//   0x050 CHAR_DATA       RO  [7:0] head byte; a read pops the 16-entry FIFO
//   0x058 CHAR_STATUS     RO  [4:0] count, [5] empty, [6] full, [7] overflow
//   0x060 CHAR_CLEAR      W1C [0] overflow, [1] flush FIFO
//   0x068 CMD_DOORBELL    W1C [0] clear, [1] test-raise; hardware sets on
//                             an E57/E70/E71 extracode request
//   0x070 CMD_STATUS      RO  {vector[8:0], service, opcode[6:0], ea[14:0]}
//   0x078 CMD_A           RO  [47:0]
//   0x080 CMD_COUNT       RO  [31:0] saturating E57/E70/E71 count
//   0x088 MMU_ADDR        RW  [5:0]
//   0x090 MMU_DATA        RW  [12:0]
//   0x098 MMU_APPLY       W1P write one page entry
//   0x0A0 MMU_CTRL        RW  [0] bypass, [1] supervisor, [2] rom_en,
//                             [8:3] rom_base, [14:9] rom_end
//   0x0A8 MEDIA_CFG       RW  [5:0] unit, [6] present, [7] writable
//   0x0B0 MEDIA_TAPE_ID   RW  [47:0]
//   0x0B8 MEDIA_APPLY     W1P write the external media configuration
//   0x0C0 MEDIA_ADDR      RW  [20:0] media word address
//   0x0C8 MEDIA_DATA      RW  48-bit media word (transactional)
//   0x0D0 MEDIA_AUTOINC   RW  [0]
//   0x0D8 MEM_ADDR        RW  [PHYS_ADDR_W-1:0] main-memory word address
//   0x0E0 MEM_DATA        RW  48-bit main-memory word (transactional)
//   0x0E8 MEM_AUTOINC     RW  [0]
//   0x0F0 FILE_REQ_INFO   RO  {zones[13:0], index[28:0], unit[5:0],
//                             op[1:0], write}
//   0x0F8 FILE_REQ_DISC   RO  [47:0]
//   0x100 FILE_REQ_NAME   RO  [47:0]
//   0x108 FILE_RESP_INFO  RW  [0] ack, [1] slot_valid, [3:2] slot,
//                             [9:4] error, [18:10] zones
//   0x110 FILE_RESP_OFF   RW  [28:0] offset
//   0x118 FILE_STATUS     RO  [0] pending, [1] ack_pulse, [2] overflow
//   0x130 HEARTBEAT       RO  [31:0] free-running counter (liveness)
//   0x140 PAGED_CTRL      RW  [0] paging_enable, [1] assignment_blocked (M17.0),
//                             [2] protection_blocked (M17.1)
//   0x148 PTE_ADDR        RW  [4:0] virtual page index
//   0x150 PTE_DATA        RW  [15:0] {present,modified,referenced,sup,x,w,r,
//                             ppn[PHYS_PAGES]}
//   0x158 PTE_APPLY       W1P write the PTE (broadcast to both MMU copies)
//   0x160 RP_GROUP        RW  [2:0] RP0..RP7
//   0x168 RP_DATA         RW  [47:0] four PPN fields (PPN_W each)
//   0x170 RP_APPLY        W1P import the RP group
//   0x178 RZ_GROUP        RW  [1:0] RZ0..RZ3
//   0x180 RZ_DATA         RW  [47:0] eight protection bits
//   0x188 RZ_APPLY        W1P import the RZ group
//   0x190 SWAP_DOORBELL   W1C [0] clear, [1] test-raise
//   0x198 SWAP_STATUS     RO  [0] fault, [3:1] cause, [18:4] vaddr,
//                             [19] pte_present, [20] pte_modified,
//                             [21] pte_referenced, [22] swap_doorbell
//   0x1A0 SWAP_CMD        RW  [0] start, [1] sector (0=page), [2] writeback,
//                             [3] clear_modified
//   0x1A8 SWAP_PAGE       RW  [14:0] virtual page / page number
//   0x1B0 FAULT_COUNT     RO  [31:0] saturating fault/doorbell count
//   0x200 + 0x20*slot     volume catalog slot 0..3:
//          +0x00 ID_LO    RW  [31:0]
//          +0x08 ID_HI    RW  [47:32]
//          +0x10 FLAGS    RW  [0] present, [1] writable
//          +0x18 ZONES    RW  [13:0]
//
// All values are little-endian 64-bit.  Byte strobes are merged, so the PS may
// use 32-bit accesses for the 48-bit registers as well.
`ifndef BESM6_ZYNQ_AXIL_CTRL_SV
`define BESM6_ZYNQ_AXIL_CTRL_SV

module besm6_zynq_axil_ctrl #(
  parameter int unsigned AXI_ADDR_W    = 12,
  parameter int unsigned AXI_DATA_W    = 64,
  parameter int unsigned PHYS_ADDR_W   = 15,
  parameter int unsigned VOL_SLOTS     = 4,
  parameter bit          PAGED         = 1'b0
) (
  input  logic                       clk,
  input  logic                       rst,

  // AXI4-Lite slave (PS master).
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

  // SoC control.
  output logic                       pl_clear,
  output logic                       pl_boot_enable,
  output logic                       pl_privileged,
  output logic [14:0]                pl_boot_k,
  output logic                       pl_boot_h,
  output logic                       pl_boot_load_pulse,
  output logic [7:0]                 pl_irq_mask,

  // SoC status.
  input  logic                       boot_done,
  input  logic                       boot_error,
  input  logic                       halt,
  input  logic                       trap,
  input  logic                       unsupported,
  input  logic                       periph_busy,
  input  logic                       service_boot_mode,
  input  logic                       page_fault,
  input  logic                       write_error,
  input  logic [63:0]                retired,
  input  logic [14:0]                cpu_k,
  input  logic                       cpu_h,
  input  logic [47:0]                cpu_a,
  input  logic [7:0]                 irq_pending,
  input  logic [2:0]                 irq_index,
  input  logic                       irq_valid,

  // Character stream from *64/*71.
  input  logic [7:0]                 char_data,
  input  logic                       char_we,

  // Extracode observation (E57/E70/E71 doorbell).
  input  logic                       xc_req,
  input  logic [6:0]                 xc_opcode,
  input  logic [14:0]                xc_ea,
  input  logic [47:0]                xc_a,
  input  logic                       xc_service,
  input  logic                       xc_vector_valid,
  input  logic [8:0]                 xc_vector,
  output logic                       pl_irq,

  // Volume catalog to besm6_media (combinational).
  input  logic                       volume_query_req,
  input  logic [1:0]                 volume_query_index,
  output logic                       volume_query_ack,
  output logic [47:0]                volume_query_id,
  output logic                       volume_query_present,
  output logic                       volume_query_writable,

  // Media configuration to besm6_media.
  output logic                       media_config_we,
  output logic [5:0]                 media_unit,
  output logic [47:0]                media_tape_id,
  output logic                       media_present,
  output logic                       media_writable,

  // File catalog mailbox to besm6_media.
  input  logic                       file_req,
  input  logic [1:0]                 file_op,
  input  logic [47:0]                file_disc,
  input  logic [47:0]                file_name,
  input  logic [5:0]                 file_unit,
  input  logic [28:0]                file_index,
  input  logic [13:0]                file_zones,
  input  logic                       file_write,
  output logic                       file_ack,
  output logic [28:0]                file_offset,
  output logic [5:0]                 file_error,
  output logic [1:0]                 file_slot,
  output logic                       file_slot_valid,
  output logic [8:0]                 file_slot_zones,

  // MMU CSR/control.
  output logic                       mmu_bypass,
  output logic                       mmu_supervisor,
  output logic                       mmu_csr_we,
  output logic [5:0]                 mmu_csr_addr,
  output logic [12:0]                mmu_csr_wdata,
  output logic                       mmu_rom_en,
  output logic [5:0]                 mmu_rom_base,
  output logic [5:0]                 mmu_rom_end,

  // Reserved paged-MMU seam (besm6_mmu_paged arrives on branch `paging`).
  // The CSRs are live storage; the actual translation module is wired here
  // after the merge.  Nothing in this block implements paging.
  output logic                       paged_enable,
  output logic                       paged_assignment_blocked,
  output logic                       paged_protection_blocked,
  output logic                       paged_pte_we,
  output logic [4:0]                 paged_pte_index,
  output logic [15:0]                paged_pte_wdata,
  output logic                       paged_rp_we,
  output logic [2:0]                 paged_rp_group,
  output logic [47:0]                paged_rp_wdata,
  output logic                       paged_rz_we,
  output logic [1:0]                 paged_rz_group,
  output logic [47:0]                paged_rz_wdata,
  input  logic [15:0]                pte_rdata_i = 16'd0,

  // Fault/swap observation.  Until the paged MMU is merged these come from
  // the existing direct MMU (observability only); a present/PTE fault from
  // besm6_mmu_paged will use the same status and doorbell.
  input  logic                       fault_in,
  input  logic [2:0]                 fault_cause_in,
  input  logic [14:0]                fault_addr_in,
  input  logic                       pte_present_in,
  input  logic                       pte_modified_in,
  input  logic                       pte_referenced_in,

  // Main-memory host window (word protocol).
  output logic                       mem_req,
  output logic                       mem_write,
  output logic [PHYS_ADDR_W-1:0]     mem_addr,
  output logic [47:0]                mem_wdata,
  output logic [5:0]                 mem_be,
  input  logic                       mem_ready,
  input  logic [47:0]                mem_rdata,
  input  logic                       mem_error,

  // Media window (word protocol).
  output logic                       mw_req,
  output logic                       mw_write,
  output logic [20:0]                mw_addr,
  output logic [47:0]                mw_wdata,
  input  logic                       mw_ready,
  input  logic [47:0]                mw_rdata,
  input  logic                       mw_error
);
  // ---------------------------------------------------------------------
  // Register offsets.
  // ---------------------------------------------------------------------
  localparam logic [11:0] R_SYS_CTRL       = 12'h000;
  localparam logic [11:0] R_SYS_STATUS     = 12'h008;
  localparam logic [11:0] R_IRQ_MASK       = 12'h010;
  localparam logic [11:0] R_IRQ_STATUS     = 12'h018;
  localparam logic [11:0] R_RETIRED        = 12'h020;
  localparam logic [11:0] R_CPU_KH         = 12'h028;
  localparam logic [11:0] R_CPU_A          = 12'h030;
  localparam logic [11:0] R_BOOT_K         = 12'h038;
  localparam logic [11:0] R_BOOT_H         = 12'h040;
  localparam logic [11:0] R_BOOT_LOAD      = 12'h048;
  localparam logic [11:0] R_CHAR_DATA      = 12'h050;
  localparam logic [11:0] R_CHAR_STATUS    = 12'h058;
  localparam logic [11:0] R_CHAR_CLEAR     = 12'h060;
  localparam logic [11:0] R_CMD_DOORBELL   = 12'h068;
  localparam logic [11:0] R_CMD_STATUS     = 12'h070;
  localparam logic [11:0] R_CMD_A          = 12'h078;
  localparam logic [11:0] R_CMD_COUNT      = 12'h080;
  localparam logic [11:0] R_MMU_ADDR       = 12'h088;
  localparam logic [11:0] R_MMU_DATA       = 12'h090;
  localparam logic [11:0] R_MMU_APPLY      = 12'h098;
  localparam logic [11:0] R_MMU_CTRL       = 12'h0A0;
  localparam logic [11:0] R_MEDIA_CFG      = 12'h0A8;
  localparam logic [11:0] R_MEDIA_TAPE_ID  = 12'h0B0;
  localparam logic [11:0] R_MEDIA_APPLY    = 12'h0B8;
  localparam logic [11:0] R_MEDIA_ADDR     = 12'h0C0;
  localparam logic [11:0] R_MEDIA_DATA     = 12'h0C8;
  localparam logic [11:0] R_MEDIA_AUTOINC  = 12'h0D0;
  localparam logic [11:0] R_MEM_ADDR       = 12'h0D8;
  localparam logic [11:0] R_MEM_DATA       = 12'h0E0;
  localparam logic [11:0] R_MEM_AUTOINC    = 12'h0E8;
  localparam logic [11:0] R_FILE_REQ_INFO  = 12'h0F0;
  localparam logic [11:0] R_FILE_REQ_DISC  = 12'h0F8;
  localparam logic [11:0] R_FILE_REQ_NAME  = 12'h100;
  localparam logic [11:0] R_FILE_RESP_INFO = 12'h108;
  localparam logic [11:0] R_FILE_RESP_OFF  = 12'h110;
  localparam logic [11:0] R_FILE_STATUS    = 12'h118;
  localparam logic [11:0] R_HEARTBEAT      = 12'h130;
  localparam logic [11:0] R_PAGED_CTRL     = 12'h140;
  localparam logic [11:0] R_PTE_ADDR       = 12'h148;
  localparam logic [11:0] R_PTE_DATA       = 12'h150;
  localparam logic [11:0] R_PTE_APPLY      = 12'h158;
  localparam logic [11:0] R_RP_GROUP       = 12'h160;
  localparam logic [11:0] R_RP_DATA        = 12'h168;
  localparam logic [11:0] R_RP_APPLY       = 12'h170;
  localparam logic [11:0] R_RZ_GROUP       = 12'h178;
  localparam logic [11:0] R_RZ_DATA        = 12'h180;
  localparam logic [11:0] R_RZ_APPLY       = 12'h188;
  localparam logic [11:0] R_SWAP_DOORBELL  = 12'h190;
  localparam logic [11:0] R_SWAP_STATUS    = 12'h198;
  localparam logic [11:0] R_SWAP_CMD       = 12'h1A0;
  localparam logic [11:0] R_SWAP_PAGE      = 12'h1A8;
  localparam logic [11:0] R_FAULT_COUNT    = 12'h1B0;

  // AXI-Lite state.
  localparam logic [2:0] S_IDLE    = 3'd0;
  localparam logic [2:0] S_WR_WAIT = 3'd1;
  localparam logic [2:0] S_WR_EXEC = 3'd2;
  localparam logic [2:0] S_WR_RESP = 3'd3;
  localparam logic [2:0] S_RD_EXEC = 3'd4;
  localparam logic [2:0] S_RD_RESP = 3'd5;

  logic [2:0]  state;
  logic [11:0] awaddr_q;
  logic [11:0] araddr_q;
  logic [63:0] rdata_q;

  logic        wr_slow_mem;
  logic        wr_slow_media;
  logic        rd_slow_mem;
  logic        rd_slow_media;
  logic [PHYS_ADDR_W-1:0] mem_addr_q;
  logic [47:0] mem_wdata_q;
  logic [20:0] mw_addr_q;
  logic [47:0] mw_wdata_q;

  // Control registers.
  logic        clear_q;
  logic        boot_enable_q;
  logic        privileged_q;
  logic [14:0] boot_k_q;
  logic        boot_h_q;
  logic        boot_load_q;
  logic [7:0]  irq_mask_q;

  logic [5:0]  mmu_addr_q;
  logic [12:0] mmu_data_q;
  logic        mmu_apply_q;
  logic [63:0] mmu_ctrl_q;

  logic [63:0] media_cfg_q;
  logic [63:0] media_tape_q;
  logic        media_apply_q;
  logic [20:0] media_addr_q;
  logic        media_autoinc_q;
  logic [PHYS_ADDR_W-1:0] mem_addr_reg;
  logic        mem_autoinc_q;

  // Reserved paged-MMU CSR shadow.
  logic [63:0] paged_ctrl_q;
  logic [4:0]  pte_addr_q;
  logic [15:0] pte_data_q;
  logic        pte_apply_q;
  logic [2:0]  rp_group_q;
  logic [63:0] rp_data_q;
  logic        rp_apply_q;
  logic [1:0]  rz_group_q;
  logic [63:0] rz_data_q;
  logic        rz_apply_q;
  logic [15:0] pte_shadow [0:31];
  logic [63:0] rp_shadow  [0:7];
  logic [63:0] rz_shadow  [0:3];

  // Swap doorbell/command.
  logic [63:0] swap_cmd_q;
  logic [14:0] swap_page_q;
  logic        swap_doorbell_q;
  logic        fault_seen_q;
  logic [31:0] fault_count_q;

  // File mailbox.
  logic [63:0] file_req_info_q;
  logic [63:0] file_req_disc_q;
  logic [63:0] file_req_name_q;
  logic [63:0] file_resp_info_q;
  logic [63:0] file_resp_off_q;
  logic        file_pending_q;
  logic        file_ack_q;
  logic        file_overflow_q;

  // Command doorbell.
  logic        cmd_doorbell_q;
  logic [63:0] cmd_status_q;
  logic [63:0] cmd_a_q;
  logic [31:0] cmd_count_q;

  // Character FIFO.
  logic [7:0]  char_fifo [0:15];
  logic [3:0]  char_wr;
  logic [3:0]  char_rd;
  logic [4:0]  char_count;
  logic        char_overflow_q;
  logic        char_push;
  logic        char_pop;

  // Volume catalog.
  logic [63:0] vol_id_lo  [0:VOL_SLOTS-1];
  logic [63:0] vol_id_hi  [0:VOL_SLOTS-1];
  logic [63:0] vol_flags  [0:VOL_SLOTS-1];
  logic [63:0] vol_zones  [0:VOL_SLOTS-1];

  logic [31:0] heartbeat_q;

  // ---------------------------------------------------------------------
  // Helpers.
  // ---------------------------------------------------------------------
  function automatic logic [63:0] merge64(
      input logic [63:0] oldv,
      input logic [63:0] newv,
      input logic [7:0]  strb);
    logic [63:0] v;
    for (int b = 0; b < 8; b++)
      v[8*b +: 8] = strb[b] ? newv[8*b +: 8] : oldv[8*b +: 8];
    return v;
  endfunction

  // Registered-read source selected by the captured address.
  function automatic logic [63:0] read_reg(input logic [11:0] a);
    logic [63:0] v;
    v = 64'd0;
    case (a)
      R_SYS_CTRL:       v = {62'd0, privileged_q, boot_enable_q, clear_q};
      R_SYS_STATUS:     v = {
                          48'd0,
                          heartbeat_q[15],
                          char_overflow_q,
                          (char_count == 5'd16),
                          (char_count == 5'd0),
                          write_error,
                          page_fault,
                          irq_valid,
                          cmd_doorbell_q,
                          file_pending_q,
                          service_boot_mode,
                          periph_busy,
                          unsupported,
                          trap,
                          halt,
                          boot_error,
                          boot_done};
      R_IRQ_MASK:       v = {56'd0, irq_mask_q};
      R_IRQ_STATUS:     v = {52'd0, irq_valid, irq_index, irq_pending};
      R_RETIRED:        v = retired;
      R_CPU_KH:         v = {48'd0, cpu_h, cpu_k};
      R_CPU_A:          v = {16'd0, cpu_a};
      R_BOOT_K:         v = {49'd0, boot_k_q};
      R_BOOT_H:         v = {63'd0, boot_h_q};
      R_CHAR_DATA:      v = {56'd0, char_fifo[char_rd]};
      R_CHAR_STATUS:    v = {56'd0,
                                    char_overflow_q,
                                    (char_count == 5'd16),
                                    (char_count == 5'd0),
                                    char_count};
      R_CMD_STATUS:     v = cmd_status_q;
      R_CMD_A:          v = cmd_a_q;
      R_CMD_COUNT:      v = {32'd0, cmd_count_q};
      R_MMU_ADDR:       v = {58'd0, mmu_addr_q};
      R_MMU_DATA:       v = {51'd0, mmu_data_q};
      R_MMU_CTRL:       v = mmu_ctrl_q;
      R_MEDIA_CFG:      v = media_cfg_q;
      R_MEDIA_TAPE_ID:  v = media_tape_q;
      R_MEDIA_ADDR:     v = {43'd0, media_addr_q};
      R_MEDIA_DATA:     v = {16'd0, mw_rdata}; // slow path normally handles it
      R_MEDIA_AUTOINC:  v = {63'd0, media_autoinc_q};
      R_MEM_ADDR:       v = {{(64-PHYS_ADDR_W){1'b0}}, mem_addr_reg};
      R_MEM_AUTOINC:    v = {63'd0, mem_autoinc_q};
      R_FILE_REQ_INFO:  v = file_req_info_q;
      R_FILE_REQ_DISC:  v = file_req_disc_q;
      R_FILE_REQ_NAME:  v = file_req_name_q;
      R_FILE_RESP_INFO: v = file_resp_info_q;
      R_FILE_RESP_OFF:  v = file_resp_off_q;
      R_FILE_STATUS:    v = {61'd0, file_overflow_q, file_ack_q,
                                    file_pending_q};
      R_HEARTBEAT:      v = {32'd0, heartbeat_q};
      R_PAGED_CTRL:     v = paged_ctrl_q;
      R_PTE_ADDR:       v = {59'd0, pte_addr_q};
      R_PTE_DATA:       v = PAGED ? {48'd0, pte_rdata_i}
                                  : {48'd0, pte_shadow[pte_addr_q]};
      R_RP_GROUP:       v = {61'd0, rp_group_q};
      R_RP_DATA:        v = rp_shadow[rp_group_q];
      R_RZ_GROUP:       v = {62'd0, rz_group_q};
      R_RZ_DATA:        v = rz_shadow[rz_group_q];
      R_SWAP_STATUS:    v = {
                          41'd0,
                          swap_doorbell_q,
                          pte_referenced_in,
                          pte_modified_in,
                          pte_present_in,
                          fault_addr_in,
                          fault_cause_in,
                          fault_in};
      R_SWAP_CMD:       v = swap_cmd_q;
      R_SWAP_PAGE:      v = {49'd0, swap_page_q};
      R_FAULT_COUNT:    v = {32'd0, fault_count_q};
      default: begin
        if (a[11:7] == 5'b00100) begin
          // 0x200..0x27F: four catalog slots, 0x20 apart.
          case (a[4:3])
            3'd0: v = vol_id_lo[a[6:5]];
            3'd1: v = vol_id_hi[a[6:5]];
            3'd2: v = vol_flags[a[6:5]];
            3'd3: v = vol_zones[a[6:5]];
            default: v = 64'd0;
          endcase
        end
      end
    endcase
    return v;
  endfunction

  // ---------------------------------------------------------------------
  // Slow-path requests.
  // ---------------------------------------------------------------------
  assign mem_req   = (state == S_RD_EXEC && rd_slow_mem) ||
                     (state == S_WR_EXEC && wr_slow_mem);
  assign mem_write = (state == S_WR_EXEC && wr_slow_mem);
  assign mem_addr  = mem_addr_q;
  assign mem_wdata = mem_wdata_q;
  assign mem_be    = 6'h3F;

  assign mw_req   = (state == S_RD_EXEC && rd_slow_media) ||
                    (state == S_WR_EXEC && wr_slow_media);
  assign mw_write = (state == S_WR_EXEC && wr_slow_media);
  assign mw_addr  = mw_addr_q;
  assign mw_wdata = mw_wdata_q;

  // ---------------------------------------------------------------------
  // AXI-Lite slave.
  // ---------------------------------------------------------------------
  assign s_axi_awready = (state == S_IDLE) && !s_axi_arvalid;
  assign s_axi_arready = (state == S_IDLE);
  assign s_axi_wready  = (state == S_WR_WAIT);
  assign s_axi_bvalid  = (state == S_WR_RESP);
  assign s_axi_bresp   = 2'b00;
  assign s_axi_rvalid  = (state == S_RD_RESP);
  assign s_axi_rresp   = 2'b00;
  assign s_axi_rdata   = AXI_DATA_W'(rdata_q);

  // ---------------------------------------------------------------------
  // Catalog / media / MMU outputs.
  // ---------------------------------------------------------------------
  assign volume_query_ack      = volume_query_req;
  assign volume_query_id       = {vol_id_hi[volume_query_index][15:0],
                                  vol_id_lo[volume_query_index][31:0]};
  assign volume_query_present  = vol_flags[volume_query_index][0];
  assign volume_query_writable = vol_flags[volume_query_index][1];

  assign media_config_we = media_apply_q;
  assign media_unit      = media_cfg_q[5:0];
  assign media_present   = media_cfg_q[6];
  assign media_writable  = media_cfg_q[7];
  assign media_tape_id   = media_tape_q[47:0];

  assign mmu_bypass      = mmu_ctrl_q[0];
  assign mmu_supervisor  = mmu_ctrl_q[1];
  assign mmu_rom_en      = mmu_ctrl_q[2];
  assign mmu_rom_base    = mmu_ctrl_q[8:3];
  assign mmu_rom_end     = mmu_ctrl_q[14:9];
  assign mmu_csr_we      = mmu_apply_q;
  assign mmu_csr_addr    = mmu_addr_q;
  assign mmu_csr_wdata   = mmu_data_q;

  assign paged_enable             = paged_ctrl_q[0];
  assign paged_assignment_blocked = paged_ctrl_q[1];
  assign paged_protection_blocked = paged_ctrl_q[2];
  assign paged_pte_we             = pte_apply_q;
  assign paged_pte_index          = pte_addr_q;
  assign paged_pte_wdata          = pte_data_q;
  assign paged_rp_we              = rp_apply_q;
  assign paged_rp_group           = rp_group_q;
  assign paged_rp_wdata           = rp_data_q[47:0];
  assign paged_rz_we              = rz_apply_q;
  assign paged_rz_group           = rz_group_q;
  assign paged_rz_wdata           = rz_data_q[47:0];

  assign file_ack         = file_ack_q;
  assign file_offset      = file_resp_off_q[28:0];
  assign file_error       = file_resp_info_q[9:4];
  assign file_slot        = file_resp_info_q[3:2];
  assign file_slot_valid  = file_resp_info_q[1];
  assign file_slot_zones  = file_resp_info_q[18:10];

  assign pl_clear           = clear_q;
  assign pl_boot_enable     = boot_enable_q;
  assign pl_privileged      = privileged_q;
  assign pl_boot_k          = boot_k_q;
  assign pl_boot_h          = boot_h_q;
  assign pl_boot_load_pulse = boot_load_q;
  assign pl_irq_mask        = irq_mask_q;

  assign pl_irq = cmd_doorbell_q || file_pending_q || swap_doorbell_q;

  // ---------------------------------------------------------------------
  // Main FSM and register file.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state          <= S_IDLE;
      awaddr_q       <= 12'd0;
      araddr_q       <= 12'd0;
      rdata_q        <= 64'd0;
      wr_slow_mem    <= 1'b0;
      wr_slow_media  <= 1'b0;
      rd_slow_mem    <= 1'b0;
      rd_slow_media  <= 1'b0;
      mem_addr_q     <= '0;
      mem_wdata_q    <= 48'd0;
      mw_addr_q      <= 21'd0;
      mw_wdata_q     <= 48'd0;

      clear_q        <= 1'b0;
      boot_enable_q  <= 1'b1;   // hardware cold boot by default
      privileged_q   <= 1'b0;
      boot_k_q       <= 15'd0;
      boot_h_q       <= 1'b0;
      boot_load_q    <= 1'b0;
      irq_mask_q     <= 8'hFF;

      mmu_addr_q     <= 6'd0;
      mmu_data_q     <= 13'd0;
      mmu_apply_q    <= 1'b0;
      mmu_ctrl_q     <= 64'h0000_0000_0000_0001; // bypass on at reset

      media_cfg_q    <= 64'd0;
      media_tape_q   <= 64'd0;
      media_apply_q  <= 1'b0;
      media_addr_q   <= 21'd0;
      media_autoinc_q <= 1'b0;
      mem_addr_reg   <= '0;
      mem_autoinc_q  <= 1'b0;

      file_req_info_q  <= 64'd0;
      file_req_disc_q  <= 64'd0;
      file_req_name_q  <= 64'd0;
      file_resp_info_q <= 64'd0;
      file_resp_off_q  <= 64'd0;
      file_pending_q   <= 1'b0;
      file_ack_q       <= 1'b0;
      file_overflow_q  <= 1'b0;

      cmd_doorbell_q <= 1'b0;
      cmd_status_q   <= 64'd0;
      cmd_a_q        <= 64'd0;
      cmd_count_q    <= 32'd0;

      char_wr         <= 4'd0;
      char_rd         <= 4'd0;
      char_count      <= 5'd0;
      char_overflow_q <= 1'b0;

      heartbeat_q    <= 32'd0;

      paged_ctrl_q   <= 64'd0;
      pte_addr_q     <= 5'd0;
      pte_data_q     <= 16'd0;
      pte_apply_q    <= 1'b0;
      rp_group_q     <= 3'd0;
      rp_data_q      <= 64'd0;
      rp_apply_q     <= 1'b0;
      rz_group_q     <= 2'd0;
      rz_data_q      <= 64'd0;
      rz_apply_q     <= 1'b0;
      swap_cmd_q     <= 64'd0;
      swap_page_q    <= 15'd0;
      swap_doorbell_q <= 1'b0;
      fault_seen_q   <= 1'b0;
      fault_count_q  <= 32'd0;

      for (int i = 0; i < 32; i++)
        pte_shadow[i] <= 16'd0;
      for (int i = 0; i < 8; i++)
        rp_shadow[i] <= 64'd0;
      for (int i = 0; i < 4; i++)
        rz_shadow[i] <= 64'd0;

      for (int i = 0; i < VOL_SLOTS; i++) begin
        vol_id_lo[i] <= 64'd0;
        vol_id_hi[i] <= 64'd0;
        vol_flags[i] <= 64'd0;
        vol_zones[i] <= 64'd0;
      end
      for (int i = 0; i < 16; i++)
        char_fifo[i] <= 8'd0;
    end else begin
      heartbeat_q <= heartbeat_q + 32'd1;

      // Default one-cycle strobes.
      boot_load_q   <= 1'b0;
      media_apply_q <= 1'b0;
      mmu_apply_q   <= 1'b0;
      file_ack_q    <= 1'b0;
      pte_apply_q   <= 1'b0;
      rp_apply_q    <= 1'b0;
      rz_apply_q    <= 1'b0;

      // -----------------------------------------------------------------
      // Fault observation and swap doorbell.  A rising fault input latches
      // the doorbell and increments the saturating fault counter.  The PS
      // clears the doorbell through SWAP_DOORBELL and performs the E70 swap
      // from SD/FAT in software.
      // -----------------------------------------------------------------
      if (fault_in && !fault_seen_q) begin
        swap_doorbell_q <= 1'b1;
        if (fault_count_q != 32'hFFFF_FFFF)
          fault_count_q <= fault_count_q + 32'd1;
      end
      fault_seen_q <= fault_in;

      // -----------------------------------------------------------------
      // Character FIFO.  A simultaneous push and pop keeps the count and
      // advances both pointers.
      // -----------------------------------------------------------------
      if (char_push && char_pop) begin
        char_fifo[char_wr] <= char_data;
        char_wr    <= char_wr + 4'd1;
        char_rd    <= char_rd + 4'd1;
      end else if (char_push) begin
        if (char_count != 5'd16) begin
          char_fifo[char_wr] <= char_data;
          char_wr    <= char_wr + 4'd1;
          char_count <= char_count + 5'd1;
        end else begin
          char_overflow_q <= 1'b1;
        end
      end else if (char_pop) begin
        char_rd    <= char_rd + 4'd1;
        char_count <= char_count - 5'd1;
      end

      // -----------------------------------------------------------------
      // File request capture.  besm6_media holds req until ack, so a
      // single-entry mailbox is sufficient.
      // -----------------------------------------------------------------
      if (file_ack_q) begin
        file_pending_q <= 1'b0;
      end else if (file_req && !file_pending_q) begin
        file_pending_q  <= 1'b1;
        file_req_info_q <= {12'd0, file_zones, file_index, file_unit,
                            file_op, file_write};
        file_req_disc_q <= {16'd0, file_disc};
        file_req_name_q <= {16'd0, file_name};
      end else if (file_req && file_pending_q) begin
        // The previous request is still waiting for the PS; this is a
        // protocol violation from the media FSM, recorded but not acked.
        file_overflow_q <= 1'b1;
      end

      // -----------------------------------------------------------------
      // Extracode doorbell: E57=47, E70=56, E71=57 (octal 57/70/71).
      // -----------------------------------------------------------------
      if (xc_req &&
          ((xc_opcode == 7'd47) || (xc_opcode == 7'd56) ||
           (xc_opcode == 7'd57))) begin
        cmd_doorbell_q <= 1'b1;
        cmd_status_q   <= {22'd0, xc_vector, xc_service, xc_opcode, xc_ea};
        cmd_a_q        <= {16'd0, xc_a};
        if (cmd_count_q != 32'hFFFF_FFFF)
          cmd_count_q <= cmd_count_q + 32'd1;
      end

      case (state)
        // ---------------------------------------------------------------
        S_IDLE: begin
          wr_slow_mem   <= 1'b0;
          wr_slow_media <= 1'b0;
          rd_slow_mem   <= 1'b0;
          rd_slow_media <= 1'b0;

          if (s_axi_arvalid) begin
            araddr_q <= s_axi_araddr;
            if (s_axi_araddr == R_MEM_DATA) begin
              rd_slow_mem <= 1'b1;
              mem_addr_q  <= mem_addr_reg;
              state       <= S_RD_EXEC;
            end else if (s_axi_araddr == R_MEDIA_DATA) begin
              rd_slow_media <= 1'b1;
              mw_addr_q     <= media_addr_q;
              state         <= S_RD_EXEC;
            end else begin
              rdata_q <= read_reg(s_axi_araddr);
              state   <= S_RD_RESP;
            end
          end else if (s_axi_awvalid) begin
            awaddr_q <= s_axi_awaddr;
            state    <= S_WR_WAIT;
          end
        end

        // ---------------------------------------------------------------
        S_WR_WAIT: begin
          if (s_axi_wvalid) begin
            if (awaddr_q == R_MEM_DATA) begin
              wr_slow_mem <= 1'b1;
              mem_addr_q  <= mem_addr_reg;
              mem_wdata_q <= s_axi_wdata[47:0];
              state       <= S_WR_EXEC;
            end else if (awaddr_q == R_MEDIA_DATA) begin
              wr_slow_media <= 1'b1;
              mw_addr_q     <= media_addr_q;
              mw_wdata_q    <= s_axi_wdata[47:0];
              state         <= S_WR_EXEC;
            end else begin
              // Normal register write (byte-merged).
              case (awaddr_q)
                R_SYS_CTRL: begin
                  clear_q       <= s_axi_wdata[0];
                  boot_enable_q <= s_axi_wdata[1];
                  privileged_q  <= s_axi_wdata[2];
                end
                R_IRQ_MASK:      irq_mask_q <= s_axi_wdata[7:0];
                R_BOOT_K:        boot_k_q   <= s_axi_wdata[14:0];
                R_BOOT_H:        boot_h_q   <= s_axi_wdata[0];
                R_BOOT_LOAD:     boot_load_q <= s_axi_wdata[0];
                R_CHAR_CLEAR: begin
                  if (s_axi_wdata[0]) char_overflow_q <= 1'b0;
                  if (s_axi_wdata[1]) begin
                    char_wr    <= 4'd0;
                    char_rd    <= 4'd0;
                    char_count <= 5'd0;
                  end
                end
                R_CMD_DOORBELL: begin
                  if (s_axi_wdata[0]) cmd_doorbell_q <= 1'b0;
                  if (s_axi_wdata[1]) cmd_doorbell_q <= 1'b1;
                end
                R_MMU_ADDR:   mmu_addr_q   <= s_axi_wdata[5:0];
                R_MMU_DATA:   mmu_data_q   <= s_axi_wdata[12:0];
                R_MMU_APPLY:  mmu_apply_q  <= s_axi_wdata[0];
                R_MMU_CTRL:   mmu_ctrl_q   <= merge64(mmu_ctrl_q,
                                                     s_axi_wdata, s_axi_wstrb);
                R_MEDIA_CFG:  media_cfg_q  <= merge64(media_cfg_q,
                                                      s_axi_wdata, s_axi_wstrb);
                R_MEDIA_TAPE_ID: media_tape_q <= merge64(media_tape_q,
                                                        s_axi_wdata, s_axi_wstrb);
                R_MEDIA_APPLY: media_apply_q <= s_axi_wdata[0];
                R_MEDIA_ADDR: media_addr_q  <= s_axi_wdata[20:0];
                R_MEDIA_AUTOINC: media_autoinc_q <= s_axi_wdata[0];
                R_MEM_ADDR:   mem_addr_reg <= s_axi_wdata[PHYS_ADDR_W-1:0];
                R_MEM_AUTOINC: mem_autoinc_q <= s_axi_wdata[0];
                R_FILE_RESP_INFO: begin
                  file_resp_info_q <= merge64(file_resp_info_q,
                                              s_axi_wdata, s_axi_wstrb);
                  file_ack_q <= s_axi_wdata[0];
                end
                R_FILE_RESP_OFF: file_resp_off_q <=
                                   merge64(file_resp_off_q,
                                           s_axi_wdata, s_axi_wstrb);
                R_PAGED_CTRL: paged_ctrl_q <=
                                   merge64(paged_ctrl_q,
                                           s_axi_wdata, s_axi_wstrb);
                R_PTE_ADDR:   pte_addr_q <= s_axi_wdata[4:0];
                R_PTE_DATA:   pte_data_q <= s_axi_wdata[15:0];
                R_PTE_APPLY: begin
                  pte_apply_q <= s_axi_wdata[0];
                  if (s_axi_wdata[0])
                    pte_shadow[pte_addr_q] <= pte_data_q;
                end
                R_RP_GROUP:   rp_group_q <= s_axi_wdata[2:0];
                R_RP_DATA:    rp_data_q  <=
                                   merge64(rp_data_q, s_axi_wdata, s_axi_wstrb);
                R_RP_APPLY: begin
                  rp_apply_q <= s_axi_wdata[0];
                  if (s_axi_wdata[0])
                    rp_shadow[rp_group_q] <= rp_data_q;
                end
                R_RZ_GROUP:   rz_group_q <= s_axi_wdata[1:0];
                R_RZ_DATA:    rz_data_q  <=
                                   merge64(rz_data_q, s_axi_wdata, s_axi_wstrb);
                R_RZ_APPLY: begin
                  rz_apply_q <= s_axi_wdata[0];
                  if (s_axi_wdata[0])
                    rz_shadow[rz_group_q] <= rz_data_q;
                end
                R_SWAP_DOORBELL: begin
                  if (s_axi_wdata[0]) swap_doorbell_q <= 1'b0;
                  if (s_axi_wdata[1]) swap_doorbell_q <= 1'b1;
                end
                R_SWAP_CMD: begin
                  swap_cmd_q <= merge64(swap_cmd_q,
                                        s_axi_wdata, s_axi_wstrb);
                  if (s_axi_wdata[0]) swap_doorbell_q <= 1'b1;
                end
                R_SWAP_PAGE:  swap_page_q <= s_axi_wdata[14:0];
                default: begin
                  if (awaddr_q[11:7] == 5'b00100) begin
                    case (awaddr_q[4:3])
                      3'd0: vol_id_lo[awaddr_q[6:5]] <=
                              merge64(vol_id_lo[awaddr_q[6:5]],
                                      s_axi_wdata, s_axi_wstrb);
                      3'd1: vol_id_hi[awaddr_q[6:5]] <=
                              merge64(vol_id_hi[awaddr_q[6:5]],
                                      s_axi_wdata, s_axi_wstrb);
                      3'd2: vol_flags[awaddr_q[6:5]] <=
                              merge64(vol_flags[awaddr_q[6:5]],
                                      s_axi_wdata, s_axi_wstrb);
                      3'd3: vol_zones[awaddr_q[6:5]] <=
                              merge64(vol_zones[awaddr_q[6:5]],
                                      s_axi_wdata, s_axi_wstrb);
                      default: ;
                    endcase
                  end
                end
              endcase
              state <= S_WR_RESP;
            end
          end
        end

        // ---------------------------------------------------------------
        S_WR_EXEC: begin
          if (wr_slow_mem && mem_ready) begin
            if (mem_autoinc_q)
              mem_addr_reg <= mem_addr_reg + 1'b1;
            state <= S_WR_RESP;
          end else if (wr_slow_media && mw_ready) begin
            if (media_autoinc_q)
              media_addr_q <= media_addr_q + 21'd1;
            state <= S_WR_RESP;
          end
        end

        S_WR_RESP: begin
          if (s_axi_bready)
            state <= S_IDLE;
        end

        // ---------------------------------------------------------------
        S_RD_EXEC: begin
          if (rd_slow_mem && mem_ready) begin
            if (mem_autoinc_q)
              mem_addr_reg <= mem_addr_reg + 1'b1;
            rdata_q <= {16'd0, mem_rdata};
            state   <= S_RD_RESP;
          end else if (rd_slow_media && mw_ready) begin
            if (media_autoinc_q)
              media_addr_q <= media_addr_q + 21'd1;
            rdata_q <= {16'd0, mw_rdata};
            state   <= S_RD_RESP;
          end
        end

        S_RD_RESP: begin
          if (s_axi_rready)
            state <= S_IDLE;
        end

        default: state <= S_IDLE;
      endcase
    end
  end

  // char_pop is the AXI read of CHAR_DATA while the FIFO is non-empty; it is
  // consumed by the FIFO block above.
  assign char_pop = (state == S_IDLE) && s_axi_arvalid &&
                    (s_axi_araddr == R_CHAR_DATA) &&
                    (char_count != 5'd0);
  assign char_push = char_we && (char_count != 5'd16);

endmodule

`endif  // BESM6_ZYNQ_AXIL_CTRL_SV
