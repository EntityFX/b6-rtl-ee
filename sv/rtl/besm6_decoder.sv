// Opcode decoder: all 80 project mnemonics are recognised.  A set of opcodes
// is deliberately left as an explicit trap where this RTL revision does not
// implement the complete architectural data flow (multi-transfer stack forms,
// floating arithmetic, shifts or mode-dependent publications).  Trap is never a
// silent NOP.  Privileged and extracode opcodes stop at an explicit boundary.
//
// Control outputs are flat signals, not a packed struct: this keeps the RTL
// portable to Icarus Verilog 12 and to older synthesis tools.
`ifndef BESM6_DECODER_SV
`define BESM6_DECODER_SV

module besm6_decoder (
  input  logic [besm6_pkg::OPCODE_W-1:0] opcode_i,
  input  logic                           privileged_i,

  output logic                           valid_o,
  output logic                           unsupported_o,
  output logic                           trap_o,
  output logic                           halted_o,
  output logic                           privileged_o,
  output logic                           extracode_o,

  output logic                           write_memory_o,
  output logic                           write_a_o,
  output logic                           write_y_o,
  output logic                           write_r_o,
  output logic                           write_m_o,
  output logic                           write_c_o,
  output logic                           m_target_from_eff_o,
  output logic                           m_target_from_field_o,
  output logic                           branch_o,

  output logic [2:0]                     alu_op_o,
  output logic [2:0]                     rmode_o,
  output logic [2:0]                     a_source_o,
  output logic [3:0]                     m_source_o,
  output logic [1:0]                     y_source_o,
  output logic [2:0]                     branch_source_o
);
  import besm6_pkg::*;

  always_comb begin
    valid_o = 1'b1;
    unsupported_o = 1'b0;
    trap_o = 1'b0;
    halted_o = 1'b0;
    privileged_o = privileged_i;
    extracode_o = 1'b0;

    write_memory_o = 1'b0;
    write_a_o = 1'b0;
    write_y_o = 1'b0;
    write_r_o = 1'b0;
    write_m_o = 1'b0;
    write_c_o = 1'b0;
    m_target_from_eff_o = 1'b0;
    m_target_from_field_o = 1'b0;
    branch_o = 1'b0;

    alu_op_o = ALU_PASS_A;
    rmode_o = RS_HOLD;
    a_source_o = AS_ALU;
    m_source_o = MS_ZERO;
    y_source_o = YS_HOLD;
    branch_source_o = BS_EFFECTIVE;

    unique case (opcode_i)
      // ------------------------------------------------------------------
      // Data transfer forms with one memory cycle.
      // ------------------------------------------------------------------
      OP_XTA: begin
        a_source_o = AS_MEMORY;
        write_a_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_ATX: begin
        // C# FinishStore: the stack pointer increments only for the encoded
        // form addr=0/reg=15.  The conditional gate lives in besm6_core.
        write_memory_o = 1'b1;
        write_m_o = 1'b1;
        m_source_o = MS_M_PLUS_1;
      end

      // ------------------------------------------------------------------
      // Logical ALU subset.
      // ------------------------------------------------------------------
      OP_AAX, OP_AEX, OP_AOX: begin
        alu_op_o = (opcode_i == OP_AAX) ? ALU_AND :
                   (opcode_i == OP_AEX) ? ALU_XOR : ALU_OR;
        y_source_o = (opcode_i == OP_AEX) ? YS_A : YS_ZERO;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      // ------------------------------------------------------------------
      // Address modifier / index / branch-to-register group.
      // ------------------------------------------------------------------
      OP_ATI: begin
        write_m_o = 1'b1;
        m_target_from_eff_o = 1'b1;
        m_source_o = MS_A_LOW;
      end

      OP_MTJ: begin
        write_m_o = 1'b1;
        m_target_from_field_o = 1'b1;
        m_source_o = MS_INDEX_M;
      end

      OP_J_PLUS_M: begin
        write_m_o = 1'b1;
        m_target_from_field_o = 1'b1;
        m_source_o = MS_M_PLUS_M;
      end

      OP_VTM: begin
        write_m_o = 1'b1;
        m_source_o = MS_FIELD;
      end

      OP_UTM: begin
        write_m_o = 1'b1;
        m_source_o = MS_EFF;
      end

      OP_VJM: begin
        write_m_o = 1'b1;
        m_source_o = MS_PC;
        branch_o = 1'b1;
        branch_source_o = BS_FIELD;
      end

      OP_VLM: begin
        write_m_o = 1'b1;
        m_source_o = MS_M_PLUS_1;
        branch_o = 1'b1;
        branch_source_o = BS_FIELD;
      end

      OP_VZM, OP_V1M, OP_S36: begin
        branch_o = 1'b1;
        branch_source_o = BS_FIELD;
      end

      OP_UJ: begin
        branch_o = 1'b1;
        branch_source_o = BS_EFFECTIVE;
      end

      OP_UZA, OP_U1A: begin
        branch_o = 1'b1;
        branch_source_o = BS_EFFECTIVE;
        y_source_o = YS_A;       // C# writes Y=old A and leaves A unchanged
        write_y_o = 1'b1;
      end

      // ------------------------------------------------------------------
      // C / ApplyC installation.  These are not jumps in C# control code.
      // ------------------------------------------------------------------
      OP_UTC: begin
        write_c_o = 1'b1;        // C <- effective address, consumed next step
      end

      OP_WTC: begin
        write_c_o = 1'b1;        // C <- memory word low 15 bits (if nonzero)
      end

      // ------------------------------------------------------------------
      // Mode register only.  R is visible in the branch-condition logic.
      // ------------------------------------------------------------------
      OP_XTR: begin
        write_r_o = 1'b1;        // R <- operand[46:41]
      end

      OP_NTR: begin
        write_r_o = 1'b1;        // R <- address field[5:0]
      end

      // ------------------------------------------------------------------
      // Supervisor / guest boundary.  No guest handler is embedded here.
      // ------------------------------------------------------------------
      OP_MOD, OP_EXT, OP_S33, OP_S46, OP_S47, OP_IJ,
      OP_S20, OP_S21: begin
        privileged_o = 1'b1;
        extracode_o = 1'b1;
      end

      OP_S50, OP_S51, OP_S52, OP_S53, OP_S54, OP_S55, OP_S56, OP_S57,
      OP_S60, OP_S61, OP_S62, OP_S63, OP_S64, OP_S65, OP_S66, OP_S67,
      OP_S70, OP_S71, OP_S72, OP_S73, OP_S74, OP_S75, OP_S76, OP_S77: begin
        extracode_o = 1'b1;
      end

      OP_STOP: begin
        halted_o = 1'b1;
      end

      // ------------------------------------------------------------------
      // Recognised but explicitly not implemented by this RTL revision.
      // ------------------------------------------------------------------
      // STX/XTS/ITS perform a store plus a second memory data transition.
      // ITA and STI publish the selected M word; that stack form is outside
      // the single-memory-cycle datapath of this revision.
      OP_STX, OP_XTS, OP_ITA, OP_ITS, OP_STI: begin
        trap_o = 1'b1;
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
        trap_o = 1'b1;
      end

      // Mode-dependent publications / shift-and-round forms.
      OP_RTE, OP_YTA, OP_ASN: begin
        trap_o = 1'b1;
      end

      default: begin
        valid_o = 1'b0;
        unsupported_o = 1'b1;
      end
    endcase

    if (privileged_i && !trap_o) begin
      privileged_o = 1'b1;
    end
  end
endmodule

`endif  // BESM6_DECODER_SV
