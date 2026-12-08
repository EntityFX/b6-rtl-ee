// Directed regression for the fetch-redirect stale-response bug.
//
// This is the fetch-path slice of the OS Dubna 0o103 sequence:
//
//   0o361 R  VJM -> 0o366     (the branch that exposed the bug)
//   0o363 L  UJ  -> 0o115     (the next control transfer)
//
// The original failure was not in the branch logic.  The IF changed PC on the
// redirect, but a fetch request for the abandoned sequential address was still
// in flight.  The bus completed that old request and pulsed `ready` for the
// stale word, so the IF pushed it as if it were the branch target (0o363's
// word appeared at PC 0o366, and 0o367's word appeared at 0o115).  The CPU then
// ran into STOP 52525.
//
// The regression forces a redirect while a fetch is active in the bus and
// checks that the *first* FIFO push after the redirect is the target address
// with the target word, never the abandoned word.
//
// Pass line: TB_BESM6_FETCH_REDIRECT PASS
`timescale 1ns/1ps

module tb_besm6_fetch_redirect;
  localparam int          FIFO_DEPTH = 4;
  localparam int          MEM_WORDS  = 1024;
  localparam logic [14:0] START_K    = 15'o360;
  localparam logic [14:0] VJM_TARGET = 15'o366;
  localparam logic [14:0] UJ_TARGET  = 15'o115;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  function automatic logic [47:0] word_of(input int unsigned a);
    word_of = {a[15:0], a[15:0], a[15:0]};
  endfunction

  // ---------------------------------------------------------------------
  // IF <-> fetch FIFO.
  // ---------------------------------------------------------------------
  logic        redirect;
  logic [14:0] redirect_k;
  logic        redirect_h;
  logic        if_req;
  logic [14:0] if_addr;
  logic        if_ready;
  logic [47:0] if_data;
  logic        if_fault;
  logic        fifo_push;
  logic [64:0] fifo_entry;
  logic [64:0] fifo_head;
  logic        fifo_full;
  logic        fifo_empty;
  logic [2:0]  fifo_count;
  logic        fifo_pop;
  logic        fifo_flush;

  assign fifo_flush = redirect;
  assign fifo_pop   = !rst && !fifo_empty;

  besm6_fetch_fifo #(
    .DEPTH(FIFO_DEPTH)
  ) u_fifo (
    .clk(clk),
    .rst(rst),
    .flush_i(fifo_flush),
    .push_i(fifo_push),
    .entry_i(fifo_entry),
    .pop_i(fifo_pop),
    .entry_o(fifo_head),
    .invalidate_valid_i(1'b0),
    .invalidate_addr_i(15'd0),
    .full_o(fifo_full),
    .empty_o(fifo_empty),
    .count_o(fifo_count)
  );

  besm6_pipe_if #(
    .RESET_K(START_K)
  ) u_if (
    .clk(clk),
    .rst(rst),
    .boot_load_i(1'b0),
    .boot_k_i(15'd0),
    .boot_h_i(1'b0),
    .flush_i(1'b0),
    .redirect_i(redirect),
    .redirect_k_i(redirect_k),
    .redirect_h_i(redirect_h),
    .ext_skip_half_i(1'b0),
    .fifo_full_i(fifo_full && !fifo_pop),
    .fetch_req_o(if_req),
    .fetch_addr_o(if_addr),
    .fetch_ready_i(if_ready),
    .fetch_data_i(if_data),
    .fetch_fault_i(if_fault),
    .fifo_push_o(fifo_push),
    .fifo_entry_o(fifo_entry),
    .invalidate_valid_i(1'b0),
    .invalidate_addr_i(15'd0),
    .fifo_invalidate_valid_o(),
    .fifo_invalidate_addr_o(),
    .if_pc_k_o(),
    .if_pc_h_o(),
    .stalled_o()
  );

  // ---------------------------------------------------------------------
  // Bus, controller, BSRAM.
  // ---------------------------------------------------------------------
  logic        mc_req, mc_write, mc_ready, mc_error;
  logic [23:0] mc_addr;
  logic [47:0] mc_wdata, mc_rdata;
  logic [5:0]  mc_be;
  logic [1:0]  mc_size, mc_src;

  logic        mc_fetch_req, mc_data_req;
  logic        mc_fetch_ready, mc_data_ready;
  logic [47:0] mc_fetch_rdata, mc_data_rdata;
  logic        mc_fetch_error, mc_data_error;

  logic        sram_req, sram_write, sram_ready, sram_error;
  logic [14:0] sram_addr;
  logic [47:0] sram_wdata, sram_rdata;

  assign mc_fetch_req = mc_req && (mc_src == 2'd1);
  assign mc_data_req  = mc_req && (mc_src != 2'd1);
  assign mc_ready     = (mc_src == 2'd1) ? mc_fetch_ready : mc_data_ready;
  assign mc_rdata     = (mc_src == 2'd1) ? mc_fetch_rdata : mc_data_rdata;
  assign mc_error     = (mc_src == 2'd1) ? mc_fetch_error : mc_data_error;

  besm6_bus u_bus (
    .clk(clk),
    .rst(rst),
    .refresh_req_i(1'b0),
    .refresh_ack_o(),
    .fetch_req_i(if_req),
    .fetch_write_i(1'b0),
    .fetch_addr_i({9'd0, if_addr}),
    .fetch_wdata_i(48'd0),
    .fetch_be_i(6'h3F),
    .fetch_size_i(2'b00),
    .fetch_ready_o(if_ready),
    .fetch_rdata_o(if_data),
    .fetch_error_o(if_fault),
    .data_req_i(1'b0),
    .data_write_i(1'b0),
    .data_addr_i(24'd0),
    .data_wdata_i(48'd0),
    .data_be_i(6'd0),
    .data_size_i(2'd0),
    .data_ready_o(),
    .data_rdata_o(),
    .data_error_o(),
    .service_req_i(1'b0),
    .service_write_i(1'b0),
    .service_addr_i(24'd0),
    .service_wdata_i(48'd0),
    .service_be_i(6'd0),
    .service_size_i(2'd0),
    .service_ready_o(),
    .service_rdata_o(),
    .service_error_o(),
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

  besm6_mem_controller u_mc (
    .clk(clk),
    .rst(rst),
    .clear_i(1'b0),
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
    .mem_req_o(sram_req),
    .mem_write_o(sram_write),
    .mem_addr_o(sram_addr),
    .mem_wdata_o(sram_wdata),
    .mem_be_o(),
    .mem_ready_i(sram_ready),
    .mem_rdata_i(sram_rdata),
    .mem_error_i(sram_error),
    .page_write_protect_i(1'b0),
    .refresh_busy_i(1'b0),
    .page_index_o(),
    .page_fault_o(),
    .write_error_o()
  );

  besm6_mem_bsram #(
    .WORDS(MEM_WORDS),
    .ADDR_W(15)
  ) u_sram (
    .clk(clk),
    .rst(rst),
    .req_i(sram_req),
    .write_i(sram_write),
    .addr_i(sram_addr),
    .wdata_i(sram_wdata),
    .ready_o(sram_ready),
    .rdata_o(sram_rdata),
    .error_o(sram_error)
  );

  // ---------------------------------------------------------------------
  // Directed sequence.
  // ---------------------------------------------------------------------
  int errors = 0;
  int cycle_count = 0;
  int dbg = 0;
  initial dbg = $test$plusargs("DEBUG");

  always_ff @(posedge clk) begin
    if (rst)
      cycle_count <= 0;
    else
      cycle_count <= cycle_count + 1;
  end

  always @(posedge clk) begin
    if (!rst && dbg && (redirect || fifo_push || u_bus.complete ||
                        (u_bus.state == 2'd1)))
      $display("DBG cyc=%0d redir=%0d ifreq=%0d ifa=0o%0o ifrdy=%0d push=%0d ent=0o%0o/%0d busst=%0d sel=%0d qa=0o%0o comp=%0d",
               cycle_count, redirect, if_req, if_addr, if_ready,
               fifo_push, fifo_entry[16:2], fifo_entry[1],
               u_bus.state, u_bus.sel, u_bus.q_addr[14:0], u_bus.complete);
  end

  // Wait until the IF presents an address to the bus, let the bus issue that
  // request on the next posedge, then redirect on the following edge.  The
  // abandoned transaction is then still in flight when the IF has already
  // moved to the target -- the exact stale-response window.
  task automatic redirect_after_req(input logic [14:0] abandoned,
                                    input logic [14:0] target);
    begin
      @(negedge clk);
      while (!(if_req && (if_addr == abandoned)))
        @(negedge clk);
      @(negedge clk);          // bus issues `abandoned` at this posedge
      redirect   <= 1'b1;
      redirect_k <= target;
      redirect_h <= 1'b0;
      @(negedge clk);
      redirect   <= 1'b0;
    end
  endtask

  task automatic expect_first_push(input logic [14:0] k,
                                   input logic        h,
                                   input string       label);
    int n;
    bit seen;
    begin
      n = 0;
      seen = 1'b0;
      // The task is called on the negedge that deasserts redirect, so the next
      // posedge is the first cycle whose FIFO push is post-redirect.  Sample
      // there (and on following edges) before the FIFO consumes the entry.
      @(posedge clk);
      while ((n < 80) && !seen) begin
        if (fifo_push) begin
          seen = 1'b1;
          if ((fifo_entry[16:2] !== k) || (fifo_entry[1] !== h)) begin
            $display("REDIRECT FAIL %s: first push K=0o%0o H=%0d, expected K=0o%0o H=%0d",
                     label, fifo_entry[16:2], fifo_entry[1], k, h);
            errors = errors + 1;
          end else if (fifo_entry[64:17] !== word_of(k)) begin
            $display("REDIRECT FAIL %s: first push K=0o%0o has stale data %012h, expected %012h",
                     label, fifo_entry[16:2], fifo_entry[64:17], word_of(k));
            errors = errors + 1;
          end else begin
            $display("REDIRECT OK %s: first push K=0o%0o H=%0d data=%012h",
                     label, fifo_entry[16:2], fifo_entry[1], fifo_entry[64:17]);
          end
        end else begin
          @(posedge clk);
          n = n + 1;
        end
      end
      if (!seen) begin
        $display("REDIRECT FAIL %s: no push after redirect", label);
        errors = errors + 1;
      end
    end
  endtask

  initial begin
    for (int i = 0; i < MEM_WORDS; i = i + 1)
      u_sram.mem[i] = word_of(i);

    redirect   = 1'b0;
    redirect_k = 15'd0;
    redirect_h = 1'b0;
    rst = 1'b1;
    repeat (4) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;

    // 0o361 R VJM -> 0o366: let the bus issue the abandoned sequential word
    // 0o363, then redirect on the following edge.  The old transaction is
    // still in flight when the IF is already asking for 0o366.
    redirect_after_req(15'o363, VJM_TARGET);
    expect_first_push(VJM_TARGET, 1'b0, "VJM 366");

    // 0o363 L UJ -> 0o115: same hazard on the next control transfer.
    redirect_after_req(15'o367, UJ_TARGET);
    expect_first_push(UJ_TARGET, 1'b0, "UJ 115");

    if (errors == 0)
      $display("TB_BESM6_FETCH_REDIRECT PASS");
    else
      $display("TB_BESM6_FETCH_REDIRECT FAIL errors=%0d", errors);
    $finish;
  end

  initial begin
    repeat (4000) @(posedge clk);
    $display("TB_BESM6_FETCH_REDIRECT FAIL timeout");
    $finish;
  end
endmodule
