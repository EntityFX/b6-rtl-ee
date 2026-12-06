    // ---------------------------------------------------------------------
    // EX/MEM-WB register.
    // ---------------------------------------------------------------------
    assign ex_wb_valid_o       = ex_wb_valid_q;
    assign ex_wb_w_o           = ex_wb_w_q;
    assign ex_wb_k_o           = ex_wb_k_q;
    assign ex_wb_h_o           = ex_wb_h_q;
    assign ex_wb_fetch_fault_o = ex_wb_fault_q;

    // MEM-WB cannot commit while its store transaction is still pending.  The
    // data port is held/valid until the external handshake completes; a store
    // accepted earlier stays latched in ex_wb_store_accepted_q so a later
    // completion/fault hold cannot repeat it.
    wire wb_store          = ex_wb_valid_q && ex_wb_supported_q &&
                             ex_wb_store_q;
    wire wb_store_nonzero  = (ex_wb_store_addr_q != {ADDR_W{1'b0}});
    wire wb_stack_step     = wb_stack_busy && !stk_gap_q;
    wire wb_stack_txn      = wb_stk_do_write || wb_stk_do_read;
    wire wb_stack_zero     = (wb_stk_addr == {ADDR_W{1'b0}});
    // A store/load with a live transaction owns the single data port.  A
    // zero-address stack step uses no transaction and can complete directly.
    wire port_enable       = !clear_i && !halted_q && !fault_q && !fatal_q &&
                             !dbg_abort_commit;
    wire port_stack        = port_enable && wb_stack_step;
    wire port_store        = port_enable && !port_stack && wb_store &&
                             wb_store_nonzero && !ex_wb_store_accepted_q;
    wire port_read         = port_enable && !port_stack && !port_store &&
                             ex_read_req && !ex_read_done_q;
    wire mem_req_pending   = (port_stack && wb_stack_txn && !wb_stack_zero) ||
                             port_store || port_read;
    wire mem_write_pending = port_stack ? (wb_stk_do_write && !wb_stack_zero)
                                        : port_store;
    wire [ADDR_W-1:0] mem_addr_sel = port_stack ? wb_stk_addr
                                   : port_store ? ex_wb_store_addr_q
                                   : id_ex_ea_q;
    wire [WORD_W-1:0] mem_wdata_sel = port_stack ? wb_stk_wdata
                                    : ex_wb_store_data_q;
    wire read_accept       = mem_ready && !mem_write_pending;
    wire write_accept      = mem_ready && mem_write_pending;
    wire wb_stack_txn_done = !wb_stack_txn || wb_stack_zero ||
                             (port_stack &&
                              (wb_stk_do_write ? write_accept : read_accept));
    wire wb_store_accept_now = wb_store && wb_store_nonzero && port_store &&
                               write_accept;
    wire wb_store_done     = wb_store && (!wb_store_nonzero ||
                             ex_wb_store_accepted_q || wb_store_accept_now);
    wire wb_store_wait     = wb_store && !wb_store_done;
    assign ex_read_accept  = port_read && read_accept;
    wire ex_read_wait      = ex_read_req &&
                             !(ex_read_done_q || ex_read_accept);
    // Kept as an explicit comment/hook: a nonzero MEM-WB store owns the port
    // over a younger EX read, so the read waits for the next free cycle.
    wire ex_port_conflict  = ex_read_req && wb_store && wb_store_nonzero &&
                             !ex_wb_store_accepted_q;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            ex_wb_valid_q          <= 1'b0;
            ex_wb_w_q              <= 24'd0;
            ex_wb_k_q              <= {ADDR_W{1'b0}};
            ex_wb_h_q              <= 1'b0;
            ex_wb_fault_q          <= 1'b0;
            ex_wb_supported_q      <= 1'b0;
            ex_wb_opcode_q         <= {OPCODE_W{1'b0}};
            ex_wb_ea_field_q       <= {ADDR_W{1'b0}};
            ex_wb_ea_q             <= {ADDR_W{1'b0}};
            ex_wb_reg_q            <= 4'd0;
            ex_wb_rmode_q          <= RS_HOLD;
            ex_wb_fp_active_q      <= 1'b0;
            ex_wb_fp_op_q          <= FPU_NONE;
            ex_wb_extracode_q      <= 1'b0;
            ex_wb_ext_a_q          <= {WORD_W{1'b0}};
            ex_wb_ext_r_we_q       <= 1'b0;
            ex_wb_ext_r_q          <= 6'd0;
            ex_wb_ext_halt_q       <= 1'b0;
            ex_wb_ext_trap_q       <= 1'b0;
            ex_wb_ext_unsup_q      <= 1'b0;
            ex_wb_ext_vector_q     <= 1'b0;
            ex_wb_ext_vector_addr_q<= 9'd0;
            ex_wb_ext_skip_q       <= 1'b0;
            ex_wb_write_a_q        <= 1'b0;
            ex_wb_write_y_q        <= 1'b0;
            ex_wb_write_r_q        <= 1'b0;
            ex_wb_write_c_q        <= 1'b0;
            ex_wb_stack_q          <= 1'b0;
            ex_wb_operand_read_q   <= 1'b0;
            ex_wb_m_write_addr_q   <= 4'd0;
            ex_wb_m_write_en_q     <= 1'b0;
            ex_wb_m_write_b_addr_q <= 4'd0;
            ex_wb_m_write_b_next_q <= {ADDR_W{1'b0}};
            ex_wb_m_write_b_en_q   <= 1'b0;
            ex_wb_store_q          <= 1'b0;
            ex_wb_store_addr_q     <= {ADDR_W{1'b0}};
            ex_wb_store_data_q     <= {WORD_W{1'b0}};
            ex_wb_store_accepted_q <= 1'b0;
            ex_wb_branch_take_q    <= 1'b0;
            ex_wb_branch_addr_q    <= {ADDR_W{1'b0}};
            ex_wb_load_q           <= 1'b0;
            ex_wb_operand_q        <= {WORD_W{1'b0}};
            ex_wb_a_source_q       <= AS_ALU;
            ex_wb_y_source_q       <= YS_HOLD;
            ex_wb_alu_op_q         <= ALU_PASS_A;
            ex_wb_a_q              <= {WORD_W{1'b0}};
            ex_wb_a_next_q         <= {WORD_W{1'b0}};
            ex_wb_y_next_q         <= {WORD_W{1'b0}};
            ex_wb_r_next_q         <= 6'd0;
            ex_wb_m_next_q         <= {ADDR_W{1'b0}};
            stk_step_q             <= 2'd0;
            stk_gap_q              <= 1'b0;
            stk_done_q             <= 1'b0;
            stk_operand_q          <= {WORD_W{1'b0}};
        end else if (clear_i) begin
            ex_wb_valid_q          <= 1'b0;
            ex_wb_w_q              <= 24'd0;
            ex_wb_k_q              <= {ADDR_W{1'b0}};
            ex_wb_h_q              <= 1'b0;
            ex_wb_fault_q          <= 1'b0;
            ex_wb_supported_q      <= 1'b0;
            ex_wb_opcode_q         <= {OPCODE_W{1'b0}};
            ex_wb_ea_field_q       <= {ADDR_W{1'b0}};
            ex_wb_ea_q             <= {ADDR_W{1'b0}};
            ex_wb_reg_q            <= 4'd0;
            ex_wb_rmode_q          <= RS_HOLD;
            ex_wb_fp_active_q      <= 1'b0;
            ex_wb_fp_op_q          <= FPU_NONE;
            ex_wb_extracode_q      <= 1'b0;
            ex_wb_ext_a_q          <= {WORD_W{1'b0}};
            ex_wb_ext_r_we_q       <= 1'b0;
            ex_wb_ext_r_q          <= 6'd0;
            ex_wb_ext_halt_q       <= 1'b0;
            ex_wb_ext_trap_q       <= 1'b0;
            ex_wb_ext_unsup_q      <= 1'b0;
            ex_wb_ext_vector_q     <= 1'b0;
            ex_wb_ext_vector_addr_q<= 9'd0;
            ex_wb_ext_skip_q       <= 1'b0;
            ex_wb_write_a_q        <= 1'b0;
            ex_wb_write_y_q        <= 1'b0;
            ex_wb_write_r_q        <= 1'b0;
            ex_wb_write_c_q        <= 1'b0;
            ex_wb_stack_q          <= 1'b0;
            ex_wb_operand_read_q   <= 1'b0;
            ex_wb_m_write_addr_q   <= 4'd0;
            ex_wb_m_write_en_q     <= 1'b0;
            ex_wb_m_write_b_addr_q <= 4'd0;
            ex_wb_m_write_b_next_q <= {ADDR_W{1'b0}};
            ex_wb_m_write_b_en_q   <= 1'b0;
            ex_wb_store_q          <= 1'b0;
            ex_wb_store_addr_q     <= {ADDR_W{1'b0}};
            ex_wb_store_data_q     <= {WORD_W{1'b0}};
            ex_wb_store_accepted_q <= 1'b0;
            ex_wb_branch_take_q    <= 1'b0;
            ex_wb_branch_addr_q    <= {ADDR_W{1'b0}};
            ex_wb_load_q           <= 1'b0;
            ex_wb_operand_q        <= {WORD_W{1'b0}};
            ex_wb_a_source_q       <= AS_ALU;
            ex_wb_y_source_q       <= YS_HOLD;
            ex_wb_alu_op_q         <= ALU_PASS_A;
            ex_wb_a_q              <= {WORD_W{1'b0}};
            ex_wb_a_next_q         <= {WORD_W{1'b0}};
            ex_wb_y_next_q         <= {WORD_W{1'b0}};
            ex_wb_r_next_q         <= 6'd0;
            ex_wb_m_next_q         <= {ADDR_W{1'b0}};
            stk_step_q             <= 2'd0;
            stk_gap_q              <= 1'b0;
            stk_done_q             <= 1'b0;
            stk_operand_q          <= {WORD_W{1'b0}};
        end else if (flush_all_i || clear_i || hazard_flush_ex_wb_o ||
                     (retire && (wb_ext_vector || wb_intercept_take)) ||
                     irq_take || wb_sup_ret || dbg_abort_commit ||
                     wb_dbg_arm_redirect) begin
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
        end else if (wb_hold) begin
            // Hold the committing store until memory is ready.  If the store
            // handshake completed in this cycle, remember it so a following
            // completion/fault hold cannot repeat the external write.
            if (wb_store_accept_now)
                ex_wb_store_accepted_q <= 1'b1;
        end else if (wb_stack_busy) begin
            // Hold the stack instruction in MEM-WB and advance its memory
            // micro-sequence.  ID/EX and IF/ID are frozen by stack_id_hold.
            ex_wb_store_accepted_q <= 1'b0;
            if (stk_gap_q) begin
                stk_gap_q <= 1'b0;
            end else if (wb_stk_fire) begin
                if (wb_stk_last) begin
                    stk_done_q <= 1'b1;
                    if (wb_stk_do_read)
                        stk_operand_q <= mem_rdata;
                end else begin
                    stk_step_q <= stk_step_q + 2'd1;
                    stk_gap_q  <= 1'b1;
                end
            end
        end else if (ex_mem_hold || ex_ext_hold) begin
            // EX must wait, so MEM-WB takes a bubble after the current
            // instruction (which still commits on this edge).
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
        end else if (selfmod_flush_id_ex) begin
            // The younger EX instruction was discarded by store-to-fetch
            // coherence; do not let it enter MEM-WB after the committing
            // store.  The committing store itself still retires.
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
        end else begin
            ex_wb_valid_q          <= id_ex_valid_q;
            ex_wb_w_q              <= id_ex_w_q;
            ex_wb_k_q              <= id_ex_k_q;
            ex_wb_h_q              <= id_ex_h_q;
            ex_wb_fault_q          <= id_ex_fault_q || ex_data_fault;
            ex_wb_supported_q      <= id_ex_supported_q;
            ex_wb_opcode_q         <= id_ex_opcode_q;
            ex_wb_ea_field_q       <= id_ex_ea_field_q;
            ex_wb_ea_q             <= id_ex_ea_q;
            ex_wb_reg_q            <= id_ex_reg_q;
            ex_wb_rmode_q          <= id_ex_rmode_q;
            ex_wb_fp_active_q      <= ex_is_fpu;
            ex_wb_fp_op_q          <= id_ex_fp_op_q;
            ex_wb_extracode_q      <= ex_ext_active;
            ex_wb_ext_a_q          <= ext_a_result;
            ex_wb_ext_r_we_q       <= ex_ext_active && ext_r_we;
            ex_wb_ext_r_q          <= ext_r_result;
            ex_wb_ext_halt_q       <= ex_ext_active && ext_halt;
            ex_wb_ext_trap_q       <= ex_ext_active && ext_trap;
            ex_wb_ext_unsup_q      <= ex_ext_active && ext_unsup;
            ex_wb_ext_vector_q     <= ex_ext_active && ext_vector_valid;
            ex_wb_ext_vector_addr_q<= ext_vector_addr;
            ex_wb_ext_skip_q       <= ex_ext_active && !id_ex_h_q;
            ex_wb_write_a_q        <= ex_ext_active ? ext_a_we : ex_write_a;
            ex_wb_write_y_q        <= ex_write_y;
            ex_wb_write_r_q        <= ex_ext_active
                                      ? (id_ex_write_r_q || ext_r_we)
                                      : ex_write_r;
            ex_wb_write_c_q        <= id_ex_write_c_q;
            ex_wb_stack_q          <= id_ex_stack_multi_q;
            ex_wb_operand_read_q   <= id_ex_operand_read_q;
            ex_wb_m_write_addr_q   <= ex_ext_active ? 4'd14 : ex_m_write_addr;
            ex_wb_m_write_en_q     <= ex_ext_active ? ext_m14_we : ex_m_write_en;
            ex_wb_m_write_b_addr_q <= ex_ext_active ? 4'd0 : ex_m_write_b_addr;
            ex_wb_m_write_b_next_q <= ex_ext_active
                                      ? {ADDR_W{1'b0}} : ex_m_write_b_next;
            ex_wb_m_write_b_en_q   <= ex_ext_active ? 1'b0 : ex_m_write_b_en;
            ex_wb_store_q          <= id_ex_write_memory_q;
            ex_wb_store_addr_q     <= id_ex_ea_q;
            ex_wb_store_data_q     <= id_ex_a_q;
            ex_wb_store_accepted_q <= 1'b0;
            ex_wb_branch_take_q    <= ex_branch_take;
            ex_wb_branch_addr_q    <= ex_branch_addr;
            ex_wb_load_q           <= ex_is_load;
            ex_wb_operand_q        <= ex_read_done_q ? ex_read_data_q
                                   : ex_read_req   ? mem_rdata
                                   : {WORD_W{1'b0}};
            ex_wb_a_source_q       <= id_ex_a_source_q;
            ex_wb_y_source_q       <= id_ex_y_source_q;
            ex_wb_alu_op_q         <= id_ex_alu_op_q;
            ex_wb_a_q              <= id_ex_a_q;
            ex_wb_a_next_q         <= ex_a_next;
            ex_wb_y_next_q         <= ex_y_next;
            ex_wb_r_next_q         <= ex_r_next;
            ex_wb_m_next_q         <= ex_ext_active ? id_ex_ea_q : ex_m_next;
            stk_step_q             <= 2'd0;
            stk_gap_q              <= 1'b0;
            stk_done_q             <= 1'b0;
        end
    end

    // One-cycle MEM-WB pre-advance for vector-entering extracodes.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            vec_entry_wait_q <= 1'b0;
            vec_entry_pre_q  <= 1'b0;
        end else if (clear_i) begin
            vec_entry_wait_q <= 1'b0;
            vec_entry_pre_q  <= 1'b0;
        end else begin
            if (ex_ext_vector_entering_wb)
                vec_entry_wait_q <= 1'b1;
            else if (vec_entry_wait_q)
                vec_entry_wait_q <= 1'b0;

            if (vec_entry_wait_q && wb_ext_vector)
                vec_entry_pre_q <= 1'b1;
            else if (vec_entry_pre_q)
                vec_entry_pre_q <= 1'b0;
        end
    end

    // IRQ K/H pre-advance flag.  Set for one cycle before the IRQ-retiring
    // instruction commits; sticky while that instruction is held in MEM-WB so
    // the advance is never repeated, and cleared when it leaves MEM-WB.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            irq_pre_q <= 1'b0;
        end else if (clear_i) begin
            irq_pre_q <= 1'b0;
        end else if (!ex_wb_valid_q || retire || dbg_abort_commit ||
                     fault_flush || halt_flush || flush_all_i) begin
            irq_pre_q <= 1'b0;
        end else if (irq_wants && !irq_pre_q) begin
            irq_pre_q <= 1'b1;
        end
    end

    assign arch_fetch_capture = retire ? !(vec_entry_pre_q || irq_pre_q)
                                       : ((vec_entry_wait_q && wb_ext_vector) ||
                                          (irq_wants && !irq_pre_q));

