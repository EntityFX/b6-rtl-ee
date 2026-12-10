    // ---------------------------------------------------------------------
    // Hazard/forwarding unit.
    // ---------------------------------------------------------------------
    besm6_pipe_hazard u_hazard (
        .id_valid_i(if_id_valid_q),
        // EX2 is the EX1/EX2 register: the youngest forwardable producer.
        .ex_valid_i(ex2_valid_q),
        .wb_valid_i(ex_wb_valid_q),
        .ex_we_a_i(ex2_write_a_q || (ex2_mmu002_q == 2'd2)),
        .ex_we_y_i(ex2_write_y_q),
        .ex_we_r_i(ex2_write_r_q),
        .ex_we_c_i(ex2_write_c_q),
        .ex_we_m_i(ex2_m_write_en_q),
        .ex_m_idx_i(ex2_m_write_addr_q),
        .ex_we_m_b_i(ex2_m_write_b_en_q),
        .ex_m_b_idx_i(ex2_m_write_b_addr_q),
        .ex_is_load_i(ex2_is_load_q),
        // EX1 producer: result not registered, so a match stalls one cycle.
        .e1_valid_i(id_ex_valid_q),
        .e1_we_a_i(ex_write_a || (id_ex_mmu002_q == 2'd2)),
        .e1_we_y_i(ex_write_y),
        .e1_we_r_i(ex_write_r),
        .e1_we_c_i(ex_is_c_writer),
        .e1_we_m_i(ex_m_write_en),
        .e1_m_idx_i(ex_m_write_addr),
        .e1_we_m_b_i(ex_m_write_b_en),
        .e1_m_b_idx_i(ex_m_write_b_addr),
        .wb_we_a_i(ex_wb_write_a_q || (ex_wb_mmu002_q == 2'd2)),
        .wb_we_y_i(ex_wb_write_y_q),
        .wb_we_r_i(ex_wb_write_r_q),
        .wb_we_c_i(wb_c_write_actual),
        .wb_we_m_i(ex_wb_m_write_en_q),
        .wb_m_idx_i(ex_wb_m_write_addr_q),
        .wb_we_m_b_i(ex_wb_m_write_b_en_q),
        .wb_m_b_idx_i(ex_wb_m_write_b_addr_q),
        .wb_ready_i(wb_fpu_ready),
        .id_use_a_i(id_use_a),
        .id_use_y_i(id_use_y),
        .id_use_r_i(id_use_r),
        .id_use_c_i(id_use_c),
        .id_m0_use_i(id_m0_use),
        .id_m0_idx_i(id_m0_idx),
        .id_m1_use_i(id_m1_use),
        .id_m1_idx_i(id_m1_idx),
        .branch_i(int_redirect || redirect_i || ext_skip_half_i ||
                  selfmod_redirect || wb_ext_vector_redirect ||
                  wb_dbg_arm_redirect || dbg_abort_commit || irq_take ||
                  wb_sup_ret || wb_intercept_take || mmu_trap_entry ||
                  mmu002_redirect || psw_redirect),
        .ext_stall_i(ex_stack_multi),
        .commit_flush_i(flush_all_i || clear_i || halt_flush ||
                        fault_flush || mmu_trap_entry),
        .fwd_a_o(fwd_a_o),
        .fwd_y_o(fwd_y_o),
        .fwd_r_o(fwd_r_o),
        .fwd_c_o(fwd_c_o),
        .fwd_m0_o(fwd_m0_o),
        .fwd_m1_o(fwd_m1_o),
        .stall_id_o(hazard_stall_id_o),
        .stall_if_o(hazard_stall_if_o),
        .flush_if_id_o(hazard_flush_if_id_o),
        .flush_id_ex_o(hazard_flush_id_ex_o),
        .flush_ex_wb_o(hazard_flush_ex_wb_o)
    );

    // The golden STI publishes two different M values in one RETIRE.  The
    // hazard unit exposes both ports but the ID forwarding mux has a single
    // WB value, so an ID read of the secondary index waits for the commit
    // instead of consuming the primary M15 value.
    always_comb begin
        wb_sec_stall = ex_wb_valid_q && ex_wb_m_write_b_en_q &&
            (((id_m0_use) && (id_m0_idx != 4'd0) &&
              (id_m0_idx == ex_wb_m_write_b_addr_q)) ||
             ((id_m1_use) && (id_m1_idx != 4'd0) &&
              (id_m1_idx == ex_wb_m_write_b_addr_q)));
    end

    assign stall_if_total = hazard_stall_if_o || wb_sec_stall || hi_m_stall;

