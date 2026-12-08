// Gowin DDR3 48-bit-word adapter and integration seam for the BESM-6 Tang
// Mega 138K profile.
//
// The SOM carries 1 GB of DDR3 (2 x x16, 32-bit DQ) behind the Gowin DDR3
// Memory Interface IP.  The IP user interface moves one 256-bit beat per BL8
// command at a 1:4 clock ratio (400 MHz memory_clk, 100 MHz clk_out); its
// address is in 32-bit DQ-word units and one BL8 command spans eight address
// units (32 bytes).  This file adapts the SoC's single 48-bit word port to
// that interface.
//
// Address map (8-byte slots, four BESM words per 256-bit beat):
//
//   word w  -> byte offset w*8 in a 1 MiB region (128K words)
//   beat    = w[ADDR_W-1:2]                (32768 beats for 128K words)
//   slot    = w[1:0]                       (one of four 64-bit lanes)
//   app_addr= BASE_ADDR + beat*8           (32-bit DQ-word units)
//
// A lane carries 48 data bits in bytes [5:0] and two padding bytes [7:6].
// Writes use wr_data_mask (active high: 1 = byte masked / not written), so a
// single-word write never needs a read-modify-write and cannot disturb its
// three neighbours.  Padding bytes are masked.
//
// Read path: one beat cache entry (four words).  A read miss issues one BL8
// read command, caches the returned 32-byte beat and serves the following
// three words from the cache.  A write hit updates the cache and is written
// through with a byte mask; a write miss invalidates the cache.  Reads and
// writes are strictly serialized, which matches the SoC memory controller's
// single-port request/hold-until-ready contract.
//
// Timing: ready_o is a one-cycle completion pulse.  A cache hit completes one
// cycle after the request; a read miss adds the IP command handshake and the
// DRAM/controller read latency (variable in hardware, tens of cycles).  A
// write completes when both cmd_en/cmd_ready and wr_data_en/wr_data_rdy have
// fired, i.e. the command and data are accepted by the IP FIFOs.  The SoC
// holds req_i, addr_i and wdata_i until ready_o, so no assumption about a
// fixed latency is made here.
//
// Default build: this module is deliberately fail-closed.  ready_o never
// asserts and error_o reports a request, so a 128K DDR3 build cannot silently
// alias on-chip memory.  The adapter itself is always compiled; the
// simulation body is selected with BESM6_GOWIN_DDR3 and a behavioral model of
// the IP app interface (sv/tb/besm6_ddr3_app_model.sv).  A production build
// must replace the model instance with the generated
// DDR3_Memory_Interface_Top and its PLL/clock/reset wiring; see
// docs/ddr3-integration.md.  Do not instantiate an inferred 131072 x 48 array
// here: it would exceed the 6.12 Mb B-SRAM budget and defeat the profile split.
`ifndef BESM6_GOWIN_DDR3_WORD_BRIDGE_SV
`define BESM6_GOWIN_DDR3_WORD_BRIDGE_SV

// ---------------------------------------------------------------------------
// 48-bit word <-> 256-bit Gowin app-interface beat adapter.
// ---------------------------------------------------------------------------
module besm6_gowin_ddr3_word_adapter #(
  parameter int          WORDS     = 131072,
  parameter int          ADDR_W    = 17,
  // First BL8 beat of the region, in Gowin app-interface address units
  // (one unit = 32 bits).  Must be a multiple of 8 (32-byte alignment).
  parameter logic [28:0] BASE_ADDR = 29'd0
) (
  input  logic               clk,
  input  logic               rst,

  // SoC 48-bit word port.  req_i, addr_i and wdata_i are held until ready_o.
  input  logic               req_i,
  input  logic               write_i,
  input  logic [ADDR_W-1:0]  addr_i,
  input  logic [47:0]        wdata_i,
  output logic               ready_o,
  output logic [47:0]        rdata_o,
  output logic               error_o,

  // Gowin DDR3 Memory Interface user/app interface.
  output logic [2:0]         app_cmd,
  output logic               app_cmd_en,
  output logic [28:0]        app_addr,
  output logic [255:0]       app_wr_data,
  output logic               app_wr_data_en,
  output logic               app_wr_data_end,
  output logic [31:0]        app_wr_data_mask,
  input  logic               app_cmd_ready,
  input  logic               app_wr_data_rdy,
  input  logic [255:0]       app_rd_data,
  input  logic               app_rd_data_valid,
  input  logic               app_rd_data_end,
  input  logic               init_calib_complete
);
  localparam int BEAT_INDEX_W = (ADDR_W > 2) ? (ADDR_W - 2) : 1;
  localparam int APP_ADDR_W   = 29;

  // One BL8 burst is eight 32-bit DQ words, i.e. four 64-bit lanes.

  typedef enum logic [2:0] {
    S_INIT,
    S_IDLE,
    S_RD_CMD,
    S_RD_WAIT,
    S_WR,
    S_DONE,
    S_HOLD
  } state_t;

  state_t state_q;

  logic                      ready_q;
  logic [47:0]               rdata_q;
  logic                      error_q;

  logic [BEAT_INDEX_W-1:0]   beat_q;
  logic [1:0]                slot_q;
  logic [APP_ADDR_W-1:0]     app_addr_q;
  logic [255:0]              wr_beat_q;
  logic [31:0]               wr_mask_q;
  logic                      cmd_sent_q;
  logic                      data_sent_q;

  logic                      cache_valid_q;
  logic [BEAT_INDEX_W-1:0]   cache_tag_q;
  logic [255:0]              cache_data_q;

  // Request decode.
  wire [BEAT_INDEX_W-1:0] req_beat = addr_i[ADDR_W-1:2];
  wire [1:0]              req_slot = addr_i[1:0];
  wire                    in_range = (addr_i < WORDS);
  wire [APP_ADDR_W-1:0]   req_beat_ext = 29'd0 | req_beat;
  wire [APP_ADDR_W-1:0]   req_app_addr =
      BASE_ADDR + (req_beat_ext << 3);

  // Lane placement and mask for a single-word write.  app_wr_data_mask is
  // active high in the Gowin IP: a 1 masks (does not write) that byte.
  logic [255:0] req_lane_beat;
  logic [31:0]  req_lane_mask;
  always_comb begin
    req_lane_beat = 256'd0;
    req_lane_mask = 32'hFFFF_FFFF;
    case (req_slot)
      2'd0: begin
        req_lane_beat[47:0]  = wdata_i;
        req_lane_mask[5:0]   = 6'd0;
      end
      2'd1: begin
        req_lane_beat[111:64] = wdata_i;
        req_lane_mask[13:8]   = 6'd0;
      end
      2'd2: begin
        req_lane_beat[175:128] = wdata_i;
        req_lane_mask[21:16]   = 6'd0;
      end
      default: begin
        req_lane_beat[239:192] = wdata_i;
        req_lane_mask[29:24]   = 6'd0;
      end
    endcase
  end

  // Cache update for a write hit: replace only the addressed 64-bit lane and
  // clear its two padding bytes.
  logic [255:0] cache_next;
  always_comb begin
    cache_next = cache_data_q;
    case (req_slot)
      2'd0: cache_next[63:0]   = {16'd0, wdata_i};
      2'd1: cache_next[127:64] = {16'd0, wdata_i};
      2'd2: cache_next[191:128] = {16'd0, wdata_i};
      default: cache_next[255:192] = {16'd0, wdata_i};
    endcase
  end

  function automatic logic [47:0] beat_word(
      input logic [255:0] beat,
      input logic [1:0]   slot
  );
    case (slot)
      2'd0: beat_word = beat[47:0];
      2'd1: beat_word = beat[111:64];
      2'd2: beat_word = beat[175:128];
      default: beat_word = beat[239:192];
    endcase
  endfunction

  wire [47:0] hit_word = beat_word(cache_data_q, req_slot);
  wire [47:0] rd_word  = beat_word(app_rd_data, slot_q);

  assign ready_o = ready_q;
  assign rdata_o = rdata_q;
  assign error_o = error_q;

  // App-interface command/data outputs are combinational functions of the
  // latched transaction and the FSM state.  They are sampled by the IP on
  // posedge clk.
  always_comb begin
    app_cmd          = 3'b001;
    app_cmd_en       = 1'b0;
    app_addr         = app_addr_q;
    app_wr_data      = wr_beat_q;
    app_wr_data_en   = 1'b0;
    app_wr_data_end  = 1'b0;
    app_wr_data_mask = wr_mask_q;
    case (state_q)
      S_RD_CMD: begin
        app_cmd    = 3'b001;      // read
        app_cmd_en = 1'b1;
      end
      S_WR: begin
        app_cmd         = 3'b000; // write
        app_cmd_en      = !cmd_sent_q;
        app_wr_data_en  = !data_sent_q;
        app_wr_data_end = !data_sent_q;
      end
      default: ;
    endcase
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q      <= S_INIT;
      ready_q      <= 1'b0;
      rdata_q      <= 48'd0;
      error_q      <= 1'b0;
      beat_q       <= '0;
      slot_q       <= 2'd0;
      app_addr_q   <= 29'd0;
      wr_beat_q    <= 256'd0;
      wr_mask_q    <= 32'd0;
      cmd_sent_q   <= 1'b0;
      data_sent_q  <= 1'b0;
      cache_valid_q <= 1'b0;
      cache_tag_q  <= '0;
      cache_data_q <= 256'd0;
    end else begin
      ready_q <= 1'b0;

      case (state_q)
        S_INIT: begin
          if (init_calib_complete)
            state_q <= S_IDLE;
        end

        S_IDLE: begin
          error_q <= 1'b0;
          if (req_i) begin
            beat_q <= req_beat;
            slot_q <= req_slot;

            if (!in_range) begin
              // Out-of-range word for a parameterised smaller instance.
              rdata_q <= 48'd0;
              error_q <= 1'b1;
              ready_q <= 1'b1;
              state_q <= S_DONE;
            end else if (!write_i && cache_valid_q &&
                         (cache_tag_q == req_beat)) begin
              rdata_q <= hit_word;
              ready_q <= 1'b1;
              state_q <= S_DONE;
            end else if (write_i) begin
              app_addr_q <= req_app_addr;
              wr_beat_q  <= req_lane_beat;
              wr_mask_q  <= req_lane_mask;
              if (cache_valid_q && (cache_tag_q == req_beat))
                cache_data_q <= cache_next;
              else
                cache_valid_q <= 1'b0;
              cmd_sent_q  <= 1'b0;
              data_sent_q <= 1'b0;
              state_q     <= S_WR;
            end else begin
              // Read miss: fetch the whole 32-byte beat.
              app_addr_q <= req_app_addr;
              cmd_sent_q <= 1'b0;
              state_q    <= S_RD_CMD;
            end
          end
        end

        S_RD_CMD: begin
          if (app_cmd_ready)
            state_q <= S_RD_WAIT;
        end

        S_RD_WAIT: begin
          if (app_rd_data_valid) begin
            cache_data_q  <= app_rd_data;
            cache_tag_q   <= beat_q;
            cache_valid_q <= 1'b1;
            rdata_q       <= rd_word;
            error_q       <= 1'b0;
            ready_q       <= 1'b1;
            state_q       <= S_DONE;
          end
        end

        S_WR: begin
          if (!cmd_sent_q && app_cmd_ready)
            cmd_sent_q <= 1'b1;
          if (!data_sent_q && app_wr_data_rdy)
            data_sent_q <= 1'b1;
          if ((cmd_sent_q || app_cmd_ready) &&
              (data_sent_q || app_wr_data_rdy)) begin
            error_q <= 1'b0;
            ready_q <= 1'b1;
            state_q <= S_DONE;
          end
        end

        S_DONE: begin
          // One-cycle completion pulse.  Wait for the SoC to drop req_i so a
          // held request cannot be completed twice.
          if (!req_i)
            state_q <= S_IDLE;
          else
            state_q <= S_HOLD;
        end

        S_HOLD: begin
          if (!req_i)
            state_q <= S_IDLE;
        end

        default: state_q <= S_INIT;
      endcase
    end
  end

  // Elaboration-time parameter checks (ignored by synthesis).
  initial begin
    if (BASE_ADDR % 8 != 0)
      $error("besm6_gowin_ddr3_word_adapter: BASE_ADDR must be 32-byte aligned");
    if (WORDS > (1 << ADDR_W))
      $error("besm6_gowin_ddr3_word_adapter: WORDS does not fit ADDR_W");
    if (ADDR_W < 2)
      $error("besm6_gowin_ddr3_word_adapter: ADDR_W must be at least 2");
  end
endmodule

// ---------------------------------------------------------------------------
// Board-facing bridge.  Default is fail-closed; BESM6_GOWIN_DDR3 selects the
// adapter plus the simulation-only behavioral app-interface model.
// ---------------------------------------------------------------------------
module besm6_gowin_ddr3_word_bridge #(
  parameter int WORDS  = 131072,
  parameter int ADDR_W = 17,
  // Simulation model knobs (ignored by the fail-closed default).
  parameter int MODEL_BEATS         = (WORDS + 3) / 4,
  parameter int MODEL_INIT_CYCLES   = 24,
  parameter int MODEL_READ_LATENCY  = 10,
  parameter int MODEL_BP            = 0,
  parameter logic [15:0] MODEL_BP_SEED = 16'hACE1
) (
  input  logic               clk,
  input  logic               rst,
  input  logic               req_i,
  input  logic               write_i,
  input  logic [ADDR_W-1:0]  addr_i,
  input  logic [47:0]        wdata_i,
  output logic               ready_o,
  output logic [47:0]        rdata_o,
  output logic               error_o,

  output logic [14:0]        ddr3_a,
  output logic [2:0]         ddr3_ba,
  output logic               ddr3_cas_n,
  output logic               ddr3_cke,
  output logic               ddr3_ck_p,
  output logic               ddr3_ck_n,
  output logic               ddr3_cs_n,
  output logic               ddr3_ras_n,
  output logic               ddr3_reset_n,
  output logic               ddr3_we_n,
  output logic               ddr3_odt,
  inout  wire  [31:0]        ddr3_dq,
  inout  wire  [3:0]         ddr3_dqs_p,
  inout  wire  [3:0]         ddr3_dqs_n,
  output logic [3:0]         ddr3_dm
);
`ifdef BESM6_GOWIN_DDR3
  // -------------------------------------------------------------------------
  // Simulation-only functional path: adapter + behavioral app-interface model.
  // Compile sv/tb/besm6_ddr3_app_model.sv together with this file and define
  // BESM6_GOWIN_DDR3.  Never define it in a synthesis/bitstream build.
  // -------------------------------------------------------------------------
  logic [2:0]   app_cmd;
  logic         app_cmd_en;
  logic [28:0]  app_addr;
  logic [255:0] app_wr_data;
  logic         app_wr_data_en;
  logic         app_wr_data_end;
  logic [31:0]  app_wr_data_mask;
  logic         app_cmd_ready;
  logic         app_wr_data_rdy;
  logic [255:0] app_rd_data;
  logic         app_rd_data_valid;
  logic         app_rd_data_end;
  logic         init_calib_complete;

  besm6_gowin_ddr3_word_adapter #(
    .WORDS(WORDS),
    .ADDR_W(ADDR_W)
  ) u_adapter (
    .clk(clk),
    .rst(rst),
    .req_i(req_i),
    .write_i(write_i),
    .addr_i(addr_i),
    .wdata_i(wdata_i),
    .ready_o(ready_o),
    .rdata_o(rdata_o),
    .error_o(error_o),
    .app_cmd(app_cmd),
    .app_cmd_en(app_cmd_en),
    .app_addr(app_addr),
    .app_wr_data(app_wr_data),
    .app_wr_data_en(app_wr_data_en),
    .app_wr_data_end(app_wr_data_end),
    .app_wr_data_mask(app_wr_data_mask),
    .app_cmd_ready(app_cmd_ready),
    .app_wr_data_rdy(app_wr_data_rdy),
    .app_rd_data(app_rd_data),
    .app_rd_data_valid(app_rd_data_valid),
    .app_rd_data_end(app_rd_data_end),
    .init_calib_complete(init_calib_complete)
  );

  besm6_ddr3_app_model #(
    .BEATS(MODEL_BEATS),
    .ADDR_W(29),
    .INIT_CYCLES(MODEL_INIT_CYCLES),
    .READ_LATENCY(MODEL_READ_LATENCY),
    .BP(MODEL_BP),
    .BP_SEED(MODEL_BP_SEED)
  ) u_model (
    .clk(clk),
    .rst(rst),
    .cmd(app_cmd),
    .cmd_en(app_cmd_en),
    .addr(app_addr),
    .wr_data(app_wr_data),
    .wr_data_en(app_wr_data_en),
    .wr_data_end(app_wr_data_end),
    .wr_data_mask(app_wr_data_mask),
    .rd_data(app_rd_data),
    .rd_data_valid(app_rd_data_valid),
    .rd_data_end(app_rd_data_end),
    .cmd_ready(app_cmd_ready),
    .wr_data_rdy(app_wr_data_rdy),
    .sr_req(1'b0),
    .ref_req(1'b0),
    .sr_ack(),
    .ref_ack(),
    .burst(1'b0),
    .init_calib_complete(init_calib_complete)
  );

  // No physical DDR3 pins are driven by the behavioral model.
  assign ddr3_a       = 15'd0;
  assign ddr3_ba      = 3'd0;
  assign ddr3_cas_n   = 1'b1;
  assign ddr3_cke     = 1'b0;
  assign ddr3_ck_p    = 1'b0;
  assign ddr3_ck_n    = 1'b1;
  assign ddr3_cs_n    = 1'b1;
  assign ddr3_ras_n   = 1'b1;
  assign ddr3_reset_n = 1'b0;
  assign ddr3_we_n    = 1'b1;
  assign ddr3_odt     = 1'b0;
  assign ddr3_dm      = 4'b0000;
`else
  // -------------------------------------------------------------------------
  // Fail-closed default: no backend, no silent aliasing.
  // -------------------------------------------------------------------------
  assign ready_o = 1'b0;
  assign rdata_o = 48'd0;
  assign error_o = req_i;

  assign ddr3_a       = 15'd0;
  assign ddr3_ba      = 3'd0;
  assign ddr3_cas_n   = 1'b1;
  assign ddr3_cke     = 1'b0;
  assign ddr3_ck_p    = 1'b0;
  assign ddr3_ck_n    = 1'b1;
  assign ddr3_cs_n    = 1'b1;
  assign ddr3_ras_n   = 1'b1;
  assign ddr3_reset_n = 1'b0;
  assign ddr3_we_n    = 1'b1;
  assign ddr3_odt     = 1'b0;
  assign ddr3_dm      = 4'b0000;

  // Keep unused inputs referenced without implying a controller.
  logic unused;
  assign unused = clk ^ rst ^ write_i ^ addr_i[0] ^ wdata_i[0];
`endif
endmodule

`endif  // BESM6_GOWIN_DDR3_WORD_BRIDGE_SV
