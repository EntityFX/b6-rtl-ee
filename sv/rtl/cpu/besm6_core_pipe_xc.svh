    // ---------------------------------------------------------------------
    // Extracode boundary controller.  Start in EX1, hold EX1 until the
    // controller reaches EX_DONE, latch the result into EX2, and commit it in
    // MEM-WB.  A previous extracode still sitting in EX2 or MEM-WB keeps the
    // next one out of the service controller, so two extracodes can never
    // share the ABI latches.
    // ---------------------------------------------------------------------
    wire [ADDR_W-1:0] ex_ext_return_k = id_ex_h_q
        ? (id_ex_k_q + {{(ADDR_W-1){1'b0}}, 1'b1}) : id_ex_k_q;
    wire ex_ext_return_h = ~id_ex_h_q;
    // Do not start a service for an extracode that a same-cycle store
    // coherence, EX2 branch or external redirect is about to discard.
    wire ext_start = ex_ext_active && !fatal_q && !id_ex_dbg_read_kill &&
                     !selfmod_redirect && !ex2_branch_redirect &&
                     !ext_redirect_kill && !flush_all_i && !clear_i;
    wire ext_boundary_done = ext_done | ext_halt | ext_trap | ext_unsup;
    assign ex_ext_hold = ex_ext_active &&
                         (!ext_boundary_done || ex_wb_extracode_q ||
                          ex2_extracode_q);
    // The cycle this vector-bound extracode enters MEM-WB (from the EX2
    // register) is the one where architectural K/H is advanced early for its
    // EnterExtracode save.  It must not fire while WB is holding the EX2
    // payload, otherwise the pre-advance would be repeated.
    assign ex_ext_vector_entering_wb = ex2_valid_q && ex2_extracode_q &&
                                       ex2_ext_vector_q &&
                                       !ex_wb_extracode_q && !wb_hold &&
                                       !clear_i;
