// Four-phase control: RPK -> PVR -> SPOP -> IZOP -> RETIRE.  Stage transitions
// mirror hardware/chips/gate_microsequence.py: clear dominates, hold suppresses
// issue/completion, and only RETIRE increments the retired counter.
//
// SPOP waits for the operand read handshake and IZOP waits for the store
// handshake and for the CPU-side extracode boundary/external service.  A store
// therefore costs one operand read plus one write, which keeps the memory port
// simple and explicit.
`ifndef BESM6_CONTROL_SV
`define BESM6_CONTROL_SV

module besm6_control (
  input  logic                     clk,
  input  logic                     rst,
  input  logic                     clear_i,
  input  logic                     phase_fetch_i,
  input  logic                     fetch_valid_i,
  input  logic                     mem_ready_i,
  input  logic                     mem_write_i,
  input  logic                     op_done_i,
  input  logic                     fault_i,
  input  logic                     completion_held_i,
  input  logic                     ext_busy_i,
  input  logic                     dbg_abort_i,
  input  logic                     valid_i,
  input  logic                     queued_i,
  input  logic                     halted_i,

  output logic [1:0]               stage_o,  // besm6_pkg phase constants
  output logic                     rpk_o,
  output logic                     pvr_o,
  output logic                     spop_o,
  output logic                     izop_o,
  output logic                     retire_o,
  output logic                     hold_o,
  output logic [63:0]              retired_o
);
  import besm6_pkg::*;

  logic [1:0] stage_q;
  logic hold_effect;
  logic queued;

  assign stage_o = stage_q;
  assign hold_effect = fault_i || completion_held_i;
  assign hold_o = hold_effect || clear_i || ext_busy_i;
  assign queued = valid_i && queued_i && !hold_effect;

  assign rpk_o = !clear_i && !halted_i && (stage_q == ST_IDLE) && !hold_effect;
  assign pvr_o = rpk_o && phase_fetch_i && fetch_valid_i && queued;
  assign spop_o = !clear_i && (stage_q == ST_PREPARED) && !hold_effect;
  assign izop_o = !clear_i && (stage_q == ST_ACTIVE) && !hold_effect;
  assign retire_o = !clear_i && (stage_q == ST_COMPLETE) && !hold_effect;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      stage_q   <= ST_IDLE;
      retired_o <= 64'd0;
    end else if (clear_i) begin
      stage_q   <= ST_IDLE;
      retired_o <= 64'd0;
    end else begin
      // A debug-watch hit discards the watched instruction: return to RPK
      // without a RETIRE count or register/memory publication.  Otherwise the
      // priority is clear > retire > pvr > spop > izop > stay.
      if (dbg_abort_i) begin
        stage_q <= ST_IDLE;
      end else if (retire_o) begin
        stage_q <= ST_IDLE;
        retired_o <= retired_o + 64'd1;
      end else if (pvr_o) begin
        stage_q <= ST_PREPARED;
      end else if (spop_o && mem_ready_i) begin
        stage_q <= ST_ACTIVE;
      end else if (izop_o && (!mem_write_i || mem_ready_i) &&
                   op_done_i && !ext_busy_i) begin
        stage_q <= ST_COMPLETE;
      end
    end
  end
endmodule

`endif  // BESM6_CONTROL_SV
