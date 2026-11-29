// Opcode decoder: all 80 project mnemonics are recognised.  A set of opcodes
// is deliberately left as an explicit trap where this RTL revision does not
// implement the complete architectural data flow (multi-transfer stack forms,
// floating arithmetic, shifts or mode-dependent publications).  Trap is never a
// silent NOP.  Privileged and extracode opcodes stop at an explicit boundary.
`ifndef BESM6_DECODER_SV
`define BESM6_DECODER_SV

module besm6_decoder (
  input  logic [besm6_pkg::OPCODE_W-1:0] opcode_i,
  input  logic                           privileged_i,
  output besm6_pkg::decode_control_t     controls_o
);
  import besm6_pkg::*;

  decode_control_t d;

  always_comb begin
    d = '0;
    d.valid = 1'b1;
    d.rmode = RS_HOLD;
    d.alu_op = ALU_PASS_A;
    d.a_source = AS_ALU;
    d.m_source = MS_ZERO;
    d.y_source = YS_HOLD;
    d.branch_source = BS_EFFECTIVE;

    unique case (opcode_i)
      // ------------------------------------------------------------------
      // Data transfer forms with one memory cycle.
      // ------------------------------------------------------------------
      OP_XTA: begin
        d.a_source = AS_MEMORY;
        d.write_a = 1'b1;
        d.write_r = 1'b1;
        d.rmode = RS_LOG;
      end

      OP_ATX: begin
        // C# FinishStore: the stack pointer increments only for the encoded
        // form addr=0/reg=15.  The conditional gate lives in besm6_core.
        d.write_memory = 1'b1;
        d.write_m = 1'b1;
        d.m_source = MS_M_PLUS_1;
      end

      // ------------------------------------------------------------------
      // Logical ALU subset.  These use the explicit ALU block; Y follows the
      // published architectural rule (AND/OR -> 0, XOR -> old A).
      // ------------------------------------------------------------------
      OP_AAX, OP_AEX, OP_AOX: begin
        d.alu_op = (opcode_i == OP_AAX) ? ALU_AND :
                   (opcode_i == OP_AEX) ? ALU_XOR : ALU_OR;
        d.y_source = (opcode_i == OP_AEX) ? YS_A : YS_ZERO;
        d.write_a = 1'b1;
        d.write_y = 1'b1;
        d.write_r = 1'b1;
        d.rmode = RS_LOG;
      end

      // ------------------------------------------------------------------
      // Address modifier / index / branch-to-register group.
      // ------------------------------------------------------------------
      OP_ATI: begin
        d.write_m = 1'b1;
        d.m_target_from_eff = 1'b1;
        d.m_source = MS_A_LOW;
      end

      OP_MTJ: begin
        d.write_m = 1'b1;
        d.m_target_from_field = 1'b1;
        d.m_source = MS_INDEX_M;
      end

      OP_J_PLUS_M: begin
        d.write_m = 1'b1;
        d.m_target_from_field = 1'b1;
        d.m_source = MS_M_PLUS_M;
      end

      OP_VTM: begin
        d.write_m = 1'b1;
        d.m_source = MS_FIELD;
      end

      OP_UTM: begin
        d.write_m = 1'b1;
        d.m_source = MS_EFF;
      end

      OP_VJM: begin
        d.write_m = 1'b1;
        d.m_source = MS_PC;
        d.branch = 1'b1;
        d.branch_source = BS_FIELD;
      end

      OP_VLM: begin
        d.write_m = 1'b1;
        d.m_source = MS_M_PLUS_1;
        d.branch = 1'b1;
        d.branch_source = BS_FIELD;
      end

      OP_VZM, OP_V1M, OP_S36: begin
        d.branch = 1'b1;
        d.branch_source = BS_FIELD;
      end

      OP_UJ: begin
        d.branch = 1'b1;
        d.branch_source = BS_EFFECTIVE;
      end

      OP_UZA, OP_U1A: begin
        d.branch = 1'b1;
        d.branch_source = BS_EFFECTIVE;
        d.y_source = YS_A;       // C# writes Y=old A and leaves A unchanged
        d.write_y = 1'b1;
      end

      // ------------------------------------------------------------------
      // C / ApplyC installation.  These are not jumps in C# control code.
      // ------------------------------------------------------------------
      OP_UTC: begin
        d.write_c = 1'b1;        // C <- effective address, consumed next step
      end

      OP_WTC: begin
        d.write_c = 1'b1;        // C <- memory word low 15 bits (if nonzero)
      end

      // ------------------------------------------------------------------
      // Mode register only.  R is visible in the branch-condition logic.
      // ------------------------------------------------------------------
      OP_XTR: begin
        d.write_r = 1'b1;        // R <- operand[46:41]
      end

      OP_NTR: begin
        d.write_r = 1'b1;        // R <- address field[5:0]
      end

      // ------------------------------------------------------------------
      // Supervisor / guest boundary.  No guest handler is embedded here.
      // ------------------------------------------------------------------
      OP_MOD, OP_EXT, OP_S33, OP_S46, OP_S47, OP_IJ,
      OP_S20, OP_S21: begin
        d.privileged = 1'b1;
        d.extracode = 1'b1;
      end

      OP_S50, OP_S51, OP_S52, OP_S53, OP_S54, OP_S55, OP_S56, OP_S57,
      OP_S60, OP_S61, OP_S62, OP_S63, OP_S64, OP_S65, OP_S66, OP_S67,
      OP_S70, OP_S71, OP_S72, OP_S73, OP_S74, OP_S75, OP_S76, OP_S77: begin
        d.extracode = 1'b1;
      end

      OP_STOP: begin
        d.halted = 1'b1;
      end

      // ------------------------------------------------------------------
      // Recognised but explicitly not implemented by this RTL revision.
      // ------------------------------------------------------------------
      // STX/XTS/ITS perform a store plus a second memory data transition.
      // ITA and STI publish the selected M word; that stack form is outside
      // the single-memory-cycle datapath of this revision.
      OP_STX, OP_XTS, OP_ITA, OP_ITS, OP_STI: begin
        d.trap = 1'b1;
      end

      // Floating additive/subtractive, exponent, shift, pack/unpack and
      // multiply/divide operators require a word-format ALU that this RTL
      // revision does not contain.  The raw 8-operation ALU block is present,
      // but claiming these opcodes would be false.
      OP_A_PLUS_X, OP_A_MINUS_X, OP_X_MINUS_A, OP_AMX,
      OP_ARX, OP_AVX, OP_A_DIV_X, OP_A_MUL_X,
      OP_APX, OP_AUX, OP_ACX, OP_ANX,
      OP_E_PLUS_X, OP_E_MINUS_X, OP_ASX,
      OP_E_PLUS_N, OP_E_MINUS_N: begin
        d.trap = 1'b1;
      end

      // Mode-dependent publications / shift-and-round forms.
      OP_RTE, OP_YTA, OP_ASN: begin
        d.trap = 1'b1;
      end

      default: begin
        d.valid = 1'b0;
        d.unsupported = 1'b1;
      end
    endcase

    if (privileged_i && !d.trap) begin
      d.privileged = 1'b1;
    end
    controls_o = d;
  end
endmodule

`endif  // BESM6_DECODER_SV
