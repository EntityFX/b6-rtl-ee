// Normal RTL support package for the BESM-6 CPU.
//
// This is hand-written RTL source, not a flattened NAND dump.  It describes
// registers, decoder controls, ALU operations, an address unit and a memory
// handshake.  It is a logical model: no pinout, propagation delay, DRAM
// RAS/CAS/refresh or guest handler is implied here.
`ifndef BESM6_PKG_SV
`define BESM6_PKG_SV

// CPU floating-point helpers (pure functions, no module instance).
`include "cpu/besm6_fpu.sv"

package besm6_pkg;

  localparam int WORD_W   = 48;
  localparam int HALF_W   = 24;
  localparam int ADDR_W   = 15;
  localparam int REG_W    = 4;
  localparam int OPCODE_W = 7;
  localparam int R_W      = 6;
  localparam int ALU_W    = 52;
  localparam int STORE_W  = 50;
  localparam int STORE_COUNT = 8;

  // Plain localparams, not SystemVerilog enums/structs: Icarus Verilog 12
  // miscompiles struct member selects inside always blocks.  A flat,
  // portable control interface is also easier to drive from a testbench.
  localparam logic [1:0] ST_IDLE     = 2'd0;  // RPK: fetch/decode half-word
  localparam logic [1:0] ST_PREPARED = 2'd1;  // SPOP: operand address/read
  localparam logic [1:0] ST_ACTIVE   = 2'd2;  // IZOP: execute
  localparam logic [1:0] ST_COMPLETE = 2'd3;  // RETIRE: publish results

  localparam logic [2:0] ALU_PASS_A = 3'd0;
  localparam logic [2:0] ALU_PASS_B = 3'd1;
  localparam logic [2:0] ALU_ADD    = 3'd2;
  localparam logic [2:0] ALU_SUB    = 3'd3;
  localparam logic [2:0] ALU_REVSUB = 3'd4;
  localparam logic [2:0] ALU_AND    = 3'd5;
  localparam logic [2:0] ALU_OR     = 3'd6;
  localparam logic [2:0] ALU_XOR    = 3'd7;

  localparam logic [2:0] RS_HOLD = 3'd0;
  localparam logic [2:0] RS_LOG  = 3'd1;
  localparam logic [2:0] RS_ADD  = 3'd2;
  localparam logic [2:0] RS_MULT = 3'd3;
  localparam logic [2:0] RS_XTR  = 3'd4;
  localparam logic [2:0] RS_NTR  = 3'd5;
  localparam logic [2:0] RS_RTE  = 3'd6;
  localparam logic [2:0] RS_ASN  = 3'd7;

  localparam logic [2:0] AS_ALU     = 3'd0;
  localparam logic [2:0] AS_MEMORY  = 3'd1;
  localparam logic [2:0] AS_INDEX_M = 3'd2;
  localparam logic [2:0] AS_Y       = 3'd3;
  localparam logic [2:0] AS_A_HOLD  = 3'd4;
  localparam logic [2:0] AS_R       = 3'd5;
  localparam logic [2:0] AS_M_EA    = 3'd6;  // M[effective address low nibble]
  localparam logic [2:0] AS_FPU     = 3'd7;  // combinational floating block

  localparam logic [3:0] MS_ZERO     = 4'd0;
  localparam logic [3:0] MS_FIELD    = 4'd1;  // raw 15-bit address field
  localparam logic [3:0] MS_EFF      = 4'd2;  // addr + M + ApplyC*C
  localparam logic [3:0] MS_A_LOW    = 4'd3;
  localparam logic [3:0] MS_INDEX_M  = 4'd4;  // selected M[reg]
  localparam logic [3:0] MS_M_REG    = 4'd5;
  localparam logic [3:0] MS_M_TARGET = 4'd6;
  localparam logic [3:0] MS_M_PLUS_M = 4'd7;  // M[target] + M[reg]
  localparam logic [3:0] MS_PC       = 4'd8;
  localparam logic [3:0] MS_M_PLUS_1 = 4'd9;

  localparam logic [2:0] YS_HOLD = 3'd0;
  localparam logic [2:0] YS_ALU  = 3'd1;
  localparam logic [2:0] YS_A    = 3'd2;
  localparam logic [2:0] YS_ZERO = 3'd3;
  localparam logic [2:0] YS_FPU  = 3'd4;

  localparam logic [2:0] BS_EFFECTIVE = 3'd0;
  localparam logic [2:0] BS_FIELD     = 3'd1;
  localparam logic [2:0] BS_MEMORY    = 3'd2;
  localparam logic [2:0] BS_VECTOR    = 3'd3;

  // Supervisor entry vectors for the extracode boundary.  The CPU only
  // transfers here; guest handlers and external services own the semantics.
  localparam logic [8:0] EX_VECTOR_BASE = 9'h140;
  localparam logic [8:0] EX_VECTOR_20   = 9'h170;
  localparam logic [8:0] EX_VECTOR_21   = 9'h171;

  // ---------------------------------------------------------------------------
  // Math hardware policy.  A bit set means that class of E50..E56 sub-ops is
  // implemented by the on-chip besm6_math service; a clear bit routes the
  // request to the guest supervisor vector 0500+opcode instead.  The build-time
  // default comes from BESM6_MATH_HW_MASK (decimal or sized literal); the
  // native profile defaults to sqrt + RTC so the faithful machine keeps only
  // sqrt and the board clock in hardware.
  //
  //   bit 0 SQRT    E50 000
  //   bit 1 VALOPS  E50 007 floor and other value ops
  //   bit 2 TRIG    sin/cos/atan/asin (E50 001..004, E51..E54)
  //   bit 3 LOGEXP  log/exp (E50 005/006, E55/E56)
  //   bit 4 FORMAT  parse 014, decimal format 017, plotter/other
  //   bit 5 RTC     DATE 067, CTIME/STIME and the 070200 constants
  // ---------------------------------------------------------------------------
  localparam int MATH_HW_SQRT   = 0;
  localparam int MATH_HW_VALOPS = 1;
  localparam int MATH_HW_TRIG   = 2;
  localparam int MATH_HW_LOGEXP = 3;
  localparam int MATH_HW_FORMAT = 4;
  localparam int MATH_HW_RTC    = 5;
  localparam logic [5:0] MATH_HW_ALL       = 6'b111111;
  localparam logic [5:0] MATH_HW_NATIVE    = 6'b100001;  // sqrt + rtc

`ifdef BESM6_MATH_HW_MASK
  `define BESM6_MATH_HW_DEFAULT `BESM6_MATH_HW_MASK
`elsif BESM6_NATIVE_XC
  `define BESM6_MATH_HW_DEFAULT 6'b100001
`else
  `define BESM6_MATH_HW_DEFAULT 6'b111111
`endif

  // E50 0xx subcommands that are cheap no-ops in the hosted reference.  They
  // are grouped with RTC (they are mostly CTIME/STIME/date family) so a
  // native machine can keep the small clock service without the formatter.
  function automatic logic math_e50_noop(input logic [14:0] fn);
    case (fn)
      15'd52, 15'd57, 15'd61, 15'd62, 15'd66, 15'd67,
      15'd130, 15'd131, 15'd133, 15'd136, 15'd139,
      15'd28815, 15'd28819, 15'd28830, 15'd29331,
      15'd29824, 15'd29833, 15'd29836, 15'd29838,
      15'd29840, 15'd29841, 15'd29842,
      15'd30848, 15'd31161, 15'd31163, 15'd31872:
        math_e50_noop = 1'b1;
      default:
        math_e50_noop = 1'b0;
    endcase
  endfunction


  // Canonical opcode index from tools/besm6tape.py.  Short opcodes are
  // half[17:12] (0..63); long opcodes are 64 + half[18:15] (64..79).
  // The frozen v3 gate composite has a different long-bit convention; this
  // RTL does not claim differential equivalence with that artifact.
  localparam logic [OPCODE_W-1:0] OP_ATX     = 7'd0;
  localparam logic [OPCODE_W-1:0] OP_STX     = 7'd1;
  localparam logic [OPCODE_W-1:0] OP_MOD     = 7'd2;
  localparam logic [OPCODE_W-1:0] OP_XTS     = 7'd3;
  localparam logic [OPCODE_W-1:0] OP_A_PLUS_X = 7'd4;
  localparam logic [OPCODE_W-1:0] OP_A_MINUS_X = 7'd5;
  localparam logic [OPCODE_W-1:0] OP_X_MINUS_A = 7'd6;
  localparam logic [OPCODE_W-1:0] OP_AMX     = 7'd7;
  localparam logic [OPCODE_W-1:0] OP_XTA     = 7'd8;
  localparam logic [OPCODE_W-1:0] OP_AAX     = 7'd9;
  localparam logic [OPCODE_W-1:0] OP_AEX     = 7'd10;
  localparam logic [OPCODE_W-1:0] OP_ARX     = 7'd11;
  localparam logic [OPCODE_W-1:0] OP_AVX     = 7'd12;
  localparam logic [OPCODE_W-1:0] OP_AOX     = 7'd13;
  localparam logic [OPCODE_W-1:0] OP_A_DIV_X = 7'd14;
  localparam logic [OPCODE_W-1:0] OP_A_MUL_X = 7'd15;
  localparam logic [OPCODE_W-1:0] OP_APX     = 7'd16;
  localparam logic [OPCODE_W-1:0] OP_AUX     = 7'd17;
  localparam logic [OPCODE_W-1:0] OP_ACX     = 7'd18;
  localparam logic [OPCODE_W-1:0] OP_ANX     = 7'd19;
  localparam logic [OPCODE_W-1:0] OP_E_PLUS_X = 7'd20;
  localparam logic [OPCODE_W-1:0] OP_E_MINUS_X = 7'd21;
  localparam logic [OPCODE_W-1:0] OP_ASX     = 7'd22;
  localparam logic [OPCODE_W-1:0] OP_XTR     = 7'd23;
  localparam logic [OPCODE_W-1:0] OP_RTE     = 7'd24;
  localparam logic [OPCODE_W-1:0] OP_YTA     = 7'd25;
  localparam logic [OPCODE_W-1:0] OP_EXT     = 7'd26;
  localparam logic [OPCODE_W-1:0] OP_S33     = 7'd27;
  localparam logic [OPCODE_W-1:0] OP_E_PLUS_N = 7'd28;
  localparam logic [OPCODE_W-1:0] OP_E_MINUS_N = 7'd29;
  localparam logic [OPCODE_W-1:0] OP_ASN     = 7'd30;
  localparam logic [OPCODE_W-1:0] OP_NTR     = 7'd31;
  localparam logic [OPCODE_W-1:0] OP_ATI     = 7'd32;
  localparam logic [OPCODE_W-1:0] OP_STI     = 7'd33;
  localparam logic [OPCODE_W-1:0] OP_ITA     = 7'd34;
  localparam logic [OPCODE_W-1:0] OP_ITS     = 7'd35;
  localparam logic [OPCODE_W-1:0] OP_MTJ     = 7'd36;
  localparam logic [OPCODE_W-1:0] OP_J_PLUS_M = 7'd37;
  localparam logic [OPCODE_W-1:0] OP_S46     = 7'd38;
  localparam logic [OPCODE_W-1:0] OP_S47     = 7'd39;
  localparam logic [OPCODE_W-1:0] OP_S50     = 7'd40;
  localparam logic [OPCODE_W-1:0] OP_S51     = 7'd41;
  localparam logic [OPCODE_W-1:0] OP_S52     = 7'd42;
  localparam logic [OPCODE_W-1:0] OP_S53     = 7'd43;
  localparam logic [OPCODE_W-1:0] OP_S54     = 7'd44;
  localparam logic [OPCODE_W-1:0] OP_S55     = 7'd45;
  localparam logic [OPCODE_W-1:0] OP_S56     = 7'd46;
  localparam logic [OPCODE_W-1:0] OP_S57     = 7'd47;
  localparam logic [OPCODE_W-1:0] OP_S60     = 7'd48;
  localparam logic [OPCODE_W-1:0] OP_S61     = 7'd49;
  localparam logic [OPCODE_W-1:0] OP_S62     = 7'd50;
  localparam logic [OPCODE_W-1:0] OP_S63     = 7'd51;
  localparam logic [OPCODE_W-1:0] OP_S64     = 7'd52;
  localparam logic [OPCODE_W-1:0] OP_S65     = 7'd53;
  localparam logic [OPCODE_W-1:0] OP_S66     = 7'd54;
  localparam logic [OPCODE_W-1:0] OP_S67     = 7'd55;
  localparam logic [OPCODE_W-1:0] OP_S70     = 7'd56;
  localparam logic [OPCODE_W-1:0] OP_S71     = 7'd57;
  localparam logic [OPCODE_W-1:0] OP_S72     = 7'd58;
  localparam logic [OPCODE_W-1:0] OP_S73     = 7'd59;
  localparam logic [OPCODE_W-1:0] OP_S74     = 7'd60;
  localparam logic [OPCODE_W-1:0] OP_S75     = 7'd61;
  localparam logic [OPCODE_W-1:0] OP_S76     = 7'd62;
  localparam logic [OPCODE_W-1:0] OP_S77     = 7'd63;
  localparam logic [OPCODE_W-1:0] OP_S20     = 7'd64;
  localparam logic [OPCODE_W-1:0] OP_S21     = 7'd65;
  localparam logic [OPCODE_W-1:0] OP_UTC     = 7'd66;
  localparam logic [OPCODE_W-1:0] OP_WTC     = 7'd67;
  localparam logic [OPCODE_W-1:0] OP_VTM     = 7'd68;
  localparam logic [OPCODE_W-1:0] OP_UTM     = 7'd69;
  localparam logic [OPCODE_W-1:0] OP_UZA     = 7'd70;
  localparam logic [OPCODE_W-1:0] OP_U1A     = 7'd71;
  localparam logic [OPCODE_W-1:0] OP_UJ      = 7'd72;
  localparam logic [OPCODE_W-1:0] OP_VJM     = 7'd73;
  localparam logic [OPCODE_W-1:0] OP_IJ      = 7'd74;
  localparam logic [OPCODE_W-1:0] OP_STOP    = 7'd75;
  localparam logic [OPCODE_W-1:0] OP_VZM     = 7'd76;
  localparam logic [OPCODE_W-1:0] OP_V1M     = 7'd77;
  localparam logic [OPCODE_W-1:0] OP_S36     = 7'd78;
  localparam logic [OPCODE_W-1:0] OP_VLM     = 7'd79;

  function automatic logic [OPCODE_W-1:0] opcode_of(input logic [HALF_W-1:0] half);
    if (half[19]) begin
      opcode_of = {1'b1, 2'b00, half[18:15]};  // 64 + long index
    end else begin
      opcode_of = {1'b0, half[17:12]};  // short index 0..63
    end
  endfunction

  function automatic logic [ADDR_W-1:0] address_of(input logic [HALF_W-1:0] half);
    if (half[19]) begin
      address_of = half[14:0];
    end else if (half[18]) begin
      address_of = {3'b111, half[11:0]};
    end else begin
      address_of = {3'b000, half[11:0]};
    end
  endfunction

endpackage

`endif  // BESM6_PKG_SV
