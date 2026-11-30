// Opcode decoder: all 80 project mnemonics are recognised.  Unsupported or
// privileged/extracode opcodes stop at an explicit trap or boundary; there is
// no silent NOP.
//
// This revision implements the stack transfer forms (STX/XTS/ITA/ITS/STI), the
// floating additive/multiplicative/exponent/shift/pack group, RTE/YTA and the
// mode-dependent publications in the CPU data path.  The floating arithmetic
// itself lives in the combinational besm6_fpu_pkg functions; this decoder only
// selects the operation, publication targets and R mode.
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

  // Multi-transfer stack sequencing.
  output logic                           operand_read_o,
  output logic                           mem_first_write_o,
  output logic                           mem_read_o,
  output logic [1:0]                     read_addr_sel_o,
  output logic                           first_addr_sel_o,
  output logic                           m15_dec_o,
  output logic                           m15_inc_o,
  output logic                           stack_load_o,
  output logic                           write_m_extra_o,

  // Floating-point operation select.
  output logic                           fp_active_o,
  output logic [4:0]                     fp_op_o,

  output logic [2:0]                     alu_op_o,
  output logic [2:0]                     rmode_o,
  output logic [2:0]                     a_source_o,
  output logic [3:0]                     m_source_o,
  output logic [2:0]                     y_source_o,
  output logic [2:0]                     branch_source_o
);
  import besm6_pkg::*;
  import besm6_fpu_pkg::*;

  localparam logic [1:0] RA_EFF       = 2'd0;
  localparam logic [1:0] RA_M15_MINUS = 2'd1;
  localparam logic [1:0] RA_STI_LOAD  = 2'd2;

  // C# MemoryInstructionExecutor.PrepareStack: these loads pop the data stack
  // when the C-applied address field is zero and the register field is 15.
  assign stack_load_o =
      (opcode_i == OP_XTA) ||
      (opcode_i == OP_A_PLUS_X) ||
      (opcode_i == OP_A_MINUS_X) ||
      (opcode_i == OP_X_MINUS_A) ||
      (opcode_i == OP_AMX) ||
      (opcode_i == OP_A_MUL_X) ||
      (opcode_i == OP_A_DIV_X) ||
      (opcode_i == OP_AVX) ||
      (opcode_i == OP_ASX) ||
      (opcode_i == OP_XTR) ||
      (opcode_i == OP_AAX) ||
      (opcode_i == OP_AEX) ||
      (opcode_i == OP_ARX) ||
      (opcode_i == OP_AOX) ||
      (opcode_i == OP_APX) ||
      (opcode_i == OP_AUX) ||
      (opcode_i == OP_ACX) ||
      (opcode_i == OP_ANX) ||
      (opcode_i == OP_E_PLUS_X) ||
      (opcode_i == OP_E_MINUS_X) ||
      (opcode_i == OP_WTC);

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

    operand_read_o = 1'b1;
    mem_first_write_o = 1'b0;
    mem_read_o = 1'b0;
    read_addr_sel_o = RA_EFF;
    first_addr_sel_o = 1'b0;
    m15_dec_o = 1'b0;
    m15_inc_o = 1'b0;
    write_m_extra_o = 1'b0;

    fp_active_o = 1'b0;
    fp_op_o = FPU_NONE;

    alu_op_o = ALU_PASS_A;
    rmode_o = RS_HOLD;
    a_source_o = AS_ALU;
    m_source_o = MS_ZERO;
    y_source_o = YS_HOLD;
    branch_source_o = BS_EFFECTIVE;

    unique case (opcode_i)
      // ------------------------------------------------------------------
      // Data transfer and stack forms.  STX/XTS/ITS/STI perform a store and a
      // second transfer; the core owns the two-step memory sequence.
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
        operand_read_o = 1'b0;
      end

      OP_STX: begin
        // write A at eff, M15--, then A <- read(new M15); R=logical.
        operand_read_o = 1'b0;
        mem_first_write_o = 1'b1;
        first_addr_sel_o = 1'b0;
        mem_read_o = 1'b1;
        read_addr_sel_o = RA_M15_MINUS;
        m15_dec_o = 1'b1;
        write_m_o = 1'b1;
        write_a_o = 1'b1;
        a_source_o = AS_MEMORY;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_XTS: begin
        // write A at old M15, M15++, then A <- read(eff computed with old M15).
        operand_read_o = 1'b0;
        mem_first_write_o = 1'b1;
        first_addr_sel_o = 1'b1;
        mem_read_o = 1'b1;
        read_addr_sel_o = RA_EFF;
        m15_inc_o = 1'b1;
        write_m_o = 1'b1;
        write_a_o = 1'b1;
        a_source_o = AS_MEMORY;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_ITS: begin
        // write A at old M15, M15++, then A <- M[eff & 15].
        operand_read_o = 1'b0;
        mem_first_write_o = 1'b1;
        first_addr_sel_o = 1'b1;
        m15_inc_o = 1'b1;
        write_m_o = 1'b1;
        write_a_o = 1'b1;
        a_source_o = AS_M_EA;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_STI: begin
        // M[eff & 15] <- old A low 15; A <- read(load address).  The load
        // address is old A for target 15, otherwise the decremented M15.  A
        // second M write publishes the target register.
        operand_read_o = 1'b0;
        mem_read_o = 1'b1;
        read_addr_sel_o = RA_STI_LOAD;
        write_m_o = 1'b1;
        write_m_extra_o = 1'b1;
        write_a_o = 1'b1;
        a_source_o = AS_MEMORY;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_ITA: begin
        // A <- M[eff & 15]; no memory cycle.
        operand_read_o = 1'b0;
        write_a_o = 1'b1;
        a_source_o = AS_M_EA;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      // ------------------------------------------------------------------
      // Floating additive/multiplicative group.  BESM-6 format conversion,
      // normalisation and round/Y remainder are in besm6_fpu_pkg.
      // ------------------------------------------------------------------
      OP_A_PLUS_X: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_ADD;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_ADD;
      end

      OP_A_MINUS_X: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_SUB;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_ADD;
      end

      OP_X_MINUS_A: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_REVSUB;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_ADD;
      end

      OP_AMX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_AMX;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_ADD;
      end

      OP_A_MUL_X: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_MUL;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_MULT;
      end

      OP_A_DIV_X: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_DIV;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_MULT;
      end

      OP_E_PLUS_X: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_EXP_MEM_ADD; // multiplicative completion below
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_MULT;
      end

      OP_E_MINUS_X: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_EXP_MEM_SUB; // multiplicative completion below
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_MULT;
      end

      OP_E_PLUS_N: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_EXP_IMM_ADD; // multiplicative completion below
        operand_read_o = 1'b0;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_MULT;
      end

      OP_E_MINUS_N: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_EXP_IMM_SUB; // multiplicative completion below
        operand_read_o = 1'b0;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_MULT;
      end

      OP_AVX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_CHSIGN;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_ADD;
      end

      OP_ARX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_CYCLIC;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_MULT;
      end

      OP_APX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_PACK;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_AUX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_UNPACK;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_ACX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_COUNT;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_ANX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_ANX;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_ASX: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_SHIFT_MEM;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_ASN: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_SHIFT_IMM;
        operand_read_o = 1'b0;
        a_source_o = AS_FPU;
        y_source_o = YS_FPU;
        write_a_o = 1'b1;
        write_y_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_RTE: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_RTE;
        operand_read_o = 1'b0;
        a_source_o = AS_FPU;
        write_a_o = 1'b1;
        write_r_o = 1'b1;
        rmode_o = RS_LOG;
      end

      OP_YTA: begin
        fp_active_o = 1'b1;
        fp_op_o = FPU_YTA;
        operand_read_o = 1'b0;
        a_source_o = AS_FPU;
        write_a_o = 1'b1;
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
        operand_read_o = 1'b0;
      end

      OP_MTJ: begin
        write_m_o = 1'b1;
        m_target_from_field_o = 1'b1;
        m_source_o = MS_INDEX_M;
        operand_read_o = 1'b0;
      end

      OP_J_PLUS_M: begin
        write_m_o = 1'b1;
        m_target_from_field_o = 1'b1;
        m_source_o = MS_M_PLUS_M;
        operand_read_o = 1'b0;
      end

      OP_VTM: begin
        write_m_o = 1'b1;
        m_source_o = MS_FIELD;
        operand_read_o = 1'b0;
      end

      OP_UTM: begin
        write_m_o = 1'b1;
        m_source_o = MS_EFF;
        operand_read_o = 1'b0;
      end

      OP_VJM: begin
        write_m_o = 1'b1;
        m_source_o = MS_PC;
        branch_o = 1'b1;
        branch_source_o = BS_FIELD;
        operand_read_o = 1'b0;
      end

      OP_VLM: begin
        write_m_o = 1'b1;
        m_source_o = MS_M_PLUS_1;
        branch_o = 1'b1;
        branch_source_o = BS_FIELD;
        operand_read_o = 1'b0;
      end

      OP_VZM, OP_V1M, OP_S36: begin
        branch_o = 1'b1;
        branch_source_o = BS_FIELD;
        operand_read_o = 1'b0;
      end

      OP_UJ: begin
        branch_o = 1'b1;
        branch_source_o = BS_EFFECTIVE;
        operand_read_o = 1'b0;
      end

      OP_UZA, OP_U1A: begin
        branch_o = 1'b1;
        branch_source_o = BS_EFFECTIVE;
        y_source_o = YS_A;       // C# writes Y=old A and leaves A unchanged
        write_y_o = 1'b1;
        operand_read_o = 1'b0;
      end

      // ------------------------------------------------------------------
      // C / ApplyC installation.  These are not jumps in C# control code.
      // ------------------------------------------------------------------
      OP_UTC: begin
        write_c_o = 1'b1;        // C <- effective address, consumed next step
        operand_read_o = 1'b0;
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
        write_r_o = 1'b1;        // R <- C-applied address field[5:0]
        operand_read_o = 1'b0;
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
        // C# ExtracodeInstructionExecutor ends with SetLogical() for every
        // ordinary extracode.  It preserves the non-mode R flags.
        write_r_o = 1'b1;
        rmode_o   = RS_LOG;
      end

      OP_STOP: begin
        halted_o = 1'b1;
        operand_read_o = 1'b0;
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
