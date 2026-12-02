// M3a lockstep testbench: golden multi-cycle besm6_core vs four-stage
// besm6_core_pipe ordinary-instruction datapath.
//
// Both cores run against independent copies of the same simple memory model
// (combinational read, synchronous full-word write).  Snapshot comparison is
// by retired index, never by absolute cycle, and follows the field list of
// tools/pipeline_lockstep_compare.py:
//
//   retired, K/H, A/Y/R/C, ApplyC, M1..M15, trap/unsupported/halted
//
// Memory writes are compared in commit order.  The final memory image is
// compared too, so a dropped store cannot hide behind a matching register
// state.
//
// Directed programs are selected with +PROG=:
//   1: register ALU chain with RAW/WAW hazards, M index forwarding;
//   2: load-use, store, store/load boundary, memory operand, zero operand;
//   3: branches (taken/not), H-half pairs, VLM loop with M update;
//   4: stack forms, XTS reg=15, STI target15, predec, ATX stack;
//   5: UTC/WTC C/ApplyC, including branch and stack targets;
//   6: self-modifying ordinary store already in the speculative stream;
//   7: XTR/NTR/S36 and the remaining branch forms;
//   9: self-modifying stack (STX) store;
//  10: full FPU group with A/Y/R dependencies and zero/edge exponents;
//  11: extracode E50-E56 plus E57/E64 service, M14 and A/R result use;
//  12: left-half ext_skip_half vs right-half extracode;
//  13: S74 halt, 14: reserved E60 trap;
//  15: service-reported E70 trap, 16: service-reported E71 halt;
//  17: E20 guest vector transfer (K=0x170/H=0, right half skipped).
// +PROG=8 loads a sparse $readmemh image from +IMEM=<file>; this is the seeded
// random path (+SEED only labels the PASS line).
//
// The extracode service model below is deterministic and drives *both* cores:
// E50-E57/E64 return fixed A/R, E70 traps and E71 halts.  A wrapper that never
// asserts done leaves the request pending, so no local fake success exists.
//
// +RETIRES=N stops both cores at a fixed commit count (programs end in a
// supported self-branch, so no STOP/unsupported instruction is needed).
//
// Output: "PIPE_LOCKSTEP PASS prog=<p> retired=<n>" plus per-program counts,
// or a single "FIRST_DIVERGENCE ..." dump followed by FAIL.
`timescale 1ns/1ps

module besm6_core_pipe_lockstep_tb;
    import besm6_pkg::*;

    localparam int MAXR    = 512;
    localparam int MEM_WORDS = 32768;
    localparam logic [14:0] BOOT_K = 15'h0020;

    logic clk = 1'b0;
    logic rst = 1'b1;
    logic boot_load = 1'b0;
    logic [14:0] boot_k = BOOT_K;
    logic          boot_h = 1'b0;
    // A fetch master must not return data during the boot cycle; otherwise
    // the golden core's RPK/PVR would consume the stale word at K=0.
    wire fetch_enable = !rst && !boot_load;

    always #5 clk = ~clk;

    // ------------------------------------------------------------------
    // Memories: imem is the shared initial image, gmem/dmem are the two
    // independent banks so one core cannot observe the other's timing.
    // ------------------------------------------------------------------
    logic [47:0] imem [0:MEM_WORDS-1];
    logic [47:0] gmem [0:MEM_WORDS-1];
    logic [47:0] dmem [0:MEM_WORDS-1];

    // Golden core.
    logic [14:0] g_fetch_addr;
    logic        g_mem_req;
    logic        g_mem_write;
    logic [14:0] g_mem_addr;
    logic [47:0] g_mem_wdata;
    logic [63:0] g_retired;
    logic [47:0] g_a, g_y;
    logic [5:0]  g_r;
    logic [14:0] g_k, g_c;
    logic        g_h, g_apply_c;
    logic [224:0] g_m_flat;
    logic        g_trap, g_unsupported, g_halted;

    wire [47:0] g_fetch_data = gmem[g_fetch_addr];
    wire [47:0] g_data_rdata = gmem[g_mem_addr];

    // DUT core.
    logic        d_fetch_req;
    logic [14:0] d_fetch_addr;
    logic        d_data_req, d_data_write;
    logic [14:0] d_data_addr;
    logic [47:0] d_data_wdata;
    logic [63:0] d_retired;
    logic [47:0] d_a, d_y;
    logic [5:0]  d_r;
    logic [14:0] d_k, d_c;
    logic        d_h, d_apply_c;
    logic [224:0] d_m_flat;
    logic        d_trap, d_unsupported, d_fatal, d_halted;

    wire [47:0] d_fetch_data = dmem[d_fetch_addr];
    wire [47:0] d_data_rdata = dmem[d_data_addr];

    // ------------------------------------------------------------------
    // Deterministic external extracode service model.  Both cores see the
    // same fixed A/R answer and the same explicit terminal classifications.
    // E70 reports "service unsupported" by trapping; E71 by halting.  A
    // wrapper that never asserts done leaves the core executing forever, so
    // there is no local fake-success path.
    // ------------------------------------------------------------------
    localparam logic [47:0] SVC_A = 48'h0123456789AB;
    localparam logic [5:0]  SVC_R = 6'b101010;

    function automatic logic svc_terminal(input logic [6:0] op);
        svc_terminal = (op == OP_S70) || (op == OP_S71);
    endfunction
    function automatic logic svc_halt(input logic [6:0] op);
        svc_halt = (op == OP_S71);
    endfunction
    function automatic logic svc_trap(input logic [6:0] op);
        svc_trap = (op == OP_S70);
    endfunction

    // Golden service bus.
    logic        g_ext_req;
    logic [6:0]  g_ext_op;
    logic [14:0] g_ext_ea, g_ext_m14;
    logic [47:0] g_ext_a_abus, g_ext_a_in;
    logic [5:0]  g_ext_r_in;
    logic        g_ext_done, g_ext_a_we, g_ext_r_we;
    logic        g_ext_halt, g_ext_trap, g_ext_vector;
    logic        g_ext_busy, g_ext_done_o, g_ext_vec_valid, g_ext_super;
    logic [8:0]  g_ext_vec_addr;

    assign g_ext_done   = g_ext_req;
    assign g_ext_a_in   = SVC_A;
    assign g_ext_a_we   = g_ext_req && !svc_terminal(g_ext_op);
    assign g_ext_r_in   = SVC_R;
    assign g_ext_r_we   = g_ext_req && !svc_terminal(g_ext_op);
    assign g_ext_halt   = g_ext_req && svc_halt(g_ext_op);
    assign g_ext_trap   = g_ext_req && svc_trap(g_ext_op);
    assign g_ext_vector = 1'b0;

    // DUT service bus.
    logic        d_ext_req;
    logic [6:0]  d_ext_op;
    logic [14:0] d_ext_ea, d_ext_m14;
    logic [47:0] d_ext_a_abus, d_ext_r_abus, d_ext_a_in;
    logic [5:0]  d_ext_r_in, d_ext_r_out;
    logic        d_ext_done, d_ext_a_we, d_ext_r_we;
    logic        d_ext_halt, d_ext_trap, d_ext_vector;
    logic        d_ext_busy, d_ext_done_o, d_ext_vec_valid, d_ext_super;
    logic [8:0]  d_ext_vec_addr;

    assign d_ext_done   = d_ext_req;
    assign d_ext_a_in   = SVC_A;
    assign d_ext_a_we   = d_ext_req && !svc_terminal(d_ext_op);
    assign d_ext_r_in   = SVC_R;
    assign d_ext_r_we   = d_ext_req && !svc_terminal(d_ext_op);
    assign d_ext_halt   = d_ext_req && svc_halt(d_ext_op);
    assign d_ext_trap   = d_ext_req && svc_trap(d_ext_op);
    assign d_ext_vector = 1'b0;

    besm6_core u_golden (
        .clk(clk),
        .rst(rst),
        .boot_load_i(boot_load),
        .boot_k_i(boot_k),
        .boot_h_i(boot_h),
        .clear_i(1'b0),
        .privileged_i(1'b0),
        .phase_fetch_i(1'b1),
        .fetch_valid_i(fetch_enable),
        .fetch_data_i(g_fetch_data),
        .fault_i(1'b0),
        .completion_held_i(1'b0),
        .ext_mem_ready_i(1'b1),
        .ext_mem_rdata_i(g_data_rdata),
        .mem_req_o(g_mem_req),
        .mem_write_o(g_mem_write),
        .mem_addr_o(g_mem_addr),
        .mem_wdata_o(g_mem_wdata),
        .fetch_addr_o(g_fetch_addr),
        .retired_o(g_retired),
        .a_o(g_a),
        .y_o(g_y),
        .r_o(g_r),
        .k_o(g_k),
        .h_o(g_h),
        .c_o(g_c),
        .apply_c_o(g_apply_c),
        .m_flat_o(g_m_flat),
        .trap_o(g_trap),
        .unsupported_o(g_unsupported),
        .halted_o(g_halted),
        .ext_req_o(g_ext_req),
        .ext_opcode_o(g_ext_op),
        .ext_ea_o(g_ext_ea),
        .ext_m14_o(g_ext_m14),
        .ext_a_o(g_ext_a_abus),
        .ext_done_i(g_ext_done),
        .ext_a_i(g_ext_a_in),
        .ext_a_we_i(g_ext_a_we),
        .ext_r_i(g_ext_r_in),
        .ext_r_we_i(g_ext_r_we),
        .ext_halt_i(g_ext_halt),
        .ext_trap_i(g_ext_trap),
        .ext_vector_i(g_ext_vector),
        .ext_busy_o(g_ext_busy),
        .ext_done_o(g_ext_done_o),
        .ext_vector_valid_o(g_ext_vec_valid),
        .ext_vector_addr_o(g_ext_vec_addr),
        .ext_supervisor_o(g_ext_super)
    );

    besm6_core_pipe u_dut (
        .clk(clk),
        .rst(rst),
        .boot_load_i(boot_load),
        .boot_k_i(boot_k),
        .boot_h_i(boot_h),
        .flush_all_i(1'b0),
        .redirect_i(1'b0),
        .redirect_k_i(15'd0),
        .redirect_h_i(1'b0),
        .ext_skip_half_i(1'b0),
        .ext_req_o(d_ext_req),
        .ext_opcode_o(d_ext_op),
        .ext_ea_o(d_ext_ea),
        .ext_m14_o(d_ext_m14),
        .ext_a_o(d_ext_a_abus),
        .ext_r_o(d_ext_r_abus),
        .ext_done_i(d_ext_done),
        .ext_a_i(d_ext_a_in),
        .ext_a_we_i(d_ext_a_we),
        .ext_r_i(d_ext_r_in),
        .ext_r_we_i(d_ext_r_we),
        .ext_halt_i(d_ext_halt),
        .ext_trap_i(d_ext_trap),
        .ext_vector_i(d_ext_vector),
        .ext_busy_o(d_ext_busy),
        .ext_done_o(d_ext_done_o),
        .ext_vector_valid_o(d_ext_vec_valid),
        .ext_vector_addr_o(d_ext_vec_addr),
        .ext_supervisor_o(d_ext_super),
        .fetch_req_o(d_fetch_req),
        .fetch_addr_o(d_fetch_addr),
        .fetch_ready_i(fetch_enable),
        .fetch_data_i(d_fetch_data),
        .fetch_fault_i(1'b0),
        .data_req_o(d_data_req),
        .data_write_o(d_data_write),
        .data_addr_o(d_data_addr),
        .data_wdata_o(d_data_wdata),
        .data_ready_i(1'b1),
        .data_rdata_i(d_data_rdata),
        .invalidate_valid_i(1'b0),
        .invalidate_addr_i(15'd0),
        .retired_o(d_retired),
        .retire_o(),
        .a_o(d_a),
        .y_o(d_y),
        .r_o(d_r),
        .k_o(d_k),
        .h_o(d_h),
        .c_o(d_c),
        .apply_c_o(d_apply_c),
        .m_flat_o(d_m_flat),
        .pipe_unsupported_o(d_unsupported),
        .pipe_trap_o(d_trap),
        .pipe_fatal_o(d_fatal),
        .pipe_halted_o(d_halted)
    );

    // ------------------------------------------------------------------
    // Memory writes.  The golden core writes in IZOP (one cycle before its
    // RETIRE); the DUT writes on the retire edge.  Both are recorded with
    // the owning instruction's retired index (retired_before + 1).
    // ------------------------------------------------------------------
    logic [63:0] g_wr_ret [0:255];
    logic [14:0] g_wr_addr[0:255];
    logic [47:0] g_wr_data[0:255];
    logic [63:0] d_wr_ret [0:255];
    logic [14:0] d_wr_addr[0:255];
    logic [47:0] d_wr_data[0:255];
    int g_wr_count = 0;
    int d_wr_count = 0;

    always @(posedge clk) begin
        if (!rst && g_mem_req && g_mem_write) begin
            gmem[g_mem_addr] <= g_mem_wdata;
            if (g_wr_count < 256) begin
                g_wr_ret[g_wr_count]  = g_retired + 64'd1;
                g_wr_addr[g_wr_count] = g_mem_addr;
                g_wr_data[g_wr_count] = g_mem_wdata;
                g_wr_count = g_wr_count + 1;
            end
        end
        if (!rst && d_data_write) begin
            dmem[d_data_addr] <= d_data_wdata;
            if (d_wr_count < 256) begin
                d_wr_ret[d_wr_count]  = d_retired + 64'd1;
                d_wr_addr[d_wr_count] = d_data_addr;
                d_wr_data[d_wr_count] = d_data_wdata;
                d_wr_count = d_wr_count + 1;
            end
        end
    end

    // ------------------------------------------------------------------
    // Snapshot capture, one entry per retired index.
    // ------------------------------------------------------------------
    logic        g_seen [0:MAXR];
    logic [14:0] g_k_s  [0:MAXR];
    logic        g_h_s  [0:MAXR];
    logic [47:0] g_a_s  [0:MAXR];
    logic [47:0] g_y_s  [0:MAXR];
    logic [5:0]  g_r_s  [0:MAXR];
    logic [14:0] g_c_s  [0:MAXR];
    logic        g_ac_s [0:MAXR];
    logic [224:0] g_m_s [0:MAXR];
    logic        g_tr_s [0:MAXR];
    logic        g_un_s [0:MAXR];
    logic        g_ha_s [0:MAXR];

    logic        d_seen [0:MAXR];
    logic [14:0] d_k_s  [0:MAXR];
    logic        d_h_s  [0:MAXR];
    logic [47:0] d_a_s  [0:MAXR];
    logic [47:0] d_y_s  [0:MAXR];
    logic [5:0]  d_r_s  [0:MAXR];
    logic [14:0] d_c_s  [0:MAXR];
    logic        d_ac_s [0:MAXR];
    logic [224:0] d_m_s [0:MAXR];
    logic        d_tr_s [0:MAXR];
    logic        d_un_s [0:MAXR];
    logic        d_ha_s [0:MAXR];

    logic [63:0] g_prev = 64'd0;
    logic [63:0] d_prev = 64'd0;

    always @(posedge clk) begin
        #1;
        if (!rst) begin
            if (g_retired != g_prev) begin
                if (g_retired <= MAXR) begin
                    g_seen[g_retired] <= 1'b1;
                    g_k_s[g_retired]  <= g_k;
                    g_h_s[g_retired]  <= g_h;
                    g_a_s[g_retired]  <= g_a;
                    g_y_s[g_retired]  <= g_y;
                    g_r_s[g_retired]  <= g_r;
                    g_c_s[g_retired]  <= g_c;
                    g_ac_s[g_retired] <= g_apply_c;
                    g_m_s[g_retired]  <= g_m_flat;
                    g_tr_s[g_retired] <= g_trap;
                    g_un_s[g_retired] <= g_unsupported;
                    g_ha_s[g_retired] <= g_halted;
                end
                g_prev <= g_retired;
            end
            if (d_retired != d_prev) begin
                if (d_retired <= MAXR) begin
                    d_seen[d_retired] <= 1'b1;
                    d_k_s[d_retired]  <= d_k;
                    d_h_s[d_retired]  <= d_h;
                    d_a_s[d_retired]  <= d_a;
                    d_y_s[d_retired]  <= d_y;
                    d_r_s[d_retired]  <= d_r;
                    d_c_s[d_retired]  <= d_c;
                    d_ac_s[d_retired] <= d_apply_c;
                    d_m_s[d_retired]  <= d_m_flat;
                    d_tr_s[d_retired] <= d_trap;
                    d_un_s[d_retired] <= d_unsupported;
                    d_ha_s[d_retired] <= d_halted;
                end
                d_prev <= d_retired;
            end
        end
    end

    // ------------------------------------------------------------------
    // Instruction encoder (short and long BESM-6 forms).
    // ------------------------------------------------------------------
    function automatic logic [23:0] enc(
        input int op,
        input int rf,
        input int addr
    );
        logic [3:0]  lng;
        logic [5:0]  sop;
        if (op < 64) begin
            sop = op[5:0];
            enc = {rf[3:0], 1'b0, 1'b0, sop, addr[11:0]};
        end else begin
            lng = op - 64;
            enc = {rf[3:0], 1'b1, lng, addr[14:0]};
        end
    endfunction

    task automatic poke(
        input int wa,
        input int hf,
        input int op,
        input int rf,
        input int addr
    );
        logic [23:0] e;
        e = enc(op, rf, addr);
        if (hf) imem[wa][23:0] = e;
        else    imem[wa][47:24] = e;
    endtask

    // ------------------------------------------------------------------
    // Program images.
    // ------------------------------------------------------------------
    task automatic program_alu_chain();
        // Register/ALU chain: load-use, RAW, WAW, M index forwarding and
        // M target/index publications (VTM/MTJ/J_PLUS_M/UTM/VJM).
        poke(15'h0020, 0, OP_XTA,     0, 15'h0100);
        poke(15'h0020, 1, OP_AAX,     0, 15'h0101);
        poke(15'h0021, 0, OP_AEX,     0, 15'h0102);
        poke(15'h0021, 1, OP_AOX,     0, 15'h0103);
        poke(15'h0022, 0, OP_AAX,     0, 15'h0104);
        poke(15'h0022, 1, OP_ATI,     0, 15'h0011);
        poke(15'h0023, 0, OP_AAX,     1, 15'h0000);
        poke(15'h0023, 1, OP_VTM,     3, 15'h00AA);
        poke(15'h0024, 0, OP_VTM,     3, 15'h00BB);
        poke(15'h0024, 1, OP_AAX,     3, 15'h0000);
        poke(15'h0025, 0, OP_AEX,     0, 15'h0100);
        poke(15'h0025, 1, OP_AOX,     0, 15'h0001);
        poke(15'h0026, 0, OP_VTM,     4, 15'h00CC);
        poke(15'h0026, 1, OP_MTJ,     4, 15'h0012);
        poke(15'h0027, 0, OP_J_PLUS_M,2, 15'h0013);
        poke(15'h0027, 1, OP_UTM,     5, 15'h00DD);
        poke(15'h0030, 0, OP_VJM,     6, 15'h0030);
        poke(15'h0030, 1, OP_AAX,     0, 15'h0100);  // skipped

        imem[15'h0100] = 48'h000000000100;
        imem[15'h0101] = 48'h00000000FFFF;
        imem[15'h0102] = 48'h000000000005;
        imem[15'h0103] = 48'h00000000000A;
        imem[15'h0104] = 48'hFFFFFFFFFFFF;
        imem[15'h010F] = 48'h00000000ABCD;
        imem[15'h00BB] = 48'h000000001234;
        imem[15'h0001] = 48'h000000005678;
        imem[15'h00CC] = 48'h00000000CCCC;
    endtask

    task automatic program_memory();
        // Load-use, store, store/load boundary, memory operand, zero operand.
        poke(15'h0020, 0, OP_XTA, 0, 15'h0100);
        poke(15'h0020, 1, OP_AAX, 0, 15'h0101);
        poke(15'h0021, 0, OP_ATX, 0, 15'h0200);
        poke(15'h0021, 1, OP_XTA, 0, 15'h0200);
        poke(15'h0022, 0, OP_AAX, 0, 15'h0102);
        poke(15'h0022, 1, OP_ATX, 0, 15'h0201);
        poke(15'h0023, 0, OP_VTM, 4, 15'h00FF);
        poke(15'h0023, 1, OP_ITA, 0, 15'h0004);
        poke(15'h0024, 0, OP_ATX, 0, 15'h0000);  // zero store: dropped
        poke(15'h0024, 1, OP_XTA, 0, 15'h0000);  // zero load: returns 0
        poke(15'h0025, 0, OP_ATX, 0, 15'h0202);
        poke(15'h0025, 1, OP_AAX, 0, 15'h0100);
        poke(15'h0026, 0, OP_XTA, 0, 15'h0202);
        poke(15'h0026, 1, OP_AOX, 0, 15'h0103);
        poke(15'h0027, 0, OP_UJ,  0, 15'h0027);
        poke(15'h0027, 1, OP_AAX, 0, 15'h0100);  // skipped

        imem[15'h0100] = 48'h000000001234;
        imem[15'h0101] = 48'h000000000F0F;
        imem[15'h0102] = 48'h00000000F0F0;
        imem[15'h0103] = 48'h0000000000FF;
    endtask

    task automatic program_branch_half();
        // H-half pairs, taken/not-taken branches, R-mode UZA/U1A, VLM loop.
        poke(15'h0040, 0, OP_VTM, 1, 15'h0001);
        poke(15'h0040, 1, OP_AAX, 0, 15'h0100);
        poke(15'h0041, 0, OP_V1M, 0, 15'h0046);  // not taken
        poke(15'h0041, 1, OP_VZM, 0, 15'h0044);  // taken
        poke(15'h0042, 0, OP_AAX, 0, 15'h0101);  // skipped
        poke(15'h0042, 1, OP_AAX, 0, 15'h0102);  // skipped
        poke(15'h0043, 0, OP_XTA, 0, 15'h0103);  // skipped
        poke(15'h0044, 0, OP_AAX, 0, 15'h0104);  // A=0, R logical
        poke(15'h0044, 1, OP_UZA, 0, 15'h0046);  // taken (A==0)
        poke(15'h0045, 0, OP_AAX, 0, 15'h0105);  // skipped
        poke(15'h0046, 0, OP_U1A, 0, 15'h0050);  // not taken (A==0)
        poke(15'h0046, 1, OP_VTM, 1, 15'h0001);
        poke(15'h0047, 0, OP_VLM, 1, 15'h0040);  // taken, M1++
        poke(15'h0047, 1, OP_AAX, 0, 15'h0100);  // never reached

        imem[15'h0100] = 48'h00000000FFFF;
        imem[15'h0101] = 48'h000000001111;
        imem[15'h0102] = 48'h000000002222;
        imem[15'h0103] = 48'h000000003333;
        imem[15'h0104] = 48'h000000004444;
        imem[15'h0105] = 48'h000000005555;
    endtask

    task automatic program_stack();
        // STX/XTS/ITS/STI, stack pre-decrement, ATX stack increment and the
        // second M write port.  M15 starts at 0x300; all stack traffic stays
        // inside the initialized data window.
        poke(15'h0020, 0, OP_VTM, 15, 15'h0300);
        poke(15'h0020, 1, OP_VTM, 1,  15'h0010);
        poke(15'h0021, 0, OP_XTA, 0,  15'h0100);
        poke(15'h0021, 1, OP_STX, 0,  15'h0310);
        // XTS with reg=15 forms its read address with M15+1.
        poke(15'h0022, 0, OP_XTS, 15, 15'h0320);
        poke(15'h0022, 1, OP_ITS, 0,  15'h0001);
        poke(15'h0023, 0, OP_STI, 0,  15'h0002);
        poke(15'h0023, 1, OP_ATI, 0,  15'h0003);
        // Target M15: M15 <- old A, then load from old A.
        poke(15'h0024, 0, OP_XTA, 0,  15'h0400);
        poke(15'h0024, 1, OP_STI, 0,  15'h000F);
        poke(15'h0025, 0, OP_VTM, 2,  15'h0020);
        poke(15'h0025, 1, OP_XTA, 15, 15'h0000);  // stack pre-decrement
        poke(15'h0026, 0, OP_ATX, 15, 15'h0000);  // stack push, M15++
        poke(15'h0027, 0, OP_UJ,  0,  15'h0027);

        imem[15'h0100] = 48'h00000000AAAA;
        imem[15'h02FF] = 48'h000000000111;
        imem[15'h0300] = 48'h000000000444;
        imem[15'h0310] = 48'h000000000222;
        imem[15'h0620] = 48'h000000000555;
        imem[15'h0400] = 48'h000000000400;
        imem[15'h03FF] = 48'h000000000777;
    endtask

    task automatic program_apply_c();
        // UTC/WTC, nonzero and zero C, and ApplyC applied to a load, to ITA
        // and to another UTC (so the writer's own address uses the old C).
        poke(15'h0020, 0, OP_VTM, 14, 15'h1234);
        poke(15'h0020, 1, OP_UTC, 0,  15'h0040);
        poke(15'h0021, 0, OP_XTA, 0,  15'h0100);  // EA=0x140
        poke(15'h0021, 1, OP_XTA, 0,  15'h0100);  // EA=0x100
        poke(15'h0022, 0, OP_WTC, 0,  15'h0101);  // C=0xABC, apply
        poke(15'h0022, 1, OP_UTC, 0,  15'h0010);  // EA=0xACC, C=0xACC
        poke(15'h0023, 0, OP_XTA, 0,  15'h0100);  // EA=0xBCC
        poke(15'h0023, 1, OP_WTC, 0,  15'h0101);  // C=0xABC, apply
        poke(15'h0024, 0, OP_ITA, 0,  15'h0002);  // EA=0xABE, A=M14
        poke(15'h0024, 1, OP_UTC, 0,  15'h0000);  // C stays 0xABC
        poke(15'h0025, 0, OP_XTA, 0,  15'h0100);  // EA=0x100
        poke(15'h0025, 1, OP_WTC, 0,  15'h0102);  // operand 0, C stays
        poke(15'h0026, 0, OP_XTA, 0,  15'h0100);
        // ApplyC also modifies a branch target: 0x0030 + 0x0040 = 0x0070.
        poke(15'h0026, 1, OP_UTC, 0,  15'h0040);
        poke(15'h0027, 0, OP_UJ,  0,  15'h0030);
        // ApplyC modifies a stack form's effective address too.
        poke(15'h0070, 0, OP_UTC, 0,  15'h0040);  // C=0x40, apply
        poke(15'h0070, 1, OP_STX, 0,  15'h0300);  // write at 0x340, M15--
        poke(15'h0071, 0, OP_UJ,  0,  15'h0071);

        imem[15'h0100] = 48'h000000001111;
        imem[15'h0101] = 48'h000000000ABC;
        imem[15'h0102] = 48'h000000000000;
        imem[15'h0140] = 48'h000000002222;
        imem[15'h0BCC] = 48'h000000003333;
    endtask

    task automatic program_selfmod();
        // A store overwrites the next-but-one instruction word, which has
        // already been speculatively fetched.  Correct behaviour is to flush
        // the younger stream and re-fetch the new halves.
        poke(15'h0020, 0, OP_XTA, 0, 15'h0100);  // A = new word for 0x22
        poke(15'h0020, 1, OP_ATX, 0, 15'h0022);
        poke(15'h0021, 0, OP_VTM, 1, 15'h0001);
        poke(15'h0021, 1, OP_VTM, 2, 15'h0002);
        poke(15'h0022, 0, OP_VTM, 6, 15'h1111);  // stale, to be replaced
        poke(15'h0022, 1, OP_VTM, 6, 15'h2222);  // stale, to be replaced
        poke(15'h0023, 0, OP_XTA, 0, 15'h0102);
        poke(15'h0024, 0, OP_UJ,  0, 15'h0024);

        imem[15'h0100] = {enc(OP_VTM, 6, 15'h00AA),
                          enc(OP_VTM, 6, 15'h00BB)};
        imem[15'h0102] = 48'h000000004444;
    endtask

    task automatic program_stack_selfmod();
        // A stack write (STX) stores into a code word that is already in the
        // speculative stream.  The stack-write coherence path must flush and
        // re-fetch, exactly like the ordinary ATX store path.
        poke(15'h0030, 0, OP_VTM, 15, 15'h0A00);
        poke(15'h0030, 1, OP_XTA, 0,  15'h0200);  // A = new word for 0x33
        poke(15'h0031, 0, OP_STX, 0,  15'h0033);  // write code word, M15--
        poke(15'h0031, 1, OP_VTM, 1,  15'h0001);
        poke(15'h0032, 0, OP_VTM, 2,  15'h0002);
        poke(15'h0032, 1, OP_VTM, 3,  15'h0003);
        poke(15'h0033, 0, OP_VTM, 5,  15'h1111);  // stale, already in FIFO
        poke(15'h0033, 1, OP_VTM, 5,  15'h2222);  // stale, already in FIFO
        poke(15'h0034, 0, OP_UJ,  0,  15'h0034);

        imem[15'h0200] = {enc(OP_VTM, 4, 15'hAAAA),
                          enc(OP_VTM, 4, 15'hBBBB)};
        imem[15'h09FF] = 48'h000000000123;
    endtask

    task automatic program_misc();
        // Remaining ordinary opcodes: XTR, NTR, S36 (with its VZM alias
        // condition), VLM/V1M not taken and UTM.
        poke(15'h0030, 0, OP_VTM, 15, 15'h0350);
        poke(15'h0030, 1, OP_VTM, 1,  15'h0000);
        poke(15'h0031, 0, OP_XTR, 0,  15'h0103);
        poke(15'h0031, 1, OP_NTR, 0,  15'h0025);
        poke(15'h0032, 0, OP_S36, 0,  15'h0034);  // taken
        poke(15'h0032, 1, OP_VTM, 6,  15'h1111);  // skipped
        poke(15'h0033, 0, OP_VTM, 6,  15'h2222);  // skipped
        poke(15'h0034, 0, OP_VLM, 1,  15'h0036);  // not taken
        poke(15'h0034, 1, OP_V1M, 1,  15'h0036);  // not taken
        poke(15'h0035, 0, OP_VTM, 2,  15'h0001);
        poke(15'h0035, 1, OP_VZM, 2,  15'h0037);  // not taken
        poke(15'h0036, 0, OP_UTM, 3,  15'h00AB);
        poke(15'h0036, 1, OP_UJ,  0,  15'h0038);
        poke(15'h0037, 0, OP_VTM, 6,  15'h3333);  // skipped
        poke(15'h0038, 0, OP_ATI, 0,  15'h0005);
        poke(15'h0039, 0, OP_UJ,  0,  15'h0039);

        imem[15'h0103] = 48'h000020000000;
    endtask

    task automatic program_fpu();
        // Full floating group: A/X memory operands, zero and edge exponents,
        // and back-to-back A/Y/R dependencies (MEM-WB forwarding).
        poke(15'h0020, 0, OP_NTR,       0, 15'h0000);  // R = 0
        poke(15'h0020, 1, OP_XTA,       0, 15'h0200);  // A = 0
        poke(15'h0021, 0, OP_A_PLUS_X,  0, 15'h0201);
        poke(15'h0021, 1, OP_A_MINUS_X, 0, 15'h0202);
        poke(15'h0022, 0, OP_X_MINUS_A, 0, 15'h0203);
        poke(15'h0022, 1, OP_AMX,       0, 15'h0204);
        poke(15'h0023, 0, OP_A_MUL_X,   0, 15'h0205);
        poke(15'h0023, 1, OP_A_DIV_X,   0, 15'h0206);
        poke(15'h0024, 0, OP_E_PLUS_X,  0, 15'h0207);
        poke(15'h0024, 1, OP_E_MINUS_X, 0, 15'h0208);
        poke(15'h0025, 0, OP_E_PLUS_N,  0, 15'h0005);
        poke(15'h0025, 1, OP_E_MINUS_N, 0, 15'h0003);
        poke(15'h0026, 0, OP_AVX,       0, 15'h0209);
        poke(15'h0026, 1, OP_ARX,       0, 15'h020A);
        poke(15'h0027, 0, OP_APX,       0, 15'h020B);
        poke(15'h0027, 1, OP_AUX,       0, 15'h020C);
        poke(15'h0028, 0, OP_ACX,       0, 15'h020D);
        poke(15'h0028, 1, OP_ANX,       0, 15'h020E);
        poke(15'h0029, 0, OP_ASX,       0, 15'h020F);
        poke(15'h0029, 1, OP_ASN,       0, 15'h0007);
        poke(15'h002A, 0, OP_RTE,       0, 15'h0000);
        poke(15'h002A, 1, OP_YTA,       0, 15'h0000);
        // R-mode variation and dependent chain.
        poke(15'h002B, 0, OP_NTR,       0, 15'h0017);
        poke(15'h002B, 1, OP_XTA,       0, 15'h0210);
        poke(15'h002C, 0, OP_A_PLUS_X,  0, 15'h0211);
        poke(15'h002C, 1, OP_A_MUL_X,   0, 15'h0212);
        poke(15'h002D, 0, OP_ASX,       0, 15'h0213);  // consumes prev Y
        poke(15'h002D, 1, OP_U1A,       0, 15'h0020);  // A/R from FPU
        poke(15'h002E, 0, OP_UJ,        0, 15'h002E);

        imem[15'h0200] = 48'h000000000000;  // +0
        imem[15'h0201] = 48'h000000000001;  // tiny
        imem[15'h0202] = 48'h7FFFFFFFFFFFFF; // max exponent
        imem[15'h0203] = 48'hFEFFFFFFFFFF;  // sat pattern
        imem[15'h0204] = 48'h3FFFFFFFFFFF;
        imem[15'h0205] = 48'h400000000000;
        imem[15'h0206] = 48'h000001000000;
        imem[15'h0207] = 48'h7F0000000000;
        imem[15'h0208] = 48'h001000000000;
        imem[15'h0209] = 48'h800000000001;
        imem[15'h020A] = 48'h000000000002;
        imem[15'h020B] = 48'h000000000003;
        imem[15'h020C] = 48'h000000000004;
        imem[15'h020D] = 48'h0000000000FF;
        imem[15'h020E] = 48'h00000000FFFF;
        imem[15'h020F] = 48'h000000000F0F;
        imem[15'h0210] = 48'h0123456789AB;
        imem[15'h0211] = 48'h0FEDCBA98765;
        imem[15'h0212] = 48'h3F0000000000;
        imem[15'h0213] = 48'h000000000005;
    endtask

    task automatic program_extracode();
        // E50-E56 plus E57/E64 boundary service, M14 = EA, A/R result use and
        // the logical R close.  Loops so a 160-retire run repeats the chain.
        poke(15'h0020, 0, OP_VTM, 15, 15'h0300);
        poke(15'h0020, 1, OP_VTM, 14, 15'h0123);
        poke(15'h0021, 0, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 1, OP_XTA, 0, 15'h0200);
        poke(15'h0022, 0, OP_S50, 0, 15'h0210);
        poke(15'h0022, 1, OP_AAX, 0, 15'h0201);  // A from service
        poke(15'h0023, 0, OP_S51, 0, 15'h0211);
        poke(15'h0023, 1, OP_AEX, 0, 15'h0202);
        poke(15'h0024, 0, OP_S52, 0, 15'h0212);
        poke(15'h0024, 1, OP_AOX, 0, 15'h0203);
        poke(15'h0025, 0, OP_S53, 0, 15'h0213);
        poke(15'h0025, 1, OP_S54, 0, 15'h0214);
        poke(15'h0026, 0, OP_S55, 0, 15'h0215);
        poke(15'h0026, 1, OP_S56, 0, 15'h0216);
        poke(15'h0027, 0, OP_S57, 0, 15'h0217);  // E57 boundary stub
        poke(15'h0027, 1, OP_S64, 0, 15'h0218);  // E64 boundary stub
        poke(15'h0028, 0, OP_ITA, 0, 15'h000E);  // A = M14 = EA
        poke(15'h0028, 1, OP_U1A, 0, 15'h0020);  // use A/R, loop
        poke(15'h0029, 0, OP_UJ, 0, 15'h0029);

        imem[15'h0200] = 48'h000000000000;
        imem[15'h0201] = 48'hFFFFFFFFFFFF;
        imem[15'h0202] = 48'h0000000000FF;
        imem[15'h0203] = 48'h0000000000F0;
        imem[15'h0210] = 48'h111111111111;
        imem[15'h0211] = 48'h222222222222;
        imem[15'h0212] = 48'h333333333333;
        imem[15'h0213] = 48'h444444444444;
        imem[15'h0214] = 48'h555555555555;
        imem[15'h0215] = 48'h666666666666;
        imem[15'h0216] = 48'h777777777777;
        imem[15'h0217] = 48'h888888888888;
        imem[15'h0218] = 48'h999999999999;
    endtask

    task automatic program_ext_skip();
        // A left-half extracode consumes the whole word; the right-half VTM
        // fillers must never execute.  A right-half extracode does not skip.
        poke(15'h0030, 0, OP_S50, 0, 15'h0210);  // left: skip 0x30 right
        poke(15'h0030, 1, OP_VTM, 5, 15'hDEAD);  // skipped
        poke(15'h0031, 0, OP_VTM, 6, 15'h1234);
        poke(15'h0031, 1, OP_S51, 0, 15'h0211);  // right: no skip
        poke(15'h0032, 0, OP_VTM, 7, 15'h5678);
        poke(15'h0032, 1, OP_AAX, 0, 15'h0201);
        poke(15'h0033, 0, OP_S52, 0, 15'h0212);  // left: skip 0x33 right
        poke(15'h0033, 1, OP_VTM, 8, 15'hBEEF);  // skipped
        poke(15'h0034, 0, OP_UJ, 0, 15'h0030);
        poke(15'h0034, 1, OP_VTM, 9, 15'h9999);  // killed by branch
        imem[15'h0201] = 48'h0000000000F0;
        imem[15'h0210] = 48'h000000000010;
        imem[15'h0211] = 48'h000000000011;
        imem[15'h0212] = 48'h000000000012;
    endtask

    task automatic program_halt();
        // S74 halts after retiring; M14 = EA and R logical stay observable.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S74, 0, 15'h0123);
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);  // never executes
        poke(15'h0022, 0, OP_VTM, 3, 15'h3333);
    endtask

    task automatic program_trap();
        // Reserved E60 traps after retiring; no fake success.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S60, 0, 15'h0123);
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);
        poke(15'h0022, 0, OP_VTM, 3, 15'h3333);
    endtask

    task automatic program_ext_trap();
        // E70 is an unimplemented service in the stub: it reports trap.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S70, 0, 15'h0123);
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);
        poke(15'h0022, 0, OP_VTM, 3, 15'h3333);
    endtask

    task automatic program_ext_halt();
        // E71 is a service-requested halt in the stub.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S71, 0, 15'h0123);
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);
        poke(15'h0022, 0, OP_VTM, 3, 15'h3333);
    endtask

    task automatic program_ext_vector();
        // E20 is a CPU-owned guest vector transfer (0x170), not a service
        // request.  The retire must set K=0x170/H=0 and skip the right half.
        // Full supervisor-mode return remains M3b2; the target only loops.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S20, 0, 15'h0123);
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);  // skipped by vector
        poke(15'h0170, 0, OP_VTM, 3, 15'h3333);
        poke(15'h0171, 0, OP_UJ, 0, 15'h0171);
    endtask

    // ------------------------------------------------------------------
    // Compare helpers.
    // ------------------------------------------------------------------
    int n_retire = 48;
    int prog = 1;
    int seed_arg = 0;
    int errors = 0;

    task automatic fail_field(
        input int r,
        input string name,
        input logic [255:0] gold,
        input logic [255:0] cand
    );
        if (errors == 0) begin
            $display("FIRST_DIVERGENCE retired=%0d field=%s golden=0x%0h candidate=0x%0h",
                     r, name, gold, cand);
        end
        errors = errors + 1;
    endtask

    task automatic compare_all();
        int r;
        int i;
        logic [14:0] gm;
        logic [14:0] dm;

        for (r = 0; r <= n_retire; r++) begin
            if (!g_seen[r] || !d_seen[r]) begin
                if (errors == 0)
                    $display("FIRST_DIVERGENCE retired=%0d missing snapshot golden=%0d candidate=%0d",
                             r, g_seen[r], d_seen[r]);
                errors = errors + 1;
            end else begin
                if (g_k_s[r]  != d_k_s[r])  fail_field(r, "k",  g_k_s[r], d_k_s[r]);
                if (g_h_s[r]  != d_h_s[r])  fail_field(r, "h",  g_h_s[r], d_h_s[r]);
                if (g_a_s[r]  != d_a_s[r])  fail_field(r, "a",  g_a_s[r], d_a_s[r]);
                if (g_y_s[r]  != d_y_s[r])  fail_field(r, "y",  g_y_s[r], d_y_s[r]);
                if (g_r_s[r]  != d_r_s[r])  fail_field(r, "r",  g_r_s[r], d_r_s[r]);
                if (g_c_s[r]  != d_c_s[r])  fail_field(r, "c",  g_c_s[r], d_c_s[r]);
                if (g_ac_s[r] != d_ac_s[r]) fail_field(r, "apply_c", g_ac_s[r], d_ac_s[r]);
                if (g_tr_s[r] != d_tr_s[r]) fail_field(r, "trap", g_tr_s[r], d_tr_s[r]);
                if (g_un_s[r] != d_un_s[r]) fail_field(r, "unsupported", g_un_s[r], d_un_s[r]);
                if (g_ha_s[r] != d_ha_s[r]) fail_field(r, "halted", g_ha_s[r], d_ha_s[r]);
                for (i = 1; i < 16; i++) begin
                    gm = (g_m_s[r] >> ((i-1)*15)) & 15'h7FFF;
                    dm = (d_m_s[r] >> ((i-1)*15)) & 15'h7FFF;
                    if (gm != dm) begin
                        if (errors == 0)
                            $display("FIRST_DIVERGENCE retired=%0d field=M%0d golden=0x%0h candidate=0x%0h",
                                     r, i, gm, dm);
                        errors = errors + 1;
                    end
                end
            end
        end

        // Memory writes: ordered list up to the stop index.
        begin : mem_trace
            int gi, di;
            gi = 0;
            di = 0;
            while (gi < g_wr_count || di < d_wr_count) begin
                logic g_ok, d_ok;
                g_ok = (gi < g_wr_count) && (g_wr_ret[gi] <= n_retire);
                d_ok = (di < d_wr_count) && (d_wr_ret[di] <= n_retire);
                if (!g_ok && !d_ok) disable mem_trace;
                if (!g_ok || !d_ok) begin
                    if (errors == 0)
                        $display("FIRST_DIVERGENCE memory write count golden=%0d candidate=%0d",
                                 gi, di);
                    errors = errors + 1;
                    disable mem_trace;
                end else if ((g_wr_ret[gi] != d_wr_ret[di]) ||
                             (g_wr_addr[gi] != d_wr_addr[di]) ||
                             (g_wr_data[gi] != d_wr_data[di])) begin
                    if (errors == 0)
                        $display("FIRST_DIVERGENCE memory[%0d] golden=(%0d,0x%0h,0x%0h) candidate=(%0d,0x%0h,0x%0h)",
                                 gi,
                                 g_wr_ret[gi], g_wr_addr[gi], g_wr_data[gi],
                                 d_wr_ret[di], d_wr_addr[di], d_wr_data[di]);
                    errors = errors + 1;
                    disable mem_trace;
                end
                gi = gi + 1;
                di = di + 1;
            end
        end

        // Final memory image over the used data window.
        for (i = 0; i < 16'h0600; i++) begin
            if (gmem[i] !== dmem[i]) begin
                if (errors == 0)
                    $display("FIRST_DIVERGENCE memory image addr=0x%0h golden=0x%0h candidate=0x%0h",
                             i, gmem[i], dmem[i]);
                errors = errors + 1;
            end
        end

        if (errors == 0) begin
            if (prog == 8)
                $display("PIPE_LOCKSTEP PASS prog=8 seed=%0d retired=%0d memory_writes=%0d",
                         seed_arg, n_retire, g_wr_count);
            else
                $display("PIPE_LOCKSTEP PASS prog=%0d retired=%0d memory_writes=%0d",
                         prog, n_retire, g_wr_count);
        end else begin
            if (prog == 8)
                $display("PIPE_LOCKSTEP FAIL prog=8 seed=%0d retired=%0d",
                         seed_arg, n_retire);
            else
                $display("PIPE_LOCKSTEP FAIL prog=%0d retired=%0d",
                         prog, n_retire);
            $fatal(1, "PIPE_LOCKSTEP FAIL");
        end
        $finish;
    endtask

    // ------------------------------------------------------------------
    // Driver.
    // ------------------------------------------------------------------
    initial begin
        int timeout;
        string imem_path;

        if (!$value$plusargs("PROG=%d", prog))
            prog = 1;
        if (!$value$plusargs("RETIRES=%d", n_retire))
            n_retire = 48;
        if (!$value$plusargs("SEED=%d", seed_arg))
            seed_arg = 0;

        for (int i = 0; i < MEM_WORDS; i++)
            imem[i] = 48'd0;

        case (prog)
            1: program_alu_chain();
            2: program_memory();
            3: program_branch_half();
            4: program_stack();
            5: program_apply_c();
            6: program_selfmod();
            7: program_misc();
            9: program_stack_selfmod();
            10: program_fpu();
            11: program_extracode();
            12: program_ext_skip();
            13: program_halt();
            14: program_trap();
            15: program_ext_trap();
            16: program_ext_halt();
            17: program_ext_vector();
            8: begin
                if (!$value$plusargs("IMEM=%s", imem_path)) begin
                    $display("PIPE_LOCKSTEP FAIL prog=8 missing +IMEM");
                    $finish;
                end
                $readmemh(imem_path, imem);
            end
            default: begin
                $display("PIPE_LOCKSTEP FAIL unknown PROG=%0d", prog);
                $finish;
            end
        endcase

        for (int i = 0; i < MEM_WORDS; i++) begin
            gmem[i] = imem[i];
            dmem[i] = imem[i];
        end

        rst = 1'b1;
        boot_load = 1'b0;
        repeat (3) @(posedge clk);
        @(negedge clk);
        rst = 1'b0;
        boot_load = 1'b1;
        boot_k = BOOT_K;
        boot_h = 1'b0;
        @(negedge clk);
        boot_load = 1'b0;
        #1;

        // Retired 0: boot K/H and reset state must already agree.
        g_seen[0] = 1'b1;
        d_seen[0] = 1'b1;
        g_k_s[0]  = g_k;   d_k_s[0]  = d_k;
        g_h_s[0]  = g_h;   d_h_s[0]  = d_h;
        g_a_s[0]  = g_a;   d_a_s[0]  = d_a;
        g_y_s[0]  = g_y;   d_y_s[0]  = d_y;
        g_r_s[0]  = g_r;   d_r_s[0]  = d_r;
        g_c_s[0]  = g_c;   d_c_s[0]  = d_c;
        g_ac_s[0] = g_apply_c; d_ac_s[0] = d_apply_c;
        g_m_s[0]  = g_m_flat;  d_m_s[0]  = d_m_flat;
        g_tr_s[0] = g_trap;    d_tr_s[0] = d_trap;
        g_un_s[0] = g_unsupported; d_un_s[0] = d_unsupported;
        g_ha_s[0] = g_halted;  d_ha_s[0] = d_halted;

        timeout = 0;
        while ((g_retired < n_retire) || (d_retired < n_retire)) begin
            @(posedge clk);
            timeout = timeout + 1;
            if (timeout > 20000) begin
                $display("PIPE_LOCKSTEP FAIL prog=%0d timeout golden_retired=%0d candidate_retired=%0d",
                         prog, g_retired, d_retired);
                $fatal(1, "PIPE_LOCKSTEP FAIL timeout");
            end
        end

        // Let the final commit snapshot settle.
        @(negedge clk);
        compare_all();
        $finish;
    end

endmodule
