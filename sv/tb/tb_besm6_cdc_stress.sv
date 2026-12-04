// tb_besm6_cdc_stress -- randomized clock-domain-crossing stress for the Tang
// video/UI CDC blocks.
//
// Scope: the two CDC primitives only.
//   * besm6_cdc_char_fifo  (source queue + two-phase toggle/ack handshake)
//   * besm6_cdc_bundle     (wide bundled-data toggle transfer)
//
// Clocking: a 33 MHz SoC clock and a 25 MHz pixel clock (non-integer 1.32
// ratio) with a random start phase.  A later phase reconfigures the pixel
// clock to a slower, cycle-to-cycle irregular clock (5-10 MHz) and resets both
// domains before it is used.
//
// Checks (procedural, Icarus-compatible):
//   * character stream: exact order, no loss, no duplication, writes while full
//     are dropped without corrupting the queue, pull-from-empty is never seen;
//   * source: a toggle only starts when a word is queued and no transfer is in
//     flight, and the held word cannot change until it is acknowledged;
//   * destination: ack_toggle only moves on the cycle a word is captured, and
//     dst_valid only pulses with dst_ready high;
//   * status bundle: every accepted bundle is a complete self-consistent bundle
//     that was actually sent (never a torn mix), and (with the documented send
//     spacing) none are lost.
//
// Reset coverage: reset both domains together (supported contract), release in
// either order, and -- separately and deliberately -- assert one domain alone
// while idle to characterise the out-of-contract behaviour.  The board
// integration ORs the SoC reset into the pixel reset, so a one-sided reset is
// not reachable there; the TB prints a marker instead of failing on it.
//
// This is a simulation-only check.  It does not prove metastability behaviour,
// reset removal timing or board operation.
`timescale 1ns/1ps
`ifndef TB_BESM6_CDC_STRESS_SV
`define TB_BESM6_CDC_STRESS_SV

module tb_besm6_cdc_stress;
  // -----------------------------------------------------------------------
  // Clocks.  33 MHz SoC (30.303 ns) and a pixel clock whose half period is a
  // variable so a later phase can use a slower / irregular clock.
  // -----------------------------------------------------------------------
  real pix_half_ns = 20.0;      // 25 MHz
  bit  pix_jitter  = 1'b0;

  logic clk_soc = 1'b0;
  logic clk_pix = 1'b0;

  initial begin
    clk_soc = 1'b0;
    forever #(15.1515) clk_soc = ~clk_soc;
  end

  initial begin
    // Random-ish initial phase so the two clocks are not edge aligned.
    #(7.3);
    forever begin
      if (pix_jitter) begin
        #(pix_half_ns + ((($random % 5) - 2) * 1.0));
        clk_pix = 1'b1;
        #(pix_half_ns + ((($random % 5) - 2) * 1.0));
        clk_pix = 1'b0;
      end else begin
        #(pix_half_ns);
        clk_pix = 1'b1;
        #(pix_half_ns);
        clk_pix = 1'b0;
      end
    end
  end

  // -----------------------------------------------------------------------
  // DUTs.
  // -----------------------------------------------------------------------
  logic       rst_soc = 1'b1;
  logic       rst_pix = 1'b1;

  logic       src_we   = 1'b0;
  logic [7:0] src_data = 8'h00;
  logic       src_full;
  logic       src_idle;
  logic       dst_ready = 1'b0;
  logic       dst_valid;
  logic [7:0] dst_data;

  besm6_cdc_char_fifo #(
    .ADDR_W(4)
  ) u_char (
    .src_clk (clk_soc),
    .src_rst (rst_soc),
    .src_we  (src_we),
    .src_data(src_data),
    .src_full(src_full),
    .src_idle(src_idle),
    .dst_clk (clk_pix),
    .dst_rst (rst_pix),
    .dst_ready(dst_ready),
    .dst_valid(dst_valid),
    .dst_data (dst_data)
  );

  localparam int BW = 80;

  logic [BW-1:0] b_src_data = {BW{1'b0}};
  logic          b_src_send = 1'b0;
  logic [BW-1:0] b_dst_data;
  logic          b_dst_valid;

  besm6_cdc_bundle #(
    .WIDTH(BW)
  ) u_bundle (
    .src_clk (clk_soc),
    .src_rst (rst_soc),
    .src_data(b_src_data),
    .src_send(b_src_send),
    .dst_clk (clk_pix),
    .dst_rst (rst_pix),
    .dst_data (b_dst_data),
    .dst_valid(b_dst_valid)
  );

  // -----------------------------------------------------------------------
  // Scoreboards and counters.
  // -----------------------------------------------------------------------
  localparam int CHAR_MEM = 8192;
  logic [7:0] exp_mem [0:CHAR_MEM-1];
  integer     exp_head = 0;
  integer     exp_tail = 0;
  integer     exp_count = 0;

  localparam int BUNDLE_MEM = 4096;
  logic [BW-1:0] sent_bundle [0:BUNDLE_MEM-1];
  integer        sent_count = 0;
  integer        b_recv_count = 0;
  integer        b_last_seq = -1;

  integer char_accepted = 0;
  integer char_received = 0;
  integer failures = 0;

  bit checks_enabled = 1'b0;

  // Random pixel-domain backpressure: 0 = random, 1 = always ready, 2 = never.
  integer ready_mode = 0;

  // Bundle consistency: five 16-bit fields.
  function automatic logic [BW-1:0] make_bundle(input logic [15:0] seq);
    logic [15:0] rot;
    begin
      rot = {seq[3:0], seq[15:4]};
      make_bundle = {seq, ~seq, 16'hC0DE, rot, 16'h3F21};
    end
  endfunction

  function automatic logic bundle_ok(input logic [BW-1:0] d);
    logic [15:0] f0, f1, f2, f3, f4;
    begin
      {f0, f1, f2, f3, f4} = d;
      bundle_ok = (f1 == ~f0) && (f2 == 16'hC0DE) &&
                  (f3 == {f0[3:0], f0[15:4]}) && (f4 == 16'h3F21);
    end
  endfunction

  task automatic fail(input string what);
    begin
      $display("CDC_STRESS FAIL: %s", what);
      $fflush();
      failures = failures + 1;
    end
  endtask

  // -----------------------------------------------------------------------
  // Pixel-domain ready driver.
  // -----------------------------------------------------------------------
  always @(negedge clk_pix) begin
    if (rst_pix) begin
      dst_ready <= 1'b0;
    end else begin
      case (ready_mode)
        0: dst_ready <= (($random % 100) < 20) ? 1'b0 : 1'b1;
        1: dst_ready <= 1'b1;
        default: dst_ready <= 1'b0;
      endcase
    end
  end

  // -----------------------------------------------------------------------
  // Source-domain checks.
  // -----------------------------------------------------------------------
  logic       src_prev_valid = 1'b0;
  logic       prev_busy;
  logic       prev_send_toggle;
  logic [7:0] prev_head;
  logic [7:0] prev_send_data;
  logic [4:0] prev_wr_count;
  logic       prev_ack;
  logic [4:0] src_count_before;
  logic       src_push_now, src_ack_now;

  // Count-step check runs on the source edge, before the DUT's nonblocking
  // updates, then samples the result one tick later.  This avoids any race with
  // the testbench driving src_we at the opposite edge.
  always @(posedge clk_soc) begin
    if (!rst_soc && checks_enabled) begin
      src_count_before = u_char.wr_count_q;
      src_push_now     = src_we && !src_full;
      src_ack_now      = (u_char.ack_sync_q != u_char.ack_seen_q);
      #1;
      if (u_char.wr_count_q !==
          (src_count_before + (src_push_now ? 5'd1 : 5'd0) -
           (src_ack_now ? 5'd1 : 5'd0)))
        fail($sformatf("source count stepped unexpectedly %0d -> %0d (push=%b ack=%b)",
                       src_count_before, u_char.wr_count_q,
                       src_push_now, src_ack_now));
      if (u_char.wr_count_q > 16)
        fail($sformatf("source queue overflow/underflow: count=%0d",
                       u_char.wr_count_q));
    end
  end

  always @(negedge clk_soc) begin
    if (!rst_soc && checks_enabled) begin
      if (src_full !== (u_char.wr_count_q == 5'd16))
        fail("src_full does not match count==DEPTH");
      if (u_char.send_busy_q && (u_char.wr_count_q == 5'd0))
        fail("send_busy with empty source queue");

      if (src_prev_valid) begin
        // Toggle only starts from idle, with a queued word, using the head.
        if (u_char.send_toggle_q !== prev_send_toggle) begin
          if (prev_busy)
            fail("send toggle changed while a transfer was in flight");
          if (prev_wr_count == 5'd0)
            fail("send toggle changed with an empty source queue");
          if (u_char.send_data_q !== prev_head)
            fail("send data is not the queue head at transfer start");
        end

        // The held word must be stable for the whole flight.
        if (prev_busy && u_char.send_busy_q &&
            (u_char.send_data_q !== prev_send_data))
          fail("send data changed before acknowledge");
        if (prev_busy && !u_char.send_busy_q && !prev_ack)
          fail("send_busy cleared without an acknowledge");
      end

      src_prev_valid    <= 1'b1;
      prev_busy        <= u_char.send_busy_q;
      prev_send_toggle <= u_char.send_toggle_q;
      prev_head        <= u_char.q_flat_q[7:0];
      prev_send_data   <= u_char.send_data_q;
      prev_wr_count    <= u_char.wr_count_q;
      prev_ack         <= (u_char.ack_sync_q != u_char.ack_seen_q);
    end else if (rst_soc) begin
      src_prev_valid <= 1'b0;
    end
  end

  // -----------------------------------------------------------------------
  // Destination-domain checks: ack only after capture, valid only with a word.
  // -----------------------------------------------------------------------
  logic pix_prev_valid = 1'b0;
  logic prev_ack_toggle;
  logic ready_at_edge;

  always @(posedge clk_pix) begin
    if (!rst_pix)
      ready_at_edge <= dst_ready;
  end

  always @(negedge clk_pix) begin
    if (!rst_pix && checks_enabled) begin
      if (dst_valid) begin
        if (exp_count == 0) begin
          fail("dst_valid pulsed with an empty queue (read when empty)");
        end else if (dst_data !== exp_mem[exp_head]) begin
          fail($sformatf("character mismatch/order: got %02h expected %02h",
                         dst_data, exp_mem[exp_head]));
          exp_head  = (exp_head + 1) % CHAR_MEM;
          exp_count = exp_count - 1;
          char_received = char_received + 1;
        end else begin
          exp_head  = (exp_head + 1) % CHAR_MEM;
          exp_count = exp_count - 1;
          char_received = char_received + 1;
        end
        if (!ready_at_edge)
          fail("dst_valid while dst_ready was low");
      end

      if (pix_prev_valid && (u_char.ack_toggle_q !== prev_ack_toggle)) begin
        if (!dst_valid)
          fail("ack_toggle moved without a capture in the same cycle");
      end

      // Status bundle: complete, self-consistent and actually sent.
      if (b_dst_valid) begin
        logic [15:0] seq;
        seq = b_dst_data[BW-1:BW-16];
        if (!bundle_ok(b_dst_data)) begin
          fail($sformatf("torn status bundle: %020h", b_dst_data));
        end else if (seq >= BUNDLE_MEM) begin
          fail($sformatf("bundle sequence out of range: %0d", seq));
        end else if ((sent_count == 0) || (seq >= sent_count)) begin
          fail($sformatf("bundle received that was never sent: seq=%0d", seq));
        end else if (b_dst_data !== sent_bundle[seq]) begin
          fail($sformatf("bundle data mismatch: seq=%0d", seq));
        end else if ((b_last_seq >= 0) && (seq < b_last_seq)) begin
          fail($sformatf("bundle order regressed: %0d after %0d",
                         seq, b_last_seq));
        end else begin
          b_last_seq   = seq;
          b_recv_count = b_recv_count + 1;
        end
      end

      pix_prev_valid  <= 1'b1;
      prev_ack_toggle <= u_char.ack_toggle_q;
    end else if (rst_pix) begin
      pix_prev_valid <= 1'b0;
    end
  end

  // -----------------------------------------------------------------------
  // Helpers.
  // -----------------------------------------------------------------------
  task automatic clear_scoreboards;
    begin
      exp_head = 0;
      exp_tail = 0;
      exp_count = 0;
      char_accepted = 0;
      char_received = 0;
      sent_count = 0;
      b_recv_count = 0;
      b_last_seq = -1;
      src_prev_valid = 1'b0;
      pix_prev_valid = 1'b0;
      src_we = 1'b0;
      src_data = 8'h00;
      b_src_send = 1'b0;
      b_src_data = {BW{1'b0}};
    end
  endtask

  // Reset both domains together (the contract the Tang integration provides).
  task automatic reset_both;
    begin
      checks_enabled = 1'b0;
      rst_soc = 1'b1;
      rst_pix = 1'b1;
      src_we = 1'b0;
      b_src_send = 1'b0;
      ready_mode = 2;
      repeat (6) @(negedge clk_soc);
      repeat (6) @(negedge clk_pix);
      @(negedge clk_soc);
      rst_soc = 1'b0;
      repeat (3) @(negedge clk_pix);
      @(negedge clk_pix);
      rst_pix = 1'b0;
      repeat (12) @(negedge clk_pix);
      clear_scoreboards();
      checks_enabled = 1'b1;
    end
  endtask

  // Assert both, then release src first (or pixel first) with a gap.
  task automatic reset_release_order(input bit src_first);
    begin
      checks_enabled = 1'b0;
      rst_soc = 1'b1;
      rst_pix = 1'b1;
      ready_mode = 2;
      src_we = 1'b0;
      b_src_send = 1'b0;
      repeat (6) @(negedge clk_soc);
      repeat (6) @(negedge clk_pix);
      if (src_first) begin
        @(negedge clk_soc); rst_soc = 1'b0;
        repeat (12) @(negedge clk_pix);
        @(negedge clk_pix); rst_pix = 1'b0;
      end else begin
        @(negedge clk_pix); rst_pix = 1'b0;
        repeat (12) @(negedge clk_soc);
        @(negedge clk_soc); rst_soc = 1'b0;
      end
      repeat (12) @(negedge clk_pix);
      clear_scoreboards();
      checks_enabled = 1'b1;
    end
  endtask

  // Exactly one source-clock write strobe.  The first edge presents the data,
  // the next edge removes the strobe, so the caller cannot accidentally leave
  // src_we high across an unknown number of clocks.
  task automatic push_char(input logic [7:0] c);
    begin
      @(negedge clk_soc);
      src_data = c;
      src_we   = 1'b1;
      if (!src_full) begin
        exp_mem[exp_tail] = c;
        exp_tail  = (exp_tail + 1) % CHAR_MEM;
        exp_count = exp_count + 1;
        char_accepted = char_accepted + 1;
      end
      @(negedge clk_soc);
      src_we   = 1'b0;
      src_data = 8'h00;
    end
  endtask

  task automatic wait_char_idle(input integer max_pix_cycles);
    integer n;
    begin
      n = 0;
      ready_mode = 1;
      while (((exp_count != 0) || !src_idle) && (n < max_pix_cycles)) begin
        @(negedge clk_pix);
        n = n + 1;
      end
      if (n >= max_pix_cycles)
        fail($sformatf("character drain timed out: exp=%0d idle=%b",
                       exp_count, src_idle));
      repeat (6) @(negedge clk_pix);
    end
  endtask

  task automatic check_char_idle(input string tag);
    begin
      if (!src_idle)
        fail({tag, ": src_idle low after drain"});
      if (u_char.send_busy_q)
        fail({tag, ": send_busy still set after drain"});
      if (u_char.wr_count_q != 5'd0)
        fail({tag, ": source count not zero after drain"});
      if (u_char.send_toggle_q !== u_char.ack_toggle_q)
        fail({tag, ": send/ack toggle not returned to idle parity"});
    end
  endtask

  task automatic send_bundle(input logic [15:0] seq, input integer dst_gap);
    begin
      repeat (dst_gap) @(posedge clk_pix);
      @(negedge clk_soc);
      b_src_data = make_bundle(seq);
      sent_bundle[seq] = b_src_data;
      sent_count = seq + 1;
      b_src_send = 1'b1;
      @(negedge clk_soc);
      b_src_send = 1'b0;
    end
  endtask

  // -----------------------------------------------------------------------
  // Main sequence.
  // -----------------------------------------------------------------------
  integer i;
  integer gap;
  logic [7:0] c;

  initial begin
    $display("CDC_STRESS start: src=33MHz pix=25MHz random phase");
    $fflush();
    reset_both();

    // ---- Phase 1: randomized character stream with backpressure ---------
    ready_mode = 0;
    for (i = 0; i < 600; i = i + 1) begin
      c = $random;
      // Occasional back-to-back bursts, mostly small random gaps.
      if (($random % 11) == 0)
        gap = 0;
      else
        gap = 1 + ($random % 6);
      repeat (gap) @(negedge clk_soc);
      if (src_full) begin
        // Respect full: wait for the destination to make room.
        while (src_full) @(negedge clk_soc);
      end
      push_char(c);
    end
    // Clear the last write strobe.
    @(negedge clk_soc);
    src_we = 1'b0;
    src_data = 8'h00;
    wait_char_idle(60000);
    check_char_idle("phase1");
    if (char_received != char_accepted)
      fail($sformatf("phase1 char count: accepted=%0d received=%0d",
                     char_accepted, char_received));
    $display("CDC_STRESS char random: accepted=%0d received=%0d",
             char_accepted, char_received);
    $fflush();

    // ---- Phase 2: full queue and dropped-when-full ----------------------
    reset_both();
    ready_mode = 2;                       // destination not ready
    for (i = 0; i < 16; i = i + 1) begin
      while (src_full) @(negedge clk_soc);
      push_char(8'h40 + i[7:0]);
    end
    @(negedge clk_soc);
    src_we = 1'b0;
    repeat (4) @(negedge clk_soc);
    if (src_full !== 1'b1)
      fail("queue did not assert src_full at depth 16");
    if (u_char.wr_count_q != 5'd16)
      fail($sformatf("queue depth is %0d, expected 16", u_char.wr_count_q));
    // Ignore full for 8 writes: none may enter or corrupt the queue.
    for (i = 0; i < 8; i = i + 1)
      push_char(8'hF0 + i[7:0]);
    @(negedge clk_soc);
    src_we = 1'b0;
    repeat (4) @(negedge clk_soc);
    if (u_char.wr_count_q != 5'd16)
      fail($sformatf("write-while-full changed count to %0d",
                     u_char.wr_count_q));
    if (char_accepted != 16)
      fail($sformatf("write-while-full accepted %0d extra chars", char_accepted - 16));
    ready_mode = 1;
    wait_char_idle(60000);
    check_char_idle("full-queue");
    if (char_received != 16)
      fail($sformatf("full-queue drain: received=%0d expected=16", char_received));
    $display("CDC_STRESS char full/backpressure: 16 accepted, 8 dropped cleanly");
    $fflush();

    // ---- Phase 3: both-domain reset in the middle of a burst ------------
    reset_both();
    ready_mode = 1;
    for (i = 0; i < 200; i = i + 1) begin
      push_char($random);
      @(negedge clk_soc);
    end
    src_we = 1'b0;
    repeat (5) @(negedge clk_pix);
    // Reset while transfers may be in flight; queue contents are discarded.
    reset_both();
    ready_mode = 1;
    for (i = 0; i < 120; i = i + 1) begin
      push_char(8'h20 + i[7:0]);
      @(negedge clk_soc);
    end
    src_we = 1'b0;
    wait_char_idle(60000);
    check_char_idle("mid-reset");
    if (char_received != char_accepted)
      fail($sformatf("post-reset count: accepted=%0d received=%0d",
                     char_accepted, char_received));
    $display("CDC_STRESS both-domain reset mid-stream: recovered, %0d chars",
             char_received);
    $fflush();

    // ---- Phase 4: asymmetric reset release order ------------------------
    reset_release_order(1'b1);            // src released first
    ready_mode = 1;
    for (i = 0; i < 60; i = i + 1) begin
      while (src_full) @(negedge clk_soc);
      push_char(8'h80 + i[7:0]);
      @(negedge clk_soc);
    end
    src_we = 1'b0;
    wait_char_idle(60000);
    check_char_idle("release-src-first");
    if (char_received != 60)
      fail($sformatf("src-first release: received=%0d expected=60", char_received));
    $display("CDC_STRESS asymmetric release src-first: OK");
    $fflush();

    reset_release_order(1'b0);            // pixel released first
    ready_mode = 1;
    for (i = 0; i < 60; i = i + 1) begin
      while (src_full) @(negedge clk_soc);
      push_char(8'hC0 + i[7:0]);
      @(negedge clk_soc);
    end
    src_we = 1'b0;
    wait_char_idle(60000);
    check_char_idle("release-pix-first");
    if (char_received != 60)
      fail($sformatf("pix-first release: received=%0d expected=60", char_received));
    $display("CDC_STRESS asymmetric release pixel-first: OK");
    $fflush();

    // ---- Phase 5: status bundle, changing data, spaced sends ------------
    reset_both();
    ready_mode = 1;
    for (i = 0; i < 200; i = i + 1)
      send_bundle(i[15:0], 6);            // >= 6 dst clocks between sends
    b_src_send = 1'b0;
    repeat (20) @(negedge clk_pix);
    if (b_recv_count != 200)
      fail($sformatf("bundle stress: received=%0d expected=200", b_recv_count));
    $display("CDC_STRESS bundle moving status: %0d complete bundles, 0 torn",
             b_recv_count);
    $fflush();

    // ---- Phase 6: character FIFO under a slower, irregular pixel clock --
    checks_enabled = 1'b0;
    rst_soc = 1'b1;
    rst_pix = 1'b1;
    ready_mode = 2;
    repeat (8) @(negedge clk_soc);
    pix_half_ns = 65.0;                   // ~7.7 MHz, non-integer duty
    pix_jitter  = 1'b1;                   // +/- 2 ns every half cycle
    repeat (20) @(negedge clk_pix);
    @(negedge clk_pix); rst_soc = 1'b0;
    repeat (4) @(negedge clk_pix);
    @(negedge clk_pix); rst_pix = 1'b0;
    repeat (20) @(negedge clk_pix);
    clear_scoreboards();
    checks_enabled = 1'b1;
    ready_mode = 0;
    for (i = 0; i < 200; i = i + 1) begin
      gap = ($random % 9);
      repeat (gap) @(negedge clk_soc);
      while (src_full) @(negedge clk_soc);
      push_char($random);
    end
    @(negedge clk_soc);
    src_we = 1'b0;
    wait_char_idle(200000);
    check_char_idle("slow-clock");
    if (char_received != char_accepted)
      fail($sformatf("slow-clock count: accepted=%0d received=%0d",
                     char_accepted, char_received));
    $display("CDC_STRESS slow/irregular pixel clock: accepted=%0d received=%0d",
             char_accepted, char_received);
    $fflush();

    // ---- Phase 7: one-sided reset characterisation (out of contract) ----
    // The Tang integration ORs the SoC reset into the pixel reset, so these
    // cases are not reachable on the board.  They are recorded, not failed.
    reset_both();
    pix_half_ns = 20.0;
    pix_jitter  = 1'b0;
    repeat (10) @(negedge clk_pix);

    // Get to idle after an odd number of transfers so ack parity is 1.
    ready_mode = 1;
    while (u_char.ack_toggle_q !== 1'b1) begin
      push_char(8'h11);
      @(negedge clk_soc);
      src_we = 1'b0;
      wait_char_idle(20000);
    end
    while (u_char.ack_seen_q !== 1'b1)
      @(negedge clk_soc);

    // Pixel-only reset while idle: resets ack_toggle but not ack_seen, so the
    // source sees a spurious ack and pops from an empty queue.
    checks_enabled = 1'b0;
    ready_mode = 2;
    repeat (5) @(negedge clk_pix);
    rst_pix = 1'b1;
    repeat (6) @(negedge clk_pix);
    rst_pix = 1'b0;
    repeat (40) @(negedge clk_soc);
    if ((u_char.wr_count_q != 5'd0) || u_char.send_busy_q || !src_idle)
      $display("CDC_DST_ONLY_RESET_QUEUE_CORRUPTION count=%0d busy=%b idle=%b",
               u_char.wr_count_q, u_char.send_busy_q, src_idle);
    else
      $display("CDC_DST_ONLY_RESET_CLEAN");
    $fflush();

    reset_both();
    ready_mode = 1;
    while (u_char.ack_toggle_q !== 1'b1) begin
      push_char(8'h22);
      @(negedge clk_soc);
      src_we = 1'b0;
      wait_char_idle(20000);
    end
    while (u_char.ack_seen_q !== 1'b1)
      @(negedge clk_soc);

    // SoC-only reset while idle: resets ack_seen but not the pixel ack_toggle,
    // so the returning ack pops an empty queue.
    checks_enabled = 1'b0;
    ready_mode = 2;
    repeat (5) @(negedge clk_soc);
    rst_soc = 1'b1;
    repeat (6) @(negedge clk_soc);
    rst_soc = 1'b0;
    repeat (40) @(negedge clk_soc);
    if ((u_char.wr_count_q != 5'd0) || u_char.send_busy_q || !src_idle)
      $display("CDC_SRC_ONLY_RESET_QUEUE_CORRUPTION count=%0d busy=%b idle=%b",
               u_char.wr_count_q, u_char.send_busy_q, src_idle);
    else
      $display("CDC_SRC_ONLY_RESET_CLEAN");
    $fflush();

    // Recover and prove the FIFO still works after the out-of-contract pokes.
    reset_both();
    ready_mode = 1;
    for (i = 0; i < 32; i = i + 1) begin
      while (src_full) @(negedge clk_soc);
      push_char(8'h30 + i[7:0]);
      @(negedge clk_soc);
    end
    src_we = 1'b0;
    wait_char_idle(20000);
    check_char_idle("post-hazard");
    if (char_received != 32)
      fail($sformatf("post-hazard recovery: received=%0d expected=32", char_received));

    // ---- Phase 8: back-to-back bundle sends under a slow pixel clock ----
    // This reproduces the one integration pattern that can turn the toggle into
    // a single source-clock pulse: a page change landing on the 4096-tick
    // boundary.  A slow destination clock can miss such a pulse entirely.
    reset_both();
    checks_enabled = 1'b0;
    rst_soc = 1'b1;
    rst_pix = 1'b1;
    pix_half_ns = 100.0;                  // 5 MHz destination
    pix_jitter  = 1'b0;
    repeat (10) @(negedge clk_pix);
    @(negedge clk_pix); rst_soc = 1'b0;
    repeat (4) @(negedge clk_pix);
    @(negedge clk_pix); rst_pix = 1'b0;
    repeat (10) @(negedge clk_pix);
    clear_scoreboards();
    checks_enabled = 1'b1;

    // Align just after a pixel edge so the 1-src-cycle toggle pulse sits
    // entirely between two destination edges.
    @(posedge clk_pix);
    @(negedge clk_soc);
    b_src_data = make_bundle(16'd500);
    sent_bundle[500] = b_src_data;
    sent_count = 501;
    b_src_send = 1'b1;
    @(negedge clk_soc);
    b_src_data = make_bundle(16'd501);
    sent_bundle[501] = b_src_data;
    sent_count = 502;
    @(negedge clk_soc);
    b_src_send = 1'b0;
    repeat (10) @(negedge clk_pix);
    if (b_recv_count == 0)
      $display("CDC_BUNDLE_B2B_PULSE_LOST (page-change/tick collision pattern)");
    else
      $display("CDC_BUNDLE_B2B_PULSE_SEEN recv=%0d", b_recv_count);
    $fflush();

    // A normal spaced send behind the collision still arrives intact.
    b_recv_count = 0;
    b_last_seq = -1;
    send_bundle(16'd600, 6);
    repeat (12) @(negedge clk_pix);
    if (b_recv_count != 1)
      fail($sformatf("bundle recovery after collision: recv=%0d expected=1",
                     b_recv_count));
    else
      $display("CDC_BUNDLE_B2B recovery: single bundle intact");
    $fflush();

    // ---- Summary --------------------------------------------------------
    if (failures == 0)
      $display("TB_BESM6_CDC_STRESS PASS");
    else
      $display("TB_BESM6_CDC_STRESS FAIL (%0d checks)", failures);
    $fflush();
    $finish;
  end

  initial begin
    #50_000_000;
    $display("TB_BESM6_CDC_STRESS FAIL: timeout");
    $fflush();
    $finish;
  end

endmodule

`endif  // TB_BESM6_CDC_STRESS_SV
