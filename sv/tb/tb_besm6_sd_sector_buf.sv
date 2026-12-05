// tb_besm6_sd_sector_buf -- directed 512-byte BSRAM sector beat.
//
// Fills the buffer through the byte stream with a known pattern, then reads all
// 512 bytes back through the registered byte port and checks order, byte 0 and
// byte 511.  A watchdog fails fast instead of hanging.
`ifndef TB_BESM6_SD_SECTOR_BUF_SV
`define TB_BESM6_SD_SECTOR_BUF_SV

module tb_besm6_sd_sector_buf;
  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        rd_req_i;
  logic [31:0] rd_sector_i;
  logic        rd_start_i;
  logic        rd_byte_valid_i;
  logic [7:0]  rd_byte_i;
  logic        rd_byte_ready_o;
  logic        rd_done_i;
  logic        rd_error_i;

  logic        core_rd_req_o;
  logic [31:0] core_rd_sector_o;

  logic [8:0]  byte_addr_i;
  logic [7:0]  byte_data_o;

  logic [31:0] lba;
  integer cycles, errors, i;
  integer m_state, byte_idx;
  localparam integer M_IDLE = 0, M_START = 1, M_BYTE = 2;

  always #5 clk = ~clk;

  besm6_sd_sector_buf dut (
    .clk(clk), .rst(rst),
    .rd_req_i(rd_req_i), .rd_sector_i(rd_sector_i),
    .rd_start_i(rd_start_i), .rd_byte_valid_i(rd_byte_valid_i),
    .rd_byte_i(rd_byte_i), .rd_byte_ready_o(rd_byte_ready_o),
    .rd_done_i(rd_done_i), .rd_error_i(rd_error_i),
    .core_rd_req_o(core_rd_req_o), .core_rd_sector_o(core_rd_sector_o),
    .byte_addr_i(byte_addr_i), .byte_data_o(byte_data_o)
  );

  function automatic logic [7:0] pattern(input integer idx);
    pattern = 8'((idx * 7) + 3);
  endfunction

  // Mock streaming core.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      m_state         <= M_IDLE;
      rd_start_i      <= 1'b0;
      rd_byte_valid_i <= 1'b0;
      rd_byte_i       <= 8'd0;
      rd_done_i       <= 1'b0;
      byte_idx        <= 0;
      lba             <= 32'd0;
    end else begin
      rd_start_i <= 1'b0;
      rd_done_i  <= 1'b0;
      case (m_state)
        M_IDLE: begin
          rd_byte_valid_i <= 1'b0;
          if (core_rd_req_o) begin
            lba     <= core_rd_sector_o;
            m_state <= M_START;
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
            rd_byte_i       <= pattern(byte_idx);
          end else if (rd_byte_ready_o) begin
            if (byte_idx == 511) begin
              rd_byte_valid_i <= 1'b0;
              rd_done_i       <= 1'b1;
              m_state         <= M_IDLE;
            end else begin
              byte_idx  <= byte_idx + 1;
              rd_byte_i <= pattern(byte_idx + 1);
            end
          end
        end
        default: m_state <= M_IDLE;
      endcase
    end
  end

  // Watchdog: 64K cycles is far more than the ~2K needed.
  always @(posedge clk) begin
    if (!rst) cycles = cycles + 1;
    if (!rst && cycles > 65536) begin
      $display("SD_BUF_ERROR watchdog cycles=%0d m_state=%0d byte_idx=%0d",
               cycles, m_state, byte_idx);
      $finish;
    end
  end

  initial begin
    rd_req_i       = 1'b0;
    rd_sector_i    = 32'd0;
    rd_byte_valid_i = 1'b0;
    rd_done_i      = 1'b0;
    rd_byte_i      = 8'd0;
    byte_addr_i    = 9'd0;
    rd_error_i     = 1'b0;
    cycles         = 0;
    errors         = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    rd_sector_i = 32'd77;
    rd_req_i    = 1'b1;
    while (!rd_start_i && (cycles < 4096)) @(negedge clk);
    rd_req_i = 1'b0;
    while (!rd_done_i && (cycles < 4096)) @(negedge clk);
    if (!rd_done_i || rd_error_i) begin
      errors = errors + 1;
      $display("SD_BUF_ERROR no done done=%b err=%b", rd_done_i, rd_error_i);
    end
    if (lba != 32'd77) begin
      errors = errors + 1;
      $display("SD_BUF_ERROR lba=%0d", lba);
    end

    // Read every byte back: the buffer registers the read one cycle later.
    for (i = 0; i < 512; i = i + 1) begin
      @(negedge clk);
      byte_addr_i = i[8:0];
      @(negedge clk);
      if (byte_data_o !== pattern(i)) begin
        errors = errors + 1;
        if (errors < 8)
          $display("SD_BUF_ERROR byte %0d got=%02x want=%02x",
                   i, byte_data_o, pattern(i));
      end
    end
    if (byte_data_o !== pattern(511)) begin
      errors = errors + 1;
      $display("SD_BUF_ERROR last byte got=%02x want=%02x",
               byte_data_o, pattern(511));
    end

    if (errors == 0)
      $display("TB_BESM6_SD_SECTOR_BUF PASS bytes=512 cycles=%0d", cycles);
    else
      $display("TB_BESM6_SD_SECTOR_BUF FAIL errors=%0d cycles=%0d",
               errors, cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SD_SECTOR_BUF_SV
