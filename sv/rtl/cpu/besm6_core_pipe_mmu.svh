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
            trap_next_k_sel = ex_wb_h_q
                ? (ex_wb_k_q + {{(ADDR_W-1){1'b0}}, 1'b1}) : ex_wb_k_q;
            trap_next_h_sel = ~ex_wb_h_q;
        end
        // SPSW bit 10 is БлПр (0o2000), bit 9 is NEXT_RK (ГД./ДК2), and
        // bit 8 is RIGHT_INSTR (ПрК = resume half).  The old packing put the
        // copied PSW БлПр at bit 13, which is not a PSW field.
        spsw_next = {4'b0000, psw_arch[10], 1'b1, trap_next_h_sel,
                     3'b000, 1'b0, ruu_q[3:2], psw_arch[1], psw_arch[0]};
        arch_fault_flags = spsw_next; // bit8 is the resume half for IJ
        unique case (trap_kind_sel)
            2'd1: grp_set = grp_q | 48'h0000_0000_0000_4000; // INSN_PROT
            2'd2: grp_set = (grp_q & ~48'h0000_0000_0000_03E0) |
                            ({43'd0, trap_page_sel} << 5) |
                            48'h0000_0000_0010_0000;         // OPRND_PROT
            2'd3: grp_set = grp_q | 48'h0000_0000_0000_2000; // ILL_INSN
            default: grp_set = grp_q | 48'h0000_0000_0000_8000; // CHECK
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
    // Hardware SPSW mirror.  The C# sup_flags_q (M23) is kept bit-exact for
    // the legacy lockstep reference; the OS-facing M[027] is this parallel
    // image, carrying the real SPSW PSW bits (БлП/БлЗ/БлПр) as well as the
    // resume half / supervisor bits.  It is what ITA 027 reads and what IJ
    // restores the PSW bits from.
    // ---------------------------------------------------------------------
    assign hw_irq_flags = (sup_status & 15'h0403) |
                          ({13'd0, sup_mode} << 2) |
                          ((dbg_hold_c_active ? c_active_o
                            : (retire && wb_c_write_actual)) ? 15'h0010 : 15'd0) |
                          (h_o ? 15'h0100 : 15'd0);
    assign hw_ext_flags = hw_irq_flags & ~(15'h0100 | 15'h0030);
    assign spsw_on_irq  = (hw_irq_flags & ~(15'h0403 | 15'h000C)) |
                          ({13'd0, ruu_q[3:2]} << 2) |
                          (psw_arch & 15'h0403);
    assign spsw_on_ext  = (hw_ext_flags & ~(15'h0403 | 15'h000C)) |
                          ({13'd0, ruu_q[3:2]} << 2) |
                          (psw_arch & 15'h0403);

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
        end else if (sup_ret_take && psw_saved_valid_q &&
                     (mmu_fault_entry_valid_q || abi_sup)) begin
            psw_we   = 1'b1;
            psw_next = (psw_arch & ~15'h0403) | (spsw_q & 15'h0403);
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

    // M[027] written through ATI/MTJ/J+M (primary M port).
    assign wb_m_write_23 = retire && ex_wb_valid_q && ex_wb_supported_q &&
                           !ex_wb_stack_q && ex_wb_m_write_en_q &&
                           (ex_wb_m_write_addr_q == 5'd23);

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
            spsw_q           <= 15'd0;
            psw_saved_valid_q <= 1'b0;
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
            spsw_q           <= 15'd0;
            psw_saved_valid_q <= 1'b0;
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

            // Internal trap entry (op_int_1).  PSW forcing is in psw_we.
            if (mmu_trap_entry) begin
                spsw_q           <= spsw_next;
                mmu_eret_q       <= trap_next_k_sel;
                mmu_eret_valid_q <= 1'b1;
                ruu_q            <= 9'o10;             // РежПр
                grp_q            <= grp_set;
                mmu_trap_q       <= 1'b1;
                psw_saved_valid_q <= 1'b1;
                mmu_fault_entry_valid_q <= 1'b1;
                mmu_fault_kind_q <= trap_kind_sel;
                mmu_fault_page_q <= trap_page_sel;
            end else if (irq_take && abi_sup) begin
                // Native external interrupt: save the hardware SPSW image.
                spsw_q           <= spsw_on_irq;
                mmu_eret_valid_q <= 1'b1;
                psw_saved_valid_q <= 1'b1;
            end else if (retire && ex_wb_extracode_q &&
                         ex_wb_ext_vector_q && ex_wb_supported_q && abi_sup) begin
                // EnterExtracode: ERET is M26 (arch_regs), SPSW M23 is the
                // masked flags plus the current PSW bits.
                spsw_q           <= spsw_on_ext;
                mmu_eret_valid_q <= 1'b1;
                psw_saved_valid_q <= 1'b1;
            end else if (wb_m_write_23) begin
                // SPSW (octal 027 = decimal index 23) is software-visible.
                // The OS Dubna software IRET writes it with `MTJ 027(14)`
                // immediately before `IJ reg=3`; SIMH's case 0320 restores
                // PSW bit 10 (БлПр) unconditionally from M[SPSW].  A direct
                // guest write therefore also makes the saved PSW image valid
                // (without this, an IJ that follows a software SPSW write is
                // silently barred from restoring БлПр, so the external
                // interrupt level 0o501 is never accepted).
                spsw_q            <= wb_m_next;
                psw_saved_valid_q <= 1'b1;
            end else if (sup_ret_take && psw_saved_valid_q &&
                         (mmu_fault_entry_valid_q || abi_sup)) begin
                // IJ return: supervisor bits come from SPSW; K/H/ApplyC and
                // the C# M23 restore are in arch_regs.  PSW restore is in
                // psw_we above.
                ruu_q[3:2] <= spsw_q[3:2];
                mmu_eret_valid_q <= 1'b0;
                mmu_trap_q <= 1'b0;
                psw_saved_valid_q <= 1'b0;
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
