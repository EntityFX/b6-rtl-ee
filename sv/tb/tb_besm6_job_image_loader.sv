// tb_besm6_job_image_loader -- sector beats -> media word writes.
`ifndef TB_BESM6_JOB_IMAGE_LOADER_SV
`define TB_BESM6_JOB_IMAGE_LOADER_SV

module tb_besm6_job_image_loader;
  localparam logic [20:0] DEST = 21'd32768;
  localparam integer WORDS = 100;

  logic clk = 1'b0;
  logic rst = 1'b1;
  logic start_i;
  logic [20:0] dest_i;
  logic [31:0] word_count_i;
  logic busy_o, done_o, error_o;

  logic        beat_valid_i;
  logic        beat_last_i;
  logic        beat_ready_o;
  logic [8:0]  beat_byte_addr_o;
  logic [7:0]  beat_byte_data_i;

  logic        wr_req_o;
  logic [20:0] wr_addr_o;
  logic [47:0] wr_wdata_o;
  logic        wr_ready_i;
  logic        wr_error_i;

  logic [47:0] mem [0:131071];
  integer delay_cycles, delay_cnt;
  integer cycles, writes, errors, i, b;
  integer sector_idx, byte_idx, wait_cnt;
  logic [4095:0] sector;
  logic [47:0] ew;

  always #5 clk = ~clk;

  besm6_job_image_loader dut (
    .clk(clk), .rst(rst), .start_i(start_i),
    .dest_word_base_i(dest_i), .word_count_i(word_count_i),
    .busy_o(busy_o), .done_o(done_o), .error_o(error_o),
    .beat_valid_i(beat_valid_i), .beat_last_i(beat_last_i),
    .beat_ready_o(beat_ready_o),
    .beat_byte_addr_o(beat_byte_addr_o), .beat_byte_data_i(beat_byte_data_i),
    .wr_req_o(wr_req_o), .wr_addr_o(wr_addr_o), .wr_wdata_o(wr_wdata_o),
    .wr_ready_i(wr_ready_i), .wr_error_i(wr_error_i)
  );

  // Staged-sector window: the loader addresses bytes and sees them combination-
  // ally here (the real producer registers the BSRAM read one cycle after the
  // address, which the loader's ST_RD/ST_FETCH pair covers).
  assign beat_byte_data_i = sector[beat_byte_addr_o*8 +: 8];

  function automatic logic [47:0] expected_word(input integer index);
    expected_word = (48'hA5A5A5000000 | index[47:0]);
  endfunction

  // Media sink with backpressure.
  always @(posedge clk or posedge rst) begin
    if (rst) begin
      wr_ready_i <= 1'b0;
      delay_cnt  <= 0;
      writes     <= 0;
      errors     <= 0;
    end else begin
      wr_ready_i <= 1'b0;
      if (wr_req_o && !wr_ready_i) begin
        if (delay_cnt >= delay_cycles) begin
          wr_ready_i <= 1'b1;
          delay_cnt  <= 0;
          writes     <= writes + 1;
          if (wr_addr_o < DEST || wr_addr_o >= DEST + WORDS) begin
            errors = errors + 1;
            $display("JOB_ERROR bad address %0d", wr_addr_o);
          end else if (wr_wdata_o !== expected_word(wr_addr_o - DEST)) begin
            errors = errors + 1;
            $display("JOB_ERROR addr=%0d got=%012x want=%012x",
                     wr_addr_o, wr_wdata_o,
                     expected_word(wr_addr_o - DEST));
          end
          mem[wr_addr_o] <= wr_wdata_o;
        end else begin
          delay_cnt <= delay_cnt + 1;
        end
      end else begin
        delay_cnt <= 0;
      end
    end
  end
  assign wr_error_i = 1'b0;

  always @(posedge clk) if (!rst) cycles = cycles + 1;
  // Fail fast instead of hanging: dump the FSM and abort if the loader makes
  // no progress for a long time.
  always @(posedge clk) if (!rst && (cycles > 300000)) begin
    $display("JOB_ERROR watchdog cycles=%0d state=%0d pos=%0d wi=%0d done=%b",
             cycles, dut.state, dut.beat_pos_q, dut.word_idx_q, done_o);
    $finish;
  end

  // Drive 2 sectors (600 meaningful bytes, rest zero).
  initial begin
    for (i = 0; i < 131072; i = i + 1) mem[i] = 48'd0;
    if (!$value$plusargs("DELAY=%d", delay_cycles)) delay_cycles = 0;
    dest_i = DEST;
    word_count_i = WORDS;
    start_i = 1'b0;
    beat_valid_i = 1'b0;
    beat_last_i = 1'b0;
    sector = 4096'd0;
    cycles = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    start_i = 1'b1;
    @(negedge clk);
    start_i = 1'b0;

    for (sector_idx = 0; sector_idx < 2; sector_idx = sector_idx + 1) begin
      sector = 4096'd0;
      for (b = 0; b < 512; b = b + 1) begin
        byte_idx = sector_idx * 512 + b;
        if (byte_idx < WORDS * 6) begin
          ew = expected_word(byte_idx / 6);
          sector[b*8 +: 8] = ew[(byte_idx % 6)*8 +: 8];
        end
      end
      beat_valid_i = 1'b1;
      beat_last_i = (sector_idx == 1);
      // Sector 0 must be popped at byte 511 before changing the beat data.  The
      // final sector finishes as soon as word_count is reached, possibly before
      // byte 511, so wait for done instead of a beat pop there.
      wait_cnt = 0;
      while (((sector_idx == 0) ? !beat_ready_o : !done_o) &&
             (wait_cnt < 20000)) begin
        @(negedge clk);
        wait_cnt = wait_cnt + 1;
      end
      if (wait_cnt >= 20000) begin
        errors = errors + 1;
        $display("JOB_ERROR watchdog sector=%0d state=%0d pos=%0d wi=%0d ready=%b done=%b",
                 sector_idx, dut.state, dut.beat_pos_q, dut.word_idx_q,
                 beat_ready_o, done_o);
        $finish;
      end
      @(negedge clk);
      beat_valid_i = 1'b0;
      beat_last_i = 1'b0;
      // Leave the beat low for a full cycle so the loader observes the
      // sector boundary (it re-arms its byte window on !beat_valid).
      @(negedge clk);
    end

    wait (done_o || error_o || (cycles > 200000));
    if (!done_o || error_o) begin
      errors = errors + 1;
      $display("JOB_ERROR timeout done=%b error=%b cycles=%0d",
               done_o, error_o, cycles);
    end
    if (writes !== WORDS) begin
      errors = errors + 1;
      $display("JOB_ERROR writes=%0d want=%0d", writes, WORDS);
    end
    if (errors == 0)
      $display("TB_BESM6_JOB_IMAGE_LOADER PASS words=%0d delay=%0d cycles=%0d",
               WORDS, delay_cycles, cycles);
    else
      $display("TB_BESM6_JOB_IMAGE_LOADER FAIL errors=%0d writes=%0d cycles=%0d",
               errors, writes, cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_JOB_IMAGE_LOADER_SV
