    // ---------------------------------------------------------------------
    // Real BESM-6 RP/RZ MMU integration.
    //
    // One fetch-side and one data-side instance share the same programming
    // stream.  fetch and data can be translated in the same cycle, which the
    // single-instance module cannot do (its lookup is combinational but it has
    // one request port).  Both copies see identical 002 writes and reset, so
    // their RP/RZ files stay in lockstep.
    //
    // Reset (architectural): supervisor (RUU=РежЭ), PSW БлП|БлЗ|ПоП|ПоК|БлПр
    // set, RP/RZ zero.  Supervisor fetch is physical, data is unmapped and
    // unprotected, so every existing hosted/machine program is unchanged.
    // ---------------------------------------------------------------------
    assign mmu_supervisor = |ruu_q[3:2];

    // 002 repair: a RP/RZ write commits at RETIRE; the MMU samples it on that
    // edge.  The fetch stream was prefetched under the old mapping, so the
    // core flushes it and redirects to the next sequential half-word.  This
    // is the pipeline equivalent of the real machine's prefetch invalidation
    // and is what makes ``рег 020`` visible to the following instruction.
    assign mmu_reg_sel  = ex_wb_ea_q[5:0];
    assign mmu_reg_data = ex_wb_a_q;
    assign mmu_reg_we   = retire && (ex_wb_mmu002_q == 2'd1) &&
                          !mmu_trap_entry;
    assign mmu002_grp_read_commit = retire && (ex_wb_mmu002_q == 2'd2);
    assign wb_mmu_ill  = ex_wb_valid_q && ex_wb_supported_q &&
                         (ex_wb_mmu002_q == 2'd3);
    assign mmu_next_k  = ex_wb_h_q
        ? (ex_wb_k_q + {{(ADDR_W-1){1'b0}}, 1'b1}) : ex_wb_k_q;
    assign mmu_next_h  = ~ex_wb_h_q;
    assign mmu002_redirect = retire && (ex_wb_mmu002_q == 2'd1) &&
        (((ex_wb_ea_q[7:0] >= 8'o020) && (ex_wb_ea_q[7:0] <= 8'o027)) ||
         ((ex_wb_ea_q[7:0] >= 8'o030) && (ex_wb_ea_q[7:0] <= 8'o033)));

    generate
    if (MMU_RP_ENABLE) begin : g_mmu_rp
    besm6_mmu_rp #(.PADDR_W(17)) u_mmu_fetch (
        .clk(clk),
        .rst(rst),
        .clear(clear_i),
        .reg_we(mmu_reg_we),
        .reg_sel(mmu_reg_sel),
        .reg_data(mmu_reg_data),
        .vaddr(if_pc_k_o[14:0]),
        .is_fetch(1'b1),
        .is_write(1'b0),
        .supervisor(mmu_supervisor),
        .mmap_disable(psw_arch[0]),
        .prot_disable(psw_arch[1]),
        .phys_in(1'b0),
        .paddr(mmu_fetch_paddr),
        .paddr_phys(),
        .fault(mmu_fetch_fault),
        .fault_kind(mmu_fetch_kind),
        .fault_page(mmu_fetch_page)
    );

    besm6_mmu_rp #(.PADDR_W(17)) u_mmu_data (
        .clk(clk),
        .rst(rst),
        .clear(clear_i),
        .reg_we(mmu_reg_we),
        .reg_sel(mmu_reg_sel),
        .reg_data(mmu_reg_data),
        .vaddr(mem_addr_sel[14:0]),
        .is_fetch(1'b0),
        .is_write(mmu_data_is_write),
        .supervisor(mmu_supervisor),
        .mmap_disable(psw_arch[0]),
        .prot_disable(psw_arch[1]),
        .phys_in(1'b0),
        .paddr(mmu_data_paddr),
        .paddr_phys(),
        .fault(mmu_data_fault),
        .fault_kind(mmu_data_kind),
        .fault_page(mmu_data_page)
    );
    end else begin : g_mmu_off
        // Historical physical build.  All existing tests use the architectural
        // reset state instead, so this branch exists only for explicit A/B.
        assign mmu_fetch_paddr = {2'b00, if_pc_k_o};
        assign mmu_fetch_fault = 1'b0;
        assign mmu_fetch_kind  = 2'd0;
        assign mmu_fetch_page  = 5'd0;
        assign mmu_data_paddr  = {2'b00, mem_addr_sel};
        assign mmu_data_fault  = 1'b0;
        assign mmu_data_kind   = 2'd0;
        assign mmu_data_page   = 5'd0;
    end
    endgenerate

    // ---------------------------------------------------------------------
    // PSW / RUU / ГРП / saved trap image.
    // ---------------------------------------------------------------------
    logic [14:0] spsw_next;
    logic [14:0] arch_fault_flags;
    logic [1:0]  trap_kind_sel;
    logic [4:0]  trap_page_sel;
    logic [14:0] trap_next_k_sel;
    logic        trap_next_h_sel;
    logic [47:0] grp_set;
    logic        trap_is_fetch;

    assign pipe_drained = fifo_empty_o && !if_id_valid_q && !id_ex_valid_q &&
                          !ex2_valid_q && !ex_wb_valid_q && !wb_stack_live &&
                          !ext_busy && !fpu_busy;
    assign fetch_stop = fetch_prot_pending_q;

    // Hold MMU fault detection off for two clocks after reset.  Some harnesses
    // deassert rst in the same delta as the first clock edge, leaving FIFO/stage
    // valids temporarily X; without this gate a spurious insn_prot vector 0500
    // would be taken before the kernel fetches its first instruction.
    always_ff @(posedge clk or posedge rst) begin
        if (rst)
            mmu_reset_cnt_q <= 2'd0;
        else if (mmu_reset_cnt_q != 2'd3)
            mmu_reset_cnt_q <= mmu_reset_cnt_q + 2'd1;
    end
    assign mmu_alive = mmu_reset_cnt_q[1];

    assign trap_is_fetch = fetch_prot_pending_q && pipe_drained && mmu_alive;
    assign wb_mmu_fault = mmu_alive && ex_wb_valid_q && ex_wb_supported_q &&
                          (ex_wb_mmu_fault_q || mmu_store_fault ||
                           (stk_mmu_fault_q && stk_done_q) || wb_mmu_ill);
    assign mmu_trap_entry = !rst && !clear_i &&
                            (trap_is_fetch || wb_mmu_fault);
    assign mmu_trap_vector = 15'o500;

    always_comb begin
        trap_kind_sel  = 2'd2;
        trap_page_sel  = 5'd0;
        trap_next_k_sel = 15'd0;
        trap_next_h_sel = 1'b0;
        if (trap_is_fetch) begin
            trap_kind_sel   = 2'd1;
            trap_page_sel   = fetch_prot_page_q;
            trap_next_k_sel = fetch_prot_h_q
                ? (fetch_prot_k_q + {{(ADDR_W-1){1'b0}}, 1'b1})
                : fetch_prot_k_q;
            trap_next_h_sel = ~fetch_prot_h_q;
        end else begin
            trap_kind_sel   = wb_mmu_ill ? 2'd3
                            : ex_wb_mmu_fault_q ? ex_wb_mmu_kind_q : 2'd2;
            trap_page_sel   = ex_wb_mmu_fault_q ? ex_wb_mmu_page_q
                            : stk_mmu_fault_q ? stk_mmu_page_q
                            : mmu_data_page;
            // Data-side faults (load/store/stack/data-check) are detected
            // *after* the PC advance in SIMH (besm6_cpu.c: the store/load and
            // the `PC += 1`/`RIGHT ^= 1` advance both happen inside the same
            // instruction).  STOP_OPERAND_PROT / STOP_INSN_ADDR_MATCH then do
            //   if (RUU & RIGHT) ++PC;  RUU ^= RIGHT;
            // before op_int_1, which leaves M[IRET] = K + 1 and
            // SPSW_RIGHT_INSTR = the faulting half H.  The dispatcher uses
            // that pair to reconstruct the faulting word (IRET - 1) and its
            // half; the old `K + H` / `~H` form told it a right-half fault was
            // a left-half fault, so it rewound to the word start and re-ran the
            // dispatcher protection self-test at 0o76530 forever.
            //
            // The fetch-side fault is different: SIMH fetches *before* the
            // advance, so its handler yields IRET = K + H, RIGHT = ~H (that
            // path is unchanged above).
            trap_next_k_sel = ex_wb_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
            trap_next_h_sel = ex_wb_h_q;
        end
        // SPSW bit 10 is БлПр (0o2000), bit 9 is NEXT_RK (ГД./ДК2), and
        // bit 8 is RIGHT_INSTR (ПрК = resume half).  The old packing put the
        // copied PSW БлПр at bit 13, which is not a PSW field.
        spsw_next = {4'b0000, psw_arch[10], 1'b1, trap_next_h_sel,
                     3'b000, 1'b0, ruu_q[3:2], psw_arch[1], psw_arch[0]};
        arch_fault_flags = spsw_next; // bit8 is the resume half for IJ
        // The internal-fault ГРП encoding must match SIMH besm6_cpu.c:
        //   ILL_INSN   0o10000 -> bit 13 (0-based 12) = 0x1000
        //   INSN_CHECK 0o40000 -> bit 15 (0-based 14) = 0x4000
        //   INSN_PROT  0o20000 -> bit 14 (0-based 13) = 0x2000
        //   OPRND_PROT 0o2000000 -> bit 20 (0-based 19) = 0x80000, page 4..8
        //   RAM/CACHE CHECK 0o4000000 -> CHECK, block bits 0..2
        // The previous constants were one bit too high, so an operand
        // protection fault set GRP_CHECK and the OS Dubna dispatcher
        // diagnosed it as a БРЗ write-cache parity error ("КЧ БРЗ-0").
        unique case (trap_kind_sel)
            2'd1: grp_set = grp_q | 48'h0000_0000_0000_2000; // INSN_PROT
            2'd2: grp_set = (grp_q & ~48'h0000_0000_0000_01F0) |
                            ({43'd0, trap_page_sel} << 4) |
                            48'h0000_0000_0008_0000;         // OPRND_PROT
            2'd3: grp_set = grp_q | 48'h0000_0000_0000_1000; // ILL_INSN
            default: grp_set = grp_q | 48'h0000_0000_0000_4000; // INSN_CHECK
        endcase
    end

    // Instruction-protection pending latch.  Stop fetching at the faulting PC
    // and let older in-flight work drain; a redirect cancels the speculative
    // fault because the faulting address is no longer on the path.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            fetch_prot_pending_q <= 1'b0;
            fetch_prot_page_q    <= 5'd0;
            fetch_prot_k_q       <= 15'd0;
            fetch_prot_h_q       <= 1'b0;
        end else if (clear_i) begin
            fetch_prot_pending_q <= 1'b0;
            fetch_prot_page_q    <= 5'd0;
            fetch_prot_k_q       <= 15'd0;
            fetch_prot_h_q       <= 1'b0;
        end else if (mmu_trap_entry) begin
            fetch_prot_pending_q <= 1'b0;
        end else if (if_redirect) begin
            fetch_prot_pending_q <= 1'b0;
        end else if (mmu_alive && mmu_fetch_fault &&
                     (mmu_fetch_kind == 2'd1) &&
                     !fetch_prot_pending_q) begin
            fetch_prot_pending_q <= 1'b1;
            fetch_prot_page_q    <= mmu_fetch_page;
            fetch_prot_k_q       <= if_pc_k_o;
            fetch_prot_h_q       <= if_pc_h_o;
        end
    end

    // ---------------------------------------------------------------------
    // SPSW (M027) is one architectural register, owned by besm6_arch_regs as
    // sup_flags_q and read back here as sup_saved_flags.  It is the single
    // source for the ITA/STI read, the MTJ/STI guest write, the hardware
    // entry save and the IJ restore.  SIMH besm6_cpu.c case 0320 restores the
    // PSW address controls from M[SPSW] unconditionally; the architecture has
    // no "saved valid" flag, so the restore is gated only by the ABI/return
    // context.  (A parallel spsw_q mirror used to be updated only on hardware
    // entry and MTJ, so an OS context restore written with STI 027 was
    // invisible to the restore path.)
    // ---------------------------------------------------------------------
    assign spsw_restore_now = sup_ret_take &&
                              (mmu_fault_entry_valid_q || abi_sup);

    // 024/025 with reg=0 in supervisor mode: write only БлП/БлЗ/БлПр from V.
    // The architectural mask is 0o2003 = 15'h0403: БлПр is PSW bit 10
    // (0o2000), not bit 13.  This is the SIMH besm6_cpu.c case 0240/0250.
    assign psw_vtm_commit = retire && ex_wb_valid_q && ex_wb_supported_q &&
                            ((ex_wb_opcode_q == OP_VTM) ||
                             (ex_wb_opcode_q == OP_UTM)) &&
                            (ex_wb_reg_q == 4'd0) && abi_sup;

    // The core owns all PSW policy; arch_regs only stores.  M[021] writes via
    // ATI/STI bypass this and are handled by the arch_regs M index decode.
    always_comb begin
        psw_we   = 1'b0;
        psw_next = psw_arch;
        if (mmu_trap_entry) begin
            psw_we   = 1'b1;
            psw_next = psw_arch | 15'h0403;         // БлП|БлЗ|БлПр
        end else if (spsw_restore_now) begin
            // IJ return: SIMH `M[PSW] = (M[PSW] & WRITE_WATCH) |
            // (M[SPSW] & (INTR|MMAP|PROT_DISABLE))` - unconditional.
            psw_we   = 1'b1;
            psw_next = (psw_arch & ~15'h0403) | (sup_saved_flags & 15'h0403);
        end else if (irq_take && abi_sup) begin
            psw_we   = 1'b1;
            psw_next = psw_arch | 15'h0403;
        end else if (retire && ex_wb_extracode_q && ex_wb_ext_vector_q &&
                     ex_wb_supported_q && abi_sup) begin
            psw_we   = 1'b1;
            psw_next = psw_arch | 15'h0403;
        end else if (psw_load_we_i) begin
            psw_we   = 1'b1;
            psw_next = psw_load_i;
        end else if (psw_vtm_commit) begin
            psw_we   = 1'b1;
            psw_next = (psw_arch & ~15'h0403) | (ex_wb_ea_q & 15'h0403);
        end
    end

    // A PSW write (VTM/UTM reg=0 or ATI/STI to 021) must be visible to the
    // next instruction.  The next instruction may already be in EX1 while the
    // writer retires, so serialise exactly like a 002 RP/RZ write: retire the
    // writer, flush younger work and restart at the next sequential half.
    assign psw_index_commit = retire && ex_wb_valid_q && ex_wb_supported_q &&
        ((ex_wb_m_write_en_q && (ex_wb_m_write_addr_q == 5'd17)) ||
         (ex_wb_m_write_b_en_q && (ex_wb_m_write_b_addr_q == 5'd17)));
    assign psw_redirect = psw_vtm_commit || psw_index_commit;



    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            ruu_q            <= 9'o4;      // РежЭ: supervisor/Extracode
            ruu_ctrl_q       <= 6'd0;
            grp_q            <= 48'd0;
            mgrp_q           <= 48'd0;
            mmu_fault_entry_valid_q <= 1'b0;
            mmu_eret_q       <= 15'd0;
            mmu_eret_valid_q <= 1'b0;
            mmu_trap_q       <= 1'b0;
            mmu_fault_kind_q <= 2'd0;
            mmu_fault_page_q <= 5'd0;
        end else if (clear_i) begin
            ruu_q            <= 9'o4;
            ruu_ctrl_q       <= 6'd0;
            grp_q            <= 48'd0;
            mgrp_q           <= 48'd0;
            mmu_fault_entry_valid_q <= 1'b0;
            mmu_eret_q       <= 15'd0;
            mmu_eret_valid_q <= 1'b0;
            mmu_trap_q       <= 1'b0;
            mmu_fault_kind_q <= 2'd0;
            mmu_fault_page_q <= 5'd0;
        end else begin
            if (ruu_load_we_i)
                ruu_q <= ruu_load_i;

            // 002 «рег» writes that are not RP/RZ (those go to the MMU port
            // above).  ГРП 037 is a masked clear: GRP &= ACC | wired.
            if (retire && (ex_wb_mmu002_q == 2'd1)) begin
                if (ex_wb_ea_q[7:0] == 8'o036)
                    mgrp_q <= ex_wb_a_q;
                else if (ex_wb_ea_q[7:0] == 8'o037)
                    grp_q <= grp_q & (ex_wb_a_q | grp_wired_i);
                else if ((ex_wb_ea_q[7:0] >= 8'o100) &&
                         (ex_wb_ea_q[7:0] <= 8'o137))
                    ruu_ctrl_q <= ex_wb_ea_q[5:0];
            end

            // Internal trap entry (op_int_1).  PSW forcing and the SPSW
            // (M027) image are owned by arch_regs; this block only drives the
            // return-word / mode observability.
            if (mmu_trap_entry) begin
                mmu_eret_q       <= trap_next_k_sel;
                mmu_eret_valid_q <= 1'b1;
                ruu_q            <= 9'o10;             // РежПр
                grp_q            <= grp_set;
                mmu_trap_q       <= 1'b1;
                mmu_fault_entry_valid_q <= 1'b1;
                mmu_fault_kind_q <= trap_kind_sel;
                mmu_fault_page_q <= trap_page_sel;
            end else if (irq_take && abi_sup) begin
                // Native external interrupt: arch_regs saves M23/M27.
                mmu_eret_valid_q <= 1'b1;
            end else if (retire && ex_wb_extracode_q &&
                         ex_wb_ext_vector_q && ex_wb_supported_q && abi_sup) begin
                // EnterExtracode: ERET is M26 (arch_regs), SPSW M23 is the
                // masked flags plus the current PSW bits.
                mmu_eret_valid_q <= 1'b1;
            end else if (spsw_restore_now) begin
                // IJ return: supervisor bits come from SPSW; K/H/ApplyC and
                // the C# M23 restore are in arch_regs.  PSW restore is in
                // psw_we above.  SIMH leaves M[SPSW] untouched.
                ruu_q[3:2] <= sup_saved_flags[3:2];
                mmu_eret_valid_q <= 1'b0;
                mmu_trap_q <= 1'b0;
                mmu_fault_entry_valid_q <= 1'b0;
            end
        end
    end

    // Sticky data/check fault page for a multi-step stack transaction.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            stk_mmu_page_q <= 5'd0;
        end else if (clear_i || mmu_trap_entry) begin
            stk_mmu_page_q <= 5'd0;
        end else if (mmu_stack_fault) begin
            stk_mmu_page_q <= mmu_data_page;
        end
    end
