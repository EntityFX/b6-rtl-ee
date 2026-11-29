// Hand-written RTL top level.  Four explicit phases drive a register file,
// address unit, ALU, decoder and memory handshake.  This is a logical CPU
// description: no guest executor, host arithmetic or device service is called.
//
// Data path:
//   fetch half -> W/decoder -> address unit -> memory operand -> ALU
//   -> RETIRE register file -> K/H branch override
//
// C/M16 is a single register, M0 is constant zero, and the stack pointer is
// M15.  Unsupported multi-transfer or floating operations raise trap in the
// decoder instead of silently doing nothing.
`ifndef BESM6_CORE_SV
`define BESM6_CORE_SV

module besm6_core (
  input  logic                     clk,
  input  logic                     rst,

  // Bootstrap K/H load (C# bootstrap starts at 0o2010, left half).
  input  logic                     boot_load_i,
  input  logic [14:0]              boot_k_i,
  input  logic                     boot_h_i,

  // Architectural/environment inputs from the frozen gate CPU boundary.
  input  logic                     clear_i,
  input  logic                     privileged_i,
  input  logic                     phase_fetch_i,
  input  logic                     fetch_valid_i,
  input  logic [47:0]              fetch_data_i,
  input  logic                     fault_i,
  input  logic                     completion_held_i,

  // External memory port.  The internal 8-word store buffer is visible on
  // store_word_o; RAS/CAS/refresh/arbitration are outside this module.
  input  logic                     ext_mem_ready_i,
  input  logic [47:0]              ext_mem_rdata_i,
  output logic                     mem_req_o,
  output logic                     mem_write_o,
  output logic [14:0]              mem_addr_o,
  output logic [47:0]              mem_wdata_o,
  output logic [49:0]              store_word_o,
  output logic [399:0]             store_buffer_flat_o,

  // Extracode stops at an explicit request/ack boundary.  No guest handler is
  // implemented by this RTL module; the external boundary must hold
  // completion_held_i until done.
  output logic                     extracode_req_o,
  input  logic                     extracode_done_i,
  input  logic [47:0]              extracode_result_i,

  // Observable architectural and phase state.
  output logic [14:0]              fetch_addr_o,
  output logic [6:0]               opcode_o,
  output logic [1:0]               stage_o,  // besm6_pkg::phase_t
  output logic                     rpk_o,
  output logic                     pvr_o,
  output logic                     spop_o,
  output logic                     izop_o,
  output logic                     retire_o,
  output logic                     hold_o,
  output logic                     valid_o,
  output logic                     unsupported_o,
  output logic                     trap_o,
  output logic                     halted_o,
  output logic [63:0]              retired_o,
  output logic [47:0]              a_o,
  output logic [47:0]              y_o,
  output logic [5:0]               r_o,
  output logic [14:0]              k_o,
  output logic                     h_o,
  output logic [14:0]              c_o,
  output logic                     apply_c_o,
  output logic [14:0]              ea_o,
  output logic [14:0]              effective_addr_o,
  output logic [224:0]             m_flat_o
);
  import besm6_pkg::*;

  logic [23:0] fetch_half;
  logic [23:0] w_q;
  logic [23:0] half_word;
  logic [14:0] ea_field;
  logic [3:0]  reg_field;
  logic [OPCODE_W-1:0] opcode;

  logic        d_valid;
  logic        d_unsupported;
  logic        d_trap;
  logic        d_halted;
  logic        d_privileged;
  logic        d_extracode;
  logic        d_write_memory;
  logic        d_write_a;
  logic        d_write_y;
  logic        d_write_r;
  logic        d_write_m;
  logic        d_write_c;
  logic        d_m_target_from_eff;
  logic        d_m_target_from_field;
  logic        d_branch;
  logic [2:0]  d_alu_op;
  logic [2:0]  d_rmode;
  logic [2:0]  d_a_source;
  logic [3:0]  d_m_source;
  logic [1:0]  d_y_source;
  logic [2:0]  d_branch_source;

  logic [14:0] selected_m;
  logic [14:0] branch_addr;
  logic        branch_take;

  logic [47:0] operand_from_mem;
  logic [47:0] operand_q;
  logic [51:0] alu_result;
  logic        alu_carry;
  logic        alu_zero;
  logic        alu_negative;
  logic        alu_unsupported;

  logic [47:0] a_next;
  logic [47:0] y_next;
  logic [5:0]  r_next;
  logic [14:0] c_next;
  logic [14:0] c_value;
  logic [14:0] m_next;
  logic [3:0]  m_write_addr;
  logic [14:0] m_reg_val;
  logic [14:0] m_target_val;
  logic [14:0] m_regs [1:15];
  logic [14:0] m_read [0:15];
  logic [224:0] m_flat;

  logic mem_write;
  logic mem_req;
  logic mem_ready;

  logic halted_q;
  logic atx_stack;
  logic m_write_en;
  logic c_write_en;
  logic privileged_reg0_form;
  logic trap_any;

  // The fetch half is live while IDLE; once PVR captures W, all later phases
  // decode the latched instruction even though K/H already points at the next
  // half-word.
  assign fetch_half = h_o ? fetch_data_i[23:0] : fetch_data_i[47:24];
  assign half_word = (stage_o == ST_IDLE) ? fetch_half : w_q;
  assign opcode = opcode_of(half_word);
  assign ea_field = address_of(half_word);
  assign reg_field = half_word[23:20];
  assign opcode_o = opcode;

  // Read view with a real M0=0 entry, so variable indexing never goes out of
  // bounds and the M0 rule is visible in one place.
  assign m_read[0] = 15'd0;
  for (genvar j = 1; j <= 15; j++) begin : gen_m_read
    assign m_read[j] = m_regs[j];
    assign m_regs[j] = m_flat[(j-1)*15 +: 15];
  end

  besm6_decoder u_decoder (
    .opcode_i(opcode),
    .privileged_i(privileged_i),
    .valid_o(d_valid),
    .unsupported_o(d_unsupported),
    .trap_o(d_trap),
    .halted_o(d_halted),
    .privileged_o(d_privileged),
    .extracode_o(d_extracode),
    .write_memory_o(d_write_memory),
    .write_a_o(d_write_a),
    .write_y_o(d_write_y),
    .write_r_o(d_write_r),
    .write_m_o(d_write_m),
    .write_c_o(d_write_c),
    .m_target_from_eff_o(d_m_target_from_eff),
    .m_target_from_field_o(d_m_target_from_field),
    .branch_o(d_branch),
    .alu_op_o(d_alu_op),
    .rmode_o(d_rmode),
    .a_source_o(d_a_source),
    .m_source_o(d_m_source),
    .y_source_o(d_y_source),
    .branch_source_o(d_branch_source)
  );

  besm6_address_unit u_address (
    .ea_field_i(ea_field),
    .reg_i(reg_field),
    .m1_i(m_regs[1]),  .m2_i(m_regs[2]),  .m3_i(m_regs[3]),
    .m4_i(m_regs[4]),  .m5_i(m_regs[5]),  .m6_i(m_regs[6]),
    .m7_i(m_regs[7]),  .m8_i(m_regs[8]),  .m9_i(m_regs[9]),
    .m10_i(m_regs[10]), .m11_i(m_regs[11]), .m12_i(m_regs[12]),
    .m13_i(m_regs[13]), .m14_i(m_regs[14]), .m15_i(m_regs[15]),
    .c_i(c_o),
    .apply_c_i(apply_c_o),
    .effective_addr_o(effective_addr_o),
    .selected_m_o(selected_m)
  );

  // Supervisor status-register forms (VTM/UTM with reg=0) are not modelled by
  // the plain M0=zero rule.  Raise an explicit trap instead of silently
  // discarding the write.
  assign privileged_reg0_form = privileged_i &&
      (reg_field == 4'd0) && (opcode == OP_VTM || opcode == OP_UTM);
  assign trap_any = d_trap || privileged_reg0_form;

  besm6_control u_control (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .phase_fetch_i(phase_fetch_i),
    .fetch_valid_i(fetch_valid_i),
    .mem_ready_i(mem_ready),
    .mem_write_i(mem_write),
    .fault_i(fault_i || trap_any),
    .completion_held_i(completion_held_i),
    .valid_i(d_valid),
    .queued_i(!d_unsupported),
    .halted_i(halted_q),
    .stage_o(stage_o),
    .rpk_o(rpk_o),
    .pvr_o(pvr_o),
    .spop_o(spop_o),
    .izop_o(izop_o),
    .retire_o(retire_o),
    .hold_o(hold_o),
    .retired_o(retired_o)
  );

  assign mem_write = izop_o && d_write_memory;
  assign mem_req = spop_o || mem_write;
  assign mem_req_o = mem_req;
  assign mem_write_o = mem_write;
  assign mem_addr_o = effective_addr_o;

  besm6_memory_if u_memory (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .req_i(mem_req),
    .write_i(mem_write),
    .addr_i(effective_addr_o),
    .wdata_i(a_o),
    .ext_ready_i(ext_mem_ready_i),
    .ext_rdata_i(ext_mem_rdata_i),
    .ready_o(mem_ready),
    .rdata_o(operand_from_mem),
    .store_word_o(store_word_o),
    .store_buffer_flat_o(store_buffer_flat_o)
  );
  assign mem_wdata_o = a_o;

  // Operand word is latched when the read handshake completes.  The ALU is
  // combinational and its result is published only by RETIRE.
  always_ff @(posedge clk or posedge rst) begin
    if (rst || clear_i) begin
      operand_q <= 48'd0;
    end else if (spop_o && mem_ready) begin
      operand_q <= operand_from_mem;
    end
  end

  besm6_alu u_alu (
    .a_i({4'b0000, a_o}),
    .b_i({4'b0000, operand_q}),
    .carry_in_i(1'b0),
    .op_i(d_alu_op),
    .result_o(alu_result),
    .carry_o(alu_carry),
    .zero_o(alu_zero),
    .negative_o(alu_negative),
    .unsupported_o(alu_unsupported)
  );

  // Branch conditions use registered architectural state.  UZA/U1A select
  // their zero/one definition from the R mode bits, matching floating.py.
  always_comb begin
    branch_take = 1'b0;
    if (d_branch) begin
      unique case (opcode)
        OP_UJ, OP_VJM: branch_take = 1'b1;
        OP_UZA: begin
          if (r_o[4])       branch_take = ~a_o[41];  // additive
          else if (r_o[3])  branch_take = a_o[47];   // multiplicative
          else if (r_o[2])  branch_take = (a_o == 48'd0);
          else              branch_take = 1'b0;
        end
        OP_U1A: begin
          if (r_o[4])       branch_take = a_o[41];
          else if (r_o[3])  branch_take = ~a_o[47];
          else if (r_o[2])  branch_take = (a_o != 48'd0);
          else              branch_take = 1'b0;
        end
        OP_VZM, OP_S36: branch_take = (selected_m == 15'd0);
        OP_V1M, OP_VLM: branch_take = (selected_m != 15'd0);
        default:        branch_take = 1'b0;
      endcase
    end

    unique case (d_branch_source)
      BS_EFFECTIVE: branch_addr = effective_addr_o;
      BS_FIELD:     branch_addr = ea_field;
      BS_MEMORY:    branch_addr = operand_q[14:0];
      default:      branch_addr = effective_addr_o;
    endcase
  end

  always_comb begin
    m_reg_val = m_read[reg_field];
    m_target_val = m_read[d_m_target_from_field ? ea_field[3:0]
                                                    : effective_addr_o[3:0]];

    a_next = alu_result[47:0];
    unique case (d_a_source)
      AS_ALU:      a_next = alu_result[47:0];
      AS_MEMORY:   a_next = operand_q;
      AS_INDEX_M:  a_next = selected_m;
      AS_Y:        a_next = y_o;
      AS_A_HOLD:   a_next = a_o;
      AS_R:        a_next = {42'b0, r_o};
      default:     a_next = alu_result[47:0];
    endcase

    unique case (d_y_source)
      YS_ALU:  y_next = alu_result[47:0];
      YS_A:    y_next = a_o;
      YS_ZERO: y_next = 48'd0;
      default: y_next = y_o;
    endcase

    // XTR and NTR are the two mode-register owners: XTR takes R from the
    // memory word bits 46:41; NTR takes R from the instruction address field.
    r_next = r_o;
    if (opcode == OP_XTR) begin
      r_next = operand_q[46:41];
    end else if (opcode == OP_NTR) begin
      r_next = ea_field[5:0];
    end else begin
      unique case (d_rmode)
        RS_LOG:  r_next = (r_o & 6'b100011) | 6'b000100;
        RS_ADD:  r_next = (r_o & 6'b100011) | 6'b010000;
        RS_MULT: r_next = (r_o & 6'b100011) | 6'b001000;
        default: r_next = r_o;
      endcase
    end

    c_value = (opcode == OP_WTC) ? operand_q[14:0] : effective_addr_o;
    c_next = c_value;

    if (d_m_target_from_eff) begin
      m_write_addr = effective_addr_o[3:0];
    end else if (d_m_target_from_field) begin
      m_write_addr = ea_field[3:0];
    end else begin
      m_write_addr = reg_field;
    end

    unique case (d_m_source)
      MS_ZERO:     m_next = 15'd0;
      MS_FIELD:    m_next = ea_field;
      MS_EFF:      m_next = effective_addr_o;
      MS_A_LOW:    m_next = a_o[14:0];
      MS_INDEX_M:  m_next = selected_m;
      MS_M_REG:    m_next = m_reg_val;
      MS_M_TARGET: m_next = m_target_val;
      MS_M_PLUS_M: m_next = m_target_val + m_reg_val;
      MS_PC:       m_next = k_o;
      MS_M_PLUS_1: m_next = selected_m + 15'd1;
      default:     m_next = 15'd0;
    endcase
  end

  // ATX increments M[reg] only for the architectural stack form addr=0/reg=15.
  // VLM increments M[reg] only when its branch condition is true.
  assign atx_stack = (opcode == OP_ATX) &&
                     (ea_field == 15'd0) && (reg_field == 4'd15);
  assign m_write_en = d_write_m &&
                      ((opcode != OP_ATX) || atx_stack) &&
                      ((opcode != OP_VLM) || branch_take);

  // UTC/WTC leave C untouched when the new value is zero; ApplyC is consumed
  // by the next instruction in all cases.
  assign c_write_en = d_write_c &&
                      ((opcode != OP_UTC && opcode != OP_WTC) ||
                       (c_value != 15'd0));

  besm6_arch_regs u_regs (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .fetch_capture_i(pvr_o),
    .retire_i(retire_o),
    .w_i(fetch_half),
    .ea_field_i(ea_field),
    .reg_i(reg_field),
    .a_next_i(a_next),
    .y_next_i(y_next),
    .r_next_i(r_next),
    .c_next_i(c_next),
    .m_next_i(m_next),
    .m_write_addr_i(m_write_addr),
    .m_write_i(m_write_en),
    .write_a_i(d_write_a),
    .write_y_i(d_write_y),
    .write_r_i(d_write_r),
    .write_c_i(c_write_en),
    .branch_take_i(branch_take),
    .branch_addr_i(branch_addr),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .apply_c_o(apply_c_o),
    .ea_o(ea_o),
    .w_o(w_q),
    .reg_observed_o(),
    .m_flat_o(m_flat)
  );

  always_ff @(posedge clk or posedge rst) begin
    if (rst || clear_i) begin
      halted_q <= 1'b0;
    end else if (retire_o && d_halted) begin
      halted_q <= 1'b1;
    end
  end

  assign fetch_addr_o = k_o;
  assign m_flat_o = m_flat;

  assign extracode_req_o = d_extracode && izop_o && !extracode_done_i;
  assign valid_o = d_valid && !halted_q;
  assign unsupported_o = d_unsupported;
  assign trap_o = trap_any || fault_i;
  assign halted_o = halted_q;

endmodule

`endif  // BESM6_CORE_SV
