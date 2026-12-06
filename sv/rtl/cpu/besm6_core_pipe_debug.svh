    // ---------------------------------------------------------------------
    // Debug watch (C# ProcessorDebugWatch / E67).
    //
    // Golden timing is RPK for a fetch watch and the transaction intent for a
    // memory watch.  The pipeline has no speculative architectural side
    // effects except the operand read itself; the check therefore lives at
    // MEM-WB on the committing instruction.  Reads are suppressed in EX while
    // a matching read watch is armed, so no memory/extracode request escapes
    // from an instruction that would have been aborted at SPOP.
    // ---------------------------------------------------------------------
    // The arming E67 instruction was fetched before its own arm took effect;
    // a watch on the E67 word itself is therefore never a hit (documented
    // excluded corner in docs/pipeline.md).
    wire dbg_self_arm = ex_wb_extracode_q && (ex_wb_opcode_q == OP_S67) &&
                        (dbg_pending_q || dbg_arm_valid_i);
    assign dbg_fetch_hit = dbg_fetch_armed_q && ex_wb_valid_q &&
                           ex_wb_supported_q && !ex_wb_h_q &&
                           (dbg_fetch_addr_q == ex_wb_k_q) && !dbg_self_arm;
    assign dbg_stack_hit = wb_stack_live && !stk_done_q && !stk_gap_q &&
        dbg_mem_armed_q && !dbg_self_arm &&
        ((wb_stk_do_write && (dbg_mem_mode_q == 2'd1) &&
          (dbg_mem_addr_q == wb_stk_addr)) ||
         (wb_stk_do_read && (dbg_mem_mode_q == 2'd2) &&
          (dbg_mem_addr_q == wb_stk_addr)));
    assign dbg_mem_hit = dbg_stack_hit ||
        (dbg_mem_armed_q && ex_wb_valid_q && ex_wb_supported_q &&
         !ex_wb_stack_q && !dbg_self_arm &&
         (((dbg_mem_mode_q == 2'd2) && ex_wb_operand_read_q &&
           (dbg_mem_addr_q == ex_wb_ea_q)) ||
          ((dbg_mem_mode_q == 2'd1) && ex_wb_store_q &&
           (dbg_mem_addr_q == ex_wb_store_addr_q))));
    assign dbg_abort_addr = dbg_fetch_hit ? dbg_fetch_cont_q : dbg_mem_cont_q;
    // Debug abort owns the commit even over a fetch-tagged fault (priority
    // debug > halt/trap/fault), but an environment fault/completion hold
    // freezes the owning instruction first, exactly like the golden phases.
    assign dbg_abort_commit = (dbg_fetch_hit || dbg_mem_hit) &&
                              ex_wb_valid_q && ex_wb_supported_q &&
                              !clear_i && !flush_all_i && !fatal_q &&
                              !halted_q && !fault_q && !fault_i &&
                              !completion_held_i;

