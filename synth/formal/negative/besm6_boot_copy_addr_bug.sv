// besm6_boot_copy -- copy the 21-word MONSYS bootstrap image into RAM.
//
// The constant image lives in besm6_boot_rom.  This block pulses its copy
// stream and turns each stable copy word into one service-bus write:
//
//   service_addr_o = {9'd0, copy_addr_i[14:0]}
//   service_wdata_o = copy_wdata_i
//   service_be_o = 6'h3F (whole 48-bit word)
//
// The copy stream holds valid/addr/wdata stable until copy_ready_i, so this
// block asserts copy_ready_i only on the service-ready cycle.  A write error
// stops the walk and latches error_o; done_o is sticky until the next start.
//
// This is a bootstrap helper, not a CPU or OS loader: it copies exactly the
// 12 loader words at 1032..1043 and the 9 table words at 1536..1544.
`ifndef BESM6_BOOT_COPY_SV
`define BESM6_BOOT_COPY_SV

module besm6_boot_copy (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  input  logic        start_i,
  output logic        busy_o,
  output logic        done_o,
  output logic        error_o,

  // besm6_boot_rom copy-stream side.
  output logic        copy_start_o,
  input  logic        copy_busy_i,
  input  logic        copy_done_i,
  input  logic        copy_valid_i,
  input  logic [14:0] copy_addr_i,
  input  logic [47:0] copy_wdata_i,
  output logic        copy_ready_o,

  // Service-bus master side.
  output logic        service_req_o,
  output logic        service_write_o,
  output logic [23:0] service_addr_o,
  output logic [47:0] service_wdata_o,
  output logic [5:0]  service_be_o,
  output logic [1:0]  service_size_o,
  input  logic        service_ready_i,
  input  logic [47:0] service_rdata_i,
  input  logic        service_error_i
);
  localparam logic [2:0] BS_IDLE  = 3'd0;
  localparam logic [2:0] BS_START = 3'd1;
  localparam logic [2:0] BS_WAIT  = 3'd2;
  localparam logic [2:0] BS_REQ   = 3'd3;
  localparam logic [2:0] BS_DONE  = 3'd4;
  localparam logic [2:0] BS_ERROR = 3'd5;

  localparam logic [4:0] WORD_COUNT = 5'd21;

  logic [2:0]  state_q;
  logic [4:0]  count_q;
  logic        done_q;
  logic        error_q;

  logic        service_done;

  assign busy_o        = (state_q == BS_START) || (state_q == BS_WAIT) ||
                         (state_q == BS_REQ);
  assign done_o        = done_q;
  assign error_o       = error_q;

  assign copy_start_o  = (state_q == BS_START);
  assign copy_ready_o  = (state_q == BS_REQ) && service_ready_i &&
                         !service_error_i;

  assign service_req_o   = (state_q == BS_REQ);
  assign service_write_o = 1'b1;
  assign service_addr_o  = {9'd0, copy_addr_i} + 24'd1;  // INJECTED BUG (negative control)
  assign service_wdata_o = copy_wdata_i;
  assign service_be_o    = 6'h3F;
  assign service_size_o  = 2'b00;

  assign service_done = (state_q == BS_REQ) && service_ready_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q <= BS_IDLE;
      count_q <= 5'd0;
      done_q  <= 1'b0;
      error_q <= 1'b0;
    end else if (clear_i) begin
      state_q <= BS_IDLE;
      count_q <= 5'd0;
      done_q  <= 1'b0;
      error_q <= 1'b0;
    end else begin
      case (state_q)
        BS_IDLE: begin
          if (start_i) begin
            state_q <= BS_START;
            count_q <= 5'd0;
            done_q  <= 1'b0;
            error_q <= 1'b0;
          end
        end

        BS_START: begin
          // One-cycle pulse into besm6_boot_rom.  The ROM sets copy_valid on
          // the following edge.
          state_q <= BS_WAIT;
        end

        BS_WAIT: begin
          if (copy_valid_i) begin
            state_q <= BS_REQ;
          end else if (copy_done_i && !copy_busy_i) begin
            state_q <= BS_DONE;
            done_q  <= 1'b1;
          end
        end

        BS_REQ: begin
          if (service_done) begin
            if (service_error_i) begin
              state_q <= BS_ERROR;
              error_q <= 1'b1;
            end else begin
              count_q <= count_q + 5'd1;
              // The ROM advances on copy_ready_i; go back and wait for either
              // the next valid word or its sticky done flag.
              state_q <= BS_WAIT;
            end
          end
        end

        BS_DONE: begin
          // Sticky until the next start pulse.
          if (start_i) begin
            state_q <= BS_START;
            count_q <= 5'd0;
            done_q  <= 1'b0;
            error_q <= 1'b0;
          end
        end

        BS_ERROR: begin
          if (start_i) begin
            state_q <= BS_START;
            count_q <= 5'd0;
            done_q  <= 1'b0;
            error_q <= 1'b0;
          end
        end

        default: state_q <= BS_IDLE;
      endcase
    end
  end

  // count_q is exported only through observability in a real integration; the
  // terminal condition is the ROM's own done flag, so no separate compare is
  // needed for correctness.  Keep the count referenced for lint.
  logic unused_count;
  assign unused_count = ^count_q;

endmodule

`endif  // BESM6_BOOT_COPY_SV
