// Formal wrapper for the bootstrap loader pair besm6_boot_rom -> besm6_boot_copy.
//
// The ROM and the copy FSM are instantiated together because the interesting
// contract is the pair: a start pulse must produce exactly one 21-word copy
// walk (12 loader words at 1032..1043, 9 table words at 1536..1544), every
// service write must present the ROM word for the next address, and no word
// may be issued twice or skipped.
//
// The environment is free except:
//   * service_ready_i may stall for any number of cycles (no liveness);
//   * service_error_i is free, and an error must stop the walk with a sticky
//     error flag rather than advance the sequence.
// There is no assumption on start_i: it may pulse or stay high at any time.
//
// Reset is generated locally (same 4-bit counter pattern as the bus wrapper).
// clear_i is tied low; clear semantics are out of scope for this harness.
//
// The monitor `progress` counts copy_ready_o pulses, which is the copy FSM's
// own acknowledgement of one completed service write.  `seq_addr`/`seq_word`
// independently restate the documented image so the checks do not simply
// compare a signal with itself.
`default_nettype none
`ifndef BESM6_BOOT_COPY_FV_TOP_SV
`define BESM6_BOOT_COPY_FV_TOP_SV

module besm6_boot_copy_fv_top (
  input logic clk,

  input logic start_i,

  // Service-bus response stimulus.
  input logic        service_ready_i,
  input logic [47:0] service_rdata_i,
  input logic        service_error_i
);
  localparam logic [5:0] COPY_WORDS = 6'd21;
  localparam logic [14:0] LOADER_BASE = 15'd1032;
  localparam logic [14:0] TABLE_BASE  = 15'd1536;

  logic [3:0] reset_cnt;
  logic       rst;
  logic       past_valid;

  initial reset_cnt = 4'd0;
  always_ff @(posedge clk) begin
    if (reset_cnt != 4'd7)
      reset_cnt <= reset_cnt + 4'd1;
  end
  assign rst = (reset_cnt != 4'd7);

  always_ff @(posedge clk) begin
    past_valid <= !rst;
  end

  // ROM copy stream.
  logic        copy_start;
  logic        copy_busy;
  logic        copy_done;
  logic        copy_valid;
  logic [14:0] copy_addr;
  logic [47:0] copy_wdata;
  logic        copy_ready;

  // Copy FSM status and service master.
  logic        busy_o, done_o, error_o;
  logic        service_req_o, service_write_o;
  logic [23:0] service_addr_o;
  logic [47:0] service_wdata_o;
  logic [5:0]  service_be_o;
  logic [1:0]  service_size_o;

  besm6_boot_rom u_rom (
    .clk(clk), .rst(rst),
    .rd_req_i(1'b0), .rd_addr_i(15'd0), .rd_ready_o(),
    .rd_rdata_o(), .rd_hit_o(),
    .reset_k_o(), .reset_h_o(),
    .ov_addr_i(15'd0), .ov_rdata_o(), .ov_hit_o(),
    .copy_start_i(copy_start), .copy_busy_o(copy_busy),
    .copy_done_o(copy_done), .copy_valid_o(copy_valid),
    .copy_addr_o(copy_addr), .copy_wdata_o(copy_wdata),
    .copy_ready_i(copy_ready)
  );

  besm6_boot_copy u_copy (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .start_i(start_i), .busy_o(busy_o), .done_o(done_o), .error_o(error_o),
    .copy_start_o(copy_start), .copy_busy_i(copy_busy),
    .copy_done_i(copy_done), .copy_valid_i(copy_valid),
    .copy_addr_i(copy_addr), .copy_wdata_i(copy_wdata),
    .copy_ready_o(copy_ready),
    .service_req_o(service_req_o), .service_write_o(service_write_o),
    .service_addr_o(service_addr_o), .service_wdata_o(service_wdata_o),
    .service_be_o(service_be_o), .service_size_o(service_size_o),
    .service_ready_i(service_ready_i), .service_rdata_i(service_rdata_i),
    .service_error_i(service_error_i)
  );

  // ---------------------------------------------------------------------
  // Independent expected-image model for the monitor.
  // ---------------------------------------------------------------------
  function automatic logic [14:0] seq_addr(input logic [5:0] n);
    if (n < 6'd12)
      seq_addr = LOADER_BASE + {9'd0, n[4:0]};
    else
      seq_addr = TABLE_BASE + ({9'd0, n[4:0]} - 15'd12);
  endfunction

  function automatic logic [47:0] seq_word(input logic [5:0] n);
    begin
      case (n)
        6'd0:  seq_word = 48'h1A7FFB038602;
        6'd1:  seq_word = 48'h0080FF000608;
        6'd2:  seq_word = 48'h0080F3000040;
        6'd3:  seq_word = 48'hFA5701090000;
        6'd4:  seq_word = 48'h138608090000;
        6'd5:  seq_word = 48'h1F840C02200F;
        6'd6:  seq_word = 48'h0001CE0381CF;
        6'd7:  seq_word = 48'h00800F02000E;
        6'd8:  seq_word = 48'hE0000200B601;
        6'd9:  seq_word = 48'h00000F008600;
        6'd10: seq_word = 48'hE00000DA03BB;
        6'd11: seq_word = 48'hFC0000090000;
        6'd12: seq_word = 48'hA6EC35D2386C;
        6'd13: seq_word = 48'h000000000008;
        6'd14: seq_word = 48'h80C000011081;
        6'd15: seq_word = 48'h000000010000;
        6'd16: seq_word = 48'h00C000011007;
        6'd17: seq_word = 48'h000000011000;
        6'd18: seq_word = 48'h00C000011008;
        6'd19: seq_word = 48'h000000011001;
        6'd20: seq_word = 48'h00C00001101D;
        default: seq_word = 48'd0;
      endcase
    end
  endfunction

  logic [5:0] progress;

  always_ff @(posedge clk) begin
    if (rst)
      progress <= 6'd0;
    else if (start_i && !busy_o && !error_o)
      // A start accepted from IDLE/DONE restarts the walk.  A start from
      // ERROR retries the word where the ROM stopped; the ROM stays busy and
      // keeps its index, so the monitor must not rewind.
      progress <= 6'd0;
    else if (copy_ready && (progress != COPY_WORDS))
      progress <= progress + 6'd1;
  end

  // ---------------------------------------------------------------------
  // Properties.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (rst) begin
      // past_valid is already cleared by the generator above.
    end else begin
      if (past_valid) begin
        // Status consistency.
        assert (!(busy_o && done_o));
        assert (!(busy_o && error_o));
        assert (!(done_o && error_o));
        assert (!busy_o || (!done_o && !error_o));

        // A start pulse becomes exactly one copy_start_o pulse; it cannot
        // restart a walk that is already in progress.
        assert (!copy_start || (busy_o && !service_req_o));
        if ($past(copy_start))
          assert (!copy_start);
        if ($past(busy_o))
          assert (busy_o || done_o || error_o);

        // Service request contract.
        assert (!service_req_o || service_write_o);
        assert (!service_req_o || (service_be_o == 6'h3F));
        assert (!service_req_o || (service_size_o == 2'b00));
        assert (!service_req_o || (service_addr_o[23:15] == 9'd0));

        // Request held and payload stable until the service accepts it.
        if ($past(service_req_o) && !$past(service_ready_i)) begin
          assert (service_req_o);
          assert (service_addr_o  == $past(service_addr_o));
          assert (service_wdata_o == $past(service_wdata_o));
          assert (service_write_o == $past(service_write_o));
          assert (service_be_o    == $past(service_be_o));
          assert (service_size_o  == $past(service_size_o));
        end

        // One outstanding request, and the next request only after a
        // completion (the FSM always visits WAIT in between).
        if ($past(service_req_o && service_ready_i && !service_error_i))
          assert (!service_req_o);
        if ($past(service_req_o && service_ready_i && service_error_i))
          assert (!service_req_o && error_o);
        if ($past(copy_ready))
          assert (!copy_ready);

        // Overlay/copy handshake: the ROM may only advance on a successful
        // service cycle; copy_ready_o is gated by service_ready and no error.
        assert (!copy_ready ||
                (service_req_o && service_ready_i && !service_error_i));
        if (copy_ready)
          assert (progress < COPY_WORDS);

        // Sequence and data integrity: the next request is always the ROM
        // word for the current progress position.
        if (service_req_o) begin
          assert (progress < COPY_WORDS);
          assert (service_addr_o == seq_addr(progress));
          assert (service_wdata_o == seq_word(progress));
        end

        // Terminal flags.
        assert (!done_o || ((progress == COPY_WORDS) && !busy_o && !error_o));
        assert (!done_o || !error_o);
        if ($past(done_o) && !$past(start_i))
          assert (done_o);
        if ($past(error_o) && !$past(start_i))
          assert (error_o);
        if ($past(start_i && !busy_o))
          assert (!done_o && !error_o);
      end

      // Covers: the assumption set is satisfiable and the interesting bins
      // are reachable.
      cover (start_i && !busy_o);
      cover (copy_start);
      cover (service_req_o && !service_ready_i);
      cover (service_req_o && service_ready_i);
      cover (copy_ready);
      cover (service_req_o && (service_addr_o == 15'd1032));
      cover (service_req_o && (service_addr_o == 15'd1043));
      cover (service_req_o && (service_addr_o == 15'd1536));
      cover (service_req_o && (service_addr_o == 15'd1544));
      cover (done_o);
      cover (done_o && (progress == COPY_WORDS));
      cover (error_o);
    end
  end
endmodule

`endif  // BESM6_BOOT_COPY_FV_TOP_SV
`default_nettype wire
