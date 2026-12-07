// Directed liveness test for the pipeline fetch path.
//
// Chain under test (the real SoC blocks, no simplified models):
//
//   besm6_pipe_if -> besm6_fetch_fifo
//        ^                    |
//        | fetch req/ready    | consumer pops every cycle while non-empty
//        |                    v
//   besm6_bus -> besm6_mem_controller -> besm6_mem_bsram
//
// Straight-line code keeps the IF request pending: the PC advances on every
// accepted half-word.  The bus, however, requires the requesting master to
// drop `req` for a cycle after `ready` before it will accept the next
// request (the no-reissue rule).  If the IF never drops `req`, the bus latches
// fetch_done_q after the first response and then stays IDLE forever: the fetch
// master stops making progress.
//
// This TB counts accepted fetches and also checks the streamed {K,H} sequence
// and the fetched data (a per-address pattern), so a fix must both preserve
// liveness and avoid lost, duplicated or stale fetches.
//
// Pass line: TB_BESM6_FETCH_STREAM PASS
`timescale 1ns/1ps

module tb_besm6_fetch_stream;
  localparam int          RUN_CYCLES = 200;
  localparam int          MIN_FETCHES = 20;
  localparam int          FIFO_DEPTH = 4;
  localparam logic [14:0] START_K = 15'd64;
  localparam int          MEM_WORDS = 256;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  function automatic logic [47:0] word_of(input int unsigned a);
    word_of = {a[15:0], a[15:0], a[15:0]};
  endfunction

  // ---------------------------------------------------------------------
  // IF <-> fetch FIFO.
  // ---------------------------------------------------------------------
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

  // Consumer drains every cycle; the IF therefore sees an almost always empty
  // FIFO and would be free to fetch continuously.
  assign fifo_pop = !rst && !fifo_empty;

  besm6_fetch_fifo #(
    .DEPTH(FIFO_DEPTH)
  ) u_fifo (
    .clk(clk),
    .rst(rst),
    .flush_i(1'b0),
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
    .redirect_i(1'b0),
    .redirect_k_i(15'd0),
    .redirect_h_i(1'b0),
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
  // Bus, controller, BSRAM (same mc_src demux as besm6_soc_top).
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

  assign if_ready = mc_fetch_ready;
  assign if_data  = mc_fetch_rdata;
  assign if_fault = mc_fetch_error;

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
    .fetch_ready_o(),
    .fetch_rdata_o(),
    .fetch_error_o(),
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
  // Scoreboard: count accepted fetches and check the {K,H}/data sequence.
  // ---------------------------------------------------------------------
  int          push_count = 0;
  int          pop_count  = 0;
  int          bus_fetch_count = 0;
  int          errors     = 0;
  int          cycle_count = 0;
  logic        reuse_ok   = 1'b0;
  logic [14:0] exp_k;
  logic        exp_h;

  always_ff @(posedge clk) begin
    if (rst) begin
      push_count <= 0;
      pop_count  <= 0;
      bus_fetch_count <= 0;
      cycle_count <= 0;
    end else begin
      cycle_count <= cycle_count + 1;
      if (fifo_push)
        push_count <= push_count + 1;
      if (if_req && if_ready)
        bus_fetch_count <= bus_fetch_count + 1;
      if (fifo_pop)
        pop_count <= pop_count + 1;
    end
  end

  // Pre-edge values: these are exactly the ones captured by the FIFO.
  always @(posedge clk) begin
    if (!rst && fifo_push) begin
      if ((fifo_entry[16:2] !== exp_k) || (fifo_entry[1] !== exp_h)) begin
        $display("SEQ FAIL push=%0d got K=%0d H=%b expected K=%0d H=%b",
                 push_count, fifo_entry[16:2], fifo_entry[1], exp_k, exp_h);
        errors = errors + 1;
      end
      if (fifo_entry[64:17] !== word_of(fifo_entry[16:2])) begin
        $display("DATA FAIL push=%0d K=%0d got=%012h expected=%012h",
                 push_count, fifo_entry[16:2], fifo_entry[64:17],
                 word_of(fifo_entry[16:2]));
        errors = errors + 1;
      end
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      exp_k <= START_K;
      exp_h <= 1'b0;
    end else if (fifo_push) begin
      if (exp_h) begin
        exp_k <= exp_k + 15'd1;
        exp_h <= 1'b0;
      end else begin
        exp_h <= 1'b1;
      end
    end
  end

  // ---------------------------------------------------------------------
  // Run.
  // ---------------------------------------------------------------------
  initial begin
    for (int i = 0; i < MEM_WORDS; i = i + 1)
      u_sram.mem[i] = word_of(i);

    rst = 1'b1;
    repeat (4) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;

    repeat (RUN_CYCLES) @(posedge clk);
    #1;

    // Half-word reuse: every accepted bus fetch must yield two FIFO pushes
    // (both halves of one word), so a straight-line stream shows
    // push_count == 2*bus_fetch_count (or one push short if the run ends
    // between the two halves).
    reuse_ok = (bus_fetch_count >= (MIN_FETCHES / 2)) &&
               (push_count >= (2 * bus_fetch_count - 1)) &&
               (push_count <= (2 * bus_fetch_count));
    if ((errors == 0) && (push_count >= MIN_FETCHES) && reuse_ok) begin
      $display("TB_BESM6_FETCH_STREAM PASS pushes=%0d pops=%0d bus_fetches=%0d cycles=%0d",
               push_count, pop_count, bus_fetch_count, cycle_count);
    end else begin
      $display("TB_BESM6_FETCH_STREAM FAIL pushes=%0d pops=%0d bus_fetches=%0d cycles=%0d",
               push_count, pop_count, bus_fetch_count, cycle_count);
      $display("  stuck: if_req=%b f_ready=%b fifo_full=%b fifo_count=%0d bus_state=%0d",
               if_req, if_ready, fifo_full, fifo_count, u_bus.state);
      $display("  required >= %0d halves and 2 pushes/fetch, sequence/data errors=%0d",
               MIN_FETCHES, errors);
    end
    $finish;
  end
endmodule
