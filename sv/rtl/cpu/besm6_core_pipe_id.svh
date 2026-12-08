    // ---------------------------------------------------------------------
    // ID: decode and operand read.
    // ---------------------------------------------------------------------
    logic [23:0]            id_w;
    logic [OPCODE_W-1:0]    id_opcode;
    logic [ADDR_W-1:0]      id_ea_field;
    logic [3:0]             id_reg;

    assign id_w        = if_id_w_q;
    assign id_opcode   = opcode_of(id_w);
    assign id_ea_field = address_of(id_w);
    assign id_reg      = id_w[23:20];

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
    logic        d_operand_read;
    logic        d_mem_first_write;
    logic        d_mem_read;
    logic [1:0]  d_read_addr_sel;
    logic        d_first_addr_sel;
    logic        d_m15_dec;
    logic        d_m15_inc;
    logic        d_stack_load;
    logic        d_write_m_extra;
    logic        d_fp_active;
    logic [4:0]  d_fp_op;
    logic [2:0]  d_alu_op;
    logic [2:0]  d_rmode;
    logic [2:0]  d_a_source;
    logic [3:0]  d_m_source;
    logic [2:0]  d_y_source;
    logic [2:0]  d_branch_source;

    besm6_decoder u_decoder (
        .opcode_i(id_opcode),
        .privileged_i(1'b0),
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
        .operand_read_o(d_operand_read),
        .mem_first_write_o(d_mem_first_write),
        .mem_read_o(d_mem_read),
        .read_addr_sel_o(d_read_addr_sel),
        .first_addr_sel_o(d_first_addr_sel),
        .m15_dec_o(d_m15_dec),
        .m15_inc_o(d_m15_inc),
        .stack_load_o(d_stack_load),
        .write_m_extra_o(d_write_m_extra),
        .fp_active_o(d_fp_active),
        .fp_op_o(d_fp_op),
        .alu_op_o(d_alu_op),
        .rmode_o(d_rmode),
        .a_source_o(d_a_source),
        .m_source_o(d_m_source),
        .y_source_o(d_y_source),
        .branch_source_o(d_branch_source)
    );

    // Architectural registers read port.
    logic [WORD_W-1:0]      arch_a;
    logic [WORD_W-1:0]      arch_y;
    logic [5:0]             arch_r;
    logic [ADDR_W-1:0]      arch_c;
    logic                   arch_c_active;
    logic [224:0]           arch_m_flat;
    logic [ADDR_W-1:0]      m_arch [0:15];

    assign m_arch[0] = {ADDR_W{1'b0}};
    for (genvar mi = 1; mi <= 15; mi++) begin : gen_m_arch
        assign m_arch[mi] = arch_m_flat[(mi-1)*ADDR_W +: ADDR_W];
    end
    for (genvar mh = 16; mh <= 31; mh++) begin : gen_m_hi_arch
        assign m_hi_arch[mh] = arch_m_hi_flat[(mh-16)*ADDR_W +: ADDR_W];
    end

    // Read the 5-bit supervisor register file (M16..M31) or the ordinary
    // 4-bit M[].  M17=PSW, M23=SPSW, M26=ERET, M27=IRET are part of the flat
    // image produced by besm6_arch_regs.
    function automatic logic [ADDR_W-1:0] m_read_any(input logic [4:0] idx);
        if (idx == 5'd0)
            m_read_any = {ADDR_W{1'b0}};
        else if (idx < 5'd16)
            m_read_any = m_arch[idx[3:0]];
        else
            m_read_any = m_hi_arch[idx];
    endfunction

    // Supported M3b1 opcode sets.  The ordinary set is the M3a datapath; the
    // FPU set is the complete decoder floating group; every decoder extracode
    // (E50-E77 plus the supervisor forms) enters the real service boundary.
    // STOP and native dispatch stay unsupported (M3b2).
    logic id_is_ordinary;
    always_comb begin
        id_is_ordinary = 1'b0;
        unique case (id_opcode)
            OP_AAX, OP_AEX, OP_AOX,
            OP_XTA, OP_ATX, OP_ITA,
            OP_XTR, OP_NTR, OP_UTC, OP_WTC,
            OP_ATI, OP_MTJ, OP_J_PLUS_M, OP_VTM, OP_UTM,
            OP_STX, OP_XTS, OP_ITS, OP_STI,
            OP_UJ, OP_VJM, OP_VZM, OP_V1M, OP_S36, OP_VLM,
            OP_UZA, OP_U1A, OP_STOP:
                id_is_ordinary = 1'b1;
            default:
                id_is_ordinary = 1'b0;
        endcase
    end

    // The decoder raises d_fp_active only for the floating group, so it already
    // encodes the 20-opcode FPU set.  Reusing that output avoids a second
    // 20-way opcode compare in ID.
    logic id_is_fpu;
    assign id_is_fpu = d_fp_active;

    logic id_is_ext;
    assign id_is_ext = d_extracode && !d_fp_active;

    // ReturnFromInterrupt: IJ executed while SupervisorMode != Mathematical is
    // the C# return operation, not a new extracode vector.  It forms no EA and
    // reads no operand; the saved M26/M27/M23 image restores K/H/ApplyC/mode.
    assign id_sup_ret_instr = if_id_valid_q && (id_opcode == OP_IJ) &&
                              (sup_mode != 2'd0);

    // The stack forms rely on the decoder's multi-transfer fields.  Checking
    // them here keeps every one of those decoder outputs live and turns a
    // future decoder change into an explicit unsupported instruction rather
    // than a wrong memory sequence.
    localparam logic [1:0] RA_EFF       = 2'd0;
    localparam logic [1:0] RA_M15_MINUS = 2'd1;
    localparam logic [1:0] RA_STI_LOAD  = 2'd2;

    logic id_stack_fields_ok;
    always_comb begin
        id_stack_fields_ok = 1'b1;
        unique case (id_opcode)
            OP_STX: id_stack_fields_ok = d_mem_first_write && d_mem_read &&
                !d_first_addr_sel && (d_read_addr_sel == RA_M15_MINUS) &&
                d_m15_dec && !d_m15_inc && !d_write_m_extra;
            OP_XTS: id_stack_fields_ok = d_mem_first_write && d_mem_read &&
                d_first_addr_sel && (d_read_addr_sel == RA_EFF) &&
                d_m15_inc && !d_m15_dec && !d_write_m_extra;
            OP_ITS: id_stack_fields_ok = d_mem_first_write && !d_mem_read &&
                d_first_addr_sel && (d_read_addr_sel == RA_EFF) &&
                d_m15_inc && !d_m15_dec && !d_write_m_extra;
            OP_STI: id_stack_fields_ok = !d_mem_first_write && d_mem_read &&
                (d_read_addr_sel == RA_STI_LOAD) && d_write_m_extra &&
                !d_first_addr_sel && !d_m15_dec && !d_m15_inc;
            default: id_stack_fields_ok = 1'b1;
        endcase
    end

    logic id_supported;
    always_comb begin
        // A fetch-fault-tagged instruction is still allowed into the pipeline:
        // it must reach MEM-WB to become a precise exception.  STOP is an
        // ordinary retiring instruction (decoder d_halted), not unsupported.
        id_supported = if_id_valid_q &&
                       id_stack_fields_ok &&
                       d_valid && !d_unsupported && !d_trap &&
                       ((id_opcode != OP_STOP) || d_halted) &&
                       ((id_is_ordinary && !d_privileged &&
                         !d_extracode && !d_fp_active) ||
                        (id_is_fpu && d_fp_active && !d_extracode) ||
                        (id_is_ext && d_extracode));
    end

    // C/ApplyC are commit-time state.  The instruction in ID gets the C value
    // installed by its immediate predecessor and ApplyC exactly when that
    // predecessor writes a nonzero C.  In a contiguous stream the predecessor
    // is in EX1; after a C stall it is in EX2 and then in MEM-WB, so EX2 must
    // also be consulted before falling back to the committed c_active_o.
    logic              id_c_active;
    logic [ADDR_W-1:0] id_c_val;
    always_comb begin
        id_c_active = id_ex_valid_q ? id_ex_write_c_q :
                     ex2_valid_q   ? ex2_write_c_q :
                     ex_wb_valid_q ? wb_c_write_actual : arch_c_active;
        id_c_val   = (fwd_c_o == FWD_WB) ? wb_c_next : arch_c;
    end

