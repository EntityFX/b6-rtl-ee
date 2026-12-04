// tb_besm6_fat_file_stream -- directed FAT16/FAT32 cluster-chain read.
//
// The sector image uses the reversed-byte hex convention from
// tb_besm6_fat_dir_reader.  The TB emits an FNV-1a hash over the data bytes so
// the Python test can compare against the source file without dumping a large
// beat trace.
`ifndef TB_BESM6_FAT_FILE_STREAM_SV
`define TB_BESM6_FAT_FILE_STREAM_SV

module tb_besm6_fat_file_stream;
  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        start_i;
  logic [31:0] first_cluster_i, size_bytes_i, fat_lba_i, data_lba_i;
  logic [7:0]  spc_i;
  logic        fat32_i;
  logic        busy_o, done_o, error_o;

  logic        rd_req_o;
  logic [31:0] rd_lba_o;
  logic        rd_ready_i;
  logic [4095:0] rd_data_i;
  logic        rd_error_i;

  logic        beat_valid_o;
  logic [4095:0] beat_data_o;
  logic        beat_last_o;
  logic        beat_ready_i;

  logic [4095:0] card [0:65535];
  integer sectors, delay_cycles, delay_cnt, cycles;
  integer beats, errors, i, b;
  integer file_bytes;
  logic [63:0] hash;
  string image_path;

  always #5 clk = ~clk;

  besm6_fat_file_stream dut (
    .clk(clk), .rst(rst), .start_i(start_i),
    .first_cluster_i(first_cluster_i), .size_bytes_i(size_bytes_i),
    .fat_lba_i(fat_lba_i), .data_lba_i(data_lba_i),
    .sectors_per_cluster_i(spc_i), .fat32_i(fat32_i),
    .busy_o(busy_o), .done_o(done_o), .error_o(error_o),
    .rd_req_o(rd_req_o), .rd_lba_o(rd_lba_o), .rd_ready_i(rd_ready_i),
    .rd_data_i(rd_data_i), .rd_error_i(rd_error_i),
    .beat_valid_o(beat_valid_o), .beat_data_o(beat_data_o),
    .beat_last_o(beat_last_o), .beat_ready_i(beat_ready_i)
  );

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_ready_i <= 1'b0;
      delay_cnt  <= 0;
      rd_data_i  <= 4096'd0;
    end else begin
      rd_ready_i <= 1'b0;
      if (rd_req_o) begin
        if (delay_cnt >= delay_cycles) begin
          rd_ready_i <= 1'b1;
          rd_data_i  <= card[rd_lba_o];
          delay_cnt  <= 0;
        end else begin
          delay_cnt <= delay_cnt + 1;
        end
      end else begin
        delay_cnt <= 0;
      end
    end
  end
  assign rd_error_i = 1'b0;

  // Consume at most size_bytes_i bytes out of the (padded) final sector, but
  // walk every beat the streamer emits so beat_last is exercised.  The FNV-1a
  // update is combinational over one full beat to keep the sequential block
  // free of per-byte nonblocking reads.
  logic [63:0] fnv_c;
  integer k;
  always_comb begin
    fnv_c = hash;
    for (k = 0; k < 512; k = k + 1) begin
      if (file_bytes + k < size_bytes_i)
        fnv_c = (fnv_c ^ {56'd0, beat_data_o[k*8 +: 8]}) * 64'h100000001B3;
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      beat_ready_i <= 1'b0;
      beats        <= 0;
      hash         <= 64'hCBF29CE484222325;
      file_bytes   <= 0;
    end else begin
      beat_ready_i <= 1'b0;
      if (beat_valid_o && !beat_ready_i) begin
        beat_ready_i <= 1'b1;
        beats        <= beats + 1;
        hash         <= fnv_c;
        if (file_bytes + 512 <= size_bytes_i)
          file_bytes <= file_bytes + 512;
        else
          file_bytes <= size_bytes_i;
      end
    end
  end

  always @(posedge clk) begin
    if (!rst) cycles = cycles + 1;
  end

  initial begin
    if (!$value$plusargs("IMAGE=%s", image_path)) begin
      $display("TB_BESM6_FAT_FILE_STREAM FAIL missing +IMAGE");
      $finish;
    end
    if (!$value$plusargs("SECTORS=%d", sectors)) sectors = 64;
    if (!$value$plusargs("DELAY=%d", delay_cycles)) delay_cycles = 0;
    if (!$value$plusargs("CLUSTER=%d", first_cluster_i)) first_cluster_i = 2;
    if (!$value$plusargs("SIZE=%d", size_bytes_i)) size_bytes_i = 0;
    if (!$value$plusargs("FATLBA=%d", fat_lba_i)) fat_lba_i = 1;
    if (!$value$plusargs("DATALBA=%d", data_lba_i)) data_lba_i = 5;
    if (!$value$plusargs("SPC=%d", spc_i)) spc_i = 8'd4;
    if (!$value$plusargs("FAT32=%d", fat32_i)) fat32_i = 1'b0;
    for (i = 0; i < 65536; i = i + 1) card[i] = 4096'd0;
    $readmemh(image_path, card, 0, sectors - 1);

    start_i = 1'b0;
    cycles = 0;
    errors = 0;
    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    start_i = 1'b1;
    @(negedge clk);
    start_i = 1'b0;

    wait (done_o || error_o || (cycles > 200000));

    if (!done_o || error_o) begin
      errors = errors + 1;
      $display("FILE_ERROR timeout done=%b error=%b cycles=%0d",
               done_o, error_o, cycles);
    end
    $display("FILE_RESULT beats=%0d bytes=%0d fnv=%016x error=%b",
             beats, file_bytes, hash, error_o);
    if (errors == 0)
      $display("TB_BESM6_FAT_FILE_STREAM PASS beats=%0d bytes=%0d",
               beats, file_bytes);
    else
      $display("TB_BESM6_FAT_FILE_STREAM FAIL errors=%0d", errors);
    $finish;
  end
endmodule

`endif  // TB_BESM6_FAT_FILE_STREAM_SV
