// SIMULATION-ONLY behavioral model of the Gowin DDR3 Memory Interface user
// (app) interface.  It is NOT a DDR3 controller, PHY or timing model.  It
// implements exactly the contract the adapter relies on:
//
//   * cmd 3'b000 = write, 3'b001 = read; cmd_en is accepted on cmd_ready;
//   * addr is in 32-bit DQ-word units; one BL8 command spans eight units
//     (32 bytes), so addr[2:0] must be zero for a beat start;
//   * wr_data is one 256-bit beat; wr_data_mask is active high per byte
//     (1 = masked / not written);
//   * rd_data/rd_data_valid/rd_data_end return one beat per read command in
//     command order, after a fixed programmable latency;
//   * init_calib_complete rises after a programmable number of cycles;
//   * cmd_ready/wr_data_rdy are deasserted pseudo-randomly when BP is set so
//     the adapter's backpressure handling is actually exercised.
//
// The array is initialised to zero at time zero and deliberately not cleared
// by reset: like DRAM, a logic reset does not erase memory contents.  This
// model is intended for Icarus/Verilator only and must never be synthesized
// into a bitstream.
`ifndef BESM6_DDR3_APP_MODEL_SV
`define BESM6_DDR3_APP_MODEL_SV

module besm6_ddr3_app_model #(
  parameter int          BEATS      = 32768,   // 32-byte beats (1 MiB)
  parameter int          ADDR_W     = 29,
  parameter int          INIT_CYCLES = 24,
  parameter int          READ_LATENCY = 10,    // app-clock cycles, >= 0
  parameter int          BP         = 0,       // 1 = random ready stalls
  parameter logic [15:0] BP_SEED    = 16'hACE1
) (
  input  logic         clk,
  input  logic         rst,

  // Gowin app interface.
  input  logic [2:0]   cmd,
  input  logic         cmd_en,
  input  logic [ADDR_W-1:0] addr,
  input  logic [255:0] wr_data,
  input  logic         wr_data_en,
  input  logic         wr_data_end,
  input  logic [31:0]  wr_data_mask,
  output logic [255:0] rd_data,
  output logic         rd_data_valid,
  output logic         rd_data_end,
  output logic         cmd_ready,
  output logic         wr_data_rdy,
  input  logic         sr_req,
  input  logic         ref_req,
  output logic         sr_ack,
  output logic         ref_ack,
  input  logic         burst,
  output logic         init_calib_complete
);
  localparam int BEAT_AW = ADDR_W - 3;

  logic [255:0] mem [0:BEATS-1];

  integer i;
  integer b;
  initial begin
    for (i = 0; i < BEATS; i = i + 1)
      mem[i] = 256'd0;
  end

  // -------------------------------------------------------------------------
  // Initialization and pseudo-random backpressure.
  // -------------------------------------------------------------------------
  logic [15:0] init_cnt_q;
  logic [15:0] bp_lfsr_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      init_cnt_q <= 16'd0;
      bp_lfsr_q  <= BP_SEED;
    end else begin
      if (init_cnt_q < INIT_CYCLES)
        init_cnt_q <= init_cnt_q + 16'd1;
      bp_lfsr_q <= {bp_lfsr_q[14:0],
                    bp_lfsr_q[15] ^ bp_lfsr_q[13] ^
                    bp_lfsr_q[12] ^ bp_lfsr_q[10]};
    end
  end

  assign init_calib_complete = (init_cnt_q >= INIT_CYCLES);

  wire bp_cmd_stall = (BP != 0) && (bp_lfsr_q[1:0] == 2'd0);
  wire bp_wr_stall  = (BP != 0) && (bp_lfsr_q[3:2] == 2'd0);

  // -------------------------------------------------------------------------
  // Command/address decode.
  // -------------------------------------------------------------------------
  wire [BEAT_AW-1:0] cmd_beat = addr[ADDR_W-1:3];
  wire               cmd_in_range = (cmd_beat < BEATS);
  wire               cmd_is_write = (cmd == 3'b000);
  wire               cmd_is_read  = (cmd == 3'b001);

  logic              rd_pending_q;
  logic [BEAT_AW-1:0] rd_beat_q;
  logic [15:0]       rd_delay_q;
  logic              rd_valid_q;
  logic [255:0]      rd_data_q;

  logic              wr_pending_q;
  logic [BEAT_AW-1:0] wr_beat_q;

  wire cmd_fire = cmd_en && cmd_ready && cmd_in_range;
  wire wr_cmd_fire = cmd_fire && cmd_is_write;
  wire rd_cmd_fire = cmd_fire && cmd_is_read;

  assign cmd_ready = init_calib_complete && !rd_pending_q &&
                     !wr_pending_q && !bp_cmd_stall && cmd_in_range;

  // Data may be accepted together with the write command or after it.  The
  // adapter serializes transactions, so at most one write is ever pending.
  assign wr_data_rdy = init_calib_complete && !bp_wr_stall &&
                       (wr_pending_q || wr_cmd_fire);

  assign rd_data       = rd_data_q;
  assign rd_data_valid = rd_valid_q;
  assign rd_data_end   = rd_valid_q;

  assign sr_ack  = 1'b0;
  assign ref_ack = 1'b0;

  // The controller only accepts commands when calibration is done.  This
  // assertion catches a stray unaligned beat address in the adapter.  It is
  // a plain always block (not always_ff) so simulators do not flag the
  // simulation-only $error as an unsynthesizable process.
  always @(posedge clk) begin
    if (!rst && cmd_fire && (|addr[2:0]))
      $error("besm6_ddr3_app_model: unaligned BL8 address %h", addr);
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_pending_q <= 1'b0;
      rd_beat_q    <= '0;
      rd_delay_q   <= 16'd0;
      rd_valid_q   <= 1'b0;
      rd_data_q    <= 256'd0;
      wr_pending_q <= 1'b0;
      wr_beat_q    <= '0;
    end else begin
      rd_valid_q <= 1'b0;

      // Read response: one beat after READ_LATENCY cycles.
      if (rd_pending_q) begin
        if (rd_delay_q == 16'd0) begin
          rd_data_q    <= mem[rd_beat_q];
          rd_valid_q   <= 1'b1;
          rd_pending_q <= 1'b0;
        end else begin
          rd_delay_q <= rd_delay_q - 16'd1;
        end
      end

      if (rd_cmd_fire) begin
        rd_pending_q <= 1'b1;
        rd_beat_q    <= cmd_beat;
        rd_delay_q   <= READ_LATENCY[15:0];
      end

      // Write command and data are independent one-deep handshakes.
      if (wr_cmd_fire) begin
        wr_pending_q <= 1'b1;
        wr_beat_q    <= cmd_beat;
      end

      if (wr_data_en && wr_data_rdy) begin
        for (b = 0; b < 32; b = b + 1) begin
          if (!wr_data_mask[b])
            mem[wr_pending_q ? wr_beat_q : cmd_beat][b*8 +: 8]
                <= wr_data[b*8 +: 8];
        end
        wr_pending_q <= 1'b0;
      end

      // A command and its data in the same cycle are consumed immediately.
      if (wr_cmd_fire && wr_data_en && wr_data_rdy)
        wr_pending_q <= 1'b0;
    end
  end

  // Keep the refresh/burst inputs referenced.  The IP auto-refreshes when
  // USER_REFRESH=OFF, which is the reference configuration.
  logic unused;
  assign unused = sr_req ^ ref_req ^ burst ^ wr_data_end;
endmodule

`endif  // BESM6_DDR3_APP_MODEL_SV
