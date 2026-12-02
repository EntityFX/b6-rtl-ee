// besm6_sd_spi - SD card SPI-mode block device adapter.
//
// This is a synthesizable SPI master for a standard SD/SDHC card in SPI mode.
// It exposes a simple 512-byte-sector block interface used by the A200T media
// store:
//
//   * one outstanding read or write request at a time;
//   * req is held by the client until a one-cycle ready pulse;
//   * read data is valid together with blk_rd_ready_o;
//   * blk_*_error_o is set for a failed/unacknowledged operation.
//
// Initialisation performs the SPI power-up clocks, CMD0, CMD8 (if answered),
// the CMD55/ACMD41 init loop, CMD58 (to learn CCS/SDHC) and CMD16 (512-byte
// block length).  CMD17 is a single-block read and CMD24 a single-block write.
// SDSC cards are addressed in bytes (LBA * 512); SDHC/SDXC cards in blocks.
//
// The SPI clock is derived from clk by DIV_INIT (slow, init/commands) and
// DIV_DATA (fast, data payload) half-period counters.  DIV_* are the number of
// clk cycles per SPI half period, so the SPI clock is clk / (2*DIV).
//
// There is no card model or file I/O here.  The module cannot be verified
// against a physical card in this repository; the media store is exercised
// with a memory-backed block model instead.
`ifndef BESM6_SD_SPI_SV
`define BESM6_SD_SPI_SV

module besm6_sd_spi #(
  parameter int DIV_INIT = 80,   // ~200 kHz at 33 MHz
  parameter int DIV_DATA = 4,    // ~4 MHz at 33 MHz
  parameter int TOKEN_TIMEOUT = 16'd60000,
  parameter int BUSY_TIMEOUT  = 16'd60000,
  parameter int ACMD_TIMEOUT  = 12'd2000
) (
  input  logic        clk,
  input  logic        rst,

  // Physical SPI pins.
  output logic        sd_cs_o,
  output logic        sd_clk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  input  logic        card_present_i = 1'b1,

  // Status.
  output logic        ready_o,
  output logic        error_o,
  output logic        busy_o,

  // 512-byte block read.
  input  logic        blk_rd_req_i,
  input  logic [31:0] blk_rd_lba_i,
  output logic        blk_rd_ready_o,
  output logic [4095:0] blk_rd_data_o,
  output logic        blk_rd_error_o,

  // 512-byte block write.
  input  logic        blk_wr_req_i,
  input  logic [31:0] blk_wr_lba_i,
  input  logic [4095:0] blk_wr_data_i,
  output logic        blk_wr_ready_o,
  output logic        blk_wr_error_o
);
  // ---------------------------------------------------------------------
  // Command constants (byte 0 includes start bit 0x40; last byte is CRC).
  // CRC is the fixed 0x01 placeholder for commands where the card has CRC
  // checking disabled after CMD0/CMD8.
  // ---------------------------------------------------------------------
  localparam logic [47:0] CMD0   = {8'h40, 8'h00, 8'h00, 8'h00, 8'h00, 8'h95};
  localparam logic [47:0] CMD8   = {8'h48, 8'h00, 8'h00, 8'h01, 8'hAA, 8'h87};
  localparam logic [47:0] CMD16  = {8'h50, 8'h00, 8'h00, 8'h02, 8'h00, 8'h01};
  localparam logic [47:0] CMD55  = {8'h77, 8'h00, 8'h00, 8'h00, 8'h00, 8'h01};
  localparam logic [47:0] ACMD41 = {8'h69, 8'h40, 8'h00, 8'h00, 8'h00, 8'h01};
  localparam logic [47:0] CMD58  = {8'h7A, 8'h00, 8'h00, 8'h00, 8'h00, 8'h01};

  // ---------------------------------------------------------------------
  // FSM states.
  // ---------------------------------------------------------------------
  localparam logic [5:0] S_WAIT_CARD     = 6'd0;
  localparam logic [5:0] S_POWER_INIT    = 6'd1;
  localparam logic [5:0] S_POWER_WAIT    = 6'd2;
  localparam logic [5:0] S_INIT_CMD0     = 6'd3;
  localparam logic [5:0] S_AFTER_CMD0    = 6'd4;
  localparam logic [5:0] S_INIT_CMD8     = 6'd5;
  localparam logic [5:0] S_AFTER_CMD8    = 6'd6;
  localparam logic [5:0] S_INIT_CMD55    = 6'd7;
  localparam logic [5:0] S_AFTER_55      = 6'd8;
  localparam logic [5:0] S_INIT_ACMD41   = 6'd9;
  localparam logic [5:0] S_AFTER_41      = 6'd10;
  localparam logic [5:0] S_INIT_CMD58    = 6'd11;
  localparam logic [5:0] S_AFTER_58      = 6'd12;
  localparam logic [5:0] S_INIT_CMD16    = 6'd13;
  localparam logic [5:0] S_AFTER_16      = 6'd14;
  localparam logic [5:0] S_BETWEEN_START = 6'd15;
  localparam logic [5:0] S_BETWEEN_WAIT  = 6'd16;
  localparam logic [5:0] S_CMD_START     = 6'd17;
  localparam logic [5:0] S_CMD_SEND      = 6'd18;
  localparam logic [5:0] S_WAIT_R1       = 6'd19;
  localparam logic [5:0] S_CMD_EXTRA     = 6'd20;
  localparam logic [5:0] S_READY         = 6'd21;
  localparam logic [5:0] S_INIT_ERROR    = 6'd22;
  localparam logic [5:0] S_RD_AFTER_CMD  = 6'd23;
  localparam logic [5:0] S_RD_TOKEN_START= 6'd24;
  localparam logic [5:0] S_RD_TOKEN      = 6'd25;
  localparam logic [5:0] S_RD_DATA       = 6'd26;
  localparam logic [5:0] S_RD_CRC        = 6'd27;
  localparam logic [5:0] S_RD_END        = 6'd28;
  localparam logic [5:0] S_RD_DONE       = 6'd29;
  localparam logic [5:0] S_RD_ABORT      = 6'd30;
  localparam logic [5:0] S_RD_ERR_DONE   = 6'd31;
  localparam logic [5:0] S_WR_AFTER_CMD  = 6'd32;
  localparam logic [5:0] S_WR_TOKEN_START= 6'd33;
  localparam logic [5:0] S_WR_TOKEN      = 6'd34;
  localparam logic [5:0] S_WR_DATA       = 6'd35;
  localparam logic [5:0] S_WR_RESP       = 6'd36;
  localparam logic [5:0] S_WR_BUSY_START = 6'd37;
  localparam logic [5:0] S_WR_BUSY       = 6'd38;
  localparam logic [5:0] S_WR_END        = 6'd39;
  localparam logic [5:0] S_WR_DONE       = 6'd40;
  localparam logic [5:0] S_WR_ABORT      = 6'd41;
  localparam logic [5:0] S_WR_ERR_DONE   = 6'd42;

  logic [5:0]  state_q;
  logic [5:0]  after_state_q;

  // Byte engine.
  localparam int DIVMAX = (DIV_INIT > DIV_DATA) ? DIV_INIT : DIV_DATA;
  localparam int DIVW   = $clog2(DIVMAX + 1);

  logic                start_pulse;
  logic [7:0]          tx_byte_q;
  logic                slow_q;
  logic                byte_done_q;
  logic [7:0]          rx_byte_q;

  logic                be_busy;
  logic [2:0]          be_bit;
  logic                be_phase;
  logic [7:0]          be_tx_sr;
  logic [7:0]          be_rx_sr;
  logic [DIVW-1:0]     div_cnt;
  logic [DIVW-1:0]     div_target;

  assign div_target = slow_q ? DIVW'(DIV_INIT) : DIVW'(DIV_DATA);

  // ---------------------------------------------------------------------
  // SPI byte engine: mode 0 (clock idles low, sample on rising edge, shift
  // MOSI on falling edge).  One byte takes 8 full SPI periods.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      be_busy     <= 1'b0;
      be_bit      <= 3'd0;
      be_phase    <= 1'b0;
      be_tx_sr    <= 8'hFF;
      be_rx_sr    <= 8'h00;
      div_cnt     <= '0;
      sd_clk_o    <= 1'b0;
      sd_mosi_o   <= 1'b1;
      byte_done_q <= 1'b0;
      rx_byte_q   <= 8'hFF;
    end else begin
      byte_done_q <= 1'b0;

      if (!be_busy) begin
        if (start_pulse) begin
          be_busy   <= 1'b1;
          be_bit    <= 3'd7;
          be_phase  <= 1'b0;
          be_tx_sr  <= tx_byte_q;
          be_rx_sr  <= 8'h00;
          div_cnt   <= '0;
          sd_clk_o  <= 1'b0;
          sd_mosi_o <= tx_byte_q[7];
        end
      end else begin
        if (div_cnt == (div_target - 1'b1)) begin
          div_cnt <= '0;
          if (!be_phase) begin
            // Rising edge: sample MISO.
            sd_clk_o <= 1'b1;
            be_rx_sr[be_bit] <= sd_miso_i;
            be_phase <= 1'b1;
          end else begin
            // Falling edge: shift out the next bit or finish the byte.
            sd_clk_o <= 1'b0;
            if (be_bit == 3'd0) begin
              be_busy     <= 1'b0;
              byte_done_q <= 1'b1;
              rx_byte_q   <= be_rx_sr;
            end else begin
              be_bit    <= be_bit - 3'd1;
              be_phase  <= 1'b0;
              sd_mosi_o <= be_tx_sr[be_bit - 3'd1];
            end
          end
        end else begin
          div_cnt <= div_cnt + 1'b1;
        end
      end
    end
  end

  // ---------------------------------------------------------------------
  // Command/response and block FSM.
  // ---------------------------------------------------------------------
  logic [47:0] cmd_q;
  logic [47:0] cmd_shift_q;
  logic [2:0]  cmd_left_q;
  logic [2:0]  cmd_extra_q;
  logic [2:0]  extra_left_q;
  logic [31:0] extra_shift_q;   // OCR / R7 payload, MSB first
  logic [31:0] op_addr_q;
  logic [31:0] latched_lba_q;
  logic [7:0]  r1_q;
  logic [4:0]  r1_retry_q;
  logic        cmd_timeout_q;
  logic        sdhc_q;
  logic [3:0]  pwr_cnt_q;
  logic [11:0] acmd_cnt_q;

  logic        rd_hold_q;
  logic        wr_hold_q;
  logic [8:0]  rd_idx_q;
  logic [8:0]  wr_idx_q;
  logic [1:0]  crc_left_q;
  logic [15:0] token_timer_q;
  logic [15:0] busy_timer_q;
  logic [4095:0] rd_data_q;
  logic [4095:0] wr_data_q;
  logic [4095:0] wr_shift_q;

  assign busy_o = (state_q != S_READY);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q          <= S_WAIT_CARD;
      after_state_q    <= S_INIT_CMD0;
      start_pulse      <= 1'b0;
      tx_byte_q        <= 8'hFF;
      slow_q           <= 1'b1;
      sd_cs_o          <= 1'b1;
      ready_o          <= 1'b0;
      error_o          <= 1'b0;
      blk_rd_ready_o   <= 1'b0;
      blk_rd_error_o   <= 1'b0;
      blk_rd_data_o    <= 4096'd0;
      blk_wr_ready_o   <= 1'b0;
      blk_wr_error_o   <= 1'b0;
      cmd_q            <= CMD0;
      cmd_shift_q      <= 48'd0;
      cmd_left_q       <= 3'd0;
      cmd_extra_q      <= 3'd0;
      extra_left_q     <= 3'd0;
      extra_shift_q    <= 32'd0;
      op_addr_q        <= 32'd0;
      latched_lba_q    <= 32'd0;
      r1_q             <= 8'hFF;
      r1_retry_q       <= 5'd0;
      cmd_timeout_q    <= 1'b0;
      sdhc_q           <= 1'b0;
      pwr_cnt_q        <= 4'd0;
      acmd_cnt_q       <= 12'd0;
      rd_hold_q        <= 1'b0;
      wr_hold_q        <= 1'b0;
      rd_idx_q         <= 9'd0;
      wr_idx_q         <= 9'd0;
      crc_left_q       <= 2'd0;
      token_timer_q    <= 16'd0;
      busy_timer_q     <= 16'd0;
      rd_data_q        <= 4096'd0;
      wr_data_q        <= 4096'd0;
      wr_shift_q       <= 4096'd0;
    end else begin
      start_pulse    <= 1'b0;
      blk_rd_ready_o <= 1'b0;
      blk_wr_ready_o <= 1'b0;

      // Request hold-off: a held request is not completed twice.
      if (!blk_rd_req_i)
        rd_hold_q <= 1'b0;
      if (!blk_wr_req_i)
        wr_hold_q <= 1'b0;

      case (state_q)
        // ---------------------------------------------------------------
        S_WAIT_CARD: begin
          sd_cs_o <= 1'b1;
          if (card_present_i) begin
            error_o     <= 1'b0;
            pwr_cnt_q   <= 4'd0;
            slow_q      <= 1'b1;
            tx_byte_q   <= 8'hFF;
            start_pulse <= 1'b1;
            state_q     <= S_POWER_WAIT;
          end else begin
            // No card: fail media requests explicitly instead of stalling.
            error_o <= 1'b1;
          end
        end

        // 10 bytes of 0xFF with CS high = at least 74 power-up clocks.
        S_POWER_WAIT: begin
          if (byte_done_q) begin
            if (pwr_cnt_q == 4'd9) begin
              state_q <= S_INIT_CMD0;
            end else begin
              pwr_cnt_q <= pwr_cnt_q + 4'd1;
              tx_byte_q <= 8'hFF;
              start_pulse <= 1'b1;
            end
          end
        end

        // ---------------------------------------------------------------
        // Init command sequence.
        // ---------------------------------------------------------------
        S_INIT_CMD0: begin
          cmd_q        <= CMD0;
          cmd_extra_q  <= 3'd0;
          after_state_q<= S_AFTER_CMD0;
          state_q      <= S_CMD_START;
        end

        S_AFTER_CMD0: begin
          // CMD0 response is R1=0x01 in SPI mode (or 0x00 on some cards).
          if (!cmd_timeout_q && ((r1_q == 8'h01) || (r1_q == 8'h00))) begin
            after_state_q <= S_INIT_CMD8;
            state_q       <= S_BETWEEN_START;
          end else if (acmd_cnt_q == 12'd20) begin
            state_q <= S_INIT_ERROR;
          end else begin
            acmd_cnt_q <= acmd_cnt_q + 12'd1;
            state_q    <= S_INIT_CMD0;
          end
        end

        S_INIT_CMD8: begin
          cmd_q        <= CMD8;
          cmd_extra_q  <= 3'd4;
          after_state_q<= S_AFTER_CMD8;
          state_q      <= S_CMD_START;
        end

        S_AFTER_CMD8: begin
          // A v1 card may not answer CMD8 (R1=0xFF/timeout); that is not
          // fatal: ACMD41 below decides whether the card initialises.
          after_state_q <= S_INIT_CMD55;
          state_q       <= S_BETWEEN_START;
        end

        S_INIT_CMD55: begin
          cmd_q        <= CMD55;
          cmd_extra_q  <= 3'd0;
          after_state_q<= S_AFTER_55;
          state_q      <= S_CMD_START;
        end

        S_AFTER_55: begin
          // Issue ACMD41 immediately (CS already low).
          state_q <= S_INIT_ACMD41;
        end

        S_INIT_ACMD41: begin
          cmd_q        <= ACMD41;
          cmd_extra_q  <= 3'd0;
          after_state_q<= S_AFTER_41;
          state_q      <= S_CMD_START;
        end

        S_AFTER_41: begin
          if (!cmd_timeout_q && (r1_q == 8'h00)) begin
            acmd_cnt_q    <= 12'd0;
            after_state_q <= S_INIT_CMD58;
            state_q       <= S_BETWEEN_START;
          end else if (acmd_cnt_q == ACMD_TIMEOUT) begin
            state_q <= S_INIT_ERROR;
          end else begin
            acmd_cnt_q    <= acmd_cnt_q + 12'd1;
            after_state_q <= S_INIT_CMD55;
            state_q       <= S_BETWEEN_START;
          end
        end

        S_INIT_CMD58: begin
          cmd_q        <= CMD58;
          cmd_extra_q  <= 3'd4;
          after_state_q<= S_AFTER_58;
          state_q      <= S_CMD_START;
        end

        S_AFTER_58: begin
          // OCR bit 30 CCS: 1 = block-addressed (SDHC/SDXC).
          sdhc_q        <= extra_shift_q[30];
          after_state_q <= S_INIT_CMD16;
          state_q       <= S_BETWEEN_START;
        end

        S_INIT_CMD16: begin
          cmd_q        <= CMD16;
          cmd_extra_q  <= 3'd0;
          after_state_q<= S_AFTER_16;
          state_q      <= S_CMD_START;
        end

        S_AFTER_16: begin
          if (!cmd_timeout_q && (r1_q == 8'h00)) begin
            ready_o <= 1'b1;
            error_o <= 1'b0;
            state_q <= S_READY;
          end else begin
            state_q <= S_INIT_ERROR;
          end
        end

        S_INIT_ERROR: begin
          sd_cs_o <= 1'b1;
          ready_o <= 1'b0;
          error_o <= 1'b1;
        end

        // ---------------------------------------------------------------
        // CS-high inter-command gap: one 0xFF byte = 8 clocks.
        // ---------------------------------------------------------------
        S_BETWEEN_START: begin
          sd_cs_o    <= 1'b1;
          slow_q     <= 1'b1;
          tx_byte_q  <= 8'hFF;
          start_pulse<= 1'b1;
          state_q    <= S_BETWEEN_WAIT;
        end

        S_BETWEEN_WAIT: begin
          if (byte_done_q)
            state_q <= after_state_q;
        end

        // ---------------------------------------------------------------
        // Generic 6-byte command, R1 wait and optional extra bytes.
        // ---------------------------------------------------------------
        S_CMD_START: begin
          sd_cs_o       <= 1'b0;
          slow_q        <= 1'b1;
          cmd_shift_q   <= cmd_q;
          cmd_left_q    <= 3'd6;
          r1_retry_q    <= 5'd0;
          cmd_timeout_q <= 1'b0;
          tx_byte_q     <= cmd_q[47:40];
          start_pulse   <= 1'b1;
          state_q       <= S_CMD_SEND;
        end

        S_CMD_SEND: begin
          if (byte_done_q) begin
            if (cmd_left_q == 3'd1) begin
              // Command sent; send 0xFF until a response byte arrives.
              tx_byte_q   <= 8'hFF;
              start_pulse <= 1'b1;
              state_q     <= S_WAIT_R1;
            end else begin
              cmd_shift_q <= {cmd_shift_q[39:0], 8'h00};
              cmd_left_q  <= cmd_left_q - 3'd1;
              tx_byte_q   <= cmd_shift_q[39:32];
              start_pulse <= 1'b1;
            end
          end
        end

        S_WAIT_R1: begin
          if (byte_done_q) begin
            if (!rx_byte_q[7]) begin
              r1_q <= rx_byte_q;
              if (cmd_extra_q == 3'd0) begin
                state_q <= after_state_q;
              end else begin
                extra_left_q  <= cmd_extra_q;
                extra_shift_q <= 32'd0;
                tx_byte_q     <= 8'hFF;
                start_pulse   <= 1'b1;
                state_q       <= S_CMD_EXTRA;
              end
            end else if (r1_retry_q == 5'd15) begin
              r1_q          <= 8'hFF;
              cmd_timeout_q <= 1'b1;
              state_q       <= after_state_q;
            end else begin
              r1_retry_q  <= r1_retry_q + 5'd1;
              tx_byte_q   <= 8'hFF;
              start_pulse <= 1'b1;
            end
          end
        end

        S_CMD_EXTRA: begin
          if (byte_done_q) begin
            extra_shift_q <= {extra_shift_q[23:0], rx_byte_q};
            if (extra_left_q == 3'd1) begin
              state_q <= after_state_q;
            end else begin
              extra_left_q <= extra_left_q - 3'd1;
              tx_byte_q    <= 8'hFF;
              start_pulse  <= 1'b1;
            end
          end
        end

        // ---------------------------------------------------------------
        // Ready for a block request.  Read has priority over write; a write
        // request remains asserted and is served after the read.
        // ---------------------------------------------------------------
        S_READY: begin
          if (blk_rd_req_i && !rd_hold_q) begin
            latched_lba_q <= blk_rd_lba_i;
            op_addr_q     <= sdhc_q ? blk_rd_lba_i : (blk_rd_lba_i << 9);
            cmd_q         <= {8'h51, (sdhc_q ? blk_rd_lba_i :
                                      (blk_rd_lba_i << 9)), 8'h01};
            cmd_extra_q   <= 3'd0;
            after_state_q <= S_RD_AFTER_CMD;
            state_q       <= S_CMD_START;
          end else if (blk_wr_req_i && !wr_hold_q) begin
            latched_lba_q <= blk_wr_lba_i;
            wr_data_q     <= blk_wr_data_i;
            op_addr_q     <= sdhc_q ? blk_wr_lba_i : (blk_wr_lba_i << 9);
            cmd_q         <= {8'h58, (sdhc_q ? blk_wr_lba_i :
                                      (blk_wr_lba_i << 9)), 8'h01};
            cmd_extra_q   <= 3'd0;
            after_state_q <= S_WR_AFTER_CMD;
            state_q       <= S_CMD_START;
          end
        end

        // ---------------------------------------------------------------
        // Single-block read: CMD17, data token, 512 data bytes, 2 CRC bytes.
        // ---------------------------------------------------------------
        S_RD_AFTER_CMD: begin
          if (!cmd_timeout_q && (r1_q == 8'h00)) begin
            state_q <= S_RD_TOKEN_START;
          end else begin
            state_q <= S_RD_ABORT;
          end
        end

        S_RD_TOKEN_START: begin
          token_timer_q <= 16'd0;
          tx_byte_q     <= 8'hFF;
          start_pulse   <= 1'b1;
          state_q       <= S_RD_TOKEN;
        end

        S_RD_TOKEN: begin
          if (byte_done_q) begin
            if (rx_byte_q == 8'hFE) begin
              rd_idx_q    <= 9'd0;
              rd_data_q   <= 4096'd0;
              slow_q      <= 1'b0;
              tx_byte_q   <= 8'hFF;
              start_pulse <= 1'b1;
              state_q     <= S_RD_DATA;
            end else if (token_timer_q >= TOKEN_TIMEOUT - 1) begin
              state_q <= S_RD_ABORT;
            end else begin
              token_timer_q <= token_timer_q + 16'd1;
              tx_byte_q     <= 8'hFF;
              start_pulse   <= 1'b1;
            end
          end
        end

        S_RD_DATA: begin
          if (byte_done_q) begin
            // First byte lands in [4095:4088] after 512 left shifts.
            rd_data_q <= {rd_data_q[4087:0], rx_byte_q};
            if (rd_idx_q == 9'd511) begin
              tx_byte_q   <= 8'hFF;
              start_pulse <= 1'b1;
              crc_left_q  <= 2'd2;
              state_q     <= S_RD_CRC;
            end else begin
              rd_idx_q    <= rd_idx_q + 9'd1;
              tx_byte_q   <= 8'hFF;
              start_pulse <= 1'b1;
            end
          end
        end

        S_RD_CRC: begin
          if (byte_done_q) begin
            if (crc_left_q == 2'd1) begin
              state_q <= S_RD_END;
            end else begin
              crc_left_q  <= crc_left_q - 2'd1;
              tx_byte_q   <= 8'hFF;
              start_pulse <= 1'b1;
            end
          end
        end

        S_RD_END: begin
          sd_cs_o     <= 1'b1;
          slow_q      <= 1'b1;
          tx_byte_q   <= 8'hFF;
          start_pulse <= 1'b1;
          state_q     <= S_RD_DONE;
        end

        S_RD_DONE: begin
          if (byte_done_q) begin
            blk_rd_data_o  <= rd_data_q;
            blk_rd_ready_o <= 1'b1;
            blk_rd_error_o <= 1'b0;
            rd_hold_q      <= 1'b1;
            state_q        <= S_READY;
          end
        end

        S_RD_ABORT: begin
          sd_cs_o     <= 1'b1;
          slow_q      <= 1'b1;
          tx_byte_q   <= 8'hFF;
          start_pulse <= 1'b1;
          state_q     <= S_RD_ERR_DONE;
        end

        S_RD_ERR_DONE: begin
          if (byte_done_q) begin
            blk_rd_ready_o <= 1'b1;
            blk_rd_error_o <= 1'b1;
            rd_hold_q      <= 1'b1;
            state_q        <= S_READY;
          end
        end

        // ---------------------------------------------------------------
        // Single-block write: CMD24, token, 512 data bytes, data response,
        // then wait for the card's busy signal to release.
        // ---------------------------------------------------------------
        S_WR_AFTER_CMD: begin
          if (!cmd_timeout_q && (r1_q == 8'h00)) begin
            state_q <= S_WR_TOKEN_START;
          end else begin
            state_q <= S_WR_ABORT;
          end
        end

        S_WR_TOKEN_START: begin
          tx_byte_q   <= 8'hFE;
          start_pulse <= 1'b1;
          state_q     <= S_WR_TOKEN;
        end

        S_WR_TOKEN: begin
          if (byte_done_q) begin
            wr_idx_q    <= 9'd0;
            wr_shift_q  <= wr_data_q;
            slow_q      <= 1'b0;
            tx_byte_q   <= wr_data_q[4095:4088];
            start_pulse <= 1'b1;
            state_q     <= S_WR_DATA;
          end
        end

        S_WR_DATA: begin
          if (byte_done_q) begin
            if (wr_idx_q == 9'd511) begin
              tx_byte_q   <= 8'hFF;
              start_pulse <= 1'b1;
              state_q     <= S_WR_RESP;
            end else begin
              wr_idx_q    <= wr_idx_q + 9'd1;
              tx_byte_q   <= wr_shift_q[4087:4080];
              wr_shift_q  <= {wr_shift_q[4087:0], 8'h00};
              start_pulse <= 1'b1;
            end
          end
        end

        S_WR_RESP: begin
          if (byte_done_q) begin
            if ((rx_byte_q[4:0] == 5'h05)) begin
              state_q <= S_WR_BUSY_START;
            end else begin
              state_q <= S_WR_ABORT;
            end
          end
        end

        S_WR_BUSY_START: begin
          busy_timer_q <= 16'd0;
          tx_byte_q    <= 8'hFF;
          start_pulse  <= 1'b1;
          state_q      <= S_WR_BUSY;
        end

        S_WR_BUSY: begin
          if (byte_done_q) begin
            if (rx_byte_q == 8'hFF) begin
              state_q <= S_WR_END;
            end else if (busy_timer_q >= BUSY_TIMEOUT - 1) begin
              state_q <= S_WR_ABORT;
            end else begin
              busy_timer_q <= busy_timer_q + 16'd1;
              tx_byte_q    <= 8'hFF;
              start_pulse  <= 1'b1;
            end
          end
        end

        S_WR_END: begin
          sd_cs_o     <= 1'b1;
          slow_q      <= 1'b1;
          tx_byte_q   <= 8'hFF;
          start_pulse <= 1'b1;
          state_q     <= S_WR_DONE;
        end

        S_WR_DONE: begin
          if (byte_done_q) begin
            blk_wr_ready_o <= 1'b1;
            blk_wr_error_o <= 1'b0;
            wr_hold_q      <= 1'b1;
            state_q        <= S_READY;
          end
        end

        S_WR_ABORT: begin
          sd_cs_o     <= 1'b1;
          slow_q      <= 1'b1;
          tx_byte_q   <= 8'hFF;
          start_pulse <= 1'b1;
          state_q     <= S_WR_ERR_DONE;
        end

        S_WR_ERR_DONE: begin
          if (byte_done_q) begin
            blk_wr_ready_o <= 1'b1;
            blk_wr_error_o <= 1'b1;
            wr_hold_q      <= 1'b1;
            state_q        <= S_READY;
          end
        end

        default: state_q <= S_WAIT_CARD;
      endcase
    end
  end

endmodule

`endif  // BESM6_SD_SPI_SV
