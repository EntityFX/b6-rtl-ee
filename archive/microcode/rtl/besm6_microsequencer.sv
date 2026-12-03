// besm6_microsequencer -- Phase 0 microcode control sequencer.
//
// This module is deliberately NOT instantiated in the SoC.  It implements
// only the control part of the 64-bit microinstruction ISA documented in
// archive/microcode/isa.md:
//   * 12-bit micro-PC and a 4-deep 12-bit call stack;
//   * idle/run/wait state, level start, done/fault pulses;
//   * a combinational external ROM port (rom_addr_o/rom_data_i), so the
//     sequencer can be tested without a ROM macro;
//   * bounded WAIT with a parameter/input limit and a timeout fault.
//
// One micro-op executes per clock.  A synchronous ROM with one-cycle latency
// would need an extra fetch state; Phase 0 intentionally keeps the port
// combinational and documents that trade-off in archive/microcode/README.md.
`ifndef BESM6_MICROSEQUENCER_SV
`define BESM6_MICROSEQUENCER_SV

module besm6_microsequencer #(
  // WAIT limit used when wait_limit_i is zero.
  parameter int unsigned WAIT_LIMIT = 1024
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        start_i,
  input  logic [11:0] entry_i,
  // 0 selects WAIT_LIMIT; nonzero overrides it per level.
  input  logic [15:0] wait_limit_i,

  // Condition inputs for WAIT/BRANCH/CALL.
  input  logic        cond_zero_i,
  input  logic        cond_nzero_i,
  input  logic        cond_carry_i,
  input  logic        cond_busy_i,
  input  logic        cond_done_i,
  input  logic        cond_error_i,

  output logic        busy_o,
  output logic        done_o,
  output logic        fault_o,
  output logic [3:0]  fault_code_o,

  // External micro-ROM.  rom_data_i must be valid in the same cycle as
  // rom_addr_o (combinational read).
  output logic [11:0] rom_addr_o,
  input  logic [63:0] rom_data_i,

  // Decoded microinstruction fields.
  output logic [3:0]  op_o,
  output logic [2:0]  cond_o,
  output logic [11:0] next_o,
  output logic [3:0]  dst_o,
  output logic [3:0]  src_a_o,
  output logic [3:0]  src_b_o,
  output logic [15:0] imm_o,
  output logic [6:0]  service_o,
  output logic [9:0]  flags_o,
  output logic [11:0] pc_o,
  output logic [63:0] insn_o
);

  // Opcodes (must match archive/microcode/isa.md and microcode_asm.py).
  localparam logic [3:0] OP_NOP      = 4'd0;
  localparam logic [3:0] OP_MOVE     = 4'd1;
  localparam logic [3:0] OP_ALU      = 4'd2;
  localparam logic [3:0] OP_MEM_RD   = 4'd3;
  localparam logic [3:0] OP_MEM_WR   = 4'd4;
  localparam logic [3:0] OP_SERVICE  = 4'd5;
  localparam logic [3:0] OP_WAIT     = 4'd6;
  localparam logic [3:0] OP_BRANCH   = 4'd7;
  localparam logic [3:0] OP_CALL     = 4'd8;
  localparam logic [3:0] OP_RET      = 4'd9;
  localparam logic [3:0] OP_HALT     = 4'd10;
  localparam logic [3:0] OP_TRAP     = 4'd11;

  // Conditions.
  localparam logic [2:0] COND_ALWAYS = 3'd0;
  localparam logic [2:0] COND_ZERO   = 3'd1;
  localparam logic [2:0] COND_NZERO  = 3'd2;
  localparam logic [2:0] COND_CARRY  = 3'd3;
  localparam logic [2:0] COND_BUSY   = 3'd4;
  localparam logic [2:0] COND_DONE   = 3'd5;
  localparam logic [2:0] COND_ERROR  = 3'd6;

  // Fault codes.
  localparam logic [3:0] FAULT_NONE           = 4'd0;
  localparam logic [3:0] FAULT_WAIT_TIMEOUT   = 4'd1;
  localparam logic [3:0] FAULT_CALL_OVERFLOW  = 4'd2;
  localparam logic [3:0] FAULT_RET_UNDERFLOW  = 4'd3;
  localparam logic [3:0] FAULT_TRAP           = 4'd4;
  localparam logic [3:0] FAULT_ILLEGAL_OP     = 4'd5;

  // State.
  localparam logic [2:0] ST_IDLE = 3'd0;
  localparam logic [2:0] ST_RUN  = 3'd1;
  localparam logic [2:0] ST_WAIT = 3'd2;

  logic [2:0]  state;
  logic [11:0] pc;
  logic [11:0] stack [0:3];
  logic [2:0]  sp;          // 0..4 entries
  logic [15:0] wait_count;
  logic [15:0] wait_cap;

  // A zero input selects the parameter.  WAIT_LIMIT is expected to be in
  // 1..65535; a zero parameter gives an immediate timeout, which is still
  // bounded and therefore safe.
  assign wait_cap = (wait_limit_i != 16'd0) ? wait_limit_i
                                            : WAIT_LIMIT[15:0];

  assign rom_addr_o = pc;
  assign pc_o       = pc;
  assign insn_o     = rom_data_i;

  // Field extraction.  This is combinational decode only; all state lives in
  // the clocked block below.
  assign op_o      = rom_data_i[63:60];
  assign cond_o    = rom_data_i[59:57];
  assign next_o    = rom_data_i[56:45];
  assign dst_o     = rom_data_i[44:41];
  assign src_a_o   = rom_data_i[40:37];
  assign src_b_o   = rom_data_i[36:33];
  assign imm_o     = rom_data_i[32:17];
  assign service_o = rom_data_i[16:10];
  assign flags_o   = rom_data_i[9:0];

  function automatic logic cond_true(input logic [2:0] sel);
    case (sel)
      COND_ALWAYS: cond_true = 1'b1;
      COND_ZERO:   cond_true = cond_zero_i;
      COND_NZERO:  cond_true = cond_nzero_i;
      COND_CARRY:  cond_true = cond_carry_i;
      COND_BUSY:   cond_true = cond_busy_i;
      COND_DONE:   cond_true = cond_done_i;
      COND_ERROR:  cond_true = cond_error_i;
      default:     cond_true = 1'b0;  // reserved condition
    endcase
  endfunction

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state        <= ST_IDLE;
      pc           <= 12'd0;
      sp           <= 3'd0;
      wait_count   <= 16'd0;
      busy_o       <= 1'b0;
      done_o       <= 1'b0;
      fault_o      <= 1'b0;
      fault_code_o <= FAULT_NONE;
      for (int i = 0; i < 4; i++) begin
        stack[i] <= 12'd0;
      end
    end else begin
      // done/fault are one-cycle pulses unless re-asserted below.
      done_o  <= 1'b0;
      fault_o <= 1'b0;

      if (clear_i) begin
        state        <= ST_IDLE;
        pc           <= 12'd0;
        sp           <= 3'd0;
        wait_count   <= 16'd0;
        busy_o       <= 1'b0;
        done_o       <= 1'b0;
        fault_o      <= 1'b0;
        fault_code_o <= FAULT_NONE;
      end else begin
        case (state)
          ST_IDLE: begin
            if (start_i) begin
              pc           <= entry_i;
              sp           <= 3'd0;
              wait_count   <= 16'd0;
              busy_o       <= 1'b1;
              fault_code_o <= FAULT_NONE;
              state        <= ST_RUN;
            end
          end

          ST_RUN: begin
            case (rom_data_i[63:60])
              OP_NOP, OP_MOVE, OP_ALU, OP_MEM_RD, OP_MEM_WR, OP_SERVICE: begin
                pc <= pc + 12'd1;
              end

              OP_WAIT: begin
                if (cond_true(rom_data_i[59:57])) begin
                  pc <= pc + 12'd1;
                end else begin
                  wait_count <= 16'd1;
                  state      <= ST_WAIT;
                end
              end

              OP_BRANCH: begin
                if (cond_true(rom_data_i[59:57])) begin
                  pc <= rom_data_i[56:45];
                end else begin
                  pc <= pc + 12'd1;
                end
              end

              OP_CALL: begin
                if (cond_true(rom_data_i[59:57])) begin
                  if (sp == 3'd4) begin
                    busy_o       <= 1'b0;
                    fault_o      <= 1'b1;
                    fault_code_o <= FAULT_CALL_OVERFLOW;
                    state        <= ST_IDLE;
                  end else begin
                    stack[sp[1:0]] <= pc + 12'd1;
                    sp        <= sp + 3'd1;
                    pc        <= rom_data_i[56:45];
                  end
                end else begin
                  pc <= pc + 12'd1;
                end
              end

              OP_RET: begin
                if (sp == 3'd0) begin
                  busy_o       <= 1'b0;
                  fault_o      <= 1'b1;
                  fault_code_o <= FAULT_RET_UNDERFLOW;
                  state        <= ST_IDLE;
                end else begin
                  sp <= sp - 3'd1;
                  pc <= stack[sp[1:0] - 2'd1];
                end
              end

              OP_HALT: begin
                busy_o <= 1'b0;
                done_o <= 1'b1;
                state  <= ST_IDLE;
              end

              OP_TRAP: begin
                busy_o       <= 1'b0;
                fault_o      <= 1'b1;
                fault_code_o <= FAULT_TRAP;
                state        <= ST_IDLE;
              end

              default: begin
                busy_o       <= 1'b0;
                fault_o      <= 1'b1;
                fault_code_o <= FAULT_ILLEGAL_OP;
                state        <= ST_IDLE;
              end
            endcase
          end

          ST_WAIT: begin
            if (cond_true(rom_data_i[59:57])) begin
              pc         <= pc + 12'd1;
              wait_count <= 16'd0;
              state      <= ST_RUN;
            end else if (wait_count >= wait_cap) begin
              busy_o       <= 1'b0;
              fault_o      <= 1'b1;
              fault_code_o <= FAULT_WAIT_TIMEOUT;
              state        <= ST_IDLE;
            end else begin
              wait_count <= wait_count + 16'd1;
            end
          end

          default: begin
            // Defensive: repair an unexpected state without hanging.
            state  <= ST_IDLE;
            busy_o <= 1'b0;
          end
        endcase
      end
    end
  end

endmodule

`endif
