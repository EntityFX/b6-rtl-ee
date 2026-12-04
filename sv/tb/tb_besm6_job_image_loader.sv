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
  logic [4095:0] beat_data_i;
  logic        beat_last_i;
  logic        beat_ready_o;

  logic        wr_req_o;
  logic [20:0] wr_addr_o;
  logic [47:0] wr_wdata_o;
  logic        wr_ready_i;
  logic        wr_error_i;

  logic [47:0] mem [0:131071];
  integer delay_cycles, delay_cnt;
  integer cycles, writes, errors, i, b;
  integer sector_idx, byte_idx;
  logic [4095:0] sector;
  logic [47:0] ew;

  always #5 clk = ~clk;

  besm6_job_image_loader dut (
    .clk(clk), .rst(rst), .start_i(start_i),
    .dest_word_base_i(dest_i), .word_count_i(word_count_i),
    .busy_o(busy_o), .done_o(done_o), .error_o(error_o),
    .beat_valid_i(beat_valid_i), .beat_data_i(beat_data_i),
    .beat_last_i(beat_last_i), .beat_ready_o(beat_ready_o),
    .wr_req_o(wr_req_o), .wr_addr_o(wr_addr_o), .wr_wdata_o(wr_wdata_o),
    .wr_ready_i(wr_ready_i), .wr_error_i(wr_error_i)
  );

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

  // Drive 2 sectors (600 meaningful bytes, rest zero).
  initial begin
    for (i = 0; i < 131072; i = i + 1) mem[i] = 48'd0;
    if (!$value$plusargs("DELAY=%d", delay_cycles)) delay_cycles = 0;
    dest_i = DEST;
    word_count_i = WORDS;
    start_i = 1'b0;
    beat_valid_i = 1'b0;
    beat_last_i = 1'b0;
    beat_data_i = 4096'd0;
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
      beat_data_i = sector;
      beat_valid_i = 1'b1;
      beat_last_i = (sector_idx == 1);
      // Sector 0 must be popped at byte 511 before changing the beat data.  The
      // final sector finishes as soon as word_count is reached, possibly before
      // byte 511, so wait for done instead of a beat pop there.
      if (sector_idx == 0) @(posedge beat_ready_o);
      else                 @(posedge done_o);
      @(negedge clk);
      beat_valid_i = 1'b0;
      beat_last_i = 1'b0;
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
