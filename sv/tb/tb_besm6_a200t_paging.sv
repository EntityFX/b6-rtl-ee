// tb_besm6_a200t_paging - directed paged-MMU CSR integration smoke test.
//
// Instantiates besm6_soc_complete_top in PAGED_MMU=1 mode with a 32K image and
// drives the PTE/RP/RZ CSR window through the normal sys_* bus path
// (0xFF0800, the peripheral bridge math window).  It checks PTE/RP/RZ
// read-back, direct/assignment_blocked control, identity/default translation,
// and a remapped fetch address.  It does not boot an OS or exercise E70 swap.
`ifndef TB_BESM6_A200T_PAGING_SV
`define TB_BESM6_A200T_PAGING_SV

module tb_besm6_a200t_paging;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear_i = 1'b0;
  logic        privileged_i = 1'b0;
  logic        boot_enable_i = 1'b0;
  logic        boot_load_i = 1'b0;
  logic [14:0] boot_k_i = 15'd0;
  logic        boot_h_i = 1'b0;
  logic        boot_done_o;
  logic        boot_error_o;
  logic        boot_copy_busy_o;
  logic        boot_copy_done_o;
  logic [14:0] boot_reset_k_o;
  logic        boot_reset_h_o;
  logic        boot_overlay_en_o;
  logic        boot_ov_hit_o;
  logic [47:0] boot_ov_rdata_o;
  logic        service_boot_mode_o;

  logic        refresh_req_i = 1'b0;
  logic        refresh_ack_o;

  logic        sram_req_o;
  logic        sram_write_o;
  logic [14:0] sram_addr_o;
  logic [47:0] sram_wdata_o;
  logic [5:0]  sram_be_o;
  logic        sram_ready_i;
  logic [47:0] sram_rdata_i;
  logic        sram_error_i = 1'b0;

  logic [47:0] mem [0:32767];
  logic        sram_ready_q;
  always_ff @(posedge clk or posedge rst) begin
    if (rst) sram_ready_q <= 1'b0;
    else     sram_ready_q <= sram_req_o;
  end
  assign sram_ready_i = sram_ready_q;
  assign sram_rdata_i = mem[sram_addr_o];
  always_ff @(posedge clk) begin
    if (!rst && sram_req_o && sram_write_o && sram_ready_i)
      mem[sram_addr_o] <= sram_wdata_o;
  end

  logic        sys_req_i;
  logic        sys_write_i;
  logic [23:0] sys_addr_i;
  logic [47:0] sys_wdata_i;
  logic [5:0]  sys_be_i;
  logic [1:0]  sys_size_i;
  logic        sys_ready_o;
  logic [47:0] sys_rdata_o;
  logic        sys_error_o;

  logic        media_mem_rd_req_o;
  logic [20:0] media_mem_rd_addr_o;
  logic        media_mem_rd_ready_i;
  logic [47:0] media_mem_rd_rdata_i;
  logic        media_mem_rd_error_i;
  logic        media_mem_wr_req_o;
  logic [20:0] media_mem_wr_addr_o;
  logic [47:0] media_mem_wr_wdata_o;
  logic        media_mem_wr_ready_i;
  logic        media_mem_wr_error_i;
  logic        volume_query_req_o;
  logic [1:0]  volume_query_index_o;
  logic        volume_query_ack_i;
  logic [47:0] volume_query_id_i;
  logic        volume_query_present_i;
  logic        volume_query_writable_i;
  logic [1:0]  volume_attach_index_o;
  logic [5:0]  volume_attach_unit_o;
  logic        volume_attach_writable_o;
  logic        file_req_o;
  logic [1:0]  file_op_o;
  logic [47:0] file_disc_o;
  logic [47:0] file_name_o;
  logic [5:0]  file_unit_o;
  logic [28:0] file_index_o;
  logic [13:0] file_zones_o;
  logic        file_write_o;
  logic        file_ack_i;
  logic [28:0] file_offset_i;
  logic [5:0]  file_error_i;
  logic [1:0]  file_slot_i;
  logic        file_slot_valid_i;
  logic [8:0]  file_slot_zones_i;
  logic        release_pulse_o;
  logic [47:0] release_mask_o;
  logic        attach_pulse_o;
  logic [47:0] attach_mask_o;
  logic [5:0]  attach_unit_o;
  logic [1:0]  attach_slot_o;
  logic        attach_writable_o;
  logic [1:0]  attach_kind_o;
  logic        attach_zero_o;

  logic        char_we_o;
  logic [7:0]  char_o;
  logic        media_config_we_i = 1'b0;
  logic [5:0]  media_unit_i = 6'd24;
  logic [47:0] media_tape_id_i = 48'd0;
  logic        media_present_i = 1'b0;
  logic        media_writable_i = 1'b1;
  logic        print_finished_o;

  logic        paging_fault_valid_o;
  logic [2:0]  paging_fault_cause_o;
  logic [14:0] paging_fault_addr_o;

  assign media_mem_rd_ready_i = 1'b1;
  assign media_mem_rd_rdata_i = 48'd0;
  assign media_mem_rd_error_i = 1'b0;
  assign media_mem_wr_ready_i = 1'b1;
  assign media_mem_wr_error_i = 1'b0;
  assign volume_query_ack_i = volume_query_req_o;
  assign volume_query_id_i = 48'd0;
  assign volume_query_present_i = 1'b0;
  assign volume_query_writable_i = 1'b0;
  assign file_ack_i = file_req_o;
  assign file_offset_i = 29'd0;
  assign file_error_i = 6'd8;
  assign file_slot_i = 2'd0;
  assign file_slot_valid_i = 1'b0;
  assign file_slot_zones_i = 9'd288;

  besm6_soc_complete_top #(
    .MEM_ADDR_W(15),
    .PAGED_MMU(1'b1),
    .PHYS_PAGES(32),
    .MMU_PHYS_ADDR_W(15)
  ) dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_enable_i(boot_enable_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .boot_done_o(boot_done_o),
    .boot_error_o(boot_error_o),
    .boot_copy_busy_o(boot_copy_busy_o),
    .boot_copy_done_o(boot_copy_done_o),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_overlay_en_o(boot_overlay_en_o),
    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),
    .service_boot_mode_o(service_boot_mode_o),
    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),
    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),
    .mmu_bypass_i(1'b0),
    .sys_req_i(sys_req_i),
    .sys_write_i(sys_write_i),
    .sys_addr_i(sys_addr_i),
    .sys_wdata_i(sys_wdata_i),
    .sys_be_i(sys_be_i),
    .sys_size_i(sys_size_i),
    .sys_ready_o(sys_ready_o),
    .sys_rdata_o(sys_rdata_o),
    .sys_error_o(sys_error_o),
    .uart_tx_o(),
    .uart_rx_i(1'b1),
    .irq_mask_i(8'hFF),
    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i),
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
    .char_o(char_o),
    .char_we_o(char_we_o),
    .print_finished_o(print_finished_o),
    .paging_fault_valid_o(paging_fault_valid_o),
    .paging_fault_cause_o(paging_fault_cause_o),
    .paging_fault_addr_o(paging_fault_addr_o)
  );

  localparam logic [23:0] PAGING = 24'hFF0800;

  integer errors;
  integer cases;

  task automatic chk(input logic cond, input string msg);
    begin
      cases = cases + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("A200T_PAGING_FAIL %s", msg);
      end
    end
  endtask

  task automatic bus_xfer(
      input  logic        wr,
      input  logic [23:0] a,
      input  logic [47:0] wd,
      output logic [47:0] rd,
      output logic        err);
    begin
      @(negedge clk);
      sys_req_i   = 1'b1;
      sys_write_i = wr;
      sys_addr_i  = a;
      sys_wdata_i = wd;
      sys_be_i    = 6'h3F;
      sys_size_i  = 2'd0;
      @(posedge clk); #1;
      while (!sys_ready_o) begin
        @(posedge clk); #1;
      end
      rd  = sys_rdata_o;
      err = sys_error_o;
      @(negedge clk);
      sys_req_i = 1'b0;
      @(negedge clk);
    end
  endtask

  logic [47:0] d;
  logic        e;

  initial begin
    errors = 0;
    cases  = 0;
    sys_req_i = 1'b0;
    sys_write_i = 1'b0;
    sys_addr_i = 24'd0;
    sys_wdata_i = 48'd0;
    sys_be_i = 6'd0;
    sys_size_i = 2'd0;

    repeat (4) @(posedge clk);
    @(negedge clk); rst = 1'b0;
    repeat (2) @(posedge clk);

    // PTE0: present, r/w/x, ppn=0.  PTE1: same with ppn=2.
    bus_xfer(1'b1, PAGING + 24'h00, 48'h08E0, d, e);
    chk(!e, "PTE0 write accepted");
    bus_xfer(1'b0, PAGING + 24'h00, 48'd0, d, e);
    chk(!e && d[15:0] == 16'h08E0, "PTE0 read-back");

    bus_xfer(1'b1, PAGING + 24'h01, 48'h08E2, d, e);
    chk(!e, "PTE1 write accepted");
    bus_xfer(1'b0, PAGING + 24'h01, 48'd0, d, e);
    chk(!e && d[15:0] == 16'h08E2, "PTE1 read-back");

    // RP group 0 and RZ group 0 round-trip.
    bus_xfer(1'b1, PAGING + 24'h20, 48'h0000_0012_3456_789A, d, e);
    chk(!e, "RP0 write accepted");
    bus_xfer(1'b0, PAGING + 24'h20, 48'd0, d, e);
    chk(!e && d == 48'h0000_0012_3456_789A, "RP0 read-back");
    bus_xfer(1'b1, PAGING + 24'h28, 48'h0000_0000_0000_00A5, d, e);
    chk(!e, "RZ0 write accepted");
    bus_xfer(1'b0, PAGING + 24'h28, 48'd0, d, e);
    chk(!e && d[7:0] == 8'hA5, "RZ0 read-back");

    // RP import only rewrites PPN fields; restore the PTE entries used below
    // (the PTE CSR has priority over an RP update of the same entry).
    bus_xfer(1'b1, PAGING + 24'h00, 48'h08E0, d, e);
    chk(!e, "PTE0 rewrite accepted after RP import");
    bus_xfer(1'b1, PAGING + 24'h01, 48'h08E2, d, e);
    chk(!e, "PTE1 rewrite accepted after RP import");

    // Control resets to assignment_blocked=1 (direct/identity).
    bus_xfer(1'b0, PAGING + 24'h30, 48'd0, d, e);
    chk(!e && d[0] == 1'b1, "assignment_blocked resets high");
    chk(!e && d[1] == 1'b0, "protection_blocked resets low");

    // With direct mode active, vaddr 0x400 maps to paddr 0x400.
    force dut.cpu_fetch_addr = 15'h0400;
    #1;
    chk(dut.fetch_mmu_paddr == 15'h0400, "direct mode paddr identity");
    release dut.cpu_fetch_addr;

    // Enable paging (clear assignment_blocked), then vpage 1->ppn2.
    bus_xfer(1'b1, PAGING + 24'h30, 48'h0000, d, e);
    chk(!e, "paging control write accepted");
    bus_xfer(1'b0, PAGING + 24'h30, 48'd0, d, e);
    chk(!e && d[0] == 1'b0, "assignment_blocked cleared");
    force dut.cpu_fetch_addr = 15'h0400;
    #1;
    chk(dut.fetch_mmu_paddr == 15'h0800, "paged fetch vpage1 -> ppn2");
    release dut.cpu_fetch_addr;

    // A data-side write sets `modified` only in the data-copy MMU.  The CSR
    // PTE read must OR that status bit so the swap handler sees it.
    force dut.cpu_mem_addr  = 15'h0400;
    force dut.cpu_mem_req   = 1'b1;
    force dut.cpu_mem_write = 1'b1;
    @(posedge clk); #1;
    force dut.cpu_mem_req   = 1'b0;
    force dut.cpu_mem_write = 1'b0;
    release dut.cpu_mem_req;
    release dut.cpu_mem_write;
    release dut.cpu_mem_addr;
    bus_xfer(1'b0, PAGING + 24'h01, 48'd0, d, e);
    chk(!e && d[10] == 1'b1, "PTE read ORs data-copy modified bit");

    // Fetch to an unmapped page must fault; the CSR latch must capture it.
    force dut.cpu_fetch_addr = 15'h0C00;  // vpage 3, not programmed
    force dut.cpu_fetch_req = 1'b1;
    #1;
    chk(dut.fetch_mmu_fault == 1'b1, "unmapped fetch faults");
    @(posedge clk); #1;
    force dut.cpu_fetch_req = 1'b0;
    release dut.cpu_fetch_req;
    release dut.cpu_fetch_addr;
    bus_xfer(1'b0, PAGING + 24'h31, 48'd0, d, e);
    chk(!e && d[3] == 1'b1, "fault latch valid");
    chk(!e && d[2:0] == 3'd1, "fault cause is not-present");
    bus_xfer(1'b0, PAGING + 24'h32, 48'd0, d, e);
    chk(!e && d[14:0] == 15'h0C00, "fault address latched");

    repeat (4) @(negedge clk);
    if (errors == 0)
      $display("TB_BESM6_A200T_PAGING PASS cases=%0d", cases);
    else
      $display("TB_BESM6_A200T_PAGING FAIL errors=%0d cases=%0d",
               errors, cases);
    $finish;
  end
endmodule

`endif  // TB_BESM6_A200T_PAGING_SV
