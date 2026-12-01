// Self-checking unit TB for the M1 pipeline building blocks.
//
// Covered units:
//   * besm6_fetch_fifo: fill/drain, full/empty/count, simultaneous push+pop,
//     flush, invalidation by word address, depth 8.
//   * besm6_pipe_if: sequential H=0/H=1 fetch, ext_skip_half, branch redirect,
//     FIFO-full stall, memory-not-ready stall, fetch fault, flush, and the
//     self-modifying invalidation pass-through.
//   * besm6_pipe_hazard: EX/WB RAW forwarding, EX priority, load-use stall,
//     M-index forwarding on both M ports, C commit-time stall, branch/commit
//     flush, extracode freeze, and no false stalls.
//   * besm6_core_pipe: elaboration/smoke, IF->ID->EX->MEM-WB propagation,
//     redirect and flush-all behaviour.
//
// Every check prints a PASS/FAIL line.  The final line is
// "PIPE_UNITS_TB PASS" only when the error count is zero.
`timescale 1ns/1ps

module besm6_pipe_units_tb;
    logic clk = 1'b0;
    logic rst = 1'b1;
    int   errors = 0;

    always #5 clk = ~clk;

    // ------------------------------------------------------------------
    // Shared helpers.
    // ------------------------------------------------------------------
    task automatic check(input logic cond, input [8*80-1:0] name);
        if (cond) begin
            $display("%0s: PASS", name);
        end else begin
            $display("%0s: FAIL", name);
            errors = errors + 1;
        end
    endtask

    task automatic tick();
        @(posedge clk);
        #1;
    endtask

    task automatic do_reset();
        rst = 1'b1;
        repeat (2) tick();
        rst = 1'b0;
        #1;
    endtask

    function automatic logic [64:0] mk_entry(
        input logic [47:0] word,
        input logic [14:0] k,
        input logic        h,
        input logic        fault
    );
        mk_entry = {word, k, h, fault};
    endfunction

    function automatic logic [47:0] ent_word(input logic [64:0] e);
        ent_word = e[64:17];
    endfunction

    function automatic logic [14:0] ent_k(input logic [64:0] e);
        ent_k = e[16:2];
    endfunction

    function automatic logic ent_h(input logic [64:0] e);
        ent_h = e[1];
    endfunction

    function automatic logic ent_fault(input logic [64:0] e);
        ent_fault = e[0];
    endfunction

    // ------------------------------------------------------------------
    // FIFO, depth 4.
    // ------------------------------------------------------------------
    logic        f_flush, f_push, f_pop;
    logic        f_inv_valid;
    logic [14:0] f_inv_addr;
    logic [64:0] f_entry_i, f_entry_o;
    logic        f_full, f_empty;
    logic [2:0]  f_count;

    besm6_fetch_fifo #(
        .DEPTH(4)
    ) u_fifo4 (
        .clk(clk),
        .rst(rst),
        .flush_i(f_flush),
        .push_i(f_push),
        .entry_i(f_entry_i),
        .pop_i(f_pop),
        .entry_o(f_entry_o),
        .invalidate_valid_i(f_inv_valid),
        .invalidate_addr_i(f_inv_addr),
        .full_o(f_full),
        .empty_o(f_empty),
        .count_o(f_count)
    );

    // FIFO, depth 8.
    logic        f8_flush, f8_push, f8_pop;
    logic        f8_inv_valid;
    logic [14:0] f8_inv_addr;
    logic [64:0] f8_entry_i, f8_entry_o;
    logic        f8_full, f8_empty;
    logic [3:0]  f8_count;

    besm6_fetch_fifo #(
        .DEPTH(8)
    ) u_fifo8 (
        .clk(clk),
        .rst(rst),
        .flush_i(f8_flush),
        .push_i(f8_push),
        .entry_i(f8_entry_i),
        .pop_i(f8_pop),
        .entry_o(f8_entry_o),
        .invalidate_valid_i(f8_inv_valid),
        .invalidate_addr_i(f8_inv_addr),
        .full_o(f8_full),
        .empty_o(f8_empty),
        .count_o(f8_count)
    );

    // ------------------------------------------------------------------
    // IF stage.
    // ------------------------------------------------------------------
    logic        if_boot_load;
    logic [14:0] if_boot_k;
    logic        if_boot_h;
    logic        if_flush, if_redirect;
    logic [14:0] if_redirect_k;
    logic        if_redirect_h;
    logic        if_ext_skip;
    logic        if_fifo_full;
    logic        if_fetch_req;
    logic [14:0] if_fetch_addr;
    logic        if_fetch_ready;
    logic [47:0] if_fetch_data;
    logic        if_fetch_fault;
    logic        if_push;
    logic [64:0] if_entry;
    logic        if_inv_valid;
    logic [14:0] if_inv_addr;
    logic        if_inv_valid_o;
    logic [14:0] if_inv_addr_o;
    logic [14:0] if_pc_k;
    logic        if_pc_h;
    logic        if_stalled;
    int          if_push_count;

    logic [47:0] imem [0:32767];

    assign if_fetch_data = imem[if_fetch_addr];

    always_ff @(posedge clk) begin
        if (if_push) begin
            if_push_count <= if_push_count + 1;
        end
    end

    besm6_pipe_if u_if (
        .clk(clk),
        .rst(rst),
        .boot_load_i(if_boot_load),
        .boot_k_i(if_boot_k),
        .boot_h_i(if_boot_h),
        .flush_i(if_flush),
        .redirect_i(if_redirect),
        .redirect_k_i(if_redirect_k),
        .redirect_h_i(if_redirect_h),
        .ext_skip_half_i(if_ext_skip),
        .fifo_full_i(if_fifo_full),
        .fetch_req_o(if_fetch_req),
        .fetch_addr_o(if_fetch_addr),
        .fetch_ready_i(if_fetch_ready),
        .fetch_data_i(if_fetch_data),
        .fetch_fault_i(if_fetch_fault),
        .fifo_push_o(if_push),
        .fifo_entry_o(if_entry),
        .invalidate_valid_i(if_inv_valid),
        .invalidate_addr_i(if_inv_addr),
        .fifo_invalidate_valid_o(if_inv_valid_o),
        .fifo_invalidate_addr_o(if_inv_addr_o),
        .if_pc_k_o(if_pc_k),
        .if_pc_h_o(if_pc_h),
        .stalled_o(if_stalled)
    );

    // ------------------------------------------------------------------
    // Hazard unit.
    // ------------------------------------------------------------------
    logic        hz_id_valid, hz_ex_valid, hz_wb_valid;
    logic        hz_ex_we_a, hz_ex_we_y, hz_ex_we_r, hz_ex_we_c;
    logic        hz_ex_we_m, hz_ex_we_m_b;
    logic [3:0]  hz_ex_m_idx, hz_ex_m_b_idx;
    logic        hz_ex_is_load;
    logic        hz_wb_we_a, hz_wb_we_y, hz_wb_we_r, hz_wb_we_c;
    logic        hz_wb_we_m, hz_wb_we_m_b;
    logic [3:0]  hz_wb_m_idx, hz_wb_m_b_idx;
    logic        hz_id_use_a, hz_id_use_y, hz_id_use_r, hz_id_use_c;
    logic        hz_id_m0_use, hz_id_m1_use;
    logic [3:0]  hz_id_m0_idx, hz_id_m1_idx;
    logic        hz_branch, hz_ext_stall, hz_commit_flush;
    logic [1:0]  hz_fwd_a, hz_fwd_y, hz_fwd_r, hz_fwd_c;
    logic [1:0]  hz_fwd_m0, hz_fwd_m1;
    logic        hz_stall_id, hz_stall_if;
    logic        hz_flush_if_id, hz_flush_id_ex, hz_flush_ex_wb;

    localparam logic [1:0] FWD_NONE = 2'd0;
    localparam logic [1:0] FWD_EX   = 2'd1;
    localparam logic [1:0] FWD_WB   = 2'd2;

    besm6_pipe_hazard u_hazard (
        .id_valid_i(hz_id_valid),
        .ex_valid_i(hz_ex_valid),
        .wb_valid_i(hz_wb_valid),
        .ex_we_a_i(hz_ex_we_a),
        .ex_we_y_i(hz_ex_we_y),
        .ex_we_r_i(hz_ex_we_r),
        .ex_we_c_i(hz_ex_we_c),
        .ex_we_m_i(hz_ex_we_m),
        .ex_m_idx_i(hz_ex_m_idx),
        .ex_we_m_b_i(hz_ex_we_m_b),
        .ex_m_b_idx_i(hz_ex_m_b_idx),
        .ex_is_load_i(hz_ex_is_load),
        .wb_we_a_i(hz_wb_we_a),
        .wb_we_y_i(hz_wb_we_y),
        .wb_we_r_i(hz_wb_we_r),
        .wb_we_c_i(hz_wb_we_c),
        .wb_we_m_i(hz_wb_we_m),
        .wb_m_idx_i(hz_wb_m_idx),
        .wb_we_m_b_i(hz_wb_we_m_b),
        .wb_m_b_idx_i(hz_wb_m_b_idx),
        .id_use_a_i(hz_id_use_a),
        .id_use_y_i(hz_id_use_y),
        .id_use_r_i(hz_id_use_r),
        .id_use_c_i(hz_id_use_c),
        .id_m0_use_i(hz_id_m0_use),
        .id_m0_idx_i(hz_id_m0_idx),
        .id_m1_use_i(hz_id_m1_use),
        .id_m1_idx_i(hz_id_m1_idx),
        .branch_i(hz_branch),
        .ext_stall_i(hz_ext_stall),
        .commit_flush_i(hz_commit_flush),
        .fwd_a_o(hz_fwd_a),
        .fwd_y_o(hz_fwd_y),
        .fwd_r_o(hz_fwd_r),
        .fwd_c_o(hz_fwd_c),
        .fwd_m0_o(hz_fwd_m0),
        .fwd_m1_o(hz_fwd_m1),
        .stall_id_o(hz_stall_id),
        .stall_if_o(hz_stall_if),
        .flush_if_id_o(hz_flush_if_id),
        .flush_id_ex_o(hz_flush_id_ex),
        .flush_ex_wb_o(hz_flush_ex_wb)
    );

    task automatic haz_clear();
        hz_id_valid = 1'b0;
        hz_ex_valid = 1'b0;
        hz_wb_valid = 1'b0;
        hz_ex_we_a = 1'b0;
        hz_ex_we_y = 1'b0;
        hz_ex_we_r = 1'b0;
        hz_ex_we_c = 1'b0;
        hz_ex_we_m = 1'b0;
        hz_ex_m_idx = 4'd0;
        hz_ex_we_m_b = 1'b0;
        hz_ex_m_b_idx = 4'd0;
        hz_ex_is_load = 1'b0;
        hz_wb_we_a = 1'b0;
        hz_wb_we_y = 1'b0;
        hz_wb_we_r = 1'b0;
        hz_wb_we_c = 1'b0;
        hz_wb_we_m = 1'b0;
        hz_wb_m_idx = 4'd0;
        hz_wb_we_m_b = 1'b0;
        hz_wb_m_b_idx = 4'd0;
        hz_id_use_a = 1'b0;
        hz_id_use_y = 1'b0;
        hz_id_use_r = 1'b0;
        hz_id_use_c = 1'b0;
        hz_id_m0_use = 1'b0;
        hz_id_m0_idx = 4'd0;
        hz_id_m1_use = 1'b0;
        hz_id_m1_idx = 4'd0;
        hz_branch = 1'b0;
        hz_ext_stall = 1'b0;
        hz_commit_flush = 1'b0;
        #1;
    endtask

    // ------------------------------------------------------------------
    // Core skeleton smoke.
    // ------------------------------------------------------------------
    logic        cp_boot_load;
    logic [14:0] cp_boot_k;
    logic        cp_boot_h;
    logic        cp_flush_all;
    logic        cp_redirect;
    logic [14:0] cp_redirect_k;
    logic        cp_redirect_h;
    logic        cp_ext_skip;
    logic        cp_fetch_req;
    logic [14:0] cp_fetch_addr;
    logic        cp_fetch_ready;
    logic [47:0] cp_fetch_data;
    logic        cp_fetch_fault;
    logic        cp_inv_valid;
    logic [14:0] cp_inv_addr;
    logic [14:0] cp_if_pc_k;
    logic        cp_if_pc_h;
    logic        cp_if_stalled;
    logic        cp_fifo_empty, cp_fifo_full;
    logic [2:0]  cp_fifo_count;
    logic        cp_if_id_valid;
    logic [23:0] cp_if_id_w;
    logic [14:0] cp_if_id_k;
    logic        cp_if_id_h;
    logic [14:0] cp_if_id_word_addr;
    logic        cp_if_id_word_valid;
    logic        cp_if_id_fault;
    logic [14:0] cp_if_id_pred_k;
    logic        cp_if_id_pred_h;
    logic        cp_id_ex_valid;
    logic [23:0] cp_id_ex_w;
    logic [14:0] cp_id_ex_k;
    logic        cp_id_ex_h;
    logic        cp_id_ex_fault;
    logic        cp_ex_wb_valid;
    logic [23:0] cp_ex_wb_w;
    logic [14:0] cp_ex_wb_k;
    logic        cp_ex_wb_h;
    logic        cp_ex_wb_fault;
    logic        cp_hz_stall_id, cp_hz_stall_if;
    logic        cp_hz_flush_if_id, cp_hz_flush_id_ex, cp_hz_flush_ex_wb;
    logic [1:0]  cp_fwd_a, cp_fwd_y, cp_fwd_r, cp_fwd_c, cp_fwd_m0, cp_fwd_m1;

    assign cp_fetch_data = imem[cp_fetch_addr];

    besm6_core_pipe u_core (
        .clk(clk),
        .rst(rst),
        .boot_load_i(cp_boot_load),
        .boot_k_i(cp_boot_k),
        .boot_h_i(cp_boot_h),
        .flush_all_i(cp_flush_all),
        .redirect_i(cp_redirect),
        .redirect_k_i(cp_redirect_k),
        .redirect_h_i(cp_redirect_h),
        .ext_skip_half_i(cp_ext_skip),
        .fetch_req_o(cp_fetch_req),
        .fetch_addr_o(cp_fetch_addr),
        .fetch_ready_i(cp_fetch_ready),
        .fetch_data_i(cp_fetch_data),
        .fetch_fault_i(cp_fetch_fault),
        .invalidate_valid_i(cp_inv_valid),
        .invalidate_addr_i(cp_inv_addr),
        .if_pc_k_o(cp_if_pc_k),
        .if_pc_h_o(cp_if_pc_h),
        .if_stalled_o(cp_if_stalled),
        .fifo_empty_o(cp_fifo_empty),
        .fifo_full_o(cp_fifo_full),
        .fifo_count_o(cp_fifo_count),
        .if_id_valid_o(cp_if_id_valid),
        .if_id_w_o(cp_if_id_w),
        .if_id_k_o(cp_if_id_k),
        .if_id_h_o(cp_if_id_h),
        .if_id_word_addr_o(cp_if_id_word_addr),
        .if_id_word_valid_o(cp_if_id_word_valid),
        .if_id_fetch_fault_o(cp_if_id_fault),
        .if_id_pred_next_k_o(cp_if_id_pred_k),
        .if_id_pred_next_h_o(cp_if_id_pred_h),
        .id_ex_valid_o(cp_id_ex_valid),
        .id_ex_w_o(cp_id_ex_w),
        .id_ex_k_o(cp_id_ex_k),
        .id_ex_h_o(cp_id_ex_h),
        .id_ex_fetch_fault_o(cp_id_ex_fault),
        .ex_wb_valid_o(cp_ex_wb_valid),
        .ex_wb_w_o(cp_ex_wb_w),
        .ex_wb_k_o(cp_ex_wb_k),
        .ex_wb_h_o(cp_ex_wb_h),
        .ex_wb_fetch_fault_o(cp_ex_wb_fault),
        .hazard_stall_id_o(cp_hz_stall_id),
        .hazard_stall_if_o(cp_hz_stall_if),
        .hazard_flush_if_id_o(cp_hz_flush_if_id),
        .hazard_flush_id_ex_o(cp_hz_flush_id_ex),
        .hazard_flush_ex_wb_o(cp_hz_flush_ex_wb),
        .fwd_a_o(cp_fwd_a),
        .fwd_y_o(cp_fwd_y),
        .fwd_r_o(cp_fwd_r),
        .fwd_c_o(cp_fwd_c),
        .fwd_m0_o(cp_fwd_m0),
        .fwd_m1_o(cp_fwd_m1)
    );

    // ------------------------------------------------------------------
    // Test sequence.
    // ------------------------------------------------------------------
    logic [47:0] w0, w1, w2;
    logic [64:0] e0, e1, e2, e3, e4, e5;
    int          pcnt;
    logic [64:0] expected;

    initial begin
        // Zero the instruction image once.
        for (int i = 0; i < 32768; i++) begin
            imem[i] = 48'd0;
        end
        imem[100]  = 48'hA0B0C0D0E0F0;
        imem[101]  = 48'h123456789ABC;
        imem[102]  = 48'hFEDCBA987654;
        imem[200]  = 48'h111122223333;
        imem[201]  = 48'h444455556666;
        imem[202]  = 48'h777788889999;
        imem[203]  = 48'hAAAABBBBCCCC;
        imem[300]  = 48'h010203040506;
        imem[301]  = 48'h0708090A0B0C;
        imem[302]  = 48'h0D0E0F101112;
        imem[400]  = 48'h131415161718;
        imem[401]  = 48'h191A1B1C1D1E;

        // Default/inactive inputs.
        f_flush = 0; f_push = 0; f_pop = 0; f_inv_valid = 0;
        f_inv_addr = 0; f_entry_i = 0;
        f8_flush = 0; f8_push = 0; f8_pop = 0; f8_inv_valid = 0;
        f8_inv_addr = 0; f8_entry_i = 0;
        if_boot_load = 0; if_boot_k = 0; if_boot_h = 0;
        if_flush = 0; if_redirect = 0; if_redirect_k = 0; if_redirect_h = 0;
        if_ext_skip = 0; if_fifo_full = 0; if_fetch_ready = 1;
        if_fetch_fault = 0; if_inv_valid = 0; if_inv_addr = 0;
        if_push_count = 0;
        cp_boot_load = 0; cp_boot_k = 0; cp_boot_h = 0;
        cp_flush_all = 0; cp_redirect = 0; cp_redirect_k = 0;
        cp_redirect_h = 0; cp_ext_skip = 0; cp_fetch_ready = 1;
        cp_fetch_fault = 0; cp_inv_valid = 0; cp_inv_addr = 0;
        haz_clear();

        // ==============================================================
        // FIFO, depth 4.
        // ==============================================================
        do_reset();
        check(f_empty && !f_full && (f_count == 0), "FIFO reset empty");

        w0 = 48'h0123456789AB;
        w1 = 48'h111213141516;
        w2 = 48'h212223242526;
        e0 = mk_entry(w0, 15'd100, 1'b0, 1'b0);
        e1 = mk_entry(w1, 15'd101, 1'b0, 1'b0);
        e2 = mk_entry(w2, 15'd102, 1'b1, 1'b0);
        e3 = mk_entry(48'h313233343536, 15'd103, 1'b1, 1'b0);
        e4 = mk_entry(48'h414243444546, 15'd104, 1'b0, 1'b0);
        e5 = mk_entry(48'h515253545556, 15'd105, 1'b0, 1'b0);

        f_push = 1; f_entry_i = e0; tick(); f_push = 0;
        check(!f_empty && (f_count == 1) && (f_entry_o == e0),
              "FIFO push first entry");
        f_push = 1; f_entry_i = e1; tick(); f_push = 0;
        f_push = 1; f_entry_i = e2; tick(); f_push = 0;
        f_push = 1; f_entry_i = e3; tick(); f_push = 0;
        check(f_full && (f_count == 4) && (f_entry_o == e0),
              "FIFO fill to full");

        f_push = 1; f_entry_i = e4; tick(); f_push = 0;
        check((f_count == 4) && (f_entry_o == e0),
              "FIFO push ignored when full");

        f_pop = 1; tick(); f_pop = 0;
        check(!f_full && (f_count == 3) && (f_entry_o == e1),
              "FIFO pop advances head");

        f_push = 1; f_entry_i = e5; f_pop = 1; tick();
        f_push = 0; f_pop = 0;
        check((f_count == 3) && (f_entry_o == e2),
              "FIFO simultaneous push and pop");

        f_push = 1; f_pop = 1; f_entry_i = e0; tick();
        f_push = 0; f_pop = 0;
        check((f_count == 3) && (f_entry_o == e3),
              "FIFO push+pop on full queue");

        f_flush = 1; tick(); f_flush = 0;
        check(f_empty && (f_count == 0) && !f_full, "FIFO flush clears");

        // Invalidate by word address.
        f_push = 1; f_entry_i = mk_entry(w0, 15'd10, 0, 0); tick();
        f_entry_i = mk_entry(w1, 15'd20, 0, 0); tick();
        f_entry_i = mk_entry(w2, 15'd30, 0, 0); tick();
        f_push = 0;
        f_inv_valid = 1; f_inv_addr = 15'd20; tick();
        f_inv_valid = 0;
        check((f_count == 2) && (ent_k(f_entry_o) == 15'd10),
              "FIFO invalidate by address");
        f_pop = 1; tick(); f_pop = 0;
        check((f_count == 1) && (ent_k(f_entry_o) == 15'd30),
              "FIFO invalidate preserves order");

        f_push = 1; f_entry_i = mk_entry(w0, 15'd40, 0, 0); tick();
        f_push = 0;
        f_inv_valid = 1; f_inv_addr = 15'd99; tick();
        f_inv_valid = 0;
        check(f_count == 2, "FIFO invalidate miss keeps entries");

        // Invalidate the current head while appending a same-address entry.
        f_flush = 1; tick(); f_flush = 0;
        f_push = 1; f_entry_i = mk_entry(w0, 15'd20, 0, 0); tick();
        f_push = 0;
        f_push = 1; f_entry_i = mk_entry(w1, 15'd20, 1, 0);
        f_inv_valid = 1; f_inv_addr = 15'd20; tick();
        f_push = 0; f_inv_valid = 0;
        check((f_count == 1) && (ent_h(f_entry_o) == 1'b1) &&
              (ent_word(f_entry_o) == w1),
              "FIFO invalidate then append");

        f_flush = 1; tick(); f_flush = 0;
        check(f_empty && (f_count == 0), "FIFO drain after flush");

        // Depth 8.
        f8_flush = 1; tick(); f8_flush = 0;
        f8_push = 1;
        for (int i = 0; i < 8; i++) begin
            f8_entry_i = mk_entry(w0 + i, 15'd200 + i, i[0], 0);
            tick();
        end
        f8_push = 0;
        check(f8_full && (f8_count == 8) && !f8_empty,
              "FIFO depth 8 fills");
        f8_push = 1; f8_entry_i = mk_entry(w0, 15'd999, 0, 0); tick();
        f8_push = 0;
        check((f8_count == 8) && (ent_k(f8_entry_o) == 15'd200),
              "FIFO depth 8 full stays stable");
        f8_pop = 1; tick(); f8_pop = 0;
        check((f8_count == 7) && (ent_k(f8_entry_o) == 15'd201),
              "FIFO depth 8 pop");

        // ==============================================================
        // IF stage.
        // ==============================================================
        do_reset();
        if_boot_load = 1; if_boot_k = 15'd100; if_boot_h = 1'b0; tick();
        if_boot_load = 0;
        check((if_pc_k == 15'd100) && (if_pc_h == 1'b0) && if_fetch_req,
              "IF boot PC");

        expected = mk_entry(imem[100], 15'd100, 1'b0, 1'b0);
        check(if_push && (if_entry == expected), "IF fetch left half entry");
        tick();
        check((if_pc_k == 15'd100) && (if_pc_h == 1'b1),
              "IF left half advances H");

        expected = mk_entry(imem[100], 15'd100, 1'b1, 1'b0);
        check(if_push && (if_entry == expected), "IF fetch right half entry");
        tick();
        check((if_pc_k == 15'd101) && (if_pc_h == 1'b0),
              "IF right half advances K");

        expected = mk_entry(imem[101], 15'd101, 1'b0, 1'b0);
        check(if_push && (if_entry == expected), "IF next word left half");
        tick();
        check((if_pc_k == 15'd101) && (if_pc_h == 1'b1), "IF next word H=1");

        // Branch redirect: no fetch this cycle, PC loads target.
        if_redirect = 1; if_redirect_k = 15'd200; if_redirect_h = 1'b1;
        #1;
        check(!if_fetch_req, "IF redirect suppresses fetch");
        tick(); if_redirect = 0; #1;
        check((if_pc_k == 15'd200) && (if_pc_h == 1'b1),
              "IF branch redirect target");

        expected = mk_entry(imem[200], 15'd200, 1'b1, 1'b0);
        #1;
        check(if_push && (if_entry == expected), "IF fetch redirected half");
        tick();
        check((if_pc_k == 15'd201) && (if_pc_h == 1'b0),
              "IF redirected fetch advances");

        // ext_skip_half with H=1 drops the right half.
        tick(); // 201 H=0 -> 201 H=1
        check((if_pc_k == 15'd201) && (if_pc_h == 1'b1),
              "IF setup H=1 for ext_skip");
        pcnt = if_push_count;
        if_ext_skip = 1;
        #1;
        check(!if_fetch_req, "IF ext_skip suppresses fetch");
        tick(); if_ext_skip = 0;
        check((if_pc_k == 15'd202) && (if_pc_h == 1'b0) &&
              (if_push_count == pcnt),
              "IF ext_skip to K+1,H=0");

        // ext_skip_half with H=0 is a no-op for the next word.
        tick(); // -> 202 H=1
        tick(); // -> 203 H=0
        check((if_pc_k == 15'd203) && (if_pc_h == 1'b0),
              "IF setup H=0 for ext_skip");
        pcnt = if_push_count;
        if_ext_skip = 1; tick(); if_ext_skip = 0;
        check((if_pc_k == 15'd203) && (if_pc_h == 1'b0) &&
              (if_push_count == pcnt),
              "IF ext_skip at H=0 holds PC");

        // Redirect wins over ext_skip in the same cycle.
        if_redirect = 1; if_redirect_k = 15'd500; if_redirect_h = 1'b1;
        if_ext_skip = 1;
        tick(); if_redirect = 0; if_ext_skip = 0;
        check((if_pc_k == 15'd500) && (if_pc_h == 1'b1),
              "IF redirect priority over ext_skip");

        // FIFO-full stall.
        pcnt = if_push_count;
        if_fifo_full = 1;
        #1;
        check(!if_fetch_req && if_stalled, "IF full deasserts request");
        tick();
        check((if_pc_k == 15'd500) && (if_push_count == pcnt),
              "IF full stalls PC");
        if_fifo_full = 0;

        // Memory-not-ready stall.
        if_fetch_ready = 0;
        #1;
        check(if_fetch_req && if_stalled, "IF waits for memory ready");
        pcnt = if_push_count;
        tick();
        check((if_pc_k == 15'd500) && (if_push_count == pcnt),
              "IF not-ready stalls PC");
        if_fetch_ready = 1;
        #1;
        check(!if_stalled, "IF ready clears stall");
        tick();
        check((if_pc_k == 15'd501) && (if_push_count == pcnt + 1),
              "IF ready accepts fetch");

        // Fetch fault is attached to the pushed entry.
        if_fetch_fault = 1;
        #1;
        expected = mk_entry(imem[if_pc_k], if_pc_k, if_pc_h, 1'b1);
        check(if_push && (if_entry == expected), "IF fetch fault tagged");
        tick(); if_fetch_fault = 0;

        // Flush holds PC and suppresses fetch.
        pcnt = if_push_count;
        if_flush = 1;
        #1;
        check(!if_fetch_req, "IF flush suppresses request");
        tick(); if_flush = 0;
        check(if_push_count == pcnt, "IF flush does not push");

        // Self-modifying invalidation pass-through.
        if_inv_valid = 1; if_inv_addr = 15'd777;
        #1;
        check(if_inv_valid_o && (if_inv_addr_o == 15'd777),
              "IF invalidation pass-through");
        if_inv_valid = 0;

        // ==============================================================
        // Hazard unit.
        // ==============================================================
        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_a = 1; hz_id_use_a = 1;
        #1;
        check((hz_fwd_a == FWD_EX) && !hz_stall_id,
              "HAZ EX RAW forward A");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_wb_valid = 1; hz_wb_we_y = 1; hz_id_use_y = 1;
        #1;
        check((hz_fwd_y == FWD_WB) && !hz_stall_id,
              "HAZ WB RAW forward Y");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_wb_valid = 1;
        hz_ex_we_a = 1; hz_wb_we_a = 1; hz_id_use_a = 1;
        #1;
        check(hz_fwd_a == FWD_EX, "HAZ EX priority over WB");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_a = 1;
        hz_ex_is_load = 1; hz_id_use_a = 1;
        #1;
        check((hz_fwd_a == FWD_NONE) && hz_stall_id && hz_stall_if &&
              !hz_flush_if_id,
              "HAZ load-use A stalls");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_a = 1;
        hz_ex_is_load = 1; hz_id_use_y = 1;
        #1;
        check(!hz_stall_id && (hz_fwd_y == FWD_NONE),
              "HAZ no false load-use stall");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_m = 1;
        hz_ex_m_idx = 4'd7; hz_ex_is_load = 1;
        hz_id_m0_use = 1; hz_id_m0_idx = 4'd7;
        #1;
        check(hz_stall_id && (hz_fwd_m0 == FWD_NONE),
              "HAZ load-use M index stalls");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1;
        hz_ex_we_m = 1; hz_ex_m_idx = 4'd7;
        hz_ex_we_m_b = 1; hz_ex_m_b_idx = 4'd9;
        hz_id_m0_use = 1; hz_id_m0_idx = 4'd7;
        hz_id_m1_use = 1; hz_id_m1_idx = 4'd9;
        #1;
        check((hz_fwd_m0 == FWD_EX) && (hz_fwd_m1 == FWD_EX) &&
              !hz_stall_id,
              "HAZ EX M forwarding both ports");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_wb_valid = 1;
        hz_wb_we_m_b = 1; hz_wb_m_b_idx = 4'd5;
        hz_id_m0_use = 1; hz_id_m0_idx = 4'd5;
        #1;
        check((hz_fwd_m0 == FWD_WB) && !hz_stall_id,
              "HAZ WB M secondary forwarding");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_m = 1;
        hz_ex_m_idx = 4'd0; hz_id_m0_use = 1; hz_id_m0_idx = 4'd0;
        #1;
        check((hz_fwd_m0 == FWD_NONE) && !hz_stall_id,
              "HAZ M0 never forwards");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_m = 1;
        hz_ex_m_idx = 4'd3; hz_id_m0_use = 1; hz_id_m0_idx = 4'd4;
        #1;
        check((hz_fwd_m0 == FWD_NONE) && !hz_stall_id,
              "HAZ M index mismatch");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_wb_valid = 1;
        hz_ex_we_m = 1; hz_ex_m_idx = 4'd6; hz_ex_is_load = 1;
        hz_wb_we_m = 1; hz_wb_m_idx = 4'd6;
        hz_id_m0_use = 1; hz_id_m0_idx = 4'd6;
        #1;
        check(hz_stall_id && (hz_fwd_m0 == FWD_NONE),
              "HAZ load blocks older WB value");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_r = 1; hz_id_use_r = 1;
        #1;
        check(hz_fwd_r == FWD_EX, "HAZ EX forwarding R");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_c = 1; hz_id_use_c = 1;
        #1;
        check((hz_fwd_c == FWD_NONE) && hz_stall_id && hz_stall_if,
              "HAZ C commit-time stall");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_wb_valid = 1; hz_wb_we_c = 1; hz_id_use_c = 1;
        #1;
        check(hz_fwd_c == FWD_WB, "HAZ WB forwarding C");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_branch = 1;
        #1;
        check(hz_flush_if_id && !hz_flush_id_ex && !hz_flush_ex_wb &&
              !hz_stall_id,
              "HAZ branch flush IF/ID");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_wb_valid = 1;
        hz_commit_flush = 1;
        #1;
        check(hz_flush_if_id && hz_flush_id_ex && hz_flush_ex_wb &&
              !hz_stall_id,
              "HAZ commit flush all stages");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ext_stall = 1;
        #1;
        check(hz_stall_id && hz_stall_if && !hz_flush_if_id &&
              !hz_flush_id_ex && !hz_flush_ex_wb,
              "HAZ extracode freeze without flush");
        haz_clear();

        haz_clear();
        hz_id_valid = 1; hz_ex_valid = 1; hz_ex_we_a = 1; hz_id_use_a = 1;
        hz_ex_is_load = 1; hz_branch = 1; hz_ext_stall = 1;
        hz_commit_flush = 1;
        #1;
        check(hz_flush_if_id && hz_flush_id_ex && hz_flush_ex_wb &&
              !hz_stall_id,
              "HAZ commit flush priority");
        haz_clear();

        haz_clear();
        hz_ex_valid = 1; hz_ex_we_a = 1; hz_id_use_a = 1;
        #1;
        check((hz_fwd_a == FWD_NONE) && !hz_stall_id,
              "HAZ invalid ID causes no action");
        haz_clear();

        // ==============================================================
        // Core skeleton smoke.
        // ==============================================================
        do_reset();
        cp_boot_load = 1; cp_boot_k = 15'd300; cp_boot_h = 1'b0; tick();
        cp_boot_load = 0;
        check((cp_if_pc_k == 15'd300) && (cp_if_pc_h == 1'b0),
              "CORE boot PC");

        repeat (12) tick();
        check(cp_if_id_valid && cp_id_ex_valid && cp_ex_wb_valid,
              "CORE stages fill");
        check(cp_fifo_count <= 4, "CORE FIFO count bounded");
        check(!$isunknown({cp_if_id_valid, cp_if_id_w, cp_if_id_k,
                           cp_id_ex_valid, cp_id_ex_w,
                           cp_ex_wb_valid, cp_ex_wb_w}),
              "CORE no X in stage fields");

        // The WB instruction must be older than or equal to the ID PC.
        check(cp_ex_wb_k <= cp_if_id_k, "CORE stage PC ordering");

        // Redirect kills IF/ID and reloads the fetch PC.
        cp_redirect = 1; cp_redirect_k = 15'd400; cp_redirect_h = 1'b0;
        #1;
        check(cp_hz_flush_if_id, "CORE redirect flushes IF/ID");
        tick();
        cp_redirect = 0;
        check((cp_if_pc_k == 15'd400) && (cp_if_pc_h == 1'b0) &&
              !cp_if_id_valid,
              "CORE redirect reloads and flushes");

        repeat (2) tick();
        check(cp_if_id_valid, "CORE refetches after redirect");
        check(cp_if_id_word_addr == 15'd400,
              "CORE redirected instruction reaches ID");

        // flush_all clears stages and the FIFO.
        cp_flush_all = 1; tick(); cp_flush_all = 0;
        check(!cp_if_id_valid && !cp_id_ex_valid && !cp_ex_wb_valid &&
              cp_fifo_empty,
              "CORE flush_all clears pipeline");

        repeat (8) tick();
        check(cp_if_id_valid && cp_id_ex_valid && cp_ex_wb_valid,
              "CORE refills after flush_all");

        // --------------------------------------------------------------
        if (errors == 0) begin
            $display("PIPE_UNITS_TB PASS");
        end else begin
            $display("PIPE_UNITS_TB FAIL: %0d error(s)", errors);
        end
        $finish;
    end

endmodule
