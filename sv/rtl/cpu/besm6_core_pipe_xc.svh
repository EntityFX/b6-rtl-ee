    // ---------------------------------------------------------------------
    // Extracode boundary controller.  Start in EX, hold EX until the controller
    // reaches EX_DONE, then let the owning instruction enter MEM-WB where the
    // A/R result, M14 and vector/skip transfer are committed.  A previous
    // extracode still sitting in MEM-WB keeps the next one out of the service
    // controller, so two extracodes can never share the ABI latches.
    // ---------------------------------------------------------------------
    wire [ADDR_W-1:0] ex_ext_return_k = id_ex_h_q
        ? (id_ex_k_q + {{(ADDR_W-1){1'b0}}, 1'b1}) : id_ex_k_q;
    wire ex_ext_return_h = ~id_ex_h_q;
    wire ext_start = ex_ext_active && !fatal_q && !id_ex_dbg_read_kill;
    wire ext_boundary_done = ext_done | ext_halt | ext_trap | ext_unsup;
    assign ex_ext_hold = ex_ext_active &&
                         (!ext_boundary_done || ex_wb_extracode_q);
    // The cycle this vector-bound extracode enters MEM-WB is the one where
    // architectural K/H is advanced early for its EnterExtracode save.
    assign ex_ext_vector_entering_wb = ex_ext_active &&
                                       ext_boundary_done && ext_vector_valid &&
                                       !ex_wb_extracode_q && !clear_i;

