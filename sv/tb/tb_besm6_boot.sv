// Directed Icarus testbench for besm6_boot_rom.
//
// Coverage:
//   * reset values: K = 1032 (0o2010), H = 0, read port idle;
//   * all 12 loader words at 1032..1043 and all 9 table words at 1536..1544,
//     read through the synchronous read port and checked bit-exact against the
//     MONSYS bootstrap image;
//   * out-of-range reads: ready still pulses, hit = 0, data = 0;
//   * the combinational overlay/alias port for every ROM word and for misses;
//   * the copy loader at full speed: 21 ascending writes, correct addresses and
//     data, busy/done behaviour, no extra writes;
//   * the copy loader under backpressure: valid/address/data held stable, no
//     write until ready, a start pulse ignored while busy, then the same 21
//     words copied bit-exact.
//
// Final line is "TB_BESM6_BOOT PASS ..." or "TB_BESM6_BOOT FAIL ...".
`timescale 1ns/1ps

module tb_besm6_boot;

  localparam int unsigned WORDS    = 21;
  localparam int unsigned RAM_WORDS = 2048;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  integer errors = 0;
  integer checks = 0;

  task automatic chk(input logic cond, input string label);
    checks = checks + 1;
    if (cond !== 1'b1) begin
      errors = errors + 1;
      $display("BOOT_FAIL %s", label);
    end
  endtask

  // ---------------------------------------------------------------------
  // DUT.
  // ---------------------------------------------------------------------
  logic        rd_req;
  logic [14:0] rd_addr;
  logic        rd_ready;
  logic [47:0] rd_rdata;
  logic        rd_hit;

  logic [14:0] reset_k;
  logic        reset_h;

  logic [14:0] ov_addr;
  logic [47:0] ov_rdata;
  logic        ov_hit;

  logic        copy_start;
  logic        copy_busy;
  logic        copy_done;
  logic        copy_valid;
  logic [14:0] copy_addr;
  logic [47:0] copy_wdata;
  logic        copy_ready;

  besm6_boot_rom dut (
    .clk          (clk),
    .rst          (rst),
    .rd_req_i     (rd_req),
    .rd_addr_i    (rd_addr),
    .rd_ready_o   (rd_ready),
    .rd_rdata_o   (rd_rdata),
    .rd_hit_o     (rd_hit),
    .reset_k_o    (reset_k),
    .reset_h_o    (reset_h),
    .ov_addr_i    (ov_addr),
    .ov_rdata_o   (ov_rdata),
    .ov_hit_o     (ov_hit),
    .copy_start_i (copy_start),
    .copy_busy_o  (copy_busy),
    .copy_done_o  (copy_done),
    .copy_valid_o (copy_valid),
    .copy_addr_o  (copy_addr),
    .copy_wdata_o (copy_wdata),
    .copy_ready_i (copy_ready)
  );

  // ---------------------------------------------------------------------
  // Expected image.
  // ---------------------------------------------------------------------
  logic [14:0] exp_addr [0:WORDS-1];
  logic [47:0] exp_word [0:WORDS-1];

  initial begin
    // Loader code, 1032..1043.
    exp_addr[0]  = 15'd1032; exp_word[0]  = 48'h1A7FFB038602;
    exp_addr[1]  = 15'd1033; exp_word[1]  = 48'h0080FF000608;
    exp_addr[2]  = 15'd1034; exp_word[2]  = 48'h0080F3000040;
    exp_addr[3]  = 15'd1035; exp_word[3]  = 48'hFA5701090000;
    exp_addr[4]  = 15'd1036; exp_word[4]  = 48'h138608090000;
    exp_addr[5]  = 15'd1037; exp_word[5]  = 48'h1F840C02200F;
    exp_addr[6]  = 15'd1038; exp_word[6]  = 48'h0001CE0381CF;
    exp_addr[7]  = 15'd1039; exp_word[7]  = 48'h00800F02000E;
    exp_addr[8]  = 15'd1040; exp_word[8]  = 48'hE0000200B601;
    exp_addr[9]  = 15'd1041; exp_word[9]  = 48'h00000F008600;
    exp_addr[10] = 15'd1042; exp_word[10] = 48'hE00000DA03BB;
    exp_addr[11] = 15'd1043; exp_word[11] = 48'hFC0000090000;
    // Table data, 1536..1544 (decimal literals from MonsysBootstrapper).
    exp_addr[12] = 15'd1536; exp_word[12] = 48'hA6EC35D2386C;
    exp_addr[13] = 15'd1537; exp_word[13] = 48'h000000000008;
    exp_addr[14] = 15'd1538; exp_word[14] = 48'h80C000011081;
    exp_addr[15] = 15'd1539; exp_word[15] = 48'h000000010000;
    exp_addr[16] = 15'd1540; exp_word[16] = 48'h00C000011007;
    exp_addr[17] = 15'd1541; exp_word[17] = 48'h000000011000;
    exp_addr[18] = 15'd1542; exp_word[18] = 48'h00C000011008;
    exp_addr[19] = 15'd1543; exp_word[19] = 48'h000000011001;
    exp_addr[20] = 15'd1544; exp_word[20] = 48'h00C00001101D;
  end

  // ---------------------------------------------------------------------
  // RAM write model for the copy port.
  // ---------------------------------------------------------------------
  logic [47:0] ram [0:RAM_WORDS-1];
  logic [14:0] cap_addr [0:31];
  integer wr_count = 0;

  always @(posedge clk) begin
    if (copy_valid && copy_ready) begin
      if (wr_count < 32)
        cap_addr[wr_count] = copy_addr;
      ram[copy_addr] = copy_wdata;
      wr_count = wr_count + 1;
    end
  end

  // ---------------------------------------------------------------------
  // Test helpers.
  // ---------------------------------------------------------------------
  task automatic rom_read(input logic [14:0] addr,
                          output logic [47:0] data,
                          output logic hit,
                          output logic ready_seen);
    begin
      @(negedge clk);
      rd_req  = 1'b1;
      rd_addr = addr;
      @(posedge clk);
      #1;
      ready_seen = rd_ready;
      data       = rd_rdata;
      hit        = rd_hit;
      rd_req     = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic copy_kick(input logic ready_level);
    begin
      @(negedge clk);
      copy_ready = ready_level;
      copy_start = 1'b1;
      @(negedge clk);
      copy_start = 1'b0;
    end
  endtask

  task automatic copy_wait_done(input integer limit, output integer used);
    begin
      used = 0;
      while (!copy_done && used < limit) begin
        @(posedge clk);
        #1;
        used = used + 1;
      end
    end
  endtask

  task automatic ram_clear;
    integer i;
    begin
      for (i = 0; i < RAM_WORDS; i = i + 1)
        ram[i] = 48'd0;
    end
  endtask

  // Check the whole 21-word image against the RAM model and the capture log.
  task automatic check_copied_image;
    integer i;
    begin
      chk(wr_count == WORDS, "copy wrote exactly 21 words");
      for (i = 0; i < WORDS; i = i + 1) begin
        chk(cap_addr[i] == exp_addr[i], "copy address order");
        chk(ram[exp_addr[i]] === exp_word[i], "copied word bit-exact");
        if (ram[exp_addr[i]] !== exp_word[i])
          $display("BOOT_DETAIL addr=%0d got=%012h exp=%012h",
                   exp_addr[i], ram[exp_addr[i]], exp_word[i]);
      end
      // Neighbours of both blocks must stay untouched.
      chk(ram[1031] == 48'd0, "word below loader block untouched");
      chk(ram[1044] == 48'd0, "word above loader block untouched");
      chk(ram[1535] == 48'd0, "word below table block untouched");
      chk(ram[1545] == 48'd0, "word above table block untouched");
      chk(ram[0]    == 48'd0, "word 0 untouched");
      chk(ram[2000] == 48'd0, "unrelated word untouched");
    end
  endtask

  // ---------------------------------------------------------------------
  // Main sequence.
  // ---------------------------------------------------------------------
  integer i;
  integer k;
  integer cycles;
  integer wr_snapshot;
  logic [47:0] got;
  logic        hit_seen;
  logic        ready_seen;
  logic [14:0] held_addr;
  logic [47:0] held_data;

  initial begin
    rd_req     = 1'b0;
    rd_addr    = 15'd0;
    ov_addr    = 15'd0;
    copy_start = 1'b0;
    copy_ready = 1'b1;

    // ------------------------------------------------------------------
    // Reset and reset vector.
    // ------------------------------------------------------------------
    rst = 1'b1;
    repeat (3) @(negedge clk);
    chk(reset_k == 15'd1032, "reset K = 1032 (0o2010)");
    chk(reset_h == 1'b0, "reset H = 0");
    chk(!rd_ready, "read port idle after reset");
    chk(rd_rdata == 48'd0, "read data zero after reset");
    chk(!rd_hit, "read hit low after reset");
    chk(!copy_busy, "copy idle after reset");
    chk(!copy_done, "copy done low after reset");
    chk(!copy_valid, "copy valid low after reset");

    rst = 1'b0;
    @(negedge clk);
    chk(reset_k == 15'd1032 && reset_h == 1'b0,
        "reset vector stable out of reset");

    // ------------------------------------------------------------------
    // Synchronous read port: all 21 words, then misses.
    // ------------------------------------------------------------------
    for (i = 0; i < WORDS; i = i + 1) begin
      rom_read(exp_addr[i], got, hit_seen, ready_seen);
      chk(ready_seen, "read ready pulse");
      chk(hit_seen, "read hit inside ROM");
      chk(got === exp_word[i], "read word bit-exact");
      if (got !== exp_word[i])
        $display("BOOT_DETAIL read addr=%0d got=%012h exp=%012h",
                 exp_addr[i], got, exp_word[i]);
    end

    // Ready is a one-cycle pulse: with no new request it is low again.
    @(posedge clk);
    #1;
    chk(!rd_ready, "read ready deasserts after one cycle");

    for (i = 0; i < 7; i = i + 1) begin
      case (i)
        0: rd_addr = 15'd0;
        1: rd_addr = 15'd1031;
        2: rd_addr = 15'd1044;
        3: rd_addr = 15'd1535;
        4: rd_addr = 15'd1545;
        5: rd_addr = 15'd2048;
        default: rd_addr = 15'd32767;
      endcase
      got = 48'hFFFFFFFFFFFF;
      hit_seen = 1'b1;
      rom_read(rd_addr, got, hit_seen, ready_seen);
      chk(ready_seen, "miss still returns ready");
      chk(!hit_seen, "miss has no hit");
      chk(got == 48'd0, "miss reads zero");
    end

    // ------------------------------------------------------------------
    // Combinational overlay/alias port.
    // ------------------------------------------------------------------
    for (i = 0; i < WORDS; i = i + 1) begin
      ov_addr = exp_addr[i];
      #1;
      chk(ov_hit, "overlay hit inside ROM");
      chk(ov_rdata === exp_word[i], "overlay word bit-exact");
      if (ov_rdata !== exp_word[i])
        $display("BOOT_DETAIL overlay addr=%0d got=%012h exp=%012h",
                 exp_addr[i], ov_rdata, exp_word[i]);
    end
    ov_addr = 15'd1031;
    #1;
    chk(!ov_hit && ov_rdata == 48'd0, "overlay miss below loader");
    ov_addr = 15'd1044;
    #1;
    chk(!ov_hit && ov_rdata == 48'd0, "overlay miss above loader");
    ov_addr = 15'd1500;
    #1;
    chk(!ov_hit && ov_rdata == 48'd0, "overlay miss between blocks");
    ov_addr = 15'd1545;
    #1;
    chk(!ov_hit && ov_rdata == 48'd0, "overlay miss above table");
    ov_addr = 15'd0;

    // ------------------------------------------------------------------
    // Copy loader, full speed.
    // ------------------------------------------------------------------
    ram_clear();
    wr_count = 0;
    copy_kick(1'b1);
    chk(copy_busy, "copy busy after start");
    chk(!copy_done, "copy done cleared by start");
    copy_wait_done(100, cycles);
    chk(copy_done, "copy completed");
    chk(!copy_busy, "copy busy deasserts when done");
    chk(!copy_valid, "copy valid deasserts when done");
    chk(cycles < 100, "copy finished within timeout");
    check_copied_image();

    // done_o is sticky and no further writes occur.
    wr_snapshot = wr_count;
    repeat (5) @(posedge clk);
    #1;
    chk(copy_done, "done level stays set until next start");
    chk(wr_count == wr_snapshot, "no writes after done");
    chk(copy_done == 1'b1 && copy_busy == 1'b0, "idle/done state stable");

    // ------------------------------------------------------------------
    // Copy loader with backpressure and an ignored start while busy.
    // ------------------------------------------------------------------
    ram_clear();
    wr_count = 0;
    copy_kick(1'b0);
    chk(copy_busy && !copy_done, "backpressure copy started");

    cycles = 0;
    while (!copy_valid && cycles < 20) begin
      @(posedge clk);
      #1;
      cycles = cycles + 1;
    end
    chk(copy_valid, "copy valid asserted with ready low");
    held_addr = copy_addr;
    held_data = copy_wdata;
    chk(held_addr == 15'd1032, "copy starts at loader base");
    chk(held_data === 48'h1A7FFB038602, "copy first word correct");

    // Try to restart while busy: must be ignored.
    @(negedge clk);
    copy_start = 1'b1;
    @(negedge clk);
    copy_start = 1'b0;
    @(posedge clk);
    #1;
    chk(copy_busy && copy_valid, "ignored start keeps copy running");
    chk(copy_addr == held_addr && copy_wdata === held_data,
        "ignored start keeps stream position");

    // Hold ready low for several cycles: payload must stay stable.
    for (k = 0; k < 3; k = k + 1) begin
      @(posedge clk);
      #1;
      chk(copy_valid, "copy valid held under backpressure");
      chk(copy_addr == held_addr, "copy address held under backpressure");
      chk(copy_wdata === held_data, "copy data held under backpressure");
      chk(wr_count == 0, "no write while copy_ready is low");
      chk(copy_busy && !copy_done, "copy stays busy under backpressure");
    end

    @(negedge clk);
    copy_ready = 1'b1;
    copy_wait_done(120, cycles);
    chk(copy_done, "backpressured copy completed");
    chk(!copy_busy && !copy_valid, "backpressured copy released ports");
    check_copied_image();

    // ------------------------------------------------------------------
    // Report.
    // ------------------------------------------------------------------
    chk(reset_k == 15'd1032 && reset_h == 1'b0,
        "reset vector unchanged at end");

    if (errors == 0)
      $display("TB_BESM6_BOOT PASS checks=%0d", checks);
    else
      $display("TB_BESM6_BOOT FAIL checks=%0d errors=%0d", checks, errors);
    $finish;
  end

endmodule
