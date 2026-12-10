// Core-level directed testbench for the real BESM-6 RP/RZ MMU inside
// besm6_core_pipe.  One scenario is selected with +SCENARIO=N; the testbench
// builds a small physical memory image, boots the pipeline, optionally seeds
// user mode or PSW at a chosen *physical* fetch address, and prints a single
// machine-readable observation line when the core stops.
//
// Physical memory is flat: the core's fetch/data ports already carry the MMU
// physical address (PADDR_W=17 truncated to the implemented 15 bits).
`timescale 1ns/1ps

module besm6_core_pipe_mmu_tb;
    logic        clk = 1'b0;
    logic        rst = 1'b1;
    always #5 clk = ~clk;

    logic        boot_load = 1'b0;
    logic [14:0] boot_k = 15'o2010;
    logic        boot_h = 1'b0;

    logic        psw_load_we;
    logic [14:0] psw_load;
    logic        ruu_load_we;
    logic [8:0]  ruu_load;
    logic [47:0] grp_wired;
    int          user_ret_k;
    int          user_ret_h;
    int          psw_ret_k;
    int          psw_ret_h;
    logic [14:0] psw_val;
    logic        user_hit, psw_hit;

    logic        fetch_req;
    logic [14:0] fetch_addr;
    logic [16:0] fetch_paddr;
    logic        fetch_ready = 1'b1;
    logic [47:0] fetch_data;
    logic        fetch_fault = 1'b0;

    logic        data_req;
    logic        data_write;
    logic [14:0] data_addr;
    logic [16:0] data_paddr;
    logic [47:0] data_wdata;
    logic        data_ready = 1'b1;
    logic [47:0] data_rdata;

    logic        ext_req;
    logic [6:0]  ext_opcode;
    logic [14:0] ext_ea, ext_m14;
    logic [47:0] ext_a, ext_a_in = 48'd0;
    logic [5:0]  ext_r, ext_r_in = 6'd0;
    logic        ext_a_we = 1'b0, ext_r_we = 1'b0;
    logic        ext_halt = 1'b0, ext_trap = 1'b0;
    logic        ext_done = 1'b0;
    logic        ext_native = 1'b1;
    logic        ext_vector = 1'b0;
    logic        ext_busy, ext_done_o, ext_vec_valid, ext_super;
    logic [8:0]  ext_vec_addr;
    logic        vec_seen;
    logic [8:0]  vec_seen_addr;

    // Directed native-service observations for the 032/033 ABI scenarios.
    logic        svc_seen;
    logic        svc_inflight_q;
    logic [6:0]  svc_opcode;
    logic [14:0] svc_ea;
    logic [47:0] svc_a;
    logic        svc_a_we;
    logic [16:0] fetch_hi_seen;
    logic [16:0] data_hi_seen;

    logic        irq = 1'b0;
    logic [8:0]  irq_vector = 9'd0;
    logic        irq_ack;
    logic [14:0] irq_return_k;
    logic        irq_return_h;
    logic        irq_supervisor;

    logic        dbg_arm_valid = 1'b0;
    logic [14:0] dbg_arm_xfer = 15'd0;
    logic [1:0]  dbg_arm_mode = 2'd0;
    logic [14:0] dbg_arm_watch = 15'd0;
    logic [14:0] dbg_arm_cont = 15'd0;
    logic [14:0] dbg_prev_abort, dbg_watch_addr, dbg_hit_cont;
    logic        dbg_fetch_armed, dbg_mem_armed, dbg_hit;
    logic [1:0]  dbg_mode;

    logic        commit, halt, trap, unsupported, valid, hold;
    logic [63:0] retired;
    logic [6:0]  opcode;
    logic [1:0]  stage;
    logic [47:0] a, y;
    logic [5:0]  r;
    logic [14:0] k, c, ea, effective_addr;
    logic        h;
    logic [224:0] m_flat;

    logic [1:0]  sup_mode;
    logic [14:0] sup_saved_flags, sup_m26, sup_m27, sup_status;
    logic        sup_ret;

    logic [14:0] mmu_psw;
    logic [8:0]  mmu_ruu;
    logic        mmu_supervisor;
    logic [47:0] mmu_grp;
    logic [5:0]  mmu_ruu_ctrl;
    logic [14:0] mmu_eret;
    logic        mmu_eret_valid;
    logic [14:0] mmu_spsw;
    logic        mmu_fault;
    logic [1:0]  mmu_fault_kind;
    logic [4:0]  mmu_fault_page;

    // Physical memory.  17-bit / 128 Kwords, indexed by the full MMU paddr.
    logic [47:0] mem [0:131071];
    assign fetch_data = mem[fetch_paddr];
    assign data_rdata = mem[data_paddr];

    always_ff @(posedge clk) begin
        if (data_req && data_write)
            mem[data_paddr] <= data_wdata;
    end

    // Sticky observations prove the high paddr bits reached the memory side.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            fetch_hi_seen <= 17'd0;
            data_hi_seen  <= 17'd0;
        end else begin
            if (fetch_req && (fetch_paddr[16:15] != 2'b00))
                fetch_hi_seen <= fetch_paddr;
            if (data_req && (data_paddr[16:15] != 2'b00))
                data_hi_seen <= data_paddr;
        end
    end

    // Guest-vector observation for the E50..E77 transfer scenarios.  With
    // vector mode disabled the controller waits in EX_REQ for an external
    // service (which only completes 032/033 here), so no vector appears.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            vec_seen      <= 1'b0;
            vec_seen_addr <= 9'd0;
        end else if (ext_vec_valid) begin
            vec_seen      <= 1'b1;
            vec_seen_addr <= ext_vec_addr;
        end
    end

    // Native 032/033 service: complete the request with a deterministic A
    // value on reads, and no A write on writes.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            ext_done       <= 1'b0;
            ext_a_in       <= 48'd0;
            ext_a_we       <= 1'b0;
            svc_seen       <= 1'b0;
            svc_inflight_q <= 1'b0;
            svc_opcode     <= 7'd0;
            svc_ea         <= 15'd0;
            svc_a          <= 48'd0;
            svc_a_we       <= 1'b0;
        end else begin
            ext_done <= 1'b0;
            ext_a_we <= 1'b0;
            if (ext_req && !svc_inflight_q) begin
                if ((ext_opcode == OP_S33) || (ext_opcode == OP_EXT)) begin
                    svc_seen       <= 1'b1;
                    svc_inflight_q <= 1'b1;
                    svc_opcode     <= ext_opcode;
                    svc_ea         <= ext_ea;
                    svc_a          <= ext_a;
                    svc_a_we       <= ext_ea[11];
                    ext_a_in       <= 48'h123456789ABC;
                    ext_a_we       <= ext_ea[11];
                    ext_done       <= 1'b1;
                end
            end
            if (!ext_req)
                svc_inflight_q <= 1'b0;
        end
    end

    besm6_core_pipe dut (
        .clk(clk), .rst(rst),
        .boot_load_i(boot_load), .boot_k_i(boot_k), .boot_h_i(boot_h),
        .clear_i(1'b0), .completion_held_i(1'b0), .fault_i(1'b0),
        .psw_load_we_i(psw_load_we), .psw_load_i(psw_load),
        .ruu_load_we_i(ruu_load_we), .ruu_load_i(ruu_load),
        .grp_wired_i(grp_wired),
        .kernel_abi_i(1'b1),
        .xc_intercept_set_i(1'b0),
        .intercept_pending_o(), .intercept_taken_o(),
        .flush_all_i(1'b0), .redirect_i(1'b0), .redirect_k_i(15'd0),
        .redirect_h_i(1'b0), .ext_skip_half_i(1'b0),
        .ext_req_o(ext_req), .ext_opcode_o(ext_opcode), .ext_ea_o(ext_ea),
        .ext_m14_o(ext_m14), .ext_a_o(ext_a), .ext_r_o(ext_r),
        .ext_done_i(ext_done), .ext_a_i(ext_a_in), .ext_a_we_i(ext_a_we),
        .ext_r_i(ext_r_in), .ext_r_we_i(ext_r_we),
        .ext_halt_i(ext_halt), .ext_trap_i(ext_trap),
        .ext_vector_i(ext_vector), .ext_native_i(ext_native),
        .ext_busy_o(ext_busy), .ext_done_o(ext_done_o),
        .ext_vector_valid_o(ext_vec_valid), .ext_vector_addr_o(ext_vec_addr),
        .ext_supervisor_o(ext_super),
        .fetch_req_o(fetch_req), .fetch_addr_o(fetch_addr),
        .fetch_paddr_o(fetch_paddr),
        .fetch_ready_i(fetch_ready), .fetch_data_i(fetch_data),
        .fetch_fault_i(fetch_fault),
        .data_req_o(data_req), .data_write_o(data_write),
        .data_addr_o(data_addr), .data_paddr_o(data_paddr),
        .data_wdata_o(data_wdata),
        .data_ready_i(data_ready), .data_rdata_i(data_rdata),
        .store_word_o(), .store_buffer_flat_o(), .store_forward_hit_o(),
        .data_fault_i(1'b0),
        .invalidate_valid_i(1'b0), .invalidate_addr_i(15'd0),
        .if_pc_k_o(), .if_pc_h_o(), .if_stalled_o(),
        .fifo_empty_o(), .fifo_full_o(), .fifo_count_o(),
        .if_id_valid_o(), .if_id_w_o(), .if_id_k_o(), .if_id_h_o(),
        .if_id_word_addr_o(), .if_id_word_valid_o(), .if_id_fetch_fault_o(),
        .if_id_pred_next_k_o(), .if_id_pred_next_h_o(),
        .id_ex_valid_o(), .id_ex_w_o(), .id_ex_k_o(), .id_ex_h_o(),
        .id_ex_fetch_fault_o(),
        .ex_wb_valid_o(), .ex_wb_w_o(), .ex_wb_k_o(), .ex_wb_h_o(),
        .ex_wb_fetch_fault_o(), .ex2_valid_o(),
        .hazard_stall_id_o(), .hazard_stall_if_o(), .hazard_flush_if_id_o(),
        .hazard_flush_id_ex_o(), .hazard_flush_ex_wb_o(),
        .fwd_a_o(), .fwd_y_o(), .fwd_r_o(), .fwd_c_o(), .fwd_m0_o(), .fwd_m1_o(),
        .retired_o(retired), .retire_o(commit),
        .a_o(a), .y_o(y), .r_o(r), .k_o(k), .h_o(h), .c_o(c), .c_active_o(),
        .m_flat_o(m_flat),
        .pipe_unsupported_o(unsupported), .pipe_trap_o(trap),
        .pipe_fatal_o(), .pipe_halted_o(halt), .pipe_fault_o(),
        .mmu_psw_o(mmu_psw), .mmu_ruu_o(mmu_ruu),
        .mmu_supervisor_o(mmu_supervisor), .mmu_grp_o(mmu_grp),
        .mmu_ruu_ctrl_o(mmu_ruu_ctrl), .mmu_eret_o(mmu_eret),
        .mmu_eret_valid_o(mmu_eret_valid), .mmu_spsw_o(mmu_spsw),
        .mmu_fault_o(mmu_fault), .mmu_fault_kind_o(mmu_fault_kind),
        .mmu_fault_page_o(mmu_fault_page),
        .sup_mode_o(sup_mode), .sup_saved_flags_o(sup_saved_flags),
        .sup_m26_o(sup_m26), .sup_m27_o(sup_m27), .sup_status_o(sup_status),
        .sup_ret_o(sup_ret),
        .irq_i(irq), .irq_vector_i(irq_vector), .irq_ack_o(irq_ack),
        .irq_return_k_o(irq_return_k), .irq_return_h_o(irq_return_h),
        .irq_supervisor_o(irq_supervisor),
        .dbg_arm_valid_i(dbg_arm_valid), .dbg_arm_xfer_i(dbg_arm_xfer),
        .dbg_arm_mode_i(dbg_arm_mode), .dbg_arm_watch_i(dbg_arm_watch),
        .dbg_arm_cont_i(dbg_arm_cont), .dbg_prev_abort_o(dbg_prev_abort),
        .dbg_fetch_armed_o(dbg_fetch_armed), .dbg_mem_armed_o(dbg_mem_armed),
        .dbg_mode_o(dbg_mode), .dbg_watch_addr_o(dbg_watch_addr),
        .dbg_hit_o(dbg_hit), .dbg_hit_cont_o(dbg_hit_cont)
    );

    function automatic logic [23:0] enc(
        input int op, input int rf, input int addr
    );
        logic [3:0] lng;
        logic [5:0] sop;
        if (op < 64) begin
            sop = op[5:0];
            enc = {rf[3:0], 1'b0, 1'b0, sop, addr[11:0]};
        end else begin
            // Long form: half[23:20]=register field, half[19]=long flag,
            // half[18:15]=opcode index (op-64), half[14:0]=address.  The
            // opcode index is four bits; using six bits here shifted the
            // register field and silently encoded M15 for M17.
            lng = op - 64;
            enc = {rf[3:0], 1'b1, lng[3:0], addr[14:0]};
        end
    endfunction

    task automatic poke(input int wa, input int hf, input int op,
                        input int rf, input int addr);
        logic [23:0] e;
        e = enc(op, rf, addr);
        if (hf) mem[wa][23:0]  = e;
        else    mem[wa][47:24] = e;
    endtask

    // Pack one RP descriptor (page j of a four-page RP register).  PADDR_W is
    // 17 here, so ppn[6:5] are the two high physical-page bits.
    function automatic logic [47:0] rp_desc(input int page, input int j);
        logic [47:0] v;
        v = 48'd0;
        v[5*j +: 5] = page[4:0];
        v[28 + j]   = page[5];
        v[32 + j]   = page[6];
        v[36 + j]   = page[7];
        v[40 + j]   = page[8];
        v[44 + j]   = page[9];
        rp_desc = v;
    endfunction

    localparam int OP_ATX  = 0;
    localparam int OP_MOD  = 2;
    localparam int OP_XTA  = 8;
    localparam int OP_AAX  = 9;    // 011: A &= operand
    localparam int OP_U1A  = 71;   // 7-bit core opcode (long form 027)
    localparam int OP_UZA  = 70;   // 0260

    localparam int OP_ANX  = 19;   // 023: A = 48 - highest_bit(A)
    localparam int OP_EXT  = 26;   // 032
    localparam int OP_S33  = 27;   // 033
    localparam int OP_ATI  = 32;
    localparam int OP_ITA  = 34;
    localparam int OP_STI  = 33;
    localparam int OP_ITS  = 35;
    localparam int OP_MTJ  = 36;
    localparam int OP_VTM  = 68;
    localparam int OP_WTC  = 67;
    localparam int OP_UTM  = 69;
    localparam int OP_UJ   = 72;
    localparam int OP_IJ   = 74;
    localparam int OP_E70  = 56;   // 070: disk/drum extracode
    localparam int OP_STOP = 75;
    localparam int OP_V1M  = 77;

    int scenario;
    int cycles;
    int boot_addr;
    int ext_vector_arg;
    bit trap_seen;
    logic [47:0] grp_wired_val;

    // Mode/PSW seeding is synchronous with the retiring instruction so the
    // update lands on the same edge as its redirect/branch.  This is the
    // hardware's "the new mode is in force for the next fetched instruction".
    // Mode seeding is synchronous with the taken branch's EX2 redirect: the
    // branch target is fetched on the following cycle, so the new RUU must be
    // installed on the same edge as the redirect.
    assign user_hit = (user_ret_k != 0) && !rst &&
                      dut.ex2_valid_q && dut.ex2_branch_take_q &&
                      (int'(dut.ex2_k_q) == user_ret_k) &&
                      (int'(dut.ex2_h_q) == user_ret_h);
    assign psw_hit  = (psw_ret_k != 0) && !rst && commit &&
                      (int'(dut.ex_wb_k_q) == psw_ret_k) &&
                      (int'(dut.ex_wb_h_q) == psw_ret_h);
    assign ruu_load_we = user_hit;
    assign ruu_load    = 9'd0;
    assign psw_load_we = psw_hit;
    assign psw_load    = psw_val;
    assign grp_wired   = grp_wired_val;

    initial begin
        for (int i = 0; i < 131072; i++) mem[i] = 48'd0;
        scenario = 1;
        boot_addr = 15'o2010;
        user_ret_k = 0;
        user_ret_h = 0;
        psw_ret_k = 0;
        psw_ret_h = 0;
        psw_val = 15'd0;
        grp_wired_val = 48'd0;
        ext_vector_arg = -1;
        trap_seen = 1'b0;
        if ($value$plusargs("SCENARIO=%d", scenario)) ;
        if ($value$plusargs("EXT_VECTOR=%d", ext_vector_arg)) ;
        if ($value$plusargs("USER_RET_K=%d", user_ret_k)) ;
        if ($value$plusargs("USER_RET_H=%d", user_ret_h)) ;
        if ($value$plusargs("PSW_RET_K=%d", psw_ret_k)) ;
        if ($value$plusargs("PSW_RET_H=%d", psw_ret_h)) ;
        if ($value$plusargs("PSW_VAL=%d", psw_val)) ;
        if ($value$plusargs("GRP_WIRED=%h", grp_wired_val)) ;
        // Default supervisor setup image at 0o2010.
        poke(15'o2010, 0, OP_XTA, 0, 15'o3000);     // A = 0o140
        poke(15'o2011, 0, OP_MOD, 0, 15'o020);      // рег 020: page1 -> 3
        poke(15'o2012, 0, OP_VTM, 0, 15'd0);        // safe filler
        poke(15'o2013, 0, OP_VTM, 0, 15'd0);
        poke(15'o2014, 0, OP_VTM, 0, 15'd0);
        mem[15'o3000] = 48'o140;                    // 3 << 5 (page 1 -> 3)

        unique case (scenario)
            1: begin
                // Supervisor fetch must ignore RP (page1 -> 3).
                poke(15'o2012, 0, OP_UJ, 0, 15'o2000);
                poke(15'o2000, 0, OP_VTM, 2, 15'o1111);
                poke(15'o2001, 0, OP_STOP, 0, 15'd0);
                poke(15'o6000, 0, OP_VTM, 2, 15'o2222);
                poke(15'o6001, 0, OP_STOP, 0, 15'd0);
            end
            2: begin
                // User fetch maps virtual 0o2000 -> physical 0o6000.
                poke(15'o2014, 0, OP_UJ, 0, 15'o2000);
                poke(15'o6000, 0, OP_VTM, 2, 15'o2222);
                poke(15'o6001, 0, OP_STOP, 0, 15'd0);
                poke(15'o2000, 0, OP_VTM, 9, 15'h9999);  // must not run
                poke(15'o2001, 0, OP_STOP, 0, 15'd0);
            end
            3: begin
                // User fetch from a zero RP entry -> insn_prot -> 0o500.
                poke(15'o2011, 0, OP_UJ, 0, 15'o4000);
                poke(15'o2012, 0, OP_VTM, 9, 15'h9999);
                poke(15'o0500, 0, OP_VTM, 7, 15'hDEAD);
                poke(15'o0501, 0, OP_STOP, 0, 15'd0);
            end
            4, 5, 6, 10: begin
                // Data-side RZ fault / БлП / БлЗ variants.
                poke(15'o2012, 0, OP_XTA, 0, 15'o3001);     // A = RZ mask
                poke(15'o2013, 0, OP_MOD, 0, 15'o030);      // рег 030
                poke(15'o2014, 0, OP_VTM, 1, 15'd0);        // spacer (not reg 0)
                poke(15'o2015, 0, OP_VTM, 1, 15'd0);        // spacer (not reg 0)
                poke(15'o2016, 0, OP_VTM, 1, 15'd0);        // left filler
                if (scenario == 10)
                    poke(15'o2016, 1, OP_ATX, 0, 15'o2000); // store, must fault
                else
                    poke(15'o2016, 1, OP_XTA, 0, 15'o2000); // load
                poke(15'o2017, 0, OP_STOP, 0, 15'd0);
                mem[15'o3001] = 48'h0000000000200000;       // acc bit 22
                mem[15'o2000] = 48'h1111;
                mem[15'o6000] = 48'h2222;
                poke(15'o0500, 0, OP_VTM, 7, 15'hBEEF);
                poke(15'o0501, 0, OP_STOP, 0, 15'd0);
            end
            7: begin
                // 002 0237 reads ГРП; wired bits are visible.
                poke(15'o2012, 0, OP_MOD, 0, 15'o237);
                poke(15'o2013, 0, OP_STOP, 0, 15'd0);
            end
            8: begin
                // User-mode 002 -> illegal instruction trap.
                poke(15'o2012, 0, OP_UJ, 0, 15'o2000);
                poke(15'o6000, 0, OP_MOD, 0, 15'o020);
                poke(15'o6001, 0, OP_STOP, 0, 15'd0);
                poke(15'o0500, 0, OP_VTM, 7, 15'hCAFE);
                poke(15'o0501, 0, OP_STOP, 0, 15'd0);
            end
            9: begin
                // insn_prot -> handler fixes RP0 p2, IJ reg=3 returns to the
                // next half in user mode; the retried fetch then succeeds.
                poke(15'o2011, 0, OP_UJ, 0, 15'o4000);
                poke(15'o0500, 0, OP_XTA, 0, 15'o0520);   // A = 4 << 10
                poke(15'o0501, 0, OP_MOD, 0, 15'o020);    // RP0 p2 -> page 4
                poke(15'o0502, 0, OP_IJ, 3, 15'd0);       // return via M27
                mem[15'o0520] = 48'o10000;
                // Return H=1: the right half of word 0o4000 maps to page 4.
                poke(15'o10000, 1, OP_VTM, 7, 15'o1234);
                poke(15'o10001, 0, OP_STOP, 0, 15'd0);
            end
            11, 12: begin
                // Extracode-style ABI: handler repairs RP, reads ГРП, then
                // returns through M33/IRET (11) or copies M33->M32/ERET (12).
                poke(15'o2011, 0, OP_UJ, 0, 15'o4000);
                poke(15'o0500, 0, OP_XTA, 0, 15'o0520);
                poke(15'o0501, 0, OP_MOD, 0, 15'o020);    // RP0 p2 -> page 4
                if (scenario == 11) begin
                    poke(15'o0502, 0, OP_MOD, 0, 15'o237); // read ГРП
                    poke(15'o0503, 0, OP_IJ, 3, 15'd0);    // IRET via M27
                end else begin
                    poke(15'o0502, 0, OP_ITA, 0, 15'o033); // A = IRET
                    poke(15'o0503, 0, OP_ATI, 0, 15'o032); // ERET = A
                    poke(15'o0504, 0, OP_IJ, 2, 15'd0);    // ERET via M26
                end
                mem[15'o0520] = 48'o10000;
                poke(15'o10000, 1, OP_VTM, 7, 15'o1234);
                poke(15'o10001, 0, OP_STOP, 0, 15'd0);
            end
            13: begin
                // уиа 2(0) / уиа 3(0): copyin/copyout PSW toggle.
                poke(15'o2012, 0, OP_XTA, 0, 15'o3001);   // A = RZ mask
                poke(15'o2013, 0, OP_MOD, 0, 15'o030);    // close page 1
                poke(15'o2014, 0, OP_VTM, 0, 15'd2);      // БлП=0, БлЗ=1
                poke(15'o2015, 0, OP_XTA, 0, 15'o2000);   // mapped -> 0x2222
                poke(15'o2016, 0, OP_ATI, 0, 15'd1);      // M1 = 0x222
                poke(15'o2017, 0, OP_VTM, 0, 15'd3);      // БлП=1, БлЗ=1
                poke(15'o2020, 0, OP_XTA, 0, 15'o2000);   // physical -> 0x1111
                poke(15'o2021, 0, OP_STOP, 0, 15'd0);
                mem[15'o3001] = 48'h0000000000200000;
                mem[15'o2000] = 48'h1111;
                mem[15'o6000] = 48'h2222;
            end
            14: begin
                // PSW write/read through уи/счи M[021] (ATI/ITA index 017).
                poke(15'o2010, 0, OP_XTA, 0, 15'o3002);   // A = 3
                poke(15'o2011, 0, OP_ATI, 0, 15'o021);    // PSW = 3
                poke(15'o2012, 0, OP_XTA, 0, 15'o2000);   // physical
                poke(15'o2013, 0, OP_ATI, 0, 15'd1);      // M1 = 0x111
                poke(15'o2014, 0, OP_ITA, 0, 15'o021);    // A = PSW = 3
                poke(15'o2015, 0, OP_STOP, 0, 15'd0);
                mem[15'o3002] = 48'h3;
                mem[15'o2000] = 48'h1111;
            end
            15: begin
                // 033 write: right-half command; the next half must be 0o2011 L
                // (sequential next word), not the guest vector 0o167.
                boot_addr = 15'o2007;
                poke(15'o2007, 0, OP_XTA, 0, 15'o3000);   // A = control
                poke(15'o2007, 1, OP_VTM, 1, 15'd0);
                poke(15'o2010, 0, OP_VTM, 1, 15'd0);
                poke(15'o2010, 1, OP_S33, 0, 15'o2);      // 033 write drum2
                poke(15'o2011, 0, OP_VTM, 2, 15'o1234);
                poke(15'o2011, 1, OP_VTM, 3, 15'o5677);
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
                mem[15'o3000] = 48'h000000000001;
            end
            16: begin
                // 033 read: the native acc_out must land in A and be stored by
                // the immediately following ATX.
                boot_addr = 15'o2007;
                poke(15'o2007, 0, OP_XTA, 0, 15'o3000);
                poke(15'o2007, 1, OP_VTM, 1, 15'd0);
                poke(15'o2010, 0, OP_VTM, 1, 15'd0);
                poke(15'o2010, 1, OP_S33, 0, 15'o4003);   // 033 read disk3 status
                poke(15'o2011, 0, OP_ATX, 0, 15'o3001);   // store returned A
                poke(15'o2011, 1, OP_VTM, 3, 15'o5677);
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
                mem[15'o3000] = 48'd0;
            end
            17: begin
                // 032 (OP_EXT) takes the same native completion path.
                boot_addr = 15'o2007;
                poke(15'o2007, 0, OP_XTA, 0, 15'o3000);
                poke(15'o2007, 1, OP_VTM, 1, 15'd0);
                poke(15'o2010, 0, OP_VTM, 1, 15'd0);
                poke(15'o2010, 1, OP_EXT, 0, 15'o4003);   // 032 read (ext32 alias)
                poke(15'o2011, 0, OP_ATX, 0, 15'o3001);
                poke(15'o2011, 1, OP_VTM, 3, 15'o5677);
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
                mem[15'o3000] = 48'd0;
            end
            18, 19: begin
                // 17-bit fetch/data path: map virtual page 2 (code) and page 6
                // (data) to physical page 64 (18) or 127 (19).  The trap
                // handler writes RP0 and RP1 descriptors, then IJ returns.
                int page;
                int phys;
                page = (scenario == 18) ? 64 : 127;
                phys = page * 1024;
                boot_addr = 15'o2010;
                mem[15'o0520] = rp_desc(page, 2);
                poke(15'o2010, 0, OP_XTA, 0, 15'o0520);   // A = RP value
                poke(15'o2011, 0, OP_UJ, 0, 15'o4000);    // user fetch, p2 zero
                poke(15'o0500, 0, OP_XTA, 0, 15'o0520);
                poke(15'o0501, 0, OP_MOD, 0, 15'o020);    // RP0 pages 0..3
                poke(15'o0502, 0, OP_IJ, 3, 15'd0);       // return via M27
                // Physical user code for virtual 0o4000 R (H=1 on return).
                // The data load also uses virtual page 2, so it exercises the
                // data-side 17-bit paddr without a second RP write.
                poke(phys,     1, OP_XTA, 0, 15'o4002);   // load mapped data
                poke(phys + 1, 0, OP_ATI, 0, 2);
                poke(phys + 1, 1, OP_VTM, 7, 15'o1234);
                poke(phys + 2, 0, OP_STOP, 0, 15'd0);
                mem[phys + 2][23:0] = 15'o5677;           // data word at p2/o2
            end
            20: begin
                // OS Dubna DD 0o351 poll: 002 0237 (GRP read) -> AAX mask ->
                // U1A must observe the just-published GRP A value.  A logical
                // R mode is established first so the test isolates the MMU002
                // A forwarding (the runtime reaches 0o351 already in logical
                // mode).  The wired drum2-FREE bit (44) is the branch source,
                // exactly as when the drum exchange completes; the AAX mask is
                // the same 2^44 word the real poll reads at 0o703.
                poke(15'o2010, 0, OP_XTA, 0, 15'o3000);   // A = 0
                poke(15'o2010, 1, OP_AAX, 0, 15'o3000);   // R = logical
                poke(15'o2011, 0, OP_VTM, 1, 15'd0);      // let R commit
                poke(15'o2011, 1, OP_VTM, 1, 15'd0);
                poke(15'o2012, 0, OP_MOD, 0, 15'o237);    // A = GRP
                poke(15'o2012, 1, OP_AAX, 0, 15'o752);    // A &= 2^44
                poke(15'o2013, 0, OP_U1A, 0, 15'o2015);   // taken iff A != 0
                poke(15'o2013, 1, OP_VTM, 1, 15'h0BAD);   // not-taken marker
                poke(15'o2014, 0, OP_STOP, 0, 15'd0);
                poke(15'o2015, 0, OP_VTM, 7, 15'h600D);   // taken marker
                poke(15'o2015, 1, OP_STOP, 0, 15'd0);
                mem[15'o752] = 48'h1000_0000_0000;        // bit 44
                mem[15'o3000] = 48'd0;
            end
            21: begin
                // The real OS Dubna handler at 0o4074..0o4103: read GRP,
                // AND the timer/imitation mask at 0o2027, convert the
                // highest pending bit to M14 with ANX/ATI, then
                // UJ 04124(M14).  GRP_TIMER (bit 39) must give M14=0o11
                // (target 04124+11=04135, the console path); imitation
                // alone (bit 29) gives M14=0o23 (target 04147, the
                // checksum/STOP path).  The TB uses a local base 0o2020.
                poke(15'o2010, 0, OP_MOD, 0, 15'o237);    // A = GRP
                poke(15'o2010, 1, OP_AAX, 0, 15'o702);    // A &= mask
                poke(15'o2011, 0, OP_UZA, 0, 15'o2020);   // idle iff A == 0
                poke(15'o2011, 1, OP_ANX, 0, 15'd0);      // A = highest_bit
                poke(15'o2012, 0, OP_ATI, 0, 15'o16);     // M14 = A
                poke(15'o2012, 1, OP_VTM, 1, 15'd0);      // let M14 commit
                poke(15'o2013, 0, OP_VTM, 1, 15'd0);
                poke(15'o2013, 1, OP_UJ, 14, 15'o2020);   // 2020(M14)
                poke(15'o2014, 0, OP_VTM, 1, 15'd0);      // no-take marker
                poke(15'o2014, 1, OP_VTM, 7, 15'h0BAD);   // no-timer path
                poke(15'o2015, 0, OP_STOP, 0, 15'd0);
                poke(15'o2031, 0, OP_VTM, 7, 15'h600D);   // timer path
                poke(15'o2031, 1, OP_STOP, 0, 15'd0);
                poke(15'o2043, 0, OP_VTM, 7, 15'h0BAD);   // imitation path
                poke(15'o2043, 1, OP_STOP, 0, 15'd0);
                // Same runtime mask as SIMH at the console path: 0o90A0_0000_00,
                // i.e. GRP bits 39 (timer), 36 (slave), 31 (panel), 29.
                mem[15'o702] = 48'h0090_A000_0000;
                mem[15'o3000] = 48'd0;
            end
            22: begin
                // Supervisor втм reg=0: PSW read-modify-write of exactly
                // БлП(0)|БлЗ(1)|БлПр(10) from V=0o2003.  This is the OS
                // Dubna DD bootstrap form at 0o4403 (SIMH case 0240); it
                // must set bit 10 (0o2000), not bit 13, and must not trap.
                poke(15'o2010, 0, OP_VTM, 0, 15'o2003);
                poke(15'o2011, 0, OP_STOP, 0, 15'd0);
            end
            23: begin
                // Same form via слиа (UTM) to clear БлПр again: V=0o0003
                // leaves only MMAP|PROT.  Exercises the second opcode.
                poke(15'o2010, 0, OP_VTM, 0, 15'o2003);
                poke(15'o2011, 0, OP_UTM, 0, 15'o0003);
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
            end
            24: begin
                // VTM obeys ApplyC like every address-field instruction
                // (C# ModifiedInstructionAddress; SIMH addr = ADDR(addr +
                // M[MOD]) before case 0240).  With C = 0o601 armed by the
                // preceding WTC, VTM 0102(1) writes M1 = 0o102 + 0o601 =
                // 0o703.  The old raw-field workaround is gone; the 0o75142
                // symptom it masked is owned by the IJ/IRET-privilege fix.
                poke(15'o2010, 0, OP_WTC, 0, 15'o3002);   // C = 0o601, ApplyC
                poke(15'o2010, 1, OP_VTM, 1, 15'o0102);   // M1 = 0o703
                poke(15'o2011, 0, OP_STOP, 0, 15'd0);
                mem[15'o3002] = 48'o601;
            end
            25: begin
                // IRET is selected by supervisor privilege, not by the saved
                // SupervisorMode tag.  RUU resets to РежЭ (supervisor) while
                // arch_regs' sup_mode starts Mathematical; IJ reg=3 must still
                // return through M[033].  This is the OS Dubna 0o1272 form.
                poke(15'o2010, 0, OP_VTM, 12, 15'o2060);  // M12 = return K
                poke(15'o2010, 1, OP_MTJ, 12, 15'o33);    // M33 = M12
                poke(15'o2011, 0, OP_IJ, 3, 15'd0);       // IRET -> 0o2060
                poke(15'o2011, 1, OP_VTM, 7, 15'h0BAD);   // must not execute
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
                poke(15'o2060, 0, OP_VTM, 1, 15'o1234);   // return marker
                poke(15'o2060, 1, OP_STOP, 0, 15'd0);
            end
            26: begin
                // Back-to-back VTM -> V1M on the same index register.  The
                // OS Dubna 0o1273 V1M 1274(M12) must observe the M12=0o13
                // just written by 0o1271 VTM 13(M12); a stale EX value makes
                // the branch fall through into the VJM 04371(M13) call and
                // the monitor loops instead of continuing to the console.
                poke(15'o2010, 0, OP_VTM, 12, 15'o2070);  // M12 = 0o2070
                poke(15'o2010, 1, OP_V1M, 12, 15'o2070);  // taken iff M12 != 0
                poke(15'o2011, 0, OP_VTM, 7, 15'h0BAD);   // not-taken marker
                poke(15'o2011, 1, OP_VTM, 7, 15'h0BAD);
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
                poke(15'o2070, 0, OP_VTM, 1, 15'o1234);   // taken marker
                poke(15'o2070, 1, OP_STOP, 0, 15'd0);
            end
            27: begin
                // Supervisor STI must address the full 32-entry register
                // file.  This is the OS Dubna context restore at 0o1463:
                // `STI 00033` writes the saved interrupt return word into
                // IRET (0o033).  Truncating the dynamic target to four bits
                // writes M11 instead, so the following IJ reg=3 returns to
                // the stale monitor link and the monitor re-enters 0o1000.
                poke(15'o2010, 0, OP_VTM, 12, 15'o2060);  // M12 = return K
                poke(15'o2010, 1, OP_ITA, 0, 15'o14);     // A = M12 = 0o2060
                poke(15'o2011, 0, OP_VTM, 15, 15'o2070);  // M15 stack pointer
                poke(15'o2011, 1, OP_STI, 0, 15'o33);     // M33 = old A
                poke(15'o2012, 0, OP_VTM, 1, 15'd0);      // let the stack
                poke(15'o2012, 1, OP_VTM, 2, 15'd0);      // form commit
                poke(15'o2013, 0, OP_VTM, 3, 15'd0);
                poke(15'o2013, 1, OP_IJ, 3, 15'd0);       // IRET -> 0o2060
                poke(15'o2014, 0, OP_VTM, 7, 15'h0BAD);   // must not execute
                poke(15'o2014, 1, OP_STOP, 0, 15'd0);
                poke(15'o2060, 0, OP_VTM, 1, 15'o1234);   // return marker
                poke(15'o2060, 1, OP_STOP, 0, 15'd0);
            end
            28: begin
                // OS Dubna 0o1362..0o1363: the handler's WTC 02025(M15)
                // installs C and ApplyC; the following VTM 0(17) copies that
                // C into M17, so V1M 01376(17) sees M17 != 0 and takes the
                // 0o1376 context-save path.  With the old raw-field VTM,
                // M17 stayed 0 and V1M fell through into the 0o1364 clear-bit
                // path, leaving the pending cause mask nonempty.
                poke(15'o2010, 0, OP_WTC, 0, 15'o3002);   // C = 0o5143, ApplyC
                poke(15'o2010, 1, OP_VTM, 15, 15'd0);     // M17 = C
                poke(15'o2011, 0, OP_V1M, 15, 15'o1376);  // taken iff M17 != 0
                poke(15'o2011, 1, OP_VTM, 7, 15'h0BAD);   // fall-through marker
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
                poke(15'o1376, 0, OP_VTM, 1, 15'o1234);   // save-path marker
                poke(15'o1376, 1, OP_STOP, 0, 15'd0);
                mem[15'o3002] = 48'o5143;
            end
            29: begin
                // VTM 60(15) must set octal M15 (register field 13).  The
                // 0o1316 sentinel is `VTM 00060(15)`; a missed write leaves
                // M15=0 and the 0o1361 cause select reads Mem[02025] instead
                // of Mem[02025+M15].  Copy M15 through ITA 15 -> M1 so the
                // harness can observe it.
                poke(15'o2010, 0, OP_VTM, 13, 15'o0060);  // octal M15 = 0o60
                poke(15'o2010, 1, OP_VTM, 1, 15'd0);      // let M15 commit
                poke(15'o2011, 0, OP_VTM, 2, 15'd0);
                poke(15'o2011, 1, OP_VTM, 3, 15'd0);
                poke(15'o2012, 0, OP_VTM, 4, 15'd0);
                poke(15'o2012, 1, OP_VTM, 5, 15'd0);
                poke(15'o2013, 0, OP_ITA, 0, 15'o0015);   // A = M[0o15] (M15)
                poke(15'o2013, 1, OP_ATX, 0, 15'o3001);   // Mem[3001] = A
                poke(15'o2014, 0, OP_STOP, 0, 15'd0);
            end
            30: begin
                // OS Dubna 0o1272 software IRET: `MTJ 027(14)` writes the
                // software-visible SPSW (octal 027 = decimal index 23) and the
                // next half is `IJ reg=3`.  PSW БлПр (0o2000) is seeded set;
                // the return must restore it from SPSW=0o13 so a later
                // external interrupt is not blocked.  `MTJ 033(12)` sets the
                // IRET return word (octal 033 = decimal index 27).
                poke(15'o2010, 0, OP_VTM, 12, 15'o2060);  // M12 = return K
                poke(15'o2010, 1, OP_MTJ, 12, 15'o33);    // IRET = M12
                poke(15'o2011, 0, OP_VTM, 13, 15'o13);    // M13 = SPSW image
                poke(15'o2011, 1, OP_MTJ, 13, 15'o27);    // SPSW = M13
                poke(15'o2012, 0, OP_IJ, 3, 15'd0);       // IRET -> 0o2060
                poke(15'o2012, 1, OP_VTM, 7, 15'h0BAD);   // must not execute
                poke(15'o2013, 0, OP_STOP, 0, 15'd0);
                poke(15'o2060, 0, OP_VTM, 1, 15'o1234);   // return marker
                poke(15'o2060, 1, OP_STOP, 0, 15'd0);
            end
            31: begin
                // OS Dubna 0o1460 context restore: the task SPSW reaches M027
                // through `STI 00027`, whose published value is the *old* A
                // (A is then refilled from the supervisor stack).  The second
                // M-write port must update the one architectural SPSW register,
                // otherwise IJ restores the stale hardware-entry value.
                poke(15'o2010, 0, OP_VTM, 12, 15'o2060);  // M12 = return K
                poke(15'o2010, 1, OP_VTM, 15, 15'o3001);  // stack pointer
                poke(15'o2011, 0, OP_XTA, 0, 15'o3002);   // A = 0o13
                poke(15'o2011, 1, OP_VTM, 3, 15'd0);      // spacers: let A settle
                poke(15'o2012, 0, OP_VTM, 4, 15'd0);
                poke(15'o2012, 1, OP_VTM, 5, 15'd0);
                poke(15'o2013, 0, OP_STI, 0, 15'o27);     // SPSW(M23) = A
                poke(15'o2013, 1, OP_MTJ, 12, 15'o33);    // IRET = M12
                poke(15'o2014, 0, OP_IJ, 3, 15'd0);       // IRET -> 0o2060
                poke(15'o2014, 1, OP_VTM, 7, 15'h0BAD);   // must not execute
                poke(15'o2015, 0, OP_STOP, 0, 15'd0);
                poke(15'o2060, 0, OP_VTM, 1, 15'o1234);   // return marker
                poke(15'o2060, 1, OP_STOP, 0, 15'd0);
                mem[15'o3002] = 48'o13;                   // A source (SPSW)
                mem[15'o3000] = 48'd0;                    // stack pop word
            end
            32: begin
                // SIMH case 0320 has no "saved valid" flag: IJ always restores
                // the PSW address controls from M[SPSW].  No guest SPSW write
                // has happened, so the restore must sample the SIMH reset
                // M[SPSW] = 0o2007 (БлПр set), not skip the restore.
                poke(15'o2010, 0, OP_VTM, 12, 15'o2060);  // M12 = return K
                poke(15'o2010, 1, OP_MTJ, 12, 15'o33);    // IRET = M12
                poke(15'o2011, 0, OP_IJ, 3, 15'd0);       // IRET -> 0o2060
                poke(15'o2011, 1, OP_VTM, 7, 15'h0BAD);   // must not execute
                poke(15'o2012, 0, OP_STOP, 0, 15'd0);
                poke(15'o2060, 0, OP_VTM, 1, 15'o1234);   // return marker
                poke(15'o2060, 1, OP_STOP, 0, 15'd0);
            end
            33: begin
                // Supervisor ITS must read the full 32-entry register file.
                // This is the OS Dubna context save at 0o1207..0o1210:
                // `ITS 00033/00032/00027` push IRET/ERET/SPSW.  Truncating
                // the read target to four bits pushes M13/M12/M7 instead, so
                // the 0o1456 STI restore returns to the stale monitor link.
                poke(15'o2010, 0, OP_VTM, 11, 15'h0BAD);  // M13 poison
                poke(15'o2010, 1, OP_VTM, 10, 15'h0BEE);  // M12 poison
                poke(15'o2011, 0, OP_VTM, 7, 15'h0BEE);   // M7 poison
                poke(15'o2011, 1, OP_VTM, 2, 15'o1234);   // M2 = marker
                poke(15'o2012, 0, OP_ITA, 0, 15'o2);      // A = M2 = 0o1234
                poke(15'o2012, 1, OP_VTM, 15, 15'o2070);  // M15 stack pointer
                poke(15'o2013, 0, OP_STI, 0, 15'o33);     // M33 = old A
                poke(15'o2013, 1, OP_VTM, 3, 15'd0);      // let M33 settle
                poke(15'o2014, 0, OP_VTM, 4, 15'd0);
                poke(15'o2014, 1, OP_ITS, 0, 15'o33);     // push A, A = M33
                poke(15'o2015, 0, OP_STOP, 0, 15'd0);
                poke(15'o2015, 1, OP_STOP, 0, 15'd0);
            end
            34: begin
                // OS Dubna 0o23603: a supervisor MTJ that touches the
                // 32-entry register file (`MTJ 020(14)`, i.e. M16 = M14),
                // immediately followed by E70.  SIMH/reference takes the
                // ordinary extracode supervisor vector 0o140+070 = 0o570.
                // If the SoC leaves xc_vector_i low, E70 waits in EX_REQ for
                // an external service that only completes 032/033 and the
                // pipeline freezes with no retire.  EXT_VECTOR=1 is the
                // reference routing; EXT_VECTOR=0 is the deadlock control.
                ext_vector = (ext_vector_arg >= 0) ? ext_vector_arg[0] : 1'b1;
                poke(15'o2010, 0, OP_VTM, 14, 15'o2460);  // M14 = vector marker
                poke(15'o2010, 1, OP_MTJ, 14, 15'o020);   // M16 = M14 (high reg)
                poke(15'o2011, 0, OP_VTM, 3, 15'd0);      // let MTJ commit
                poke(15'o2011, 1, OP_VTM, 4, 15'd0);
                poke(15'o2012, 0, OP_E70, 0, 15'o0);      // E70 -> vector 0o570
                poke(15'o2012, 1, OP_STOP, 0, 15'd0);     // must not run
                poke(15'o570, 0, OP_VTM, 7, 15'o6005);    // vector target marker
                poke(15'o570, 1, OP_STOP, 0, 15'd0);
            end
            35: begin
                // Supervisor MTJ writes a high register (M16 = M14) and the
                // very next ITA reads it back.  ITA M[EA] with EA 0o20 selects
                // the 32-entry supervisor file, so the read must observe the
                // value MTJ published, not the stale committed M16.
                poke(15'o2010, 0, OP_VTM, 14, 15'o1234);  // M14 = marker
                poke(15'o2010, 1, OP_MTJ, 14, 15'o020);   // M16 = M14
                poke(15'o2011, 0, OP_ITA, 0, 15'o020);    // A = M16
                poke(15'o2011, 1, OP_STOP, 0, 15'd0);
            end
            36: begin
                // Directed operand-protection return regression (OS Dubna
                // 0o76530 pattern): БлЗ cleared, a right-half (H=1) data load
                // faults, and the handler returns with `IJ reg=3`.  A data
                // fault is raised *after* the SIMH PC advance, so
                // besm6_cpu.c STOP_OPERAND_PROT leaves IRET = K + 1 and
                // SPSW_RIGHT_INSTR = H (the faulting half).  A raw IJ reg=3
                // therefore lands on 0o2017 R (the same half of the next
                // word), not 0o2017 L.  The OS dispatcher reconstructs the
                // word-skip itself from (IRET, SPSW.RIGHT); the RTL only has
                // to expose the faithful raw pair.
                poke(15'o2012, 0, OP_XTA, 0, 15'o3001);   // A = RZ mask
                poke(15'o2013, 0, OP_MOD, 0, 15'o030);    // RZ = page bits
                poke(15'o2014, 0, OP_VTM, 1, 15'd0);      // spacers (not reg 0)
                poke(15'o2015, 0, OP_VTM, 1, 15'd0);
                poke(15'o2016, 0, OP_VTM, 1, 15'd0);      // left filler
                poke(15'o2016, 1, OP_XTA, 0, 15'o2000);   // faulting load, H=1
                poke(15'o2017, 0, OP_VTM, 1, 15'd0);      // left half (skipped)
                poke(15'o2017, 1, OP_VTM, 7, 15'h7777);   // resume marker, R
                poke(15'o2020, 0, OP_STOP, 0, 15'd0);
                mem[15'o3001] = 48'h0000000000200000;     // acc bit 22
                mem[15'o2000] = 48'h1111;
                poke(15'o0500, 0, OP_IJ, 3, 15'd0);       // IRET via M33
                poke(15'o0500, 1, OP_STOP, 0, 15'd0);
            end
            default: begin end
        endcase

        repeat (3) @(posedge clk);
        rst <= 1'b0;
        boot_load <= 1'b1;
        boot_k <= boot_addr[14:0];
        boot_h <= 1'b0;
        @(posedge clk);
        boot_load <= 1'b0;

        if (scenario == 5) psw_val = 15'o3;   // БлП|БлЗ: mapping and protection off
        if (scenario == 6) psw_val = 15'o2;   // БлЗ only (protection off)
        if (scenario == 4 || scenario == 10 || scenario == 36) psw_val = 15'd0; // mapp.+prot. on
        // Seed user mode / PSW on the retiring instruction whose redirect or
        // data access must see the new state.
        unique case (scenario)
            2: begin user_ret_k = 15'o2014; user_ret_h = 0; end
            3: begin user_ret_k = 15'o2011; user_ret_h = 0; end
            4, 5, 6, 10: begin psw_ret_k = 15'o2012; psw_ret_h = 0; end
            36: begin psw_ret_k = 15'o2012; psw_ret_h = 0; end
            8: begin user_ret_k = 15'o2012; user_ret_h = 0; end
            9: begin user_ret_k = 15'o2011; user_ret_h = 0; end
            11, 12: begin user_ret_k = 15'o2011; user_ret_h = 0; end
            18, 19: begin
                user_ret_k = 15'o2011; user_ret_h = 0;
                psw_ret_k = 15'o2011; psw_ret_h = 0; psw_val = 15'o2;
            end
            // Seed БлПр (0o2000) set just before the 0o2012 IJ so the
            // software SPSW write (MTJ 027) is what must clear it.
            30: begin psw_ret_k = 15'o2011; psw_ret_h = 1; psw_val = 15'o2013; end
            // 31: the SPSW is written by the preceding STI 00027.
            31: begin psw_ret_k = 15'o2013; psw_ret_h = 1; psw_val = 15'o2013; end
            // 32: no guest SPSW write at all; IJ still restores from M[SPSW].
            32: begin psw_ret_k = 15'o2010; psw_ret_h = 1; psw_val = 15'o2013; end
            default: begin end
        endcase

        cycles = 0;
        while (!halt && cycles < 4000) begin
            @(posedge clk);
            cycles = cycles + 1;
            if (mmu_fault && !trap_seen) begin
                trap_seen = 1'b1;
                $display("MMU_PIPE TRAP kind=%0d page=%0d eret=%0o spsw=%h grp=%h",
                         mmu_fault_kind, mmu_fault_page, mmu_eret, mmu_spsw,
                         mmu_grp);
            end
        end

        @(negedge clk);
        $display("MMU_PIPE DONE scenario=%0d halted=%0d k=%0o h=%0d a=%h m1=%h m2=%h m3=%h m7=%h m9=%h m11=%h grp=%h kind=%0d page=%0d eret=%0o spsw=%h sup=%0d psw=%h ruu=%h r=%h mem6000=%h mem3001=%h svc_seen=%0d svc_op=%0d svc_ea=%0o svc_a=%h svc_a_we=%0d fhi=%h dhi=%h vec_seen=%0d vec_addr=%0o cycles=%0d",
                 scenario, halt, k, h, a,
                 m_flat[0 +: 15], m_flat[15 +: 15], m_flat[30 +: 15],
                 m_flat[90 +: 15], m_flat[120 +: 15], m_flat[150 +: 15],
                 mmu_grp, mmu_fault_kind, mmu_fault_page, mmu_eret,
                 mmu_spsw, mmu_supervisor, mmu_psw, mmu_ruu, r,
                 mem[15'o6000], mem[15'o3001],
                 svc_seen, svc_opcode, svc_ea, svc_a, svc_a_we,
                 fetch_hi_seen, data_hi_seen, vec_seen, vec_seen_addr,
                 cycles);
        $finish;
    end
endmodule
