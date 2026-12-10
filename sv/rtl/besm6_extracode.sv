// CPU-side extracode boundary controller.
//
// This module owns *only* the processor transfer decision for an extracode:
// it latches the ABI state (opcode, effective address, A, R, return K/H and
// the privileged bit), writes M14 = effective address on RETIRE, and either
//   * stops/traps locally (*74, *60, *62, *66),
//   * transfers to a guest supervisor vector (0x170/0x171 for *20/*21 and
//     0x140 + opcode for supervisor forms or vector mode), or
//   * requests an external service wrapper through a clean req/done bus.
//
// It deliberately contains no math, print, terminal, tape or disk service and
// no system service tables.  The external wrapper/guest handler owns every
// service semantic; this block never invents a successful result for an
// unsupported operation.
`ifndef BESM6_EXTRACODE_SV
`define BESM6_EXTRACODE_SV

module besm6_extracode (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // Level request from the core: IZOP && decoded extracode.  A request is
  // accepted only in EX_IDLE, so holding it high through completion cannot
  // restart the same instruction.
  input  logic        start_i,
  // RETIRE of the owning instruction releases EX_DONE back to EX_IDLE.
  input  logic        retire_i,

  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [14:0] k_i,
  input  logic        h_i,
  input  logic        privileged_i,
  // Native privileged completion: when high, 032/033 use the external
  // req/done service instead of the guest supervisor vector.
  input  logic        native_completion_i,
  // 0: external req/done service handshake; 1: guest supervisor vector.
  input  logic        vector_mode_i,
  // Native privileged completion: when high, 032/033 use the external
  // req/done service instead of the guest supervisor vector.  Other
  // supervisor opcodes keep their vector path.
  input  logic        native_completion_i = 1'b0,

  // External service wrapper handshake.  Results are sampled only with done.
  input  logic        ext_done_i,
  input  logic [47:0] ext_a_i,
  input  logic        ext_a_we_i,
  input  logic [5:0]  ext_r_i,
  input  logic        ext_r_we_i,
  input  logic        ext_halt_i,
  input  logic        ext_trap_i,

  output logic        busy_o,
  output logic        done_o,        // successful service/vector completion
  output logic        req_o,

  // ABI state presented to the external wrapper.
  output logic [6:0]  opcode_o,
  output logic [14:0] ea_o,
  output logic [14:0] m14_o,
  output logic [47:0] a_o,
  output logic [5:0]  r_o,
  output logic [14:0] return_k_o,
  output logic        return_h_o,
  output logic        supervisor_o,
  output logic        privileged_o,

  // Guest supervisor vector transfer (applied by the core at RETIRE).
  output logic        vector_valid_o,
  output logic [8:0]  vector_addr_o,

  // Terminal/boundary classification.  done_o stays low for halt/trap/unsupported.
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,

  // Results to publish on RETIRE.
  output logic [47:0] a_result_o,
  output logic        a_we_o,
  output logic [5:0]  r_result_o,
  output logic        r_we_o,
  output logic        m14_we_o
);
  import besm6_pkg::*;

  localparam logic [1:0] EX_IDLE = 2'd0;
  localparam logic [1:0] EX_REQ  = 2'd1;
  localparam logic [1:0] EX_DONE = 2'd2;

  logic [1:0]  state_q;
  logic [6:0]  op_q;
  logic [14:0] ea_q;
  logic [47:0] a_q;
  logic [5:0]  r_q;
  logic [14:0] k_q;
  logic        h_q;
  logic        priv_q;

  logic        vector_q;
  logic        sup_q;
  logic        native_q;
  logic        halt_q;
  logic        trap_q;
  logic        unsup_q;
  logic [8:0]  vec_q;

  logic [47:0] a_res_q;
  logic        a_we_q;
  logic [5:0]  r_res_q;
  logic        r_we_q;

  logic        is_halt;
  logic        is_reserved;
  logic        is_vector20;
  logic        is_supervisor;
  logic        is_known_ext;
  logic        is_native_privileged;
  logic        take_vector;
  logic        start_service;

  // Supervisor vectors: fixed 0x170/0x171 for the reserved *20/*21 forms and
  // 0x140 + opcode for every short opcode.
  function automatic logic [8:0] vector_for(input logic [6:0] op);
    if (op == OP_S20)      vector_for = EX_VECTOR_20;
    else if (op == OP_S21) vector_for = EX_VECTOR_21;
    else                   vector_for = EX_VECTOR_BASE + {2'b00, op};
  endfunction

  assign is_halt       = (opcode_i == OP_S74);
  assign is_reserved   = (opcode_i == OP_S60) ||
                         (opcode_i == OP_S62) ||
                         (opcode_i == OP_S66);
  assign is_vector20   = (opcode_i == OP_S20) ||
                         (opcode_i == OP_S21);
  assign is_supervisor = (opcode_i == OP_IJ) ||
                         (opcode_i == OP_MOD) ||
                         (opcode_i == OP_EXT) ||
                         (opcode_i == OP_S33) ||
                         (opcode_i == OP_S46) ||
                         (opcode_i == OP_S47);
  assign is_known_ext  = (opcode_i <= OP_S77) ||
                         (opcode_i == OP_S20) ||
                         (opcode_i == OP_S21);

  // 032 is OP_EXT and 033 is OP_S33.  When the platform provides a native
  // completion path, those two use the external req/done service.  A native
  // request deliberately takes priority over vector_mode_i, because the SoC
  // must be able to suppress the guest vector for these decoded commands.
  // `=== 1'b1` keeps an omitted port (floating X in some simulators) on the
  // historical vector path rather than turning take_vector into X.
  assign is_native_privileged = (native_completion_i === 1'b1) &&
                                 ((opcode_i == OP_EXT) ||
                                  (opcode_i == OP_S33));
  // Supervisor opcodes take their vector even though OP_IJ (74) is outside the
  // ordinary E50..E77 compact range.  vector_mode_i only extends the vector
  // route to known ordinary extracodes; unknown codes still trap below.
  assign take_vector = is_vector20 ||
                       (is_supervisor && !is_native_privileged) ||
                       (is_known_ext && vector_mode_i &&
                        !is_native_privileged);

  // The first service cycle is still EX_IDLE at the accepting edge.  Report it
  // busy combinationally so the core does not advance to COMPLETE before the
  // external request has even been issued.
  assign start_service = (state_q == EX_IDLE) && start_i &&
                         !is_halt && !is_reserved && !take_vector &&
                         is_known_ext;
  assign busy_o = (state_q == EX_REQ) || start_service;
  assign req_o  = (state_q == EX_REQ);
  // halt/trap/unsupported are terminal boundaries, not successful service
  // completion.
  assign done_o = (state_q == EX_DONE) && !halt_q && !trap_q && !unsup_q;

  // Compact RTL opcode index (short *50..*74 equal their octal code); the
  // long *20/*21 forms remain 64/65 on this bus and use fixed vectors.
  assign opcode_o     = op_q;
  assign ea_o         = ea_q;
  assign m14_o        = ea_q;
  assign a_o          = a_q;
  assign r_o          = r_q;
  assign return_k_o   = k_q;
  assign return_h_o   = h_q;
  // Every extracode transfer runs in the supervisor context; privileged_o
  // additionally reports the saved incoming privileged bit.
  assign supervisor_o = sup_q;
  assign privileged_o = priv_q;

  assign vector_valid_o = vector_q;
  assign vector_addr_o  = vec_q;

  assign halt_o        = halt_q;
  assign trap_o        = trap_q;
  assign unsupported_o = unsup_q;

  assign a_result_o = a_res_q;
  assign a_we_o     = a_we_q;
  assign r_result_o = r_res_q;
  assign r_we_o     = r_we_q;
  // M14 is the effective address for every accepted *extracode* (E50..E77,
  // E20/E21).  The native privileged 032/033 commands are ordinary IO
  // instructions in SIMH (besm6_cpu.c does not publish M14 for them), so they
  // must not disturb M14: 033 031 is used inside the OS DD bootstrap's
  // subroutine at 0o6425, and clobbering M14 breaks the VJM/return chain before
  // the ATI 21 that clears PSW_INTR_DISABLE.
  assign m14_we_o   = (state_q == EX_DONE) && !native_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q  <= EX_IDLE;
      op_q     <= 7'd0;
      ea_q     <= 15'd0;
      a_q      <= 48'd0;
      r_q      <= 6'd0;
      k_q      <= 15'd0;
      h_q      <= 1'b0;
      priv_q   <= 1'b0;
      vector_q <= 1'b0;
      sup_q    <= 1'b0;
      native_q <= 1'b0;
      halt_q   <= 1'b0;
      trap_q   <= 1'b0;
      unsup_q  <= 1'b0;
      vec_q    <= 9'd0;
      a_res_q  <= 48'd0;
      a_we_q   <= 1'b0;
      r_res_q  <= 6'd0;
      r_we_q   <= 1'b0;
    end else if (clear_i) begin
      state_q  <= EX_IDLE;
      op_q     <= 7'd0;
      ea_q     <= 15'd0;
      a_q      <= 48'd0;
      r_q      <= 6'd0;
      k_q      <= 15'd0;
      h_q      <= 1'b0;
      priv_q   <= 1'b0;
      vector_q <= 1'b0;
      sup_q    <= 1'b0;
      native_q <= 1'b0;
      halt_q   <= 1'b0;
      trap_q   <= 1'b0;
      unsup_q  <= 1'b0;
      vec_q    <= 9'd0;
      a_res_q  <= 48'd0;
      a_we_q   <= 1'b0;
      r_res_q  <= 6'd0;
      r_we_q   <= 1'b0;
    end else begin
      case (state_q)
        EX_IDLE: begin
          if (start_i) begin
            op_q     <= opcode_i;
            ea_q     <= ea_i;
            a_q      <= a_i;
            r_q      <= r_i;
            k_q      <= k_i;
            h_q      <= h_i;
            priv_q   <= privileged_i;
            vector_q <= 1'b0;
            sup_q    <= 1'b1;
            native_q <= is_native_privileged;
            halt_q   <= 1'b0;
            trap_q   <= 1'b0;
            unsup_q  <= 1'b0;
            vec_q    <= 9'd0;
            a_res_q  <= 48'd0;
            a_we_q   <= 1'b0;
            r_res_q  <= 6'd0;
            r_we_q   <= 1'b0;

            if (is_halt) begin
              halt_q  <= 1'b1;
              state_q <= EX_DONE;
            end else if (is_reserved) begin
              trap_q  <= 1'b1;
              state_q <= EX_DONE;
            end else if (take_vector) begin
              vector_q <= 1'b1;
              sup_q    <= 1'b1;
              vec_q    <= vector_for(opcode_i);
              state_q  <= EX_DONE;
            end else if (!is_known_ext) begin
              // Defensive: the decoder should not request this, but an
              // unknown code must never look like a successful service.
              trap_q  <= 1'b1;
              unsup_q <= 1'b1;
              state_q <= EX_DONE;
            end else begin
              state_q <= EX_REQ;
            end
          end
        end

        EX_REQ: begin
          if (ext_done_i) begin
            if (!ext_halt_i && !ext_trap_i) begin
              a_res_q <= ext_a_i;
              a_we_q  <= ext_a_we_i;
              r_res_q <= ext_r_i;
              r_we_q  <= ext_r_we_i;
            end
            halt_q  <= ext_halt_i;
            trap_q  <= ext_trap_i;
            sup_q   <= 1'b1;
            state_q <= EX_DONE;
          end
        end

        EX_DONE: begin
          if (retire_i) begin
            state_q  <= EX_IDLE;
            vector_q <= 1'b0;
            halt_q   <= 1'b0;
            trap_q   <= 1'b0;
            unsup_q  <= 1'b0;
            a_we_q   <= 1'b0;
            r_we_q   <= 1'b0;
          end
        end

        default: state_q <= EX_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_EXTRACODE_SV
\n  input  logic        native_completion_i