// besm6_media_dpi - hybrid media service shim backed by the full C++ model.
//
// This module has the same port surface as besm6_media so besm6_xc_wrapper can
// select it with `BESM6_HYBRID_MEDIA`.  The C++ model lives in hybrid/vendor/
// (copied from the standalone b6-rtl-ee-media-cpp worktree) and is called
// through the DPI-C adapter in hybrid/media_dpi.cpp.
//
// The shim owns the service handshake and guest memory coherence.  A service is
// not cycle-accurate: it uploads the control word, asks the adapter for the
// data ranges the model will read, uploads only those ranges through the
// regular mem_* port, calls the model synchronously, writes back only changed
// words, then drains E71 terminal bytes.  This is exact for final
// state/memory/output without a 32768-word copy per service.
//
// The RTL besm6_media on Icarus remains the signoff reference.  This hybrid
// path is a speed harness, not media signoff.
`ifndef BESM6_MEDIA_DPI_SV
`define BESM6_MEDIA_DPI_SV

// The wrapper binds the optional E71 print-flush ports when this macro is
// visible.  The shim holds print_flush_req_o while waiting for the E64 print
// service before an E71 flags == 4 terminal write, matching C# ordering.
`define BESM6_MEDIA_PRINT_FLUSH

module besm6_media_dpi #(
  parameter int VOLUME_SLOTS = 3,
  parameter int MEDIA_ADDR_W = 21
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        start_i,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [14:0] m14_i,

  input  logic [224:0] m_flat_i = 225'd0,

  output logic        busy_o,
  output logic        done_o,
  output logic [47:0] a_o,
  output logic        a_we_o,
  output logic [47:0] y_o,
  output logic        y_we_o,
  output logic [5:0]  r_o,
  output logic        r_we_o,
  output logic [14:0] m14_o,
  output logic        m14_we_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,

  output logic [7:0]  char_o,
  output logic        char_we_o,

  output logic        print_flush_req_o,
  input  logic        print_flush_ack_i = 1'b1,

  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,

  // External media image memory.  The full model owns its dense images in C++;
  // this shim never issues a request on the RTL media-memory port.
  output logic        mem_rd_req_o,
  output logic [MEDIA_ADDR_W-1:0] mem_rd_addr_o,
  input  logic        mem_rd_ready_i = 1'b0,
  input  logic [47:0] mem_rd_rdata_i = 48'd0,
  input  logic        mem_rd_error_i = 1'b0,
  output logic        mem_wr_req_o,
  output logic [MEDIA_ADDR_W-1:0] mem_wr_addr_o,
  output logic [47:0] mem_wr_wdata_o,
  input  logic        mem_wr_ready_i = 1'b0,
  input  logic        mem_wr_error_i = 1'b0,

  input  logic        media_config_we_i,
  input  logic [5:0]  media_unit_i,
  input  logic [47:0] media_tape_id_i,
  input  logic        media_present_i,
  input  logic        media_writable_i,

  output logic        volume_query_req_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] volume_query_index_o,
  input  logic        volume_query_ack_i = 1'b0,
  input  logic [47:0] volume_query_id_i = 48'd0,
  input  logic        volume_query_present_i = 1'b0,
  input  logic        volume_query_writable_i = 1'b0,

  output logic        file_req_o,
  output logic [1:0]  file_op_o,
  output logic [47:0] file_disc_o,
  output logic [47:0] file_name_o,
  output logic [5:0]  file_unit_o,
  output logic [28:0] file_index_o,
  output logic [13:0] file_zones_o,
  output logic        file_write_o,
  input  logic        file_ack_i = 1'b0,
  input  logic [28:0] file_offset_i = 29'd0,
  input  logic [5:0]  file_error_i = 6'd0,
  input  logic [$clog2(VOLUME_SLOTS)-1:0] file_slot_i = 2'd0,
  input  logic        file_slot_valid_i = 1'b0,
  input  logic [8:0]  file_slot_zones_i = 9'd288,

  output logic [$clog2(VOLUME_SLOTS)-1:0] volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,

  output logic        release_pulse_o,
  output logic [47:0] release_mask_o,

  output logic        attach_pulse_o,
  output logic [47:0] attach_mask_o,
  output logic [5:0]  attach_unit_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] attach_slot_o,
  output logic        attach_writable_o,
  output logic [1:0]  attach_kind_o,
  output logic        attach_zero_o,

  input  logic [5:0]  media_probe_unit_i = 6'd24,
  output logic        media_probe_valid_o,
  output logic        media_probe_writable_o,
  output logic        media_probe_findable_o,
  output logic        media_probe_zero_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] media_probe_slot_o,
  output logic [8:0]  media_probe_zones_o,
  output logic [47:0] media_probe_tape_id_o,
  output logic [31:0] media_valid_mask_o,
  output logic [31:0] media_writable_mask_o,
  output logic [31:0] media_findable_mask_o,
  output logic [VOLUME_SLOTS-1:0] media_slot_owned_mask_o
);

  // -------------------------------------------------------------------------
  // DPI-C adapter API (hybrid/media_dpi.h).
  // -------------------------------------------------------------------------
  import "DPI-C" function void besm6_media_dpi_reset();
  import "DPI-C" function void besm6_media_dpi_set_m(
    input int idx, input int value);
  import "DPI-C" function void besm6_media_dpi_guest_begin();
  import "DPI-C" function void besm6_media_dpi_guest_write(
    input int addr, input longint word);
  import "DPI-C" function int besm6_media_dpi_service(
    input int opcode, input int ea, input longint a, input int r,
    output longint a_out, output int a_we, output int halt,
    output int trap, output int unsupported);
  import "DPI-C" function int besm6_media_dpi_dirty_count();
  import "DPI-C" function int besm6_media_dpi_dirty_addr(input int index);
  import "DPI-C" function longint besm6_media_dpi_dirty_word(input int index);
  import "DPI-C" function int besm6_media_dpi_plan(
    input int opcode, input int ea, input longint a);
  import "DPI-C" function int besm6_media_dpi_plan_count();
  import "DPI-C" function int besm6_media_dpi_plan_addr(input int index);
  import "DPI-C" function int besm6_media_dpi_plan_len(input int index);
  import "DPI-C" function int besm6_media_dpi_take_char();
  import "DPI-C" function int besm6_media_dpi_e71_flags(input int ea);
  import "DPI-C" function int besm6_media_dpi_input_enabled();
  import "DPI-C" function int besm6_media_dpi_input_ready();

  localparam int STATUS_DONE        = 0;
  localparam int STATUS_TRAP        = 1;
  localparam int STATUS_UNSUPPORTED = 2;

  localparam logic [3:0] S_IDLE        = 4'd0;
  localparam logic [3:0] S_PRE_UPLOAD  = 4'd1;
  localparam logic [3:0] S_PLAN        = 4'd2;
  localparam logic [3:0] S_RANGE       = 4'd3;
  localparam logic [3:0] S_FLUSH       = 4'd4;
  localparam logic [3:0] S_SERVICE     = 4'd5;
  localparam logic [3:0] S_DOWNLOAD    = 4'd6;
  localparam logic [3:0] S_CHAR        = 4'd7;
  localparam logic [3:0] S_RESULT      = 4'd8;
  localparam logic [3:0] S_DONE        = 4'd9;
  localparam logic [3:0] S_FLUSH_CHECK = 4'd10;
  localparam logic [3:0] S_IN_WAIT     = 4'd11;

  logic [3:0]  state_q;
  logic        busy_q;
  logic        done_q;
  logic        trap_q;
  logic        unsup_q;
  logic [47:0] a_q;
  logic        a_we_q;
  logic [5:0]  r_q;
  logic        r_we_q;
  logic [14:0] m14_q;
  logic        m14_we_q;
  logic        halt_q;
  logic [7:0]  char_q;
  logic        char_we_q;
  logic [6:0]  op_q;
  logic [14:0] ea_q;
  logic [47:0] a_in_q;
  logic [15:0] pre_count_q;
  logic [14:0] pre_addr_q;
  logic [7:0]  plan_count_q;
  logic [7:0]  plan_idx_q;
  logic [14:0] range_addr_q;
  logic [15:0] range_left_q;
  logic [15:0] dirty_count_q;
  logic [15:0] dirty_idx_q;
  logic [14:0] wr_addr_q;
  logic [47:0] wr_data_q;
  logic        res_done_q;
  logic        res_trap_q;
  logic        res_unsup_q;
  logic        res_a_we_q;
  logic        res_halt_q;
  logic [15:0] flush_timeout_q;
  logic        flush_input_q;  // S_FLUSH is for an E71 flags==6 input, not flags==4 output

  assign busy_o        = busy_q;
  assign done_o        = done_q;
  assign a_o           = a_q;
  assign a_we_o        = a_we_q;
  assign y_o           = 48'd0;
  assign y_we_o        = 1'b0;
  assign r_o           = r_q;
  assign r_we_o        = r_we_q;
  assign m14_o         = m14_q;
  assign m14_we_o      = m14_we_q;
  assign halt_o        = halt_q;
  assign trap_o        = trap_q;
  assign unsupported_o = unsup_q;

  assign char_o        = char_q;
  assign char_we_o     = char_we_q;
  assign print_flush_req_o = (state_q == S_FLUSH);

  // Guest service memory: upload reads, dirty download writes.
  always_comb begin
    mem_req_o   = 1'b0;
    mem_write_o = 1'b0;
    mem_addr_o  = 15'd0;
    mem_wdata_o = 48'd0;
    if (state_q == S_PRE_UPLOAD) begin
      mem_req_o  = 1'b1;
      mem_addr_o = pre_addr_q;
    end else if (state_q == S_RANGE) begin
      mem_req_o  = 1'b1;
      mem_addr_o = range_addr_q;
    end else if (state_q == S_DOWNLOAD) begin
      mem_req_o   = 1'b1;
      mem_write_o = 1'b1;
      mem_addr_o  = wr_addr_q;
      mem_wdata_o = wr_data_q;
    end
  end

  // External media image port is not used; the C++ model owns the images.
  assign mem_rd_req_o   = 1'b0;
  assign mem_rd_addr_o  = '0;
  assign mem_wr_req_o   = 1'b0;
  assign mem_wr_addr_o  = '0;
  assign mem_wr_wdata_o = 48'd0;

  // No catalog, file, attachment or probe model in the shim; the harness
  // configures the C++ model through the DPI config functions instead.
  assign volume_query_req_o   = 1'b0;
  assign volume_query_index_o = '0;
  assign volume_attach_index_o    = '0;
  assign volume_attach_unit_o     = 6'd0;
  assign volume_attach_writable_o = 1'b0;
  assign release_pulse_o = 1'b0;
  assign release_mask_o  = 48'd0;
  assign attach_pulse_o  = 1'b0;
  assign attach_mask_o   = 48'd0;
  assign attach_unit_o   = 6'd0;
  assign attach_slot_o   = '0;
  assign attach_writable_o = 1'b0;
  assign attach_kind_o   = 2'd0;
  assign attach_zero_o   = 1'b0;
  assign file_req_o      = 1'b0;
  assign file_op_o       = 2'd0;
  assign file_disc_o     = 48'd0;
  assign file_name_o     = 48'd0;
  assign file_unit_o     = 6'd0;
  assign file_index_o    = 29'd0;
  assign file_zones_o    = 14'd0;
  assign file_write_o    = 1'b0;
  assign media_probe_valid_o    = 1'b0;
  assign media_probe_writable_o = 1'b0;
  assign media_probe_findable_o = 1'b0;
  assign media_probe_zero_o     = 1'b0;
  assign media_probe_slot_o     = '0;
  assign media_probe_zones_o    = 9'd0;
  assign media_probe_tape_id_o  = 48'd0;
  assign media_valid_mask_o     = 32'd0;
  assign media_writable_mask_o  = 32'd0;
  assign media_findable_mask_o  = 32'd0;
  assign media_slot_owned_mask_o = '0;

  initial besm6_media_dpi_reset();

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q       <= S_IDLE;
      busy_q        <= 1'b0;
      done_q        <= 1'b0;
      trap_q        <= 1'b0;
      unsup_q       <= 1'b0;
      a_q           <= 48'd0;
      a_we_q        <= 1'b0;
      r_q           <= 6'd0;
      r_we_q        <= 1'b0;
      m14_q         <= 15'd0;
      m14_we_q      <= 1'b0;
      halt_q        <= 1'b0;
      char_q        <= 8'd0;
      char_we_q     <= 1'b0;
      op_q          <= 7'd0;
      ea_q          <= 15'd0;
      a_in_q        <= 48'd0;
      pre_count_q   <= 16'd0;
      pre_addr_q    <= 15'd0;
      plan_count_q  <= 8'd0;
      plan_idx_q    <= 8'd0;
      range_addr_q  <= 15'd0;
      range_left_q  <= 16'd0;
      dirty_count_q <= 16'd0;
      dirty_idx_q   <= 16'd0;
      wr_addr_q     <= 15'd0;
      wr_data_q     <= 48'd0;
      res_done_q    <= 1'b0;
      res_trap_q    <= 1'b0;
      res_unsup_q   <= 1'b0;
      res_a_we_q    <= 1'b0;
      res_halt_q    <= 1'b0;
      flush_timeout_q <= 16'd0;
      flush_input_q <= 1'b0;
      besm6_media_dpi_reset();
    end else if (clear_i) begin
      state_q       <= S_IDLE;
      busy_q        <= 1'b0;
      done_q        <= 1'b0;
      trap_q        <= 1'b0;
      unsup_q       <= 1'b0;
      a_q           <= 48'd0;
      a_we_q        <= 1'b0;
      r_q           <= 6'd0;
      r_we_q        <= 1'b0;
      m14_q         <= 15'd0;
      m14_we_q      <= 1'b0;
      halt_q        <= 1'b0;
      char_q        <= 8'd0;
      char_we_q     <= 1'b0;
      pre_count_q   <= 16'd0;
      pre_addr_q    <= 15'd0;
      plan_count_q  <= 8'd0;
      plan_idx_q    <= 8'd0;
      range_addr_q  <= 15'd0;
      range_left_q  <= 16'd0;
      dirty_count_q <= 16'd0;
      dirty_idx_q   <= 16'd0;
      wr_addr_q     <= 15'd0;
      wr_data_q     <= 48'd0;
      res_done_q    <= 1'b0;
      res_trap_q    <= 1'b0;
      res_unsup_q   <= 1'b0;
      res_a_we_q    <= 1'b0;
      res_halt_q    <= 1'b0;
      flush_timeout_q <= 16'd0;
      flush_input_q <= 1'b0;
      besm6_media_dpi_reset();
    end else begin
      done_q    <= 1'b0;
      trap_q    <= 1'b0;
      unsup_q   <= 1'b0;
      a_we_q    <= 1'b0;
      r_we_q    <= 1'b0;
      m14_we_q  <= 1'b0;
      char_we_q <= 1'b0;
      char_q    <= 8'd0;

      case (state_q)
        S_IDLE: begin
          if (start_i) begin
            busy_q  <= 1'b1;
            op_q    <= opcode_i;
            ea_q    <= ea_i;
            a_in_q  <= a_i;
            besm6_media_dpi_set_m(1,  int'(m_flat_i[0   +: 15]));
            besm6_media_dpi_set_m(2,  int'(m_flat_i[15  +: 15]));
            besm6_media_dpi_set_m(3,  int'(m_flat_i[30  +: 15]));
            besm6_media_dpi_set_m(4,  int'(m_flat_i[45  +: 15]));
            besm6_media_dpi_set_m(5,  int'(m_flat_i[60  +: 15]));
            besm6_media_dpi_set_m(6,  int'(m_flat_i[75  +: 15]));
            besm6_media_dpi_set_m(7,  int'(m_flat_i[90  +: 15]));
            besm6_media_dpi_set_m(8,  int'(m_flat_i[105 +: 15]));
            besm6_media_dpi_set_m(9,  int'(m_flat_i[120 +: 15]));
            besm6_media_dpi_set_m(10, int'(m_flat_i[135 +: 15]));
            besm6_media_dpi_set_m(11, int'(m_flat_i[150 +: 15]));
            besm6_media_dpi_set_m(12, int'(m_flat_i[165 +: 15]));
            besm6_media_dpi_set_m(13, int'(m_flat_i[180 +: 15]));
            besm6_media_dpi_set_m(14, int'(m_flat_i[195 +: 15]));
            besm6_media_dpi_set_m(15, int'(m_flat_i[210 +: 15]));
            besm6_media_dpi_guest_begin();
            // Only the control word is needed before planning; the adapter
            // computes the data ranges from it.  *57 ASSIGN/RELEASE/FIND do
            // not read guest memory and skip both uploads.
            pre_addr_q <= ea_i;
            if (opcode_i == 7'd57) begin
              pre_count_q <= 16'd1;
              state_q     <= S_PRE_UPLOAD;
            end else if (opcode_i == 7'd56 && ea_i != 15'd0) begin
              pre_count_q <= 16'd1;
              state_q     <= S_PRE_UPLOAD;
            end else begin
              pre_count_q <= 16'd0;
              state_q     <= S_PLAN;
            end
          end
        end

        S_PRE_UPLOAD: begin
          if (mem_ready_i) begin
            besm6_media_dpi_guest_write(int'(pre_addr_q),
                                        longint'(mem_rdata_i));
            state_q <= S_PLAN;
          end
        end

        S_PLAN: begin
          int n;
          n = besm6_media_dpi_plan(int'(op_q), int'(ea_q), longint'(a_in_q));
          plan_count_q <= 8'(n);
          plan_idx_q   <= 8'd0;
          if (n > 0) begin
            range_addr_q <= 15'(besm6_media_dpi_plan_addr(0));
            range_left_q <= 16'(besm6_media_dpi_plan_len(0));
            state_q      <= S_RANGE;
          end else begin
            state_q <= S_FLUSH_CHECK;
          end
        end

        S_RANGE: begin
          if (mem_ready_i) begin
            besm6_media_dpi_guest_write(int'(range_addr_q),
                                        longint'(mem_rdata_i));
            if (range_left_q <= 16'd1) begin
              if (plan_idx_q + 8'd1 >= plan_count_q) begin
                state_q <= S_FLUSH_CHECK;
              end else begin
                plan_idx_q   <= plan_idx_q + 8'd1;
                range_addr_q <= 15'(besm6_media_dpi_plan_addr(
                                   int'(plan_idx_q) + 1));
                range_left_q <= 16'(besm6_media_dpi_plan_len(
                                   int'(plan_idx_q) + 1));
              end
            end else begin
              range_addr_q <= (range_addr_q + 15'd1) & 15'h7FFF;
              range_left_q <= range_left_q - 16'd1;
            end
          end
        end

        S_FLUSH_CHECK: begin
          if (op_q == 7'd57) begin
            if (besm6_media_dpi_e71_flags(int'(ea_q)) == 4) begin
              flush_input_q  <= 1'b0;
              flush_timeout_q <= 16'd0;
              state_q <= S_FLUSH;
            end else if (besm6_media_dpi_e71_flags(int'(ea_q)) == 6 &&
                         besm6_media_dpi_input_enabled() != 0) begin
              // C# also calls _finishPrint() for flags==6.  Flush first, then
              // wait for a host line without ever blocking eval().
              flush_input_q  <= 1'b1;
              flush_timeout_q <= 16'd0;
              state_q <= S_FLUSH;
            end else begin
              flush_input_q <= 1'b0;
              state_q <= S_SERVICE;
            end
          end else begin
            flush_input_q <= 1'b0;
            state_q <= S_SERVICE;
          end
        end

        S_FLUSH: begin
          if (print_flush_ack_i) begin
            if (flush_input_q)
              state_q <= S_IN_WAIT;
            else
              state_q <= S_SERVICE;
            flush_input_q <= 1'b0;
          end else if (flush_timeout_q == 16'hFFFF) begin
            // Bounded wait: never hang on a missing E64Finish.
            res_done_q  <= 1'b0;
            res_trap_q  <= 1'b1;
            res_unsup_q <= 1'b0;
            res_a_we_q  <= 1'b0;
            res_halt_q  <= 1'b0;
            flush_input_q <= 1'b0;
            state_q     <= S_RESULT;
          end else begin
            flush_timeout_q <= flush_timeout_q + 16'd1;
          end
        end

        S_IN_WAIT: begin
          // Non-blocking: busy_o stays high and eval() continues; the host
          // queues a whole line and input_ready() then releases the service.
          if (besm6_media_dpi_input_ready() != 0)
            state_q <= S_SERVICE;
        end

        S_SERVICE: begin
          int     status;
          longint res_a;
          int     res_aw;
          int     res_halt;
          int     res_trap;
          int     res_unsup;
          int     ndirty;
          status = besm6_media_dpi_service(
            int'(op_q), int'(ea_q), longint'(a_in_q), int'(r_i),
            res_a, res_aw, res_halt, res_trap, res_unsup);
          a_q         <= 48'(res_a);
          res_a_we_q  <= (res_aw != 0);
          res_halt_q  <= (res_halt != 0);
          res_done_q  <= (status == STATUS_DONE);
          res_trap_q  <= (status == STATUS_TRAP) ||
                         (status == STATUS_UNSUPPORTED);
          res_unsup_q <= (status == STATUS_UNSUPPORTED);
          ndirty = besm6_media_dpi_dirty_count();
          dirty_count_q <= 16'(ndirty);
          if (ndirty > 0) begin
            dirty_idx_q <= 16'd0;
            wr_addr_q   <= 15'(besm6_media_dpi_dirty_addr(0));
            wr_data_q   <= 48'(besm6_media_dpi_dirty_word(0));
            state_q     <= S_DOWNLOAD;
          end else begin
            state_q <= S_CHAR;
          end
        end

        S_DOWNLOAD: begin
          if (mem_ready_i) begin
            if (dirty_idx_q + 16'd1 >= dirty_count_q) begin
              state_q <= S_CHAR;
            end else begin
              dirty_idx_q <= dirty_idx_q + 16'd1;
              wr_addr_q   <= 15'(besm6_media_dpi_dirty_addr(
                                 int'(dirty_idx_q) + 1));
              wr_data_q   <= 48'(besm6_media_dpi_dirty_word(
                                 int'(dirty_idx_q) + 1));
            end
          end
        end

        S_CHAR: begin
          int c;
          c = besm6_media_dpi_take_char();
          if (c >= 0) begin
            char_q    <= 8'(c);
            char_we_q <= 1'b1;
          end else begin
            state_q <= S_RESULT;
          end
        end

        S_RESULT: begin
          a_we_q   <= res_a_we_q && !res_trap_q;
          halt_q   <= res_halt_q;
          done_q   <= res_done_q;
          trap_q   <= res_trap_q;
          unsup_q  <= res_unsup_q;
          busy_q   <= 1'b0;
          state_q  <= S_DONE;
        end

        S_DONE: state_q <= S_IDLE;
        default: state_q <= S_IDLE;
      endcase
    end
  end

  // Keep intentionally unused inputs referenced so lint is quiet about stubs.
  wire unused = ^{print_flush_ack_i, mem_rd_ready_i, mem_rd_rdata_i,
                  mem_rd_error_i, mem_wr_ready_i, mem_wr_error_i,
                  media_config_we_i, media_unit_i, media_tape_id_i,
                  media_present_i, media_writable_i, volume_query_ack_i,
                  volume_query_id_i, volume_query_present_i,
                  volume_query_writable_i, file_ack_i, file_offset_i,
                  file_error_i, file_slot_i, file_slot_valid_i,
                  file_slot_zones_i, media_probe_unit_i};

endmodule

`endif  // BESM6_MEDIA_DPI_SV
