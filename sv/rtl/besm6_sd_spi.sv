// Pure-RTL SPI-mode SD/MMC block device for the BESM-6 Tang 138K media path.
//
// This module owns the SD card pins and implements the SPI-mode command set
// needed by besm6_media_sd_store:
//
//   CMD0  GO_IDLE_STATE
//   CMD8  SEND_IF_COND          (SD v2 probe)
//   CMD55 + ACMD41              (initialisation)
//   CMD58 READ_OCR              (CCS / high-capacity flag)
//   CMD16 SET_BLOCKLEN 512
//   CMD17 READ_SINGLE_BLOCK
//   CMD24 WRITE_SINGLE_BLOCK
//
// The init sequence starts at <=400 kHz and switches to the fast divider only
// after ACMD41 completes.  CRC is generated for CMD0/CMD8 and fixed 0x01 for
// the other commands (SPI mode ignores it after init).  There is no FAT or
// filesystem knowledge here: sectors are raw 512-byte blocks.  The media word
// mapping (6 bytes/word, 12 sectors/zone) lives in besm6_media_sd_store.
//
// Pin mapping matches the common SD SPI header:
//   sd_sclk_o -> CLK
//   sd_mosi_o -> CMD / DI
//   sd_miso_i <- DAT0 / DO
//   sd_cs_n_o -> DAT3 / CS
// This is SPI mode only; the 1-bit SDIO/MMC native mode is not implemented.
//
// The block ports are level-handshake interfaces: assert *_req_i until the
// matching *_ready_o pulse.  Read data is valid when rd_ready_o is high and
// holds until the next request.  Errors are reported with the same pulse.
// This block contains no simulation-only code and no vendor primitive.
`ifndef BESM6_SD_SPI_SV
`define BESM6_SD_SPI_SV

// Streaming variant of the block device.  The 512-byte sector moves one byte
// per SPI byte time (~32 clk cycles at the fast divider) through a valid/ready
// handshake instead of living in a 4096-bit beat register.  The legacy
// besm6_sd_spi wrapper at the bottom of this file rebuilds the old 4096-bit
// level interface on top of this core for clients (the FAT loader and its
// tests) that want a whole sector at once.
module besm6_sd_spi_stream #(
  // Half-period dividers in clk cycles.  The defaults are the historical
  // 33 MHz values (33 MHz / (2*41) ~= 402 kHz init, 33 MHz / (2*2) = 8.25 MHz
  // fast).  Board builds should derive DIV_INIT_HALF from the actual SoC
  // clock: ceil(CLK_HZ / 800_000) keeps SCLK <= 400 kHz (e.g. 8.33 MHz -> 11,
  // 12.5 MHz -> 16, 25 MHz -> 32, 33 MHz -> 42).  Both are clamped to >= 1.
  parameter int DIV_INIT_HALF = 41,
  parameter int DIV_FAST_HALF = 2,
  // Per-byte wait limit.  A slow byte takes 8*2*41 = 656 cycles, so 8192 is a
  // generous no-card / stuck-bus timeout.
  parameter int BYTE_TIMEOUT  = 8192,
  // ACMD41 retry count (spec allows up to 1 s; retries are byte-level here).
  parameter int ACMD41_RETRIES = 1024
) (
  input  logic          clk,
  input  logic          rst,

  // Initialisation control.
  input  logic          start_i,       // one-cycle pulse
  output logic          ready_o,       // init complete
  output logic          init_error_o,  // sticky init failure
  output logic          busy_o,
  output logic [7:0]    status_o,

  // Streaming sector read port.  rd_req_i is held until rd_start_o (data
  // phase entered) or rd_done_o (early failure).  Bytes then appear with
  // rd_byte_valid_o until rd_done_o.  A consumer may stall with
  // rd_byte_ready_i; the SPI engine simply waits between bytes.
  input  logic          rd_req_i,
  input  logic [31:0]   rd_sector_i,
  output logic          rd_start_o,
  output logic          rd_byte_valid_o,
  output logic [7:0]    rd_byte_o,
  input  logic          rd_byte_ready_i,
  output logic          rd_done_o,
  output logic          rd_error_o,

  // Streaming sector write port.  wr_req_i is held until wr_start_o (engine
  // ready for data) or wr_done_o (early failure).  Present one byte with
  // wr_byte_valid_i; it is accepted when wr_byte_ready_o is high.
  input  logic          wr_req_i,
  input  logic [31:0]   wr_sector_i,
  output logic          wr_start_o,
  input  logic          wr_byte_valid_i,
  input  logic [7:0]    wr_byte_i,
  output logic          wr_byte_ready_o,
  output logic          wr_done_o,
  output logic          wr_error_o,

  // SD SPI pins.
  output logic          sd_sclk_o,
  output logic          sd_mosi_o,
  input  logic          sd_miso_i,
  output logic          sd_cs_n_o
);
  localparam int DIV_I = (DIV_INIT_HALF < 1) ? 1 : DIV_INIT_HALF;
  localparam int DIV_F = (DIV_FAST_HALF < 1) ? 1 : DIV_FAST_HALF;

  initial begin
    if (DIV_INIT_HALF < 1 || DIV_FAST_HALF < 1) begin
      $error("besm6_sd_spi_stream: SPI half-period dividers must be >= 1");
    end
    if (BYTE_TIMEOUT < 8 * 2 * DIV_I) begin
      $error("besm6_sd_spi_stream: BYTE_TIMEOUT is shorter than one init byte");
    end
  end

  logic        sb_start;
  logic [7:0]  sb_tx_in;

  // ---------------------------------------------------------------------
  // SPI byte engine.  Mode 0: idle low, sample on rising edge, shift on
  // falling edge.  CS is owned by the command sequencer.
  // ---------------------------------------------------------------------
  localparam logic [2:0] SB_IDLE  = 3'd0;
  localparam logic [2:0] SB_DRIVE = 3'd1;
  localparam logic [2:0] SB_RISE  = 3'd2;
  localparam logic [2:0] SB_FALL  = 3'd3;
  localparam logic [2:0] SB_DONE  = 3'd4;

  logic [2:0]  sb_state;
  logic [7:0]  sb_tx;
  logic [7:0]  sb_rx;
  logic [2:0]  sb_bit;
  logic [15:0] sb_cnt;
  logic        sb_sclk;
  logic        sb_mosi;
  logic        sb_done;
  logic        sb_busy;
  logic [15:0] sb_div;
  logic        init_done_q;

  assign sb_div  = init_done_q ? DIV_F[15:0] : DIV_I[15:0];
  assign sb_busy = (sb_state != SB_IDLE);
  assign sb_done = (sb_state == SB_DONE);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      sb_state <= SB_IDLE;
      sb_tx    <= 8'd0;
      sb_rx    <= 8'd0;
      sb_bit   <= 3'd0;
      sb_cnt   <= 16'd0;
      sb_sclk  <= 1'b0;
      sb_mosi  <= 1'b0;
    end else begin
      case (sb_state)
        SB_IDLE: begin
          sb_sclk <= 1'b0;
          if (sb_start) begin
            sb_tx    <= sb_tx_in;
            sb_bit   <= 3'd7;
            sb_cnt   <= 16'd0;
            sb_mosi  <= sb_tx_in[7];
            sb_state <= SB_DRIVE;
          end
        end
        SB_DRIVE: begin
          if (sb_cnt == sb_div - 16'd1) begin
            sb_cnt   <= 16'd0;
            sb_sclk  <= 1'b1;
            sb_state <= SB_RISE;
          end else begin
            sb_cnt <= sb_cnt + 16'd1;
          end
        end
        SB_RISE: begin
          if (sb_cnt == sb_div - 16'd1) begin
            sb_cnt   <= 16'd0;
            sb_rx    <= {sb_rx[6:0], sd_miso_i};
            sb_sclk  <= 1'b0;
            sb_state <= SB_FALL;
          end else begin
            sb_cnt <= sb_cnt + 16'd1;
          end
        end
        SB_FALL: begin
          if (sb_bit == 3'd0) begin
            sb_state <= SB_DONE;
            sb_mosi  <= 1'b0;
          end else begin
            sb_bit   <= sb_bit - 3'd1;
            sb_mosi  <= sb_tx[sb_bit-3'd1];
            sb_state <= SB_DRIVE;
          end
        end
        SB_DONE: begin
          sb_state <= SB_IDLE;
        end
        default: sb_state <= SB_IDLE;
      endcase
    end
  end

  assign sd_sclk_o = sb_sclk;
  assign sd_mosi_o = sb_mosi;

  // ---------------------------------------------------------------------
  // Command sequencer.
  // ---------------------------------------------------------------------
  localparam logic [4:0] S_RESET      = 5'd0;
  localparam logic [4:0] S_POWER      = 5'd1;
  localparam logic [4:0] S_CMD_SEND   = 5'd2;
  localparam logic [4:0] S_CMD_RESP   = 5'd3;
  localparam logic [4:0] S_RESP_EXTRA = 5'd4;
  localparam logic [4:0] S_CHK_CMD0   = 5'd5;
  localparam logic [4:0] S_CHK_CMD8   = 5'd6;
  localparam logic [4:0] S_SEND_ACMD  = 5'd7;
  localparam logic [4:0] S_CHK_ACMD41 = 5'd8;
  localparam logic [4:0] S_CHK_CMD58  = 5'd9;
  localparam logic [4:0] S_CHK_CMD16  = 5'd10;
  localparam logic [4:0] S_IDLE       = 5'd11;
  localparam logic [4:0] S_READ_CMD   = 5'd12;
  localparam logic [4:0] S_READ_TOKEN = 5'd13;
  localparam logic [4:0] S_READ_DATA  = 5'd14;
  localparam logic [4:0] S_READ_CRC   = 5'd15;
  localparam logic [4:0] S_WRITE_CMD  = 5'd16;
  localparam logic [4:0] S_WRITE_TOK  = 5'd17;
  localparam logic [4:0] S_WRITE_DATA = 5'd18;
  localparam logic [4:0] S_WRITE_CRC  = 5'd19;
  localparam logic [4:0] S_WRITE_DR   = 5'd20;
  localparam logic [4:0] S_WRITE_BUSY = 5'd21;
  localparam logic [4:0] S_ERROR      = 5'd22;

  logic [4:0]   state;
  logic [47:0]  cmd_buf;
  logic [4:0]   cmd_next;
  logic [2:0]   cmd_idx;
  logic [3:0]   resp_cnt;
  logic [2:0]   extra_cnt;
  logic [7:0]   r1;
  logic [31:0]  r7;
  logic [15:0]  retry_cnt;
  logic [15:0]  byte_wait;
  logic [12:0]  data_idx;
  logic [31:0]  sector_arg;
  logic         high_capacity_q;

  // Streaming read side: one staged data byte, start/done pulses, error pulse.
  logic          rd_start_q;
  logic          rd_done_q;
  logic          rd_error_q;
  logic          rd_byte_valid_q;
  logic [7:0]    rd_byte_q;

  // Streaming write side: one byte held while the SPI engine shifts it out.
  logic          wr_start_q;
  logic          wr_done_q;
  logic          wr_error_q;
  logic          wr_byte_valid_q;

  logic          init_error_q;

  logic          sb_start_c;
  logic [7:0]    sb_tx_c;

  assign sb_start  = sb_start_c;
  assign sb_tx_in  = sb_tx_c;

  function automatic logic [47:0] make_cmd(
    input logic [5:0]  cmd,
    input logic [31:0] arg,
    input logic [7:0]  crc
  );
    make_cmd = {2'b01, cmd, arg, crc};
  endfunction

  // Sector argument: SDHC/SDXC uses block numbers, SDSC uses byte offsets.
  function automatic logic [31:0] block_arg(input logic [31:0] sector);
    block_arg = high_capacity_q ? sector : (sector << 9);
  endfunction

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state            <= S_RESET;
      cmd_buf          <= 48'd0;
      cmd_next         <= S_IDLE;
      cmd_idx          <= 3'd0;
      resp_cnt         <= 4'd0;
      extra_cnt        <= 3'd0;
      r1               <= 8'hFF;
      r7               <= 32'd0;
      retry_cnt        <= 16'd0;
      byte_wait        <= 16'd0;
      data_idx         <= 13'd0;
      sector_arg       <= 32'd0;
      high_capacity_q  <= 1'b0;
      rd_start_q       <= 1'b0;
      rd_done_q        <= 1'b0;
      rd_error_q       <= 1'b0;
      rd_byte_valid_q  <= 1'b0;
      rd_byte_q        <= 8'd0;
      wr_start_q       <= 1'b0;
      wr_done_q        <= 1'b0;
      wr_error_q       <= 1'b0;
      wr_byte_valid_q  <= 1'b0;
      init_error_q     <= 1'b0;
      init_done_q      <= 1'b0;
      sb_start_c       <= 1'b0;
      sb_tx_c          <= 8'hFF;
      sd_cs_n_o        <= 1'b1;
    end else begin
      // Defaults: one-cycle pulses.
      sb_start_c   <= 1'b0;
      rd_start_q   <= 1'b0;
      rd_done_q    <= 1'b0;
      wr_start_q   <= 1'b0;
      wr_done_q    <= 1'b0;
      rd_error_q   <= 1'b0;
      wr_error_q   <= 1'b0;

      if (start_i) begin
        state           <= S_RESET;
        init_done_q     <= 1'b0;
        init_error_q    <= 1'b0;
        high_capacity_q <= 1'b0;
        retry_cnt       <= 16'd0;
        sd_cs_n_o       <= 1'b1;
      end else begin
        case (state)
          // ---------------------------------------------------------------
          S_RESET: begin
            sd_cs_n_o <= 1'b1;
            byte_wait <= 16'd0;
            retry_cnt <= 16'd0;
            state     <= S_POWER;
          end

          // 80 clocks with CS high (10 bytes of 0xFF).  Wait for the last byte
          // to leave the byte engine before dropping CS, otherwise the card
          // sees CS fall in the middle of a byte and loses the first command
          // bit (observed with a strict behavioural card).
          S_POWER: begin
            if ((retry_cnt == 16'd10) && !sb_busy && !sb_start_c) begin
              retry_cnt <= 16'd0;
              sd_cs_n_o <= 1'b0;
              cmd_buf   <= make_cmd(6'd0, 32'd0, 8'h95);
              cmd_next  <= S_CHK_CMD0;
              extra_cnt <= 3'd0;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
              retry_cnt  <= retry_cnt + 16'd1;
            end
          end

          // Generic 6-byte command send.
          S_CMD_SEND: begin
            sd_cs_n_o <= 1'b0;
            if (!sb_busy && !sb_start_c) begin
              case (cmd_idx)
                3'd0: sb_tx_c <= cmd_buf[47:40];
                3'd1: sb_tx_c <= cmd_buf[39:32];
                3'd2: sb_tx_c <= cmd_buf[31:24];
                3'd3: sb_tx_c <= cmd_buf[23:16];
                3'd4: sb_tx_c <= cmd_buf[15:8];
                default: sb_tx_c <= cmd_buf[7:0];
              endcase
              sb_start_c <= 1'b1;
            end
            if (sb_done) begin
              if (cmd_idx == 3'd5) begin
                cmd_idx   <= 3'd0;
                resp_cnt  <= 4'd0;
                byte_wait <= 16'd0;
                state     <= S_CMD_RESP;
              end else begin
                cmd_idx <= cmd_idx + 3'd1;
              end
            end
          end

          // Read R1 (and optional R3/R7 extra bytes).
          S_CMD_RESP: begin
            if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
              byte_wait  <= byte_wait + 16'd1;
            end
            if (byte_wait >= BYTE_TIMEOUT[15:0]) begin
              init_error_q <= !init_done_q;
              rd_error_q   <= (!init_done_q) ? 1'b0 : rd_req_i;
              wr_error_q   <= (!init_done_q) ? 1'b0 : wr_req_i;
              state        <= S_ERROR;
            end else if (sb_done) begin
              byte_wait <= 16'd0;
              if (sb_rx != 8'hFF) begin
                r1 <= sb_rx;
                if (sb_rx[7] == 1'b0) begin
                  if (extra_cnt != 3'd0) begin
                    cmd_idx <= 3'd0;
                    state   <= S_RESP_EXTRA;
                  end else begin
                    state <= cmd_next;
                  end
                end
              end else begin
                resp_cnt <= resp_cnt + 4'd1;
                if (resp_cnt >= 4'd15) begin
                  init_error_q <= !init_done_q;
                  state        <= S_ERROR;
                end
              end
            end
          end

          S_RESP_EXTRA: begin
            if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
            end
            if (sb_done) begin
              r7 <= {r7[23:0], sb_rx};
              if (cmd_idx + 3'd1 == extra_cnt) begin
                cmd_idx <= 3'd0;
                state   <= cmd_next;
              end else begin
                cmd_idx <= cmd_idx + 3'd1;
              end
            end
          end

          S_CHK_CMD0: begin
            if (r1 == 8'h01 || r1 == 8'h00) begin
              cmd_buf   <= make_cmd(6'd8, 32'h000001AA, 8'h87);
              cmd_next  <= S_CHK_CMD8;
              extra_cnt <= 3'd4;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else if (retry_cnt < 16'd16) begin
              retry_cnt <= retry_cnt + 16'd1;
              cmd_buf   <= make_cmd(6'd0, 32'd0, 8'h95);
              cmd_next  <= S_CHK_CMD0;
              extra_cnt <= 3'd0;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else begin
              init_error_q <= 1'b1;
              state        <= S_ERROR;
            end
          end

          S_CHK_CMD8: begin
            // 0x05 is the legal "illegal command" answer for an SD v1 card;
            // otherwise the R7 echo must be 0x1AA.
            if ((r1 == 8'h01) && (r7 == 32'h000001AA)) begin
              cmd_buf   <= make_cmd(6'd55, 32'd0, 8'h01);
              cmd_next  <= S_SEND_ACMD;
              extra_cnt <= 3'd0;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else if (r1[2] == 1'b1) begin
              // SD v1: no CMD8 support, continue with ACMD41.
              cmd_buf   <= make_cmd(6'd55, 32'd0, 8'h01);
              cmd_next  <= S_SEND_ACMD;
              extra_cnt <= 3'd0;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else begin
              init_error_q <= 1'b1;
              state        <= S_ERROR;
            end
          end

          S_SEND_ACMD: begin
            cmd_buf   <= make_cmd(6'd41, 32'h40000000, 8'h01);
            cmd_next  <= S_CHK_ACMD41;
            extra_cnt <= 3'd0;
            cmd_idx   <= 3'd0;
            state     <= S_CMD_SEND;
          end

          S_CHK_ACMD41: begin
            if (r1 == 8'h00) begin
              cmd_buf   <= make_cmd(6'd58, 32'd0, 8'h01);
              cmd_next  <= S_CHK_CMD58;
              extra_cnt <= 3'd4;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else if (retry_cnt < ACMD41_RETRIES[15:0]) begin
              retry_cnt <= retry_cnt + 16'd1;
              cmd_buf   <= make_cmd(6'd55, 32'd0, 8'h01);
              cmd_next  <= S_SEND_ACMD;
              extra_cnt <= 3'd0;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else begin
              init_error_q <= 1'b1;
              state        <= S_ERROR;
            end
          end

          S_CHK_CMD58: begin
            if (r1 == 8'h00) begin
              high_capacity_q <= r7[30];
              cmd_buf   <= make_cmd(6'd16, 32'd512, 8'h01);
              cmd_next  <= S_CHK_CMD16;
              extra_cnt <= 3'd0;
              cmd_idx   <= 3'd0;
              state     <= S_CMD_SEND;
            end else begin
              init_error_q <= 1'b1;
              state        <= S_ERROR;
            end
          end

          S_CHK_CMD16: begin
            // A few SDHC cards return "illegal command" for CMD16; the
            // block length is already 512, so accept either answer.
            init_done_q  <= 1'b1;
            init_error_q <= 1'b0;
            sd_cs_n_o    <= 1'b1;
            state        <= S_IDLE;
          end

          // ---------------------------------------------------------------
          S_IDLE: begin
            sd_cs_n_o <= 1'b1;
            if (rd_req_i && init_done_q) begin
              sector_arg <= rd_sector_i;
              cmd_buf    <= make_cmd(6'd17, block_arg(rd_sector_i), 8'h01);
              cmd_next   <= S_READ_CMD;
              extra_cnt  <= 3'd0;
              cmd_idx    <= 3'd0;
              byte_wait  <= 16'd0;
              state      <= S_CMD_SEND;
            end else if (wr_req_i && init_done_q) begin
              sector_arg <= wr_sector_i;
              cmd_buf    <= make_cmd(6'd24, block_arg(wr_sector_i), 8'h01);
              cmd_next   <= S_WRITE_CMD;
              extra_cnt  <= 3'd0;
              cmd_idx    <= 3'd0;
              byte_wait  <= 16'd0;
              state      <= S_CMD_SEND;
            end else if ((rd_req_i || wr_req_i) && !init_done_q) begin
              // No card / init not done: fail immediately.
              rd_done_q  <= rd_req_i;
              wr_done_q  <= wr_req_i;
              rd_error_q <= rd_req_i;
              wr_error_q <= wr_req_i;
            end
          end

          // Read command response check, then data token.
          S_READ_CMD: begin
            if (r1 == 8'h00) begin
              byte_wait <= 16'd0;
              data_idx  <= 13'd0;
              state     <= S_READ_TOKEN;
            end else begin
              rd_error_q <= 1'b1;
              rd_done_q  <= 1'b1;
              sd_cs_n_o  <= 1'b1;
              state      <= S_IDLE;
            end
          end

          S_READ_TOKEN: begin
            if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
              byte_wait  <= byte_wait + 16'd1;
            end
            if (byte_wait >= BYTE_TIMEOUT[15:0]) begin
              rd_error_q <= 1'b1;
              rd_done_q  <= 1'b1;
              sd_cs_n_o  <= 1'b1;
              state      <= S_IDLE;
            end else if (sb_done) begin
              byte_wait <= 16'd0;
              if (sb_rx == 8'hFE) begin
                rd_start_q <= 1'b1;
                state      <= S_READ_DATA;
              end
            end
          end

          // One data byte is staged per SPI byte time.  The SPI engine is
          // paused between bytes until the consumer takes the staged byte,
          // so no sector-sized read buffer is needed.
          S_READ_DATA: begin
            if (rd_byte_valid_q) begin
              if (rd_byte_ready_i) begin
                rd_byte_valid_q <= 1'b0;
                if (data_idx == 13'd512) begin
                  data_idx <= 13'd0;
                  state    <= S_READ_CRC;
                end
              end
            end else if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
            end
            if (sb_done && !rd_byte_valid_q) begin
              rd_byte_q       <= sb_rx;
              rd_byte_valid_q <= 1'b1;
              data_idx        <= data_idx + 13'd1;
            end
          end

          S_READ_CRC: begin
            if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
            end
            if (sb_done) begin
              if (data_idx == 13'd1) begin
                rd_done_q <= 1'b1;
                sd_cs_n_o <= 1'b1;
                state     <= S_IDLE;
              end else begin
                data_idx <= data_idx + 13'd1;
              end
            end
          end

          // WRITE path.
          S_WRITE_CMD: begin
            if (r1 == 8'h00) begin
              // Data token 0xFE.
              if (!sb_busy && !sb_start_c) begin
                sb_tx_c    <= 8'hFE;
                sb_start_c <= 1'b1;
              end
              if (sb_done) begin
                data_idx   <= 13'd0;
                wr_start_q <= 1'b1;
                state      <= S_WRITE_DATA;
              end
            end else begin
              wr_error_q <= 1'b1;
              wr_done_q  <= 1'b1;
              sd_cs_n_o  <= 1'b1;
              state      <= S_IDLE;
            end
          end

          // A byte is accepted from the producer through wr_byte_ready_o and
          // shifted out; no 512-byte buffer is kept here.
          S_WRITE_DATA: begin
            if (!sb_busy && !sb_start_c && !wr_byte_valid_q) begin
              if (wr_byte_valid_i) begin
                wr_byte_valid_q <= 1'b1;
                sb_tx_c         <= wr_byte_i;
                sb_start_c      <= 1'b1;
              end
            end
            if (sb_done) begin
              wr_byte_valid_q <= 1'b0;
              if (data_idx == 13'd511) begin
                data_idx <= 13'd0;
                state    <= S_WRITE_CRC;
              end else begin
                data_idx <= data_idx + 13'd1;
              end
            end
          end

          S_WRITE_CRC: begin
            // Two CRC bytes (ignored by the card in SPI mode).
            if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
            end
            if (sb_done) begin
              if (data_idx == 13'd1) begin
                byte_wait <= 16'd0;
                state     <= S_WRITE_DR;
              end else begin
                data_idx <= data_idx + 13'd1;
              end
            end
          end

          S_WRITE_DR: begin
            // Data response: xxxx0ppp, ppp=010 accepted.
            if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
            end
            if (sb_done) begin
              if (sb_rx[4:0] == 5'b00101) begin
                byte_wait <= 16'd0;
                state     <= S_WRITE_BUSY;
              end else begin
                wr_error_q <= 1'b1;
                wr_done_q  <= 1'b1;
                sd_cs_n_o  <= 1'b1;
                state      <= S_IDLE;
              end
            end
          end

          S_WRITE_BUSY: begin
            if (!sb_busy && !sb_start_c) begin
              sb_tx_c    <= 8'hFF;
              sb_start_c <= 1'b1;
              byte_wait  <= byte_wait + 16'd1;
            end
            if (byte_wait >= BYTE_TIMEOUT[15:0]) begin
              wr_error_q <= 1'b1;
              wr_done_q  <= 1'b1;
              sd_cs_n_o  <= 1'b1;
              state      <= S_IDLE;
            end else if (sb_done && sb_rx == 8'hFF) begin
              wr_done_q <= 1'b1;
              sd_cs_n_o <= 1'b1;
              state     <= S_IDLE;
            end
          end

          // ---------------------------------------------------------------
          S_ERROR: begin
            sd_cs_n_o    <= 1'b1;
            init_error_q <= init_error_q || !init_done_q;
            // Fail any outstanding read/write so a higher layer cannot hang.
            rd_error_q <= rd_req_i;
            wr_error_q <= wr_req_i;
            rd_done_q  <= rd_req_i;
            wr_done_q  <= wr_req_i;
            state      <= S_IDLE;
          end

          default: state <= S_IDLE;
        endcase
      end
    end
  end

  // ---------------------------------------------------------------------
  // Outputs / status.
  // ---------------------------------------------------------------------
  assign ready_o      = init_done_q;
  assign init_error_o = init_error_q;
  assign busy_o       = (state != S_IDLE) || sb_busy;

  assign rd_start_o      = rd_start_q;
  assign rd_byte_valid_o = rd_byte_valid_q;
  assign rd_byte_o       = rd_byte_q;
  assign rd_done_o       = rd_done_q;
  assign rd_error_o      = rd_error_q;

  assign wr_start_o      = wr_start_q;
  assign wr_byte_ready_o = (state == S_WRITE_DATA) && !sb_busy &&
                           !sb_start_c && !wr_byte_valid_q;
  assign wr_done_o       = wr_done_q;
  assign wr_error_o      = wr_error_q;

  assign status_o = {2'b00, init_done_q, init_error_q,
                     high_capacity_q, busy_o, 2'b00};

  logic unused_sector;
  assign unused_sector = ^sector_arg;
endmodule

// ---------------------------------------------------------------------------
// Legacy whole-sector adapter.
//
// Keeps the original level-handshake 4096-bit ports for the FAT loader and
// its directed tests.  Read bytes are shifted into a 4096-bit register (a
// wiring-only right shift, not a 512-way write mux); write bytes are muxed
// out of the caller's beat on demand.  The media store bypasses this adapter
// and uses besm6_sd_spi_stream directly.
// ---------------------------------------------------------------------------
module besm6_sd_spi #(
  parameter int DIV_INIT_HALF = 41,
  parameter int DIV_FAST_HALF = 2,
  parameter int BYTE_TIMEOUT  = 8192,
  parameter int ACMD41_RETRIES = 1024
) (
  input  logic          clk,
  input  logic          rst,

  input  logic          start_i,
  output logic          ready_o,
  output logic          init_error_o,
  output logic          busy_o,
  output logic [7:0]    status_o,

  input  logic          rd_req_i,
  input  logic [31:0]   rd_sector_i,
  output logic          rd_ready_o,
  output logic [4095:0] rd_data_o,
  output logic          rd_error_o,

  input  logic          wr_req_i,
  input  logic [31:0]   wr_sector_i,
  input  logic [4095:0] wr_data_i,
  output logic          wr_ready_o,
  output logic          wr_error_o,

  output logic          sd_sclk_o,
  output logic          sd_mosi_o,
  input  logic          sd_miso_i,
  output logic          sd_cs_n_o
);
  logic          c_rd_req;
  logic          c_rd_start;
  logic          c_rd_byte_valid;
  logic [7:0]    c_rd_byte;
  logic          c_rd_byte_ready;
  logic          c_rd_done;
  logic          c_rd_error;
  logic          c_wr_req;
  logic          c_wr_start;
  logic          c_wr_byte_valid;
  logic [7:0]    c_wr_byte;
  logic          c_wr_byte_ready;
  logic          c_wr_done;
  logic          c_wr_error;

  logic          rd_busy_q;
  logic          rd_ready_q;
  logic          rd_error_q;
  logic [4095:0] rd_buf;

  logic          wr_busy_q;
  logic          wr_ready_q;
  logic          wr_error_q;
  logic          wr_started_q;
  logic [9:0]    wr_idx_q;

  assign c_rd_req           = rd_req_i & ~rd_busy_q;
  assign c_rd_byte_ready    = 1'b1;
  assign c_wr_req           = wr_req_i & ~wr_busy_q;
  assign c_wr_byte_valid    = wr_started_q && (wr_idx_q < 10'd512);
  assign c_wr_byte          = wr_data_i[wr_idx_q[8:0]*8 +: 8];

  besm6_sd_spi_stream #(
    .DIV_INIT_HALF(DIV_INIT_HALF),
    .DIV_FAST_HALF(DIV_FAST_HALF),
    .BYTE_TIMEOUT(BYTE_TIMEOUT),
    .ACMD41_RETRIES(ACMD41_RETRIES)
  ) u_core (
    .clk(clk),
    .rst(rst),
    .start_i(start_i),
    .ready_o(ready_o),
    .init_error_o(init_error_o),
    .busy_o(busy_o),
    .status_o(status_o),
    .rd_req_i(c_rd_req),
    .rd_sector_i(rd_sector_i),
    .rd_start_o(c_rd_start),
    .rd_byte_valid_o(c_rd_byte_valid),
    .rd_byte_o(c_rd_byte),
    .rd_byte_ready_i(c_rd_byte_ready),
    .rd_done_o(c_rd_done),
    .rd_error_o(c_rd_error),
    .wr_req_i(c_wr_req),
    .wr_sector_i(wr_sector_i),
    .wr_start_o(c_wr_start),
    .wr_byte_valid_i(c_wr_byte_valid),
    .wr_byte_i(c_wr_byte),
    .wr_byte_ready_o(c_wr_byte_ready),
    .wr_done_o(c_wr_done),
    .wr_error_o(c_wr_error),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o)
  );

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_busy_q  <= 1'b0;
      rd_ready_q <= 1'b0;
      rd_error_q <= 1'b0;
      rd_buf     <= 4096'd0;
      wr_busy_q  <= 1'b0;
      wr_ready_q <= 1'b0;
      wr_error_q <= 1'b0;
      wr_started_q <= 1'b0;
      wr_idx_q   <= 10'd0;
    end else begin
      rd_ready_q <= 1'b0;
      rd_error_q <= 1'b0;
      wr_ready_q <= 1'b0;
      wr_error_q <= 1'b0;

      if (c_rd_start)
        rd_busy_q <= 1'b1;
      if (c_rd_byte_valid) begin
        // Right shift by a byte: byte 0 lands in bits [7:0] after 512 bytes.
        rd_buf <= {c_rd_byte, rd_buf[4095:8]};
      end
      if (c_rd_done) begin
        rd_busy_q  <= 1'b0;
        rd_ready_q <= 1'b1;
        rd_error_q <= c_rd_error;
      end

      if (c_wr_start) begin
        wr_busy_q    <= 1'b1;
        wr_started_q <= 1'b1;
        wr_idx_q     <= 10'd0;
      end
      if (c_wr_byte_valid && c_wr_byte_ready)
        wr_idx_q <= wr_idx_q + 10'd1;
      if (c_wr_done) begin
        wr_busy_q    <= 1'b0;
        wr_started_q <= 1'b0;
        wr_ready_q   <= 1'b1;
        wr_error_q   <= c_wr_error;
      end
    end
  end

  assign rd_ready_o = rd_ready_q;
  assign rd_data_o  = rd_buf;
  assign rd_error_o = rd_error_q;
  assign wr_ready_o = wr_ready_q;
  assign wr_error_o = wr_error_q;
endmodule

`endif  // BESM6_SD_SPI_SV
