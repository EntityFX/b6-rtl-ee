// tb_besm6_fat_file_stream -- directed FAT16/FAT32 cluster-chain read.
//
// The sector image uses the reversed-byte hex convention from
// tb_besm6_fat_dir_reader.  The sector device is a byte stream; the consumer
// walks the staged sector through the beat byte window and emits an FNV-1a hash
// so the Python test can compare against the source file.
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
  logic        rd_start_i;
  logic        rd_byte_valid_i;
  logic [7:0]  rd_byte_i;
  logic        rd_byte_ready_o;
  logic        rd_done_i;
  logic        rd_error_i;

  logic        beat_valid_o;
  logic        beat_last_o;
  logic        beat_ready_i;
  logic [8:0]  beat_byte_addr_i;
  logic [7:0]  beat_byte_data_o;

  logic [4095:0] card [0:65535];
  integer sectors, delay_cycles, delay_cnt, cycles;
  integer beats, errors, i, b;
  integer file_bytes;
  logic [63:0] hash;
  string image_path;

  always #5 clk = ~clk;

  // Combinational byte address: the buffer registers the read one cycle later,
  // which the C_ADDR/C_DATA pair covers.
  assign beat_byte_addr_i = c_idx[8:0];

  besm6_fat_file_stream dut (
    .clk(clk), .rst(rst), .start_i(start_i),
    .first_cluster_i(first_cluster_i), .size_bytes_i(size_bytes_i),
    .fat_lba_i(fat_lba_i), .data_lba_i(data_lba_i),
    .sectors_per_cluster_i(spc_i), .fat32_i(fat32_i),
    .busy_o(busy_o), .done_o(done_o), .error_o(error_o),
    .rd_req_o(rd_req_o), .rd_lba_o(rd_lba_o),
    .rd_start_i(rd_start_i), .rd_byte_valid_i(rd_byte_valid_i),
    .rd_byte_i(rd_byte_i), .rd_byte_ready_o(rd_byte_ready_o),
    .rd_done_i(rd_done_i), .rd_error_i(rd_error_i),
    .beat_valid_o(beat_valid_o), .beat_last_o(beat_last_o),
    .beat_ready_i(beat_ready_i),
    .beat_byte_addr_i(beat_byte_addr_i),
    .beat_byte_data_o(beat_byte_data_o)
  );

  // Behavioural streaming sector device with optional request latency.
  localparam integer M_IDLE  = 0;
  localparam integer M_START = 1;
  localparam integer M_BYTE  = 2;
  integer m_state;
  integer byte_idx;
  logic [31:0] m_lba;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      m_state         <= M_IDLE;
      rd_start_i      <= 1'b0;
      rd_byte_valid_i <= 1'b0;
      rd_byte_i       <= 8'd0;
      rd_done_i       <= 1'b0;
      delay_cnt       <= 0;
      byte_idx        <= 0;
      m_lba           <= 32'd0;
    end else begin
      rd_start_i <= 1'b0;
      rd_done_i  <= 1'b0;
      case (m_state)
        M_IDLE: begin
          rd_byte_valid_i <= 1'b0;
          if (rd_req_o) begin
            m_lba <= rd_lba_o;
            if (delay_cnt >= delay_cycles) begin
              delay_cnt <= 0;
              m_state   <= M_START;
            end else begin
              delay_cnt <= delay_cnt + 1;
            end
          end else begin
            delay_cnt <= 0;
          end
        end
        M_START: begin
          rd_start_i <= 1'b1;
          byte_idx   <= 0;
          m_state    <= M_BYTE;
        end
        M_BYTE: begin
          if (!rd_byte_valid_i) begin
            rd_byte_valid_i <= 1'b1;
            rd_byte_i       <= card[m_lba][byte_idx*8 +: 8];
          end else if (rd_byte_ready_o) begin
            if (byte_idx == 511) begin
              rd_byte_valid_i <= 1'b0;
              rd_done_i       <= 1'b1;
              m_state         <= M_IDLE;
            end else begin
              byte_idx  <= byte_idx + 1;
              rd_byte_i <= card[m_lba][(byte_idx + 1)*8 +: 8];
            end
          end
        end
        default: m_state <= M_IDLE;
      endcase
    end
  end

  assign rd_error_i = 1'b0;

  // Beat consumer: walk the staged sector byte by byte and hash it.
  localparam integer C_IDLE = 0;
  localparam integer C_ADDR = 1;
  localparam integer C_DATA = 2;
  localparam integer C_WAIT = 3;
  integer c_state;
  integer c_idx;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      c_state       <= C_IDLE;
      c_idx         <= 0;
      beat_ready_i  <= 1'b0;
      beats         <= 0;
      hash          <= 64'hCBF29CE484222325;
      file_bytes    <= 0;
    end else begin
      beat_ready_i <= 1'b0;
      case (c_state)
        C_IDLE: begin
          c_idx <= 0;
          if (beat_valid_o)
            c_state <= C_ADDR;
        end
        C_ADDR: begin
          c_state <= C_DATA;
        end
        C_DATA: begin
          if (file_bytes < size_bytes_i) begin
            hash       <= (hash ^ {56'd0, beat_byte_data_o}) * 64'h100000001B3;
            file_bytes <= file_bytes + 1;
          end
          if (c_idx == 511) begin
            beat_ready_i <= 1'b1;
            beats        <= beats + 1;
            c_idx        <= 0;
            c_state      <= C_WAIT;
          end else begin
            c_idx   <= c_idx + 1;
            c_state <= C_ADDR;
          end
        end
        // Wait for the streamer to drop the beat before looking at the next one.
        C_WAIT: begin
          if (!beat_valid_o)
            c_state <= C_IDLE;
        end
        default: c_state <= C_IDLE;
      endcase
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
