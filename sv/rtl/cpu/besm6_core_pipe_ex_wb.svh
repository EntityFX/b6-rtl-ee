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
    // M3.1 ordering interlock.  A store that is one stage ahead of the load
    // (in EX2) has not reached the store buffer yet.  The load must not issue
    // its read before that older store is accepted, or it would bypass the
    // store-to-load forwarding.  Blocking here serialises store -> load
    // exactly as the old EX/WB port arbitration did.
    wire ex2_store_ahead   = ex2_valid_q && ex2_store_q &&
                             (ex2_store_addr_q != {ADDR_W{1'b0}});
    // A store/load with a live transaction owns the single data port.  A
    // zero-address stack step uses no transaction and can complete directly.
    wire port_enable       = !clear_i && !halted_q && !fault_q && !fatal_q &&
                             !dbg_abort_commit;
    // "Intent" is the transaction the stage wants; port_mmu_fault then vetoes
    // the external request but still completes the owner with a precise fault.
    assign port_stack      = port_enable && wb_stack_step;
    assign port_store      = port_enable && !port_stack && wb_store &&
                             wb_store_nonzero && !ex_wb_store_accepted_q;
    assign port_read       = port_enable && !port_stack && !port_store &&
                             ex_read_req && !ex_read_done_q &&
                             !ex2_store_ahead;
    assign mem_addr_sel = port_stack ? wb_stk_addr
                        : port_store ? ex_wb_store_addr_q
                        : id_ex_ea_q;
    wire port_stack_txn = port_stack && wb_stack_txn && !wb_stack_zero;
    assign port_is_stack     = port_stack_txn;
    assign mmu_data_is_write = port_stack ? wb_stk_do_write : port_store;
    assign port_mmu_fault    = mmu_data_fault &&
                               (port_stack_txn || port_store || port_read);
    wire port_stack_ok = port_stack_txn && !port_mmu_fault;
    wire port_store_ok = port_store && !port_mmu_fault;
    wire port_read_ok  = port_read && !port_mmu_fault;
    assign mem_req_pending   = port_stack_ok || port_store_ok || port_read_ok;
    assign mem_write_pending = port_stack_ok ? wb_stk_do_write
                                              : port_store_ok;
    wire [WORD_W-1:0] mem_wdata_sel = port_stack ? wb_stk_wdata
                                    : ex_wb_store_data_q;
    wire read_accept       = mem_ready && !mem_write_pending;
    wire write_accept      = mem_ready && mem_write_pending;
    wire wb_stack_mmu_fault = port_stack_txn && port_mmu_fault;
    assign mmu_stack_fault = wb_stack_mmu_fault;
    wire wb_stack_txn_done = !wb_stack_txn || wb_stack_zero ||
                             wb_stack_mmu_fault ||
                             (port_stack &&
                              (wb_stk_do_write ? write_accept : read_accept));
    wire wb_store_accept_now = wb_store && wb_store_nonzero && port_store_ok &&
                               write_accept;
    assign mmu_store_fault = port_store && port_mmu_fault;
    wire wb_store_done     = wb_store && (!wb_store_nonzero ||
                             ex_wb_store_accepted_q || wb_store_accept_now ||
                             mmu_store_fault);
    wire wb_store_wait     = wb_store && !wb_store_done;
    // A faulted EX read completes locally with zero data.  It is latched into
    // ex_mmu_read_fault_q and becomes a precise MEM-WB exception.
    assign ex_mmu_read_fault_accept = port_read && port_mmu_fault;
    assign ex_read_accept  = (port_read_ok && read_accept) ||
                             ex_mmu_read_fault_accept;
    wire ex_read_wait      = ex_read_req &&
                             (ex2_store_ahead ||
                              !(ex_read_done_q || ex_read_accept));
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
            ex_wb_mmu002_q         <= 2'd0;
            ex_wb_mmu_fault_q      <= 1'b0;
            ex_wb_mmu_kind_q       <= 2'd0;
            ex_wb_mmu_page_q       <= 5'd0;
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
            stk_mmu_fault_q        <= 1'b0;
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
            ex_wb_mmu002_q         <= 2'd0;
            ex_wb_mmu_fault_q      <= 1'b0;
            ex_wb_mmu_kind_q       <= 2'd0;
            ex_wb_mmu_page_q       <= 5'd0;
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
            stk_mmu_fault_q        <= 1'b0;
        end else if (flush_all_i || clear_i || hazard_flush_ex_wb_o ||
                     (retire && (wb_ext_vector || wb_intercept_take)) ||
                     irq_take || wb_sup_ret || dbg_abort_commit ||
                     mmu_trap_entry || mmu002_redirect || psw_redirect ||
                     wb_dbg_arm_redirect) begin
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
            stk_mmu_fault_q <= 1'b0;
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
            if (wb_stack_mmu_fault)
                stk_mmu_fault_q <= 1'b1;
        end else if (store_coh_valid && ex2_valid_q) begin
            // Self-modifying store committed while the oldest younger
            // instruction is in EX2.  It must be re-fetched, not allowed to
            // enter MEM-WB, so insert a bubble instead of capturing EX2.
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
        end else begin
            // M3.1: MEM-WB is fed by the registered EX1/EX2 payload.  EX holds
            // already insert a bubble in EX2, so this stage only needs its own
            // hold/flush priorities (handled above).
            ex_wb_valid_q          <= ex2_valid_q;
            ex_wb_w_q              <= ex2_w_q;
            ex_wb_k_q              <= ex2_k_q;
            ex_wb_h_q              <= ex2_h_q;
            ex_wb_fault_q          <= ex2_fault_q;
            ex_wb_supported_q      <= ex2_supported_q;
            ex_wb_opcode_q         <= ex2_opcode_q;
            ex_wb_ea_field_q       <= ex2_ea_field_q;
            ex_wb_ea_q             <= ex2_ea_q;
            ex_wb_reg_q            <= ex2_reg_q;
            ex_wb_rmode_q          <= ex2_rmode_q;
            ex_wb_fp_active_q      <= ex2_fp_active_q;
            ex_wb_fp_op_q          <= ex2_fp_op_q;
            ex_wb_extracode_q      <= ex2_extracode_q;
            ex_wb_mmu002_q         <= ex2_mmu002_q;
            ex_wb_mmu_fault_q      <= ex2_mmu_fault_q;
            ex_wb_mmu_kind_q       <= ex2_mmu_kind_q;
            ex_wb_mmu_page_q       <= ex2_mmu_page_q;
            ex_wb_ext_a_q          <= ex2_ext_a_q;
            ex_wb_ext_r_we_q       <= ex2_ext_r_we_q;
            ex_wb_ext_r_q          <= ex2_ext_r_q;
            ex_wb_ext_halt_q       <= ex2_ext_halt_q;
            ex_wb_ext_trap_q       <= ex2_ext_trap_q;
            ex_wb_ext_unsup_q      <= ex2_ext_unsup_q;
            ex_wb_ext_vector_q     <= ex2_ext_vector_q;
            ex_wb_ext_vector_addr_q<= ex2_ext_vector_addr_q;
            ex_wb_ext_skip_q       <= ex2_ext_skip_q;
            ex_wb_write_a_q        <= ex2_write_a_q;
            ex_wb_write_y_q        <= ex2_write_y_q;
            ex_wb_write_r_q        <= ex2_write_r_q;
            ex_wb_write_c_q        <= ex2_write_c_q;
            ex_wb_stack_q          <= ex2_stack_q;
            ex_wb_operand_read_q   <= ex2_operand_read_q;
            ex_wb_m_write_addr_q   <= ex2_m_write_addr_q;
            ex_wb_m_write_en_q     <= ex2_m_write_en_q;
            ex_wb_m_write_b_addr_q <= ex2_m_write_b_addr_q;
            ex_wb_m_write_b_next_q <= ex2_m_write_b_next_q;
            ex_wb_m_write_b_en_q   <= ex2_m_write_b_en_q;
            ex_wb_store_q          <= ex2_store_q;
            ex_wb_store_addr_q     <= ex2_store_addr_q;
            ex_wb_store_data_q     <= ex2_store_data_q;
            ex_wb_store_accepted_q <= 1'b0;
            ex_wb_branch_take_q    <= ex2_branch_take_q;
            ex_wb_branch_addr_q    <= ex2_branch_addr_q;
            ex_wb_load_q           <= ex2_is_load_q;
            ex_wb_operand_q        <= ex2_operand_q;
            ex_wb_a_source_q       <= ex2_a_source_q;
            ex_wb_y_source_q       <= ex2_y_source_q;
            ex_wb_alu_op_q         <= ex2_alu_op_q;
            ex_wb_a_q              <= ex2_a_q;
            ex_wb_a_next_q         <= ex2_a_next;
            ex_wb_y_next_q         <= ex2_y_next;
            ex_wb_r_next_q         <= ex2_r_next;
            ex_wb_m_next_q         <= ex2_m_next;
            stk_step_q             <= 2'd0;
            stk_gap_q              <= 1'b0;
            stk_done_q             <= 1'b0;
            stk_mmu_fault_q        <= 1'b0;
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

