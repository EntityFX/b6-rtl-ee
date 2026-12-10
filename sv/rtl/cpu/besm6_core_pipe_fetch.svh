    // ---------------------------------------------------------------------
    // Fetch FIFO and IF stage.
    // ---------------------------------------------------------------------
    logic                   fifo_push;
    logic                   fifo_pop;
    logic                   fifo_flush;
    logic [ENTRY_W-1:0]     fifo_entry;
    logic [ENTRY_W-1:0]     fifo_head;
    logic [WORD_W-1:0]      fifo_word;
    logic [ADDR_W-1:0]      fifo_word_addr;
    logic                   fifo_half;
    logic                   fifo_fault;
    logic                   if_inv_valid;
    logic [ADDR_W-1:0]      if_inv_addr;

    localparam int FIFO_ADDR_LSB = 2;
    localparam int FIFO_WORD_LSB = ADDR_W + 2;

    assign fifo_word      = fifo_head[FIFO_WORD_LSB +: WORD_W];
    assign fifo_word_addr = fifo_head[FIFO_ADDR_LSB +: ADDR_W];
    assign fifo_half      = fifo_head[1];
    assign fifo_fault     = fifo_head[0];

    // Internal branch redirect resolved in EX1 and latched into EX2.  The
    // redirect is applied during EX2, i.e. from a register, so the 48-bit
    // condition and the ALU are no longer in the redirect/FIFO cone (M3.1).
    logic                   ex_branch_take;
    logic [ADDR_W-1:0]      ex_branch_addr;
    wire                    ex2_branch_redirect = ex2_valid_q && ex2_branch_take_q;

    // Store-to-fetch coherence.  A committed store (normal or a stack write
    // step) discards every younger in-flight instruction and the speculative
    // fetch stream, then restarts from the oldest younger address.  The
    // over-approximation is intentional: it is exact for self-modifying code
    // and avoids keeping any stale fetched half-word.
    logic                   store_coh_valid;
    logic                   selfmod_redirect;
    logic [ADDR_W-1:0]      selfmod_k;
    logic                   selfmod_h;
    logic                   selfmod_flush_id_ex;

    // An extracode service runs non-speculatively in the golden core: it does
    // not fetch the following instructions until the service has completed.
    // The service may write memory (hello.dub's S70 loads the next code words),
    // so the pipeline must not let anything prefetched during the service reach
    // execution.  Redirect IF to the sequential next half-word (K+1/H=0, which
    // is also the left-half word skip) and flush the fetch stream for the whole
    // time the extracode is held in EX.  Both halves end at K+1/H=0: a left-half
    // extracode consumes its right half, a right-half one advances to the next
    // word.  A guest vector transfer is resolved in MEM-WB and redirects IF at
    // commit.  IJ in a supervisor context likewise redirects IF from its saved
    // M26/M27 image.
    wire wb_ext_vector_redirect = ex_wb_extracode_q && ex_wb_ext_vector_q &&
                                  ex_wb_supported_q;
    wire [ADDR_W-1:0] wb_sup_ret_k = (ex_wb_reg_q[2:0] == 3'd2) ? sup_m26
                                    : (ex_wb_reg_q[2:0] == 3'd3) ? sup_m27
                                    : {ADDR_W{1'b0}};
    wire wb_sup_ret_h = sup_saved_flags[8];
    // E67 arm branch: the pending xfer (or PreviousDebugAbort/cont fallback)
    // is taken at the E67 RETIRE, before the sequential half advance.
    wire wb_dbg_arm_redirect = wb_dbg_arm_branch;
    wire int_redirect      = ex2_branch_redirect || ex_ext_redirect ||
                             ex2_ext_redirect;
    // An EX/EX2 extracode holds the fetch stream.  SIMH `stop_as_extracode`
    // makes only the guest extracodes э50..э77 (octal 050..077) and the
    // long-address э20/э21 (octal 0200/0210) consume the whole word and
    // resume at the next word.  All other extracodes (002/032/033/046/047 and
    // IJ=0o112/iret) are ordinary half-word instructions and resume at the
    // right half.
    wire ex_ext_whole_word = ((id_ex_opcode_q >= OP_S50) &&
                              (id_ex_opcode_q <= OP_S77)) ||
                             (id_ex_opcode_q == OP_S20) ||
                             (id_ex_opcode_q == OP_S21);
    wire ex_ext_next_word  = id_ex_h_q || ex_ext_whole_word;
    wire ex2_ext_next_word = ex2_ext_skip_q || ex2_h_q;
    wire irq_redirect      = irq_take;
    // clear_i is a reset-class redirect to K=0/H=0 (the golden clear_i rule).
    // A debug abort owns the redirect over every other cause (C# DebugFire).
    wire if_redirect       = clear_i || mmu_trap_entry || redirect_i ||
                             selfmod_redirect || mmu002_redirect ||
                             psw_redirect ||
                             dbg_abort_commit || int_redirect ||
                             irq_redirect ||
                             wb_ext_vector_redirect || wb_dbg_arm_redirect ||
                             wb_sup_ret || wb_intercept_take;
    wire [ADDR_W-1:0] if_redirect_k = clear_i ? {ADDR_W{1'b0}}
                                     : mmu_trap_entry ? mmu_trap_vector
                                     : redirect_i ? redirect_k_i
                                     : dbg_abort_commit ? dbg_abort_addr
                                     : wb_intercept_take ? 15'd16
                                     : irq_redirect ? {6'd0, irq_vector_i}
                                     : mmu002_redirect ? mmu_next_k
                                     : psw_redirect ? mmu_next_k
                                     : selfmod_redirect ? selfmod_k
                                     : wb_ext_vector_redirect
                                         ? {6'd0, ex_wb_ext_vector_addr_q}
                                     : wb_dbg_arm_redirect ? dbg_pending_addr_q
                                     : wb_sup_ret ? wb_sup_ret_k
                                     : ex2_branch_redirect ? ex2_branch_addr_q
                                     : ex2_ext_redirect
                                         ? (ex2_k_q +
                                            (ex2_ext_next_word
                                             ? {{(ADDR_W-1){1'b0}}, 1'b1}
                                             : {ADDR_W{1'b0}}))
                                     : ex_ext_redirect
                                         ? (id_ex_k_q +
                                            (ex_ext_next_word
                                             ? {{(ADDR_W-1){1'b0}}, 1'b1}
                                             : {ADDR_W{1'b0}}))
                                     : ex2_branch_addr_q;
    wire if_redirect_h     = clear_i ? 1'b0
                                     : mmu_trap_entry ? 1'b0
                                     : redirect_i ? redirect_h_i
                                     : dbg_abort_commit ? 1'b0
                                     : wb_intercept_take ? 1'b0
                                     : irq_redirect ? 1'b0
                                     : mmu002_redirect ? mmu_next_h
                                     : psw_redirect ? mmu_next_h
                                     : selfmod_redirect ? selfmod_h
                                     : wb_sup_ret ? wb_sup_ret_h
                                     : ex2_ext_redirect
                                         ? (ex2_ext_next_word ? 1'b0 : 1'b1)
                                     : ex_ext_redirect
                                         ? (ex_ext_next_word ? 1'b0 : 1'b1)
                                     : 1'b0;

    logic                   pipe_hold;
    wire if_stall = stall_if_total || pipe_hold;

    // The FIFO's flush branch overrides its compaction result, so the pop
    // input to the FIFO does not need to be gated by flush.  Keeping flush
    // out of this input removes the branch-resolution -> flush -> compaction
    // cone from the FIFO critical path; the core-facing `fifo_pop` below is
    // still fully gated for `fifo_full_i`.
    wire fifo_pop_eff = !fifo_empty_o && !if_stall;

    besm6_fetch_fifo #(
        .DEPTH(FIFO_DEPTH),
        .WORD_W(WORD_W),
        .ADDR_W(ADDR_W),
        .CNT_W(CNT_W),
        .ENTRY_W(ENTRY_W)
    ) u_fetch_fifo (
        .clk(clk),
        .rst(rst),
        .flush_i(fifo_flush),
        .push_i(fifo_push),
        .entry_i(fifo_entry),
        .pop_i(fifo_pop_eff),
        .entry_o(fifo_head),
        .invalidate_valid_i(if_inv_valid),
        .invalidate_addr_i(if_inv_addr),
        .full_o(fifo_full_o),
        .empty_o(fifo_empty_o),
        .count_o(fifo_count_o)
    );

    besm6_pipe_if #(
        .WORD_W(WORD_W),
        .ADDR_W(ADDR_W),
        .ENTRY_W(ENTRY_W)
    ) u_if (
        .clk(clk),
        .rst(rst),
        .boot_load_i(boot_load_i),
        .boot_k_i(boot_k_i),
        .boot_h_i(boot_h_i),
        .flush_i(flush_all_i || clear_i || halted_q || fault_q ||
                 mmu_trap_entry),
        .redirect_i(if_redirect),
        .redirect_k_i(if_redirect_k),
        .redirect_h_i(if_redirect_h),
        .ext_skip_half_i(ext_skip_half_i),
        .fifo_full_i(fifo_full_o && !fifo_pop),
        .fetch_paddr_i(mmu_fetch_paddr[ADDR_W-1:0]),
        .fetch_use_paddr_i(1'b1),
        .fetch_prot_i(mmu_fetch_fault),
        .fetch_stop_i(fetch_stop),
        .fetch_vaddr_o(unused_fetch_vaddr),
        .fetch_req_o(fetch_req_o),
        .fetch_addr_o(fetch_addr_o),
        .fetch_ready_i(fetch_ready_i),
        .fetch_data_i(fetch_data_i),
        .fetch_fault_i(fetch_fault_i),
        .fifo_push_o(fifo_push),
        .fifo_entry_o(fifo_entry),
        .invalidate_valid_i(invalidate_valid_i),
        .invalidate_addr_i(invalidate_addr_i),
        .fifo_invalidate_valid_o(if_inv_valid),
        .fifo_invalidate_addr_o(if_inv_addr),
        .if_pc_k_o(if_pc_k_o),
        .if_pc_h_o(if_pc_h_o),
        .stalled_o(if_stalled_o)
    );

    // A branch/vector redirect discards every younger FIFO entry and the
    // younger ID instruction.  flush_all_i/clear_i clear the FIFO and all
    // stages; a latched halt or fault also keeps the fetch stream stopped.
    assign fifo_flush = flush_all_i || clear_i || halted_q || fault_q ||
                        hazard_flush_if_id_o || mmu_trap_entry;
    assign fifo_pop   = !fifo_empty_o && !fifo_flush && !if_stall;

