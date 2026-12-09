// M3a/M3b1/M3b2a lockstep testbench: golden multi-cycle besm6_core vs
// four-stage besm6_core_pipe datapath.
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
//  17: E20 guest vector transfer (K=0x170/H=0, right half skipped);
//  18: STOP/halt; 19: supervisor entry + IJ reg=2 return;
//  20: native E63/*20 vectors + return; 21/22: E75-armed div-zero/overflow
//  intercepts; 23/24: environment fault/completion holds; 25: clear_i;
//  26: MOD/EXT/*33/*46/*47 entry + return; 27/28: precise fetch/data fault
//  self-checks (pipeline-only, no golden comparison);
//  29/30: IRQ entry (H=0 raised before boot / H=1 via delayed S50 service)
//  and IJ reg=3 return; 31: IRQ blocked at the E67 arm and retried;
//  32: fetch watch; 33: load watch; 34: store watch; 35: dbg_hold_c_active;
//  36: debug fetch abort over a pending IRQ, then the retried IRQ;
//  37/38/39: store buffer / ready-delay programs;
//  40: right-half S70 service that writes the following code words, then a
//      long-opcode WTC (the examples/b/hello.dub stale-prefetch shape).
//  41: back-to-back slow FPU chain; 42: dependent FPU result -> A/Y/M,
//      store/load and branch; 43: FPU busy with younger load/store/stack;
//  44: FPU busy + IRQ from boot; 45: FPU busy + E67 fetch watch;
//  46/47: FPU busy + environment fault/completion hold; 48: clear_i while a
//      slow FPU operation is in flight; 49: divide/pack/unpack/count/anx
//      edge cases (2^39 divisor shortcut, div-zero, overflow, zero/all-ones
//      masks).
// +PROG=8 loads a sparse $readmemh image from +IMEM=<file>; this is the seeded
// random and opcode-sweep path (+SEED only labels the PASS line).
//
// The M3b2b IRQ source is defined per core as "pending after the same retired
// index" (+IRQ_START_HIGH, or +IRQ_ON_EXT raised on the request edge of a
// delayed service barrier).  Both cores therefore interrupt the same
// architectural instruction even though their cycle timing differs.  Debug
// arm fields are presented to both cores; E67's xfer can mirror its EA
// (+DBG_XFER_FROM_EA) for the seeded-random stream.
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

    // M3b2a environment: clear/completion/fault holds, native vector profile
    // and the E75(16) intercept pulse.  Both cores see identical stimuli.
    logic          env_clear = 1'b0;
    logic          env_fault = 1'b0;
    logic          env_completion = 1'b0;
    logic          ext_vector_mode = 1'b0;
    logic          fault_mode = 1'b0;
    logic          completion_mode = 1'b0;
    logic          fault_path_mode = 1'b0;
    logic          fetch_fault_inject;
    logic          data_fault_inject;
    logic [31:0]   cycle_count = 32'd0;
    logic          g_arm_seen = 1'b0;
    logic          d_arm_seen = 1'b0;
    // Declared before the pulse generator: Icarus 14 rejects forward refs.
    logic          g_int_set;
    logic          d_int_set;

    // M3b2b stimulus.  Interrupts are expressed per core as "pending after
    // this core reached retired index N"; both cores therefore interrupt the
    // same architectural instruction even though their cycle timing differs.
    int            irq_every = 0;
    int            irq_start = 0;
    logic [8:0]    irq_vector = 9'd0;
    logic          irq_on_ext = 1'b0;
    int            irq_ext_period = 1;
    int            irq_ext_skip = 0;
    logic          irq_start_high = 1'b0;
    logic          g_ext_req_prev = 1'b0;
    logic          d_ext_req_prev = 1'b0;
    int            g_ext_count = 0;
    int            ext_hold_cycles = 0;
    int            d_ext_count = 0;
    logic          g_irq = 1'b0;
    logic          d_irq = 1'b0;
    logic [63:0]   g_irq_next = 64'd0;
    logic [63:0]   d_irq_next = 64'd0;
    logic          g_irq_ack, d_irq_ack;
    logic          irq_extra_mode = 1'b0;

    // E67 arm fields are presented by the wrapper.  Defaults are a harmless
    // fetch watch so an E67 in the opcode sweep still has a deterministic
    // continuation; directed programs override them with plusargs.
    logic [14:0]   dbg_xfer = 15'h0070;
    logic [14:0]   dbg_watch = 15'h7FFE;
    logic [14:0]   dbg_cont = 15'h0070;
    logic [1:0]    dbg_mode = 2'd0;
    logic          dbg_xfer_from_ea = 1'b0;
    logic          g_dbg_arm_valid, d_dbg_arm_valid;
    logic [14:0]   g_dbg_xfer, d_dbg_xfer;
    logic [14:0]   g_dbg_prev, d_dbg_prev;
    logic          g_dbg_fetch_armed, d_dbg_fetch_armed;
    logic          g_dbg_mem_armed, d_dbg_mem_armed;
    logic [1:0]    g_dbg_mode_o, d_dbg_mode_o;
    logic [14:0]   g_dbg_watch_o, d_dbg_watch_o;
    logic          g_dbg_hit, d_dbg_hit;
    logic [14:0]   g_dbg_hit_cont, d_dbg_hit_cont;
    logic [14:0]   g_irq_ret_k, d_irq_ret_k;
    logic          g_irq_ret_h, d_irq_ret_h, g_irq_sup, d_irq_sup;
    int            expect_irq = 0;
    int            expect_dbg = 0;

    // Run configuration and first-divergence state.  Declared before the
    // stimulus generators so every tool (including Icarus 14) sees the names
    // before use.
    int           n_retire = 48;
    int           prog = 1;
    int           seed_arg = 0;
    int           errors = 0;

    // Program 40 exercises the exact hello.dub shape: a right-half S70 followed
    // by a long-opcode WTC in the next word.  The E70 service is treated as an
    // ordinary completed service for this program (the real hello service is not
    // the terminal stub used by programs 15/16), so both cores take the same path.
    logic         svc_plain_s70 = 1'b0;
    logic         svc_wrote = 1'b0;

    always_ff @(posedge clk or posedge rst) begin
        if (rst)
            cycle_count <= 32'd0;
        else
            cycle_count <= cycle_count + 32'd1;
    end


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
    logic        g_h, g_c_active;
    logic [224:0] g_m_flat;
    logic        g_trap, g_unsupported, g_halted;
    logic [1:0]  g_sup_mode;
    logic [14:0] g_sup_flags, g_sup_m26, g_sup_m27, g_sup_status;
    logic        g_sup_ret;
    logic        g_int_pending, g_int_taken;

    wire [47:0] g_fetch_data = gmem[g_fetch_addr];
    wire [47:0] g_data_rdata = gmem[g_mem_addr];

    // DUT core.
    logic        d_fetch_req;
    logic [14:0] d_fetch_addr;
    logic        d_data_req, d_data_write;
    logic [14:0] d_data_addr;
    logic [47:0] d_data_wdata;
    logic [49:0] d_store_word;
    logic [399:0] d_store_flat;
    logic        d_store_fwd_hit;
    int          d_fwd_hits = 0;
    logic        d_fpu_busy_seen = 1'b0;
    logic [63:0] d_retired;
    logic [47:0] d_a, d_y;
    logic [5:0]  d_r;
    logic [14:0] d_k, d_c;
    logic        d_h, d_c_active;
    logic [224:0] d_m_flat;
    logic        d_trap, d_unsupported, d_fatal, d_halted, d_fault;
    logic [1:0]  d_sup_mode;
    logic [14:0] d_sup_flags, d_sup_m26, d_sup_m27, d_sup_status;
    logic        d_sup_ret;
    logic        d_int_pending, d_int_taken;

    wire [47:0] d_fetch_data = dmem[d_fetch_addr];
    wire [47:0] d_data_rdata = dmem[d_data_addr];

    // ------------------------------------------------------------------
    // Variable data-ready model (M4a).  mode 0 keeps every existing test
    // cycle-identical to M3b2b.  Modes 1..5 insert a fixed 1..5 cycle wait
    // per transaction; mode 6 mixes 1..5 cycle waits with a deterministic
    // per-transaction pattern.  The wait counter is request-relative and is
    // reset by the ready handshake, so a held valid is never duplicated.
    // ------------------------------------------------------------------
    int            ready_mode = 0;
    int            ready_seed = 0;
    logic          g_data_ready, d_data_ready;
    logic          g_mem_req_prev = 1'b0;
    logic          d_mem_req_prev = 1'b0;
    int            g_rd_wait = 0;
    int            d_rd_wait = 0;
    int            g_rd_delay = 0;
    int            d_rd_delay = 0;
    int            g_rd_txn = 0;
    int            d_rd_txn = 0;

    function automatic int ready_delay(
        input int mode,
        input int seed,
        input int txn
    );
        case (mode)
            1: ready_delay = 1;
            2: ready_delay = 2;
            3: ready_delay = 3;
            4: ready_delay = 4;
            5: ready_delay = 5;
            6: ready_delay = ((txn * 7 + seed * 3) % 5) + 1;
            7: ready_delay = (txn % 8 == 0) ? 5 : ((txn % 3) + 1);
            default: ready_delay = 0;
        endcase
    endfunction

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            g_mem_req_prev <= 1'b0;
            g_rd_wait      <= 0;
            g_rd_delay     <= 0;
            g_rd_txn       <= 0;
        end else if (!g_mem_req) begin
            g_mem_req_prev <= 1'b0;
            g_rd_wait      <= 0;
        end else if (!g_mem_req_prev) begin
            g_mem_req_prev <= 1'b1;
            g_rd_wait      <= 1;
            g_rd_delay     <= ready_delay(ready_mode, ready_seed, g_rd_txn);
        end else if (g_data_ready) begin
            g_mem_req_prev <= 1'b0;
            g_rd_wait      <= 0;
            g_rd_txn       <= g_rd_txn + 1;
        end else begin
            g_rd_wait      <= g_rd_wait + 1;
        end
    end

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            d_mem_req_prev <= 1'b0;
            d_rd_wait      <= 0;
            d_rd_delay     <= 0;
            d_rd_txn       <= 0;
        end else if (!d_data_req) begin
            d_mem_req_prev <= 1'b0;
            d_rd_wait      <= 0;
        end else if (!d_mem_req_prev) begin
            d_mem_req_prev <= 1'b1;
            d_rd_wait      <= 1;
            d_rd_delay     <= ready_delay(ready_mode, ready_seed, d_rd_txn);
        end else if (d_data_ready) begin
            d_mem_req_prev <= 1'b0;
            d_rd_wait      <= 0;
            d_rd_txn       <= d_rd_txn + 1;
        end else begin
            d_rd_wait      <= d_rd_wait + 1;
        end
    end

    assign g_data_ready = (ready_mode == 0) ? 1'b1
        : (!rst && g_mem_req && g_mem_req_prev && (g_rd_wait >= g_rd_delay));
    assign d_data_ready = (ready_mode == 0) ? 1'b1
        : (!rst && d_data_req && d_mem_req_prev && (d_rd_wait >= d_rd_delay));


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
        svc_terminal = ((op == OP_S70) && !svc_plain_s70) || (op == OP_S71);
    endfunction
    function automatic logic svc_halt(input logic [6:0] op);
        svc_halt = (op == OP_S71);
    endfunction
    function automatic logic svc_trap(input logic [6:0] op);
        svc_trap = (op == OP_S70) && !svc_plain_s70;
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
    int          g_ext_wait = 0;
    int          d_ext_wait = 0;

    assign g_ext_done   = g_ext_req && (!irq_on_ext || (g_ext_wait >= 2)) &&
                          (g_ext_wait >= ext_hold_cycles);
    assign g_ext_a_in   = SVC_A;
    assign g_ext_a_we   = g_ext_req && !svc_terminal(g_ext_op);
    assign g_ext_r_in   = SVC_R;
    assign g_ext_r_we   = g_ext_req && !svc_terminal(g_ext_op);
    assign g_ext_halt   = g_ext_req && svc_halt(g_ext_op);
    assign g_ext_trap   = g_ext_req && svc_trap(g_ext_op);
    assign g_ext_vector = ext_vector_mode;
    assign g_dbg_arm_valid = g_ext_req && (g_ext_op == OP_S67);
    assign g_dbg_xfer = dbg_xfer_from_ea ? g_ext_ea : dbg_xfer;

    // DUT service bus.
    logic        d_ext_req;
    logic [6:0]  d_ext_op;
    logic [14:0] d_ext_ea, d_ext_m14;
    logic [47:0] d_ext_a_abus, d_ext_r_abus, d_ext_a_in;
    logic [5:0]  d_ext_r_in, d_ext_r_out;
    logic        d_ext_done, d_ext_a_we, d_ext_r_we;
    logic        d_ext_halt, d_ext_trap, d_ext_vector;
    logic        d_ext_busy, d_ext_done_o, d_ext_vec_valid, d_ext_super;
    // Program 50 is the native-033 regression: enable the native completion
    // path so a left-half 033 must execute (not skip) its right half.
    wire         d_ext_native = (prog == 50);
    logic [8:0]  d_ext_vec_addr;

    assign d_ext_done   = d_ext_req && (!irq_on_ext || (d_ext_wait >= 2)) &&
                          (d_ext_wait >= ext_hold_cycles);
    assign d_ext_a_in   = SVC_A;
    assign d_ext_a_we   = d_ext_req && !svc_terminal(d_ext_op);
    assign d_ext_r_in   = SVC_R;
    assign d_ext_r_we   = d_ext_req && !svc_terminal(d_ext_op);
    assign d_ext_halt   = d_ext_req && svc_halt(d_ext_op);
    assign d_ext_trap   = d_ext_req && svc_trap(d_ext_op);
    assign d_ext_vector = ext_vector_mode;
    assign d_dbg_arm_valid = d_ext_req && (d_ext_op == OP_S67);
    assign d_dbg_xfer = dbg_xfer_from_ea ? d_ext_ea : dbg_xfer;

    // The service barrier used for IRQ injection deliberately holds done for
    // a few cycles so the request edge raises the interrupt while the same
    // architectural instruction is still executing in both cores.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            g_ext_wait <= 0;
            d_ext_wait <= 0;
        end else begin
            if (!g_ext_req) g_ext_wait <= 0;
            else if (g_ext_wait < 65535) g_ext_wait <= g_ext_wait + 1;
            if (!d_ext_req) d_ext_wait <= 0;
            else if (d_ext_wait < 65535) d_ext_wait <= d_ext_wait + 1;
        end
    end


    besm6_core u_golden (
        .clk(clk),
        .rst(rst),
        .boot_load_i(boot_load),
        .boot_k_i(boot_k),
        .boot_h_i(boot_h),
        .clear_i(env_clear),
        // PROG=8 is the sparse canonical-opcode image.  The pipeline resets
        // with RUU=РежЭ (supervisor) while besm6_core has no RUU register and
        // defaults to privileged_i=0.  Seed the golden to the same supervisor
        // context for that image so IJ/IRET and supervisor forms compare
        // instruction semantics rather than reset-mode mismatch.
        .privileged_i(prog == 8),
        .phase_fetch_i(1'b1),
        .fetch_valid_i(fetch_enable),
        .fetch_data_i(g_fetch_data),
        .fault_i(env_fault),
        .completion_held_i(env_completion),
        .ext_mem_ready_i(g_data_ready),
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
        .c_active_o(g_c_active),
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
        .ext_supervisor_o(g_ext_super),
        .xc_intercept_set_i(g_int_set),
        .intercept_pending_o(g_int_pending),
        .intercept_taken_o(g_int_taken),
        .sup_mode_o(g_sup_mode),
        .sup_saved_flags_o(g_sup_flags),
        .sup_m26_o(g_sup_m26),
        .sup_m27_o(g_sup_m27),
        .sup_status_o(g_sup_status),
        .sup_ret_o(g_sup_ret),
        .irq_i(g_irq),
        .irq_vector_i(irq_vector),
        .irq_ack_o(g_irq_ack),
        .irq_return_k_o(g_irq_ret_k),
        .irq_return_h_o(g_irq_ret_h),
        .irq_supervisor_o(g_irq_sup),
        .dbg_arm_valid_i(g_dbg_arm_valid),
        .dbg_arm_xfer_i(g_dbg_xfer),
        .dbg_arm_mode_i(dbg_mode),
        .dbg_arm_watch_i(dbg_watch),
        .dbg_arm_cont_i(dbg_cont),
        .dbg_prev_abort_o(g_dbg_prev),
        .dbg_fetch_armed_o(g_dbg_fetch_armed),
        .dbg_mem_armed_o(g_dbg_mem_armed),
        .dbg_mode_o(g_dbg_mode_o),
        .dbg_watch_addr_o(g_dbg_watch_o),
        .dbg_hit_o(g_dbg_hit),
        .dbg_hit_cont_o(g_dbg_hit_cont)
    );

    besm6_core_pipe u_dut (
        .clk(clk),
        .rst(rst),
        .boot_load_i(boot_load),
        .boot_k_i(boot_k),
        .boot_h_i(boot_h),
        .clear_i(env_clear),
        .completion_held_i(env_completion),
        .fault_i(env_fault),
        .psw_load_we_i(1'b0),
        .psw_load_i(15'd0),
        .ruu_load_we_i(1'b0),
        .ruu_load_i(9'o4),
        .grp_wired_i(48'd0),
        .kernel_abi_i(1'b0),
        .xc_intercept_set_i(d_int_set),
        .intercept_pending_o(d_int_pending),
        .intercept_taken_o(d_int_taken),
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
        .ext_native_i(d_ext_native),
        .ext_busy_o(d_ext_busy),
        .ext_done_o(d_ext_done_o),
        .ext_vector_valid_o(d_ext_vec_valid),
        .ext_vector_addr_o(d_ext_vec_addr),
        .ext_supervisor_o(d_ext_super),
        .fetch_req_o(d_fetch_req),
        .fetch_addr_o(d_fetch_addr),
        .fetch_ready_i(fetch_enable),
        .fetch_data_i(d_fetch_data),
        .fetch_fault_i(fetch_fault_inject),
        .data_req_o(d_data_req),
        .data_write_o(d_data_write),
        .data_addr_o(d_data_addr),
        .data_wdata_o(d_data_wdata),
        .data_ready_i(d_data_ready),
        .data_rdata_i(d_data_rdata),
        .store_word_o(d_store_word),
        .store_buffer_flat_o(d_store_flat),
        .store_forward_hit_o(d_store_fwd_hit),
        .data_fault_i(data_fault_inject),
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
        .c_active_o(d_c_active),
        .m_flat_o(d_m_flat),
        .pipe_unsupported_o(d_unsupported),
        .pipe_trap_o(d_trap),
        .pipe_fatal_o(d_fatal),
        .pipe_halted_o(d_halted),
        .pipe_fault_o(d_fault),
        .sup_mode_o(d_sup_mode),
        .sup_saved_flags_o(d_sup_flags),
        .sup_m26_o(d_sup_m26),
        .sup_m27_o(d_sup_m27),
        .sup_status_o(d_sup_status),
        .sup_ret_o(d_sup_ret),
        .irq_i(d_irq),
        .irq_vector_i(irq_vector),
        .irq_ack_o(d_irq_ack),
        .irq_return_k_o(d_irq_ret_k),
        .irq_return_h_o(d_irq_ret_h),
        .irq_supervisor_o(d_irq_sup),
        .dbg_arm_valid_i(d_dbg_arm_valid),
        .dbg_arm_xfer_i(d_dbg_xfer),
        .dbg_arm_mode_i(dbg_mode),
        .dbg_arm_watch_i(dbg_watch),
        .dbg_arm_cont_i(dbg_cont),
        .dbg_prev_abort_o(d_dbg_prev),
        .dbg_fetch_armed_o(d_dbg_fetch_armed),
        .dbg_mem_armed_o(d_dbg_mem_armed),
        .dbg_mode_o(d_dbg_mode_o),
        .dbg_watch_addr_o(d_dbg_watch_o),
        .dbg_hit_o(d_dbg_hit),
        .dbg_hit_cont_o(d_dbg_hit_cont)
    );

    // Periodic environment holds are only enabled by the directed fault /
    // completion programs; they delay commits, never change architecture.
    always_comb begin
        env_fault      = fault_mode && !rst && !env_clear &&
                         (cycle_count[2:0] == 3'd3);
        env_completion = completion_mode && !rst && !env_clear &&
                         (cycle_count[2:0] == 3'd5);
        // Directed precise-fault paths are DUT-only: the golden core has no
        // per-instruction fetch/data fault tag, so these programs self-check
        // the pipeline instead of running the architectural comparison.
        fetch_fault_inject = (prog == 27) && (d_fetch_addr == 15'h0022);
        data_fault_inject  = (prog == 28) && d_data_req &&
                             (d_data_addr == 15'h0100);
    end

    // E75(16) interception is generated by the wrapper side when the *75
    // store completes at M14/EA == 16.  Each core gets its own one-cycle
    // pulse; both requests are deterministic for the same instruction.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            g_arm_seen <= 1'b0;
            d_arm_seen <= 1'b0;
        end else begin
            if (g_int_set) g_arm_seen <= 1'b1;
            if (d_int_set) d_arm_seen <= 1'b1;
        end
    end
    assign g_int_set = g_ext_req && (g_ext_op == OP_S75) &&
                       (g_ext_ea == 15'd16) && !g_arm_seen;
    assign d_int_set = d_ext_req && (d_ext_op == OP_S75) &&
                       (d_ext_ea == 15'd16) && !d_arm_seen;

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
    logic g_req_seen = 1'b0;
    logic d_req_seen = 1'b0;
    integer snap_i;

    always @(posedge clk) begin
        if (!rst && g_ext_req) g_req_seen <= 1'b1;
        if (!rst && d_ext_req) d_req_seen <= 1'b1;
        if (!rst && g_mem_req && g_mem_write && g_data_ready) begin
            gmem[g_mem_addr] <= g_mem_wdata;
            if (g_wr_count < 256) begin
                g_wr_ret[g_wr_count]  = g_retired + 64'd1;
                g_wr_addr[g_wr_count] = g_mem_addr;
                g_wr_data[g_wr_count] = g_mem_wdata;
                g_wr_count = g_wr_count + 1;
            end
        end
        if (!rst && d_data_req && d_data_write && d_data_ready) begin
            dmem[d_data_addr] <= d_data_wdata;
            if (d_wr_count < 256) begin
                d_wr_ret[d_wr_count]  = d_retired + 64'd1;
                d_wr_addr[d_wr_count] = d_data_addr;
                d_wr_data[d_wr_count] = d_data_wdata;
                d_wr_count = d_wr_count + 1;
            end
        end
        if (!rst && d_store_fwd_hit)
            d_fwd_hits = d_fwd_hits + 1;
    end

    // Positive control: the retimed FPU unit must actually enter its
    // multi-cycle path in the slow-operation programs, not merely pass by
    // running only fast operations.
    always_ff @(posedge clk or posedge rst) begin
        if (rst)
            d_fpu_busy_seen <= 1'b0;
        else if (u_dut.u_fpu.busy_o)
            d_fpu_busy_seen <= 1'b1;
    end

    // ------------------------------------------------------------------
    // M3b2b IRQ injector.  The source is defined per core as "pending once
    // this core has retired irq_start instructions, then every irq_every
    // retires".  Because retired_o is architectural, both cores interrupt the
    // same instruction; the different pipeline depth only changes wall time.
    // The level is held until that core acknowledges it.
    // ------------------------------------------------------------------
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            g_irq <= irq_start_high;
            d_irq <= irq_start_high;
            g_ext_req_prev <= 1'b0;
            d_ext_req_prev <= 1'b0;
            g_ext_count <= 0;
            d_ext_count <= 0;
        end else if (env_clear) begin
            g_irq <= irq_start_high;
            d_irq <= irq_start_high;
            g_irq_next <= irq_start;
            d_irq_next <= irq_start;
            g_ext_req_prev <= 1'b0;
            d_ext_req_prev <= 1'b0;
            g_ext_count <= 0;
            d_ext_count <= 0;
        end else begin
            g_ext_req_prev <= g_ext_req;
            d_ext_req_prev <= d_ext_req;

            // Service-barrier mode: the same architectural extracode is
            // stalled in both cores, so an IRQ raised on its request edge is
            // pending before that instruction can retire in either pipeline.
            if (irq_on_ext) begin
                if (g_ext_req && !g_ext_req_prev) begin
                    if (((g_ext_count % irq_ext_period) == irq_ext_skip) &&
                        !g_irq)
                        g_irq <= 1'b1;
                    g_ext_count <= g_ext_count + 1;
                end
                if (g_irq_ack) g_irq <= 1'b0;
                if (d_ext_req && !d_ext_req_prev) begin
                    if (((d_ext_count % irq_ext_period) == irq_ext_skip) &&
                        !d_irq)
                        d_irq <= 1'b1;
                    d_ext_count <= d_ext_count + 1;
                end
                if (d_irq_ack) d_irq <= 1'b0;
            end else if (irq_start_high) begin
                // Level raised before the first fetch; one entry only (the
                // edge detector ignores a held level after acknowledge).
                if (g_irq_ack) g_irq <= 1'b0;
                if (d_irq_ack) d_irq <= 1'b0;
            end else begin
                // Retired-index mode (diagnostic; service-barrier mode is
                // used where both cores must interrupt one exact instruction).
                if (!g_irq) begin
                    if ((irq_every > 0) && (g_retired >= g_irq_next))
                        g_irq <= 1'b1;
                end else if (g_irq_ack) begin
                    g_irq <= 1'b0;
                    g_irq_next <= g_retired + irq_every;
                end
                if (!d_irq) begin
                    if ((irq_every > 0) && (d_retired >= d_irq_next))
                        d_irq <= 1'b1;
                end else if (d_irq_ack) begin
                    d_irq <= 1'b0;
                    d_irq_next <= d_retired + irq_every;
                end
            end
        end
    end

    // Debug observability capture (used by the directed self-checks only).
    logic        d_dbg_hit_seen = 1'b0;
    logic [14:0] d_dbg_prev_last = 15'd0;
    int          g_irq_acks = 0;
    int          d_irq_acks = 0;
    int          g_dbg_hits = 0;
    int          d_dbg_hits = 0;
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            d_dbg_hit_seen  <= 1'b0;
            d_dbg_prev_last <= 15'd0;
            g_irq_acks      <= 0;
            d_irq_acks      <= 0;
            g_dbg_hits      <= 0;
            d_dbg_hits      <= 0;
        end else if (!env_clear) begin
            if (d_dbg_hit)
                d_dbg_hit_seen <= 1'b1;
            if (d_dbg_prev != 15'd0)
                d_dbg_prev_last <= d_dbg_prev;
            if (g_irq_ack && (g_retired < n_retire))
                g_irq_acks  <= g_irq_acks + 1;
            if (d_irq_ack && (d_retired < n_retire))
                d_irq_acks  <= d_irq_acks + 1;
            if (g_dbg_hit && (g_retired < n_retire))
                g_dbg_hits  <= g_dbg_hits + 1;
            if (d_dbg_hit && (d_retired < n_retire))
                d_dbg_hits  <= d_dbg_hits + 1;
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
    logic [1:0]  g_md_s [0:MAXR];
    logic [14:0] g_sf_s [0:MAXR];
    logic [14:0] g_m26_s[0:MAXR];
    logic [14:0] g_m27_s[0:MAXR];
    logic [14:0] g_st_s [0:MAXR];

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
    logic [1:0]  d_md_s [0:MAXR];
    logic [14:0] d_sf_s [0:MAXR];
    logic [14:0] d_m26_s[0:MAXR];
    logic [14:0] d_m27_s[0:MAXR];
    logic [14:0] d_st_s [0:MAXR];

    logic [63:0] g_prev = 64'd0;
    logic [63:0] d_prev = 64'd0;

    always @(posedge clk) begin
        #1;
        if (env_clear) begin
            // clear_i resets retired_o and every architectural/supervisor
            // register.  Drop the pre-clear snapshots and capture the new
            // retired=0 image, exactly like the boot capture.
            for (snap_i = 0; snap_i <= MAXR; snap_i = snap_i + 1) begin
                g_seen[snap_i] = 1'b0;
                d_seen[snap_i] = 1'b0;
            end
            g_wr_count = 0;
            d_wr_count = 0;
            g_req_seen = 1'b0;
            d_req_seen = 1'b0;
            g_prev = 64'd0;
            d_prev = 64'd0;
            g_seen[0] = 1'b1;
            g_k_s[0]  = g_k;
            g_h_s[0]  = g_h;
            g_a_s[0]  = g_a;
            g_y_s[0]  = g_y;
            g_r_s[0]  = g_r;
            g_c_s[0]  = g_c;
            g_ac_s[0] = g_c_active;
            g_m_s[0]  = g_m_flat;
            g_tr_s[0] = g_trap && !env_fault;
            g_un_s[0] = g_unsupported;
            g_ha_s[0] = g_halted;
            g_md_s[0] = g_sup_mode;
            g_sf_s[0] = g_sup_flags;
            g_m26_s[0]= g_sup_m26;
            g_m27_s[0]= g_sup_m27;
            g_st_s[0] = g_sup_status;
            d_seen[0] = 1'b1;
            d_k_s[0]  = d_k;
            d_h_s[0]  = d_h;
            d_a_s[0]  = d_a;
            d_y_s[0]  = d_y;
            d_r_s[0]  = d_r;
            d_c_s[0]  = d_c;
            d_ac_s[0] = d_c_active;
            d_m_s[0]  = d_m_flat;
            d_tr_s[0] = d_trap && !env_fault;
            d_un_s[0] = d_unsupported;
            d_ha_s[0] = d_halted;
            d_md_s[0] = d_sup_mode;
            d_sf_s[0] = d_sup_flags;
            d_m26_s[0]= d_sup_m26;
            d_m27_s[0]= d_sup_m27;
            d_st_s[0] = d_sup_status;
        end else if (!rst) begin
            if (g_retired != g_prev) begin
                if (g_retired <= MAXR) begin
                    g_seen[g_retired] <= 1'b1;
                    g_k_s[g_retired]  <= g_k;
                    g_h_s[g_retired]  <= g_h;
                    g_a_s[g_retired]  <= g_a;
                    g_y_s[g_retired]  <= g_y;
                    g_r_s[g_retired]  <= g_r;
                    g_c_s[g_retired]  <= g_c;
                    g_ac_s[g_retired] <= g_c_active;
                    g_m_s[g_retired]  <= g_m_flat;
                    g_tr_s[g_retired] <= g_trap && !env_fault;
                    g_un_s[g_retired] <= g_unsupported;
                    g_ha_s[g_retired] <= g_halted;
                    g_md_s[g_retired] <= g_sup_mode;
                    g_sf_s[g_retired] <= g_sup_flags;
                    g_m26_s[g_retired]<= g_sup_m26;
                    g_m27_s[g_retired]<= g_sup_m27;
                    g_st_s[g_retired] <= g_sup_status;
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
                    d_ac_s[d_retired] <= d_c_active;
                    d_m_s[d_retired]  <= d_m_flat;
                    d_tr_s[d_retired] <= d_trap && !env_fault;
                    d_un_s[d_retired] <= d_unsupported;
                    d_ha_s[d_retired] <= d_halted;
                    d_md_s[d_retired] <= d_sup_mode;
                    d_sf_s[d_retired] <= d_sup_flags;
                    d_m26_s[d_retired]<= d_sup_m26;
                    d_m27_s[d_retired]<= d_sup_m27;
                    d_st_s[d_retired] <= d_sup_status;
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

    // Program 40 service-side code load.  The real hello.dub S70 service writes
    // the next instruction words into memory while the extracode is executing.
    // The golden core is non-speculative and fetches them after the service; the
    // pipeline has already prefetched the old words.  Model that write here so
    // the directed lockstep program reproduces the stale-prefetch bug.
    always @(posedge clk) begin
        if (!rst && (prog == 40) && !svc_wrote &&
            g_ext_req && (g_ext_op == OP_S70) &&
            d_ext_req && (d_ext_op == OP_S70) &&
            (g_ext_wait >= 8) && (d_ext_wait >= 8)) begin
            gmem[15'h0F05] = 48'h098E7EFA0000;  // WTC EA=3710 ; VTM 15,0
            gmem[15'h0F06] = 48'h00817D01E038;  // XTA EA=381 ; ASN EA=56
            dmem[15'h0F05] = gmem[15'h0F05];
            dmem[15'h0F06] = gmem[15'h0F06];
            svc_wrote = 1'b1;
        end
    end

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

    task automatic program_store_buffer();
        // Store buffer / forwarding: same-slot conflicts must be distinguished
        // by the full address tag; a zero-address store is dropped and a
        // zero-address load returns zero.  The final two loads re-check both
        // directions after the slot has been overwritten twice.
        poke(15'h0020, 0, OP_XTA, 0, 15'h0300);  // A = 0x1111
        poke(15'h0020, 1, OP_ATX, 0, 15'h0300);  // store 0x1111
        poke(15'h0021, 0, OP_XTA, 0, 15'h0301);  // A = 0x2222
        poke(15'h0021, 1, OP_ATX, 0, 15'h0301);  // store 0x2222
        poke(15'h0022, 0, OP_XTA, 0, 15'h0300);  // forwarded 0x1111
        poke(15'h0022, 1, OP_XTA, 0, 15'h0302);  // A = 0x3333
        poke(15'h0023, 0, OP_ATX, 0, 15'h0308);  // slot 0 conflict
        poke(15'h0023, 1, OP_XTA, 0, 15'h0300);  // must be 0x1111, not 0x3333
        poke(15'h0024, 0, OP_XTA, 0, 15'h0308);  // forwarded 0x3333
        poke(15'h0024, 1, OP_ATX, 0, 15'h0000);  // zero store: dropped
        poke(15'h0025, 0, OP_XTA, 0, 15'h0000);  // zero load: A = 0
        poke(15'h0025, 1, OP_XTA, 0, 15'h0303);  // A = 0x4444
        poke(15'h0026, 0, OP_ATX, 0, 15'h0300);  // slot 0 conflict again
        poke(15'h0026, 1, OP_XTA, 0, 15'h0308);  // must be 0x3333, not 0x4444
        poke(15'h0027, 0, OP_XTA, 0, 15'h0300);  // forwarded 0x4444
        poke(15'h0027, 1, OP_UJ,  0, 15'h0027);  // loop on the left half

        imem[15'h0300] = 48'h000000001111;
        imem[15'h0301] = 48'h000000002222;
        imem[15'h0302] = 48'h000000003333;
        imem[15'h0303] = 48'h000000004444;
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

    task automatic program_c_active();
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

    task automatic program_wtc_aax();
        // Literal "MOD 101; AAX 754": WTC installs C and ApplyC; the next AAX
        // must use field+C as its effective address.
        poke(15'h0020, 0, OP_XTA, 0, 15'h0100);   // A = 0xFF00
        poke(15'h0020, 1, OP_WTC, 0, 15'h0101);   // C = 0x200, ApplyC
        poke(15'h0021, 0, OP_AAX, 0, 15'h0200);   // EA = 0x400
        poke(15'h0021, 1, OP_ATX, 0, 15'h0300);
        poke(15'h0022, 0, OP_UJ,  0, 15'h0022);
        imem[15'h0100] = 48'h00000000FF00;
        imem[15'h0101] = 48'h000000000200;
        imem[15'h0200] = 48'h00000000FFFF;   // would win without ApplyC
        imem[15'h0400] = 48'h000000000F0F;   // correct operand
    endtask

    task automatic program_utc_wtc_zero();
        // SIMH rule: WTC with a zero operand leaves C unchanged but clears
        // ApplyC; the next instruction must not apply C.
        poke(15'h0020, 0, OP_VTM, 15, 15'h0000);
        poke(15'h0020, 1, OP_UTC, 0, 15'h0100);   // C=0x100, ApplyC
        poke(15'h0021, 0, OP_WTC, 0, 15'h0040);   // EA=0x140, mem=0
        poke(15'h0021, 1, OP_XTA, 0, 15'h0200);   // EA must be 0x200
        poke(15'h0022, 0, OP_ATX, 0, 15'h0400);
        poke(15'h0022, 1, OP_UJ,  0, 15'h0022);
        imem[15'h0140] = 48'd0;
        imem[15'h0200] = 48'h00000000AAAA;
        imem[15'h0300] = 48'h00000000BBBB;
    endtask

    task automatic program_aax754();
        // SIMH interrupt-entry arithmetic at 0o1416.  TR6 =
        // 0o7417_7777_0000_0160, ASN 103 -> >>3, AAX 754 (AND) with
        // Mem[0o754]=0o10 -> A=0o10, AOX 4021 -> 0o2013.
        // Addresses here are numeric (hex literal convention of this TB).
        poke(15'h0020, 0, OP_XTA, 0, 15'h0006);   // A = Mem[6] = TR6
        poke(15'h0020, 1, OP_ASN, 0, 15'h0043);   // 0o103
        poke(15'h0021, 0, OP_AAX, 0, 15'h01EC);   // 0o754
        poke(15'h0021, 1, OP_ATX, 0, 15'h044C);   // 0o2114
        poke(15'h0022, 0, OP_AOX, 0, 15'h0811);   // 0o4021
        poke(15'h0022, 1, OP_ATX, 0, 15'h034E);   // 0o1516
        poke(15'h0023, 0, OP_UJ,  0, 15'h0023);
        imem[15'h0006] = 48'o7417777700000160;
        imem[15'h01EC] = 48'o0000000000000010;
        imem[15'h0811] = 48'o0000000000002003;
    endtask

    task automatic program_vtm_irq1414();
        // The OS 0o1414 interrupt-entry block with M15 = 0o37.  M15 selects
        // Mem[0o2025+0o37] = Mem[0o2064]; its 0o4036 mask is nonzero, so
        // 0o1415 R UZA 01442 falls through and 0o1416..0o1420 runs,
        // storing PSW 0o2013 into Mem[0o1516] (and 0o10 into Mem[0o2114]).
        // This pins the sequence the real handler must reach once the
        // channel/cause dispatcher selects 0o37 (see the catch-point notes).
        poke(15'h0020, 0, OP_VTM, 13, 15'h001F);   // M15 = 0o37
        poke(15'h0020, 1, OP_XTA, 13, 15'h0415);   // A = Mem[0o2025+0o37]
        poke(15'h0021, 0, OP_ATX, 13, 15'h0415);
        poke(15'h0021, 1, OP_ATI, 0,  15'h000F);   // M17 = A
        poke(15'h0022, 0, OP_VTM, 0,  15'h0000);   // safe filler (no A change)
        poke(15'h0022, 1, OP_AAX, 0,  15'h081E);   // A &= Mem[0o4036]
        poke(15'h0023, 0, OP_UZA, 0,  15'h0322);   // branch iff zero
        poke(15'h0023, 1, OP_XTA, 0,  15'h0006);   // TR6
        poke(15'h0024, 0, OP_ASN, 0,  15'h0043);   // 0o103 -> >>3
        poke(15'h0024, 1, OP_AAX, 0,  15'h01EC);   // & Mem[0o754]=0o10
        poke(15'h0025, 0, OP_ATX, 0,  15'h044C);   // Mem[0o2114]
        poke(15'h0025, 1, OP_AOX, 0,  15'h0811);   // | Mem[0o4021]=0o2003
        poke(15'h0026, 0, OP_ATX, 0,  15'h034E);   // Mem[0o1516]
        poke(15'h0026, 1, OP_UJ,  0,  15'h0026);
        poke(15'h0322, 0, OP_UJ,  0,  15'h0322);   // must not be reached
        imem[15'h0434] = 48'o3700000002167603;  // Mem[0o2064]
        imem[15'h081E] = 48'o0000007777700000;  // Mem[0o4036]
        imem[15'h0006] = 48'o7417777700000160;  // TR6
        imem[15'h01EC] = 48'o0000000000000010;  // Mem[0o754]
        imem[15'h0811] = 48'o0000000000002003;  // Mem[0o4021]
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

    task automatic program_fpu_back_to_back();
        // Consecutive slow FPU operations: DIV, PACK, UNPACK, COUNT, ANX with
        // no integer work between them.  Each one depends on the previous A,
        // so this also exercises the MEM-WB-ready consumer stall while the
        // unit is busy.
        poke(15'h0020, 0, OP_NTR,       0, 15'h0000);
        poke(15'h0020, 1, OP_XTA,       0, 15'h0200);
        poke(15'h0021, 0, OP_A_DIV_X,   0, 15'h0201);
        poke(15'h0021, 1, OP_APX,       0, 15'h0202);
        poke(15'h0022, 0, OP_AUX,       0, 15'h0203);
        poke(15'h0022, 1, OP_ACX,       0, 15'h0204);
        poke(15'h0023, 0, OP_ANX,       0, 15'h0205);
        poke(15'h0023, 1, OP_APX,       0, 15'h0206);
        poke(15'h0024, 0, OP_AUX,       0, 15'h0207);
        poke(15'h0024, 1, OP_ACX,       0, 15'h0208);
        poke(15'h0025, 0, OP_ANX,       0, 15'h0209);
        poke(15'h0025, 1, OP_A_DIV_X,   0, 15'h020A);
        poke(15'h0026, 0, OP_UJ,        0, 15'h0026);
        imem[15'h0200] = 48'h3F0000000001;
        imem[15'h0201] = 48'h3F0000000002;
        imem[15'h0202] = 48'hFFFFFFFFFFFF;
        imem[15'h0203] = 48'h0000000000FF;
        imem[15'h0204] = 48'h00000000FFFF;
        imem[15'h0205] = 48'h000000000F0F;
        imem[15'h0206] = 48'h000000000000;
        imem[15'h0207] = 48'hFFFFFFFFFFFF;
        imem[15'h0208] = 48'h000000000001;
        imem[15'h0209] = 48'h800000000001;
        imem[15'h020A] = 48'h000000000003;
    endtask

    task automatic program_fpu_dependent();
        // A/Y/R/M dependencies on a completed FPU result: the chain consumes
        // EVERY slow result, then stores it and reloads through the store
        // buffer before branching on the final A/R mode.
        poke(15'h0020, 0, OP_NTR,       0, 15'h0017);
        poke(15'h0020, 1, OP_XTA,       0, 15'h0200);
        poke(15'h0021, 0, OP_A_DIV_X,   0, 15'h0201);
        poke(15'h0021, 1, OP_APX,       0, 15'h0202);
        poke(15'h0022, 0, OP_AUX,       0, 15'h0203);
        poke(15'h0022, 1, OP_ACX,       0, 15'h0204);
        poke(15'h0023, 0, OP_ANX,       0, 15'h0205);
        poke(15'h0023, 1, OP_A_MUL_X,   0, 15'h0206);
        poke(15'h0024, 0, OP_ATX,       0, 15'h0300);
        poke(15'h0024, 1, OP_XTA,       0, 15'h0300);
        poke(15'h0025, 0, OP_U1A,       0, 15'h0020);
        poke(15'h0025, 1, OP_UJ,        0, 15'h0025);
        imem[15'h0200] = 48'h0123456789AB;
        imem[15'h0201] = 48'h3F0000000002;
        imem[15'h0202] = 48'hFFFFFFFFFFFF;
        imem[15'h0203] = 48'hFFFFFFFFFFFF;
        imem[15'h0204] = 48'h0000000000FF;
        imem[15'h0205] = 48'hFFFFFFFFFFFF;
        imem[15'h0206] = 48'h3F0000000001;
    endtask

    task automatic program_fpu_busy_mem();
        // DIV owns MEM-WB while younger load/store/stack instructions wait in
        // EX.  The data port must see each transaction exactly once.
        poke(15'h0020, 0, OP_VTM,      15, 15'h0A00);
        poke(15'h0020, 1, OP_NTR,       0, 15'h0000);
        poke(15'h0021, 0, OP_XTA,       0, 15'h0200);
        poke(15'h0021, 1, OP_A_DIV_X,   0, 15'h0201);
        poke(15'h0022, 0, OP_ATX,       0, 15'h0300);  // store while busy
        poke(15'h0022, 1, OP_XTA,       0, 15'h0300);  // load while busy
        poke(15'h0023, 0, OP_STX,       0, 15'h0301);
        poke(15'h0023, 1, OP_XTS,       0, 15'h0302);
        poke(15'h0024, 0, OP_ITS,       0, 15'h0001);
        poke(15'h0024, 1, OP_STI,       0, 15'h0002);
        poke(15'h0025, 0, OP_A_DIV_X,   0, 15'h0202);
        poke(15'h0025, 1, OP_ATX,       0, 15'h0303);
        poke(15'h0026, 0, OP_UJ,        0, 15'h0026);
        imem[15'h0200] = 48'h0123456789AB;
        imem[15'h0201] = 48'h3F0000000002;
        imem[15'h0202] = 48'h3F0000000003;
    endtask

    task automatic program_fpu_busy_irq();
        // The first instruction is a slow DIV and the IRQ level is raised
        // before boot.  The pipeline must not pre-advance K/H or commit the
        // interrupt until the DIV result is complete.
        poke(15'h0020, 0, OP_A_DIV_X,   0, 15'h0200);
        poke(15'h0020, 1, OP_VTM,       1, 15'h1111);
        poke(15'h0021, 0, OP_ANX,       0, 15'h0201);
        poke(15'h0021, 1, OP_VTM,       2, 15'h2222);
        poke(15'h0022, 0, OP_UJ,        0, 15'h0022);
        poke(15'h0022, 1, OP_VTM,       3, 15'h3333);
        poke(15'h0180, 0, OP_IJ,        3, 15'h0000);
        imem[15'h0200] = 48'h3F0000000001;
        imem[15'h0201] = 48'h0000000000FF;
    endtask

    task automatic program_fpu_busy_debug();
        // E67 arms a fetch watch on 0x40, then a slow DIV runs at 0x30.  The
        // watched XTA must still abort without retire (and without a duplicate
        // DIV commit) after the FPU drains.
        poke(15'h0020, 0, OP_VTM,       1, 15'h1111);
        poke(15'h0020, 1, OP_S67,       0, 15'h0000);
        poke(15'h0030, 0, OP_A_DIV_X,   0, 15'h0200);
        poke(15'h0030, 1, OP_VTM,       2, 15'h2222);
        poke(15'h0031, 0, OP_UJ,        0, 15'h0040);
        poke(15'h0040, 0, OP_XTA,       0, 15'h0105);  // watched, never retires
        poke(15'h0041, 0, OP_VTM,       7, 15'h7777);
        poke(15'h0050, 0, OP_UJ,        0, 15'h0050);
        poke(15'h0050, 1, OP_UJ,        0, 15'h0050);
        imem[15'h0200] = 48'h3F0000000001;
        imem[15'h0105] = 48'h0123456789AB;
    endtask

    task automatic program_fpu_edges();
        // Divide and bit-loop edges: exact 2^39 divisor shortcut, divide by
        // zero, overflow divide, pack/unpack with zero/all-ones masks, count
        // all ones, and ANX of zero/nonzero.
        poke(15'h0020, 0, OP_NTR,       0, 15'h0000);
        poke(15'h0020, 1, OP_XTA,       0, 15'h0200);
        poke(15'h0021, 0, OP_A_DIV_X,   0, 15'h0201);  // 2^39 shortcut
        poke(15'h0021, 1, OP_A_DIV_X,   0, 15'h0202);  // divide by zero
        poke(15'h0022, 0, OP_A_DIV_X,   0, 15'h0203);  // overflow
        poke(15'h0022, 1, OP_APX,       0, 15'h0204);  // mask all ones
        poke(15'h0023, 0, OP_APX,       0, 15'h0205);  // mask zero
        poke(15'h0023, 1, OP_AUX,       0, 15'h0206);  // unpack all ones
        poke(15'h0024, 0, OP_AUX,       0, 15'h0207);  // unpack zero mask
        poke(15'h0024, 1, OP_ACX,       0, 15'h0208);  // count all ones
        poke(15'h0025, 0, OP_ANX,       0, 15'h0209);  // ANX nonzero
        poke(15'h0025, 1, OP_XTA,       0, 15'h020A);  // A = 0
        poke(15'h0026, 0, OP_ANX,       0, 15'h020B);  // ANX zero
        poke(15'h0026, 1, OP_UJ,        0, 15'h0026);
        imem[15'h0200] = 48'h0123456789AB;
        imem[15'h0201] = 48'h7E8000000000;  // 2^39 mantissa shortcut
        imem[15'h0202] = 48'h000000000000;  // zero divisor
        imem[15'h0203] = 48'h000000000001;  // tiny divisor -> overflow
        imem[15'h0204] = 48'hFFFFFFFFFFFF;
        imem[15'h0205] = 48'h000000000000;
        imem[15'h0206] = 48'hFFFFFFFFFFFF;
        imem[15'h0207] = 48'h000000000000;
        imem[15'h0208] = 48'hFFFFFFFFFFFF;
        imem[15'h0209] = 48'hFFFFFFFFFFFF;
        imem[15'h020A] = 48'h000000000000;
        imem[15'h020B] = 48'h0000000000FF;
    endtask

    task automatic program_fpu_clear();
        // A slow DIV is running when the driver asserts clear_i.  Word 0 is a
        // self-loop, so the post-clear stream is deterministic.
        poke(15'h0020, 0, OP_A_DIV_X,   0, 15'h0200);
        poke(15'h0020, 1, OP_VTM,       1, 15'h1111);
        poke(15'h0021, 0, OP_APX,       0, 15'h0201);
        poke(15'h0021, 1, OP_UJ,        0, 15'h0021);
        imem[15'h0200] = 48'h3F0000000001;
        imem[15'h0201] = 48'hFFFFFFFFFFFF;
        imem[15'h0000] = {enc(OP_UJ, 0, 15'h0000), enc(OP_VTM, 0, 15'h0000)};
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

    task automatic program_ext_skip_long();
        // Exact hello.dub shape from the C# typed trace at sequence 5143112:
        //   WTC sets C=0o7404 and ApplyC; UJ uses ApplyC to branch to 0o7404;
        //   word 0o7404: [left] VTM 11,3879  [right] S70,EA=327
        //   word 0o7405: [left] WTC,EA=3710  [right] VTM 15,0
        //   word 0o7406: [left] XTA,EA=381   [right] ASN,EA=56
        //   word 0o7407: [left] YTA,0        [right] VTM 12,3089
        // A right-half extracode does not skip, so WTC is the next instruction.
        // Before the fix the pipeline replaces it with an STI-like word (C not
        // installed, M5 zeroed, M15 decremented), exactly like b/hello.dub.
        poke(15'h0020, 0, OP_VTM, 15, 15'd22273);  // M15 = 0o53401
        poke(15'h0020, 1, OP_VTM, 6,  15'd3082);   // M6
        poke(15'h0021, 0, OP_WTC, 6,  15'd145);    // C := M[3227]
        poke(15'h0021, 1, OP_UJ,  0,  15'd0);      // target = 0 + C

        poke(15'h0F04, 0, OP_VTM, 11, 15'd3879);
        poke(15'h0F04, 1, OP_S70, 0,  15'd327);    // right-half extracode
        poke(15'h0F05, 0, OP_WTC, 0,  15'd3710);   // C := M[3710]
        poke(15'h0F05, 1, OP_VTM, 15, 15'd0);
        poke(15'h0F06, 0, OP_XTA, 0,  15'd381);
        poke(15'h0F06, 1, OP_ASN, 0,  15'd56);
        poke(15'h0F07, 0, OP_YTA, 0,  15'd0);
        poke(15'h0F07, 1, OP_VTM, 12, 15'd3089);
        poke(15'h0F08, 0, OP_UJ,  0,  15'h0020); // loop

        imem[15'd3227] = 48'd3844;  // 0o7404: the first WTC installs this in C
        imem[15'd3710] = 48'd22273; // 0o53401: the second WTC installs this in C
        // Stale prefetch image: the S70 service replaces these words while it
        // runs.  Before the fix the pipeline executes this stale STI.
        imem[15'h0F05] = 48'h00210005FA0000;  // [STI EA=5][VTM 15,0]
        imem[15'h0F06] = 48'h000000000000;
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

    task automatic program_stop();
        // STOP retires, sets halted, flushes younger work and stops fetch.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_STOP, 0, 15'h0000);
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);  // never executes
        poke(15'h0022, 0, OP_VTM, 3, 15'h3333);
    endtask

    task automatic program_sup_return();
        // S46 enters the guest vector and the handler's IJ reg=2 returns to
        // the saved M26/H.  The left-half entry consumes its right half.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S46, 0, 15'h0123);  // vector 0x166
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);  // skipped
        poke(15'h0022, 0, OP_VTM, 0, 15'h0000);  // skipped by return H=1
        poke(15'h0022, 1, OP_UJ, 0, 15'h0022);   // resumed here
        poke(15'h0166, 0, OP_IJ, 2, 15'h0000);   // return via M26
    endtask

    task automatic program_native_dispatch();
        // Native profile vectors ordinary E63 (0x173) and CPU-owned *20
        // (0x170); both handlers return with IJ reg=2.  No external request.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S63, 0, 15'h0123);  // vector 0x173
        poke(15'h0021, 1, OP_VTM, 2, 15'h2222);  // skipped
        poke(15'h0022, 0, OP_VTM, 0, 15'h0000);  // skipped by return H=1
        poke(15'h0022, 1, OP_S20, 0, 15'h0000);  // vector 0x170
        poke(15'h0023, 0, OP_UJ, 0, 15'h0023);
        poke(15'h0023, 1, OP_VTM, 0, 15'h0000);
        poke(15'h0173, 0, OP_IJ, 2, 15'h0000);
        poke(15'h0170, 0, OP_IJ, 2, 15'h0000);
    endtask

    task automatic program_intercept_div0();
        // E75(16) arms one intercept; a_div_x by zero consumes it and
        // redirects K=16/H=0, C=0, ApplyC=0.  A/Y are not published.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_XTA, 0, 15'h0100);
        poke(15'h0021, 1, OP_S75, 0, 15'h0010);  // E75(16) arm
        poke(15'h0022, 0, OP_A_DIV_X, 0, 15'h0101);
        poke(15'h0022, 1, OP_VTM, 0, 15'h0000);
        poke(15'h0023, 0, OP_UJ, 0, 15'h0023);
        poke(15'h0010, 0, OP_UJ, 0, 15'h0010);   // intercept target
        imem[15'h0100] = 48'h3F0000000000;
        imem[15'h0101] = 48'h000000000000;
    endtask

    task automatic program_intercept_ovf();
        // E75(16) arms one intercept; a_mul_x overflows.  The saturated A/Y
        // result is published in the same RETIRE before the redirect.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0017);
        poke(15'h0021, 0, OP_XTA, 0, 15'h0100);
        poke(15'h0021, 1, OP_S75, 0, 15'h0010);  // E75(16) arm
        poke(15'h0022, 0, OP_A_MUL_X, 0, 15'h0101);
        poke(15'h0022, 1, OP_VTM, 0, 15'h0000);
        poke(15'h0023, 0, OP_UJ, 0, 15'h0023);
        poke(15'h0010, 0, OP_UJ, 0, 15'h0010);   // intercept target
        imem[15'h0100] = 48'h7FFFFFFFFFFFFF;
        imem[15'h0101] = 48'h400000000000;
    endtask

    task automatic program_native_half();
        // Native 033 is an ordinary half-word instruction: the right half
        // after the left-half command must execute.  The native completion
        // model answers the command, then the right-half VTM publishes M5.
        poke(15'h0020, 0, OP_S33, 0, 15'h0000);
        poke(15'h0020, 1, OP_VTM, 5, 15'h1234);
        poke(15'h0021, 0, OP_UJ, 0, 15'h0021);
        poke(15'h0021, 1, OP_UJ, 0, 15'h0021);
        // Golden vector fallback path (the pipe uses native completion).
        poke(15'h015B, 0, OP_IJ, 2, 15'h0000);
    endtask

    task automatic program_supervisor_all();
        // Every supervisor boundary form enters 0x140+opcode and returns via
        // IJ reg=2.  The alternation exercises saved H=0/1 and M26/M23.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0021, 0, OP_S46, 0, 15'h0001);  // -> return 0x22/H=1
        poke(15'h0021, 1, OP_VTM, 0, 15'h0000);  // skipped
        poke(15'h0022, 0, OP_VTM, 0, 15'h0000);  // skipped
        poke(15'h0022, 1, OP_S47, 0, 15'h0002);  // -> return 0x23/H=0
        poke(15'h0023, 0, OP_S33, 0, 15'h0003);  // -> return 0x24/H=1
        poke(15'h0023, 1, OP_VTM, 0, 15'h0000);  // skipped
        poke(15'h0024, 0, OP_VTM, 0, 15'h0000);  // skipped
        poke(15'h0024, 1, OP_MOD, 0, 15'h0004);  // -> return 0x25/H=0
        poke(15'h0025, 0, OP_EXT, 0, 15'h0005);  // -> return 0x26/H=1
        poke(15'h0025, 1, OP_VTM, 0, 15'h0000);  // skipped
        poke(15'h0026, 0, OP_VTM, 0, 15'h0000);  // skipped
        poke(15'h0026, 1, OP_UJ, 0, 15'h0026);   // final loop
        poke(15'h0166, 0, OP_IJ, 2, 15'h0000);
        poke(15'h0167, 0, OP_IJ, 2, 15'h0000);
        poke(15'h015B, 0, OP_IJ, 2, 15'h0000);
        poke(15'h0142, 0, OP_IJ, 2, 15'h0000);
        poke(15'h015A, 0, OP_IJ, 2, 15'h0000);
    endtask

    task automatic program_fetch_fault();
        // Word 0x22 is fetch-fault-tagged by the TB; the whole younger stream
        // must be discarded and M5/M6 must not be published.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_VTM, 2, 15'h2222);
        poke(15'h0021, 0, OP_VTM, 3, 15'h3333);
        poke(15'h0021, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0022, 0, OP_VTM, 5, 15'hDEAD);  // faulted, never commits
        poke(15'h0022, 1, OP_VTM, 6, 15'hBEEF);  // younger, flushed
        poke(15'h0023, 0, OP_UJ, 0, 15'h0023);
    endtask

    task automatic program_data_fault();
        // The load at 0x22 hits a data-side fault; no A publication and no
        // younger commit.  M5 from the prefix is already committed.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_VTM, 2, 15'h2222);
        poke(15'h0021, 0, OP_VTM, 5, 15'hDEAD);
        poke(15'h0021, 1, OP_NTR, 0, 15'h0000);
        poke(15'h0022, 0, OP_XTA, 0, 15'h0100);  // data fault
        poke(15'h0022, 1, OP_VTM, 6, 15'hBEEF);  // younger, flushed
        poke(15'h0023, 0, OP_UJ, 0, 15'h0023);
        imem[15'h0100] = 48'h0123456789AB;
    endtask

    task automatic program_irq_entry_left();
        // IRQ level raised before the first fetch: the first instruction is
        // interrupted (H=0, saved H=1) and IJ reg=3 returns to its right half.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_VTM, 2, 15'h2222);
        poke(15'h0021, 0, OP_VTM, 3, 15'h3333);
        poke(15'h0021, 1, OP_AAX, 0, 15'h0100);
        poke(15'h0022, 0, OP_AAX, 0, 15'h0101);
        poke(15'h0022, 1, OP_UJ,  0, 15'h0020);
        poke(15'h0180, 0, OP_IJ, 3, 15'h0000);  // M27 return
        imem[15'h0100] = 48'h000000000001;
        imem[15'h0101] = 48'h000000000002;
    endtask

    task automatic program_irq_entry_right();
        // The S50 service-barrier marker sits in the right half.  IRQ is
        // raised on its request edge while the service is delayed, so both
        // cores interrupt this exact instruction (H=1, saved H=0).
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_S50, 0, 15'h0200);
        poke(15'h0021, 0, OP_VTM, 2, 15'h2222);
        poke(15'h0021, 1, OP_AAX, 0, 15'h0100);
        poke(15'h0022, 0, OP_UJ,  0, 15'h0020);
        poke(15'h0180, 0, OP_IJ, 3, 15'h0000);
        imem[15'h0200] = 48'h000000000000;
        imem[15'h0100] = 48'h000000000003;
    endtask

    task automatic program_irq_blocked_e67();
        // E67 arms a watch while an IRQ is raised on its service edge.  The
        // E67 RETIRE is blocked (dbg_pending), so the pending IRQ is retried
        // at the first instruction of the xfer handler.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_S67, 0, 15'h0000);
        poke(15'h0021, 0, OP_VTM, 9, 15'h9999);  // skipped by arm branch
        poke(15'h0030, 0, OP_UJ,  0, 15'h0030);
        poke(15'h0030, 1, OP_UJ,  0, 15'h0030);
        poke(15'h0180, 0, OP_IJ, 3, 15'h0000);
    endtask

    task automatic program_dbg_fetch();
        // E67 arms a fetch watch on 0x40 and branches to 0x30.  The UJ there
        // reaches 0x40; its fetch aborts without retire and redirects to cont.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_S67, 0, 15'h0000);
        poke(15'h0030, 0, OP_UJ,  0, 15'h0040);
        poke(15'h0040, 0, OP_VTM, 5, 15'hDEAD);  // watched, never retires
        poke(15'h0041, 0, OP_VTM, 6, 15'hBEEF);  // younger, flushed
        poke(15'h0050, 0, OP_UJ,  0, 15'h0050);
        poke(15'h0050, 1, OP_UJ,  0, 15'h0050);
    endtask

    task automatic program_dbg_mem_load();
        // Read watch on the XTA operand: the speculative read is suppressed,
        // no A is published, no retire, redirect to cont.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_S67, 0, 15'h0000);
        poke(15'h0030, 0, OP_UJ,  0, 15'h0040);
        poke(15'h0040, 0, OP_XTA, 0, 15'h0105);  // watched load
        poke(15'h0041, 0, OP_AAX, 0, 15'h0100);  // younger, flushed
        poke(15'h0050, 0, OP_UJ,  0, 15'h0050);
        poke(15'h0050, 1, OP_UJ,  0, 15'h0050);
        imem[15'h0105] = 48'h0123456789AB;
        imem[15'h0100] = 48'h000000000007;
    endtask

    task automatic program_dbg_mem_store();
        // Write watch on the ATX intent: no memory write, no retire.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_S67, 0, 15'h0000);
        poke(15'h0030, 0, OP_UJ,  0, 15'h0040);
        poke(15'h0040, 0, OP_ATX, 0, 15'h0205);  // watched store
        poke(15'h0041, 0, OP_VTM, 7, 15'h7777);
        poke(15'h0050, 0, OP_UJ,  0, 15'h0050);
        poke(15'h0050, 1, OP_UJ,  0, 15'h0050);
    endtask

    task automatic program_dbg_hold_c_active();
        // UTC arms ApplyC=0x40.  E67 must not consume it, so the xfer UJ at
        // 0x30 branches with C applied to 0x70 instead of looping at 0x30.
        poke(15'h0020, 0, OP_VTM, 1, 15'h1111);
        poke(15'h0020, 1, OP_UTC, 0, 15'h0040);
        poke(15'h0021, 0, OP_S67, 0, 15'h0000);
        poke(15'h0030, 0, OP_UJ,  0, 15'h0030);
        poke(15'h0040, 0, OP_VTM, 6, 15'hBAD0);
        poke(15'h0040, 1, OP_UJ,  0, 15'h0040);
        poke(15'h0070, 0, OP_VTM, 8, 15'hABCD);
        poke(15'h0070, 1, OP_VTM, 9, 15'h1234);
        poke(15'h0071, 0, OP_UJ,  0, 15'h0070);
    endtask

    task automatic program_dbg_irq_priority();
        // IRQ is pending from boot.  E67 arms a fetch watch and blocks the
        // IRQ on its own RETIRE; the watched fetch then aborts without retire
        // (debug wins), and the still-pending IRQ is taken at the cont loop.
        poke(15'h0020, 0, OP_S67, 0, 15'h0000);
        poke(15'h0040, 0, OP_VTM, 5, 15'hDEAD);
        poke(15'h0041, 0, OP_VTM, 6, 15'hBEEF);
        poke(15'h0050, 0, OP_UJ,  0, 15'h0050);
        poke(15'h0050, 1, OP_UJ,  0, 15'h0050);
        poke(15'h0051, 0, OP_UJ,  0, 15'h0050);
        poke(15'h0180, 0, OP_IJ, 3, 15'h0000);
    endtask

    task automatic program_clear_case();
        // Pre-clear work then clear; word 0 is a self-loop so the post-clear
        // retired=0 run is deterministic.
        program_alu_chain();
        imem[15'h0000] = {enc(OP_UJ, 0, 15'h0000), enc(OP_VTM, 0, 15'h0000)};
    endtask

    // ------------------------------------------------------------------
    // Compare helpers.
    // ------------------------------------------------------------------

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
                if (g_ac_s[r] != d_ac_s[r]) fail_field(r, "c_active", g_ac_s[r], d_ac_s[r]);
                if (g_tr_s[r] != d_tr_s[r]) fail_field(r, "trap", g_tr_s[r], d_tr_s[r]);
                if (g_un_s[r] != d_un_s[r]) fail_field(r, "unsupported", g_un_s[r], d_un_s[r]);
                if (g_ha_s[r] != d_ha_s[r]) fail_field(r, "halted", g_ha_s[r], d_ha_s[r]);
                if (g_md_s[r] != d_md_s[r]) fail_field(r, "sup_mode", g_md_s[r], d_md_s[r]);
                if (g_sf_s[r] != d_sf_s[r]) fail_field(r, "sup_flags", g_sf_s[r], d_sf_s[r]);
                if (g_m26_s[r] != d_m26_s[r]) fail_field(r, "sup_m26", g_m26_s[r], d_m26_s[r]);
                if (g_m27_s[r] != d_m27_s[r]) fail_field(r, "sup_m27", g_m27_s[r], d_m27_s[r]);
                if (g_st_s[r] != d_st_s[r]) fail_field(r, "sup_status", g_st_s[r], d_st_s[r]);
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

        // Native interrupt / debug observability must match too.
        if (g_irq_acks != d_irq_acks) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE irq_ack_count golden=%0d candidate=%0d",
                         g_irq_acks, d_irq_acks);
            errors = errors + 1;
        end
        if (g_dbg_hits != d_dbg_hits) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE dbg_hit_count golden=%0d candidate=%0d",
                         g_dbg_hits, d_dbg_hits);
            errors = errors + 1;
        end
        if ((prog != 8) && (g_dbg_prev != d_dbg_prev)) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE dbg_prev_abort golden=0x%0h candidate=0x%0h",
                         g_dbg_prev, d_dbg_prev);
            errors = errors + 1;
        end
        if ((prog != 8) &&
            ((g_irq_ret_k != d_irq_ret_k) || (g_irq_ret_h != d_irq_ret_h))) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE irq_return golden=(0x%0h,%0d) candidate=(0x%0h,%0d)",
                         g_irq_ret_k, g_irq_ret_h, d_irq_ret_k, d_irq_ret_h);
            errors = errors + 1;
        end
        // Directed IRQ/debug self-checks: the events must actually have
        // happened, not merely matched by being absent on both cores.
        if ((prog == 29 || prog == 30 || prog == 31 || prog == 36 ||
             prog == 44) &&
            ((g_irq_acks == 0) || (d_irq_acks == 0))) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE irq event missing golden=%0d candidate=%0d",
                         g_irq_acks, d_irq_acks);
            errors = errors + 1;
        end
        if ((prog == 32 || prog == 33 || prog == 34 || prog == 36 ||
             prog == 45) &&
            (!d_dbg_hit_seen || (d_dbg_prev_last != dbg_cont) ||
             (d_dbg_hits == 0))) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE debug event missing seen=%0d prev=0x%0h cont=0x%0h hits=%0d",
                         d_dbg_hit_seen, d_dbg_prev_last, dbg_cont, d_dbg_hits);
            errors = errors + 1;
        end
        // Seeded-random injections must actually have produced the event.
        if (expect_irq && ((g_irq_acks == 0) || (d_irq_acks == 0))) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE expected IRQ missing golden=%0d candidate=%0d",
                         g_irq_acks, d_irq_acks);
            errors = errors + 1;
        end
        if (expect_dbg && ((g_dbg_hits == 0) || (d_dbg_hits == 0) ||
                           (d_dbg_prev_last != dbg_cont))) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE expected debug event missing g=%0d d=%0d prev=0x%0h cont=0x%0h",
                         g_dbg_hits, d_dbg_hits, d_dbg_prev_last, dbg_cont);
            errors = errors + 1;
        end

        // M4a positive control: the store-buffer directed program must really
        // hit the forwarding path, not merely produce a matching memory image.
        if ((prog == 37) && (d_fwd_hits == 0)) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE store forwarding event missing hits=%0d",
                         d_fwd_hits);
            errors = errors + 1;
        end

        // M4b2c positive control: program 40 must actually exercise the
        // service-side code rewrite, otherwise the stale-prefetch path is not
        // being tested at all.
        if ((prog == 40) && !svc_wrote) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE S70 service code write missing wrote=%0d",
                         svc_wrote);
            errors = errors + 1;
        end

        // Retimed-FPU positive control: these programs must exercise the
        // explicit multi-cycle busy path (DIV/PACK/UNPACK/COUNT/ANX).
        if ((prog >= 41) && (prog <= 49) && !d_fpu_busy_seen) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE FPU busy path not exercised prog=%0d",
                         prog);
            errors = errors + 1;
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

        // Native/supervisor vectors must never fall through to a service
        // request; that would be a fake hosted success.
        if ((prog == 20 || prog == 26) && (g_req_seen || d_req_seen)) begin
            if (errors == 0)
                $display("FIRST_DIVERGENCE native vector issued an external request golden=%0d candidate=%0d",
                         g_req_seen, d_req_seen);
            errors = errors + 1;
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
        int cfg;
        int clear_mode;
        int clear_cycle;
        string imem_path;

        if (!$value$plusargs("PROG=%d", prog))
            prog = 1;
        // Program 40 models S70 as an ordinary completed service, matching the
        // real hello.dub service rather than the terminal stub of programs 15/16.
        svc_plain_s70 = (prog == 40);
        ext_hold_cycles = (prog == 40) ? 48 : 0;
        if (!$value$plusargs("RETIRES=%d", n_retire))
            n_retire = 48;
        if (!$value$plusargs("SEED=%d", seed_arg))
            seed_arg = 0;
        clear_cycle = 0;

        // Per-program M3b2b defaults; explicit +IRQ_*/+DBG_* plusargs below
        // still override these.
        case (prog)
            29: begin irq_start_high = 1'b1; irq_vector = 9'h180; end
            30: begin irq_on_ext = 1'b1; irq_vector = 9'h180; end
            31: begin irq_on_ext = 1'b1; irq_vector = 9'h180;
                      dbg_xfer = 15'h0030; end
            32: begin dbg_xfer = 15'h0030; dbg_watch = 15'h0040;
                      dbg_cont = 15'h0050; dbg_mode = 2'd0; end
            33: begin dbg_xfer = 15'h0030; dbg_watch = 15'h0105;
                      dbg_cont = 15'h0050; dbg_mode = 2'd2; end
            34: begin dbg_xfer = 15'h0030; dbg_watch = 15'h0205;
                      dbg_cont = 15'h0050; dbg_mode = 2'd1; end
            35: begin dbg_xfer = 15'h0030; dbg_watch = 15'h7FFE;
                      dbg_cont = 15'h0060; dbg_mode = 2'd0; end
            36: begin irq_start_high = 1'b1; irq_vector = 9'h180;
                      dbg_xfer = 15'h0040; dbg_watch = 15'h0040;
                      dbg_cont = 15'h0050; dbg_mode = 2'd0; end
            37: begin ready_mode = 6; end
            38: begin ready_mode = 5; end
            39: begin ready_mode = 7; end
            44: begin irq_start_high = 1'b1; irq_vector = 9'h180; end
            45: begin dbg_xfer = 15'h0030; dbg_watch = 15'h0040;
                      dbg_cont = 15'h0050; dbg_mode = 2'd0; end
            default: begin end
        endcase

        // Directed M3b2a stimuli.  Plusargs override the program defaults so
        // the ISA sweep can exercise native vectors and env holds uniformly.
        clear_mode = (prog == 25) || (prog == 48);
        fault_path_mode = (prog == 27) || (prog == 28);
        if ($value$plusargs("CLEAR_MODE=%d", cfg)) clear_mode = cfg[0];
        if ($value$plusargs("EXTVEC=%d", cfg)) ext_vector_mode = cfg[0];
        else if (prog == 20) ext_vector_mode = 1'b1;
        if ($value$plusargs("FAULT_MODE=%d", cfg)) fault_mode = cfg[0];
        else if (prog == 23 || prog == 46) fault_mode = 1'b1;
        if ($value$plusargs("COMPLETION_MODE=%d", cfg))
            completion_mode = cfg[0];
        else if (prog == 24 || prog == 47) completion_mode = 1'b1;
        if ($value$plusargs("CLEAR_CYCLE=%d", cfg)) clear_cycle = cfg;

        // M3b2b stimuli.
        if ($value$plusargs("IRQ_EVERY=%d", cfg)) irq_every = cfg;
        if ($value$plusargs("IRQ_START=%d", cfg)) irq_start = cfg;
        if ($value$plusargs("IRQ_VEC=%d", cfg)) irq_vector = cfg[8:0];
        if ($value$plusargs("IRQ_ON_EXT=%d", cfg)) irq_on_ext = cfg[0];
        if ($value$plusargs("IRQ_EXT_PERIOD=%d", cfg)) irq_ext_period = cfg;
        if ($value$plusargs("IRQ_EXT_SKIP=%d", cfg)) irq_ext_skip = cfg;
        if ($value$plusargs("IRQ_START_HIGH=%d", cfg)) irq_start_high = cfg[0];
        if ($value$plusargs("DBG_XFER=%d", cfg)) dbg_xfer = cfg[14:0];
        if ($value$plusargs("DBG_WATCH=%d", cfg)) dbg_watch = cfg[14:0];
        if ($value$plusargs("DBG_CONT=%d", cfg)) dbg_cont = cfg[14:0];
        if ($value$plusargs("DBG_MODE=%d", cfg)) dbg_mode = cfg[1:0];
        if ($value$plusargs("DBG_XFER_FROM_EA=%d", cfg))
            dbg_xfer_from_ea = cfg[0];
        if ($value$plusargs("EXPECT_IRQ=%d", cfg)) expect_irq = cfg[0];
        if ($value$plusargs("EXPECT_DBG=%d", cfg)) expect_dbg = cfg[0];
        if ($value$plusargs("READY_MODE=%d", cfg)) ready_mode = cfg;
        if ($value$plusargs("READY_SEED=%d", cfg)) ready_seed = cfg;
        g_irq_next = irq_start;
        d_irq_next = irq_start;

        for (int i = 0; i < MEM_WORDS; i++)
            imem[i] = 48'd0;

        case (prog)
            1: program_alu_chain();
            2: program_memory();
            3: program_branch_half();
            4: program_stack();
            5: program_c_active();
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
            18: program_stop();
            19: program_sup_return();
            20: program_native_dispatch();
            21: program_intercept_div0();
            22: program_intercept_ovf();
            23: program_alu_chain();
            24: program_alu_chain();
            25: program_clear_case();
            26: program_supervisor_all();
            27: program_fetch_fault();
            28: program_data_fault();
            29: program_irq_entry_left();
            30: program_irq_entry_right();
            31: program_irq_blocked_e67();
            32: program_dbg_fetch();
            33: program_dbg_mem_load();
            34: program_dbg_mem_store();
            35: program_dbg_hold_c_active();
            36: program_dbg_irq_priority();
            37: program_store_buffer();
            38: program_stack();
            39: program_selfmod();
            40: program_ext_skip_long();
            41: program_fpu_back_to_back();
            42: program_fpu_dependent();
            43: program_fpu_busy_mem();
            44: program_fpu_busy_irq();
            45: program_fpu_busy_debug();
            46: program_fpu_back_to_back();
            47: program_fpu_back_to_back();
            48: program_fpu_clear();
            49: program_fpu_edges();
            50: program_native_half();
            90: program_aax754();
            91: program_utc_wtc_zero();
            92: program_wtc_aax();
            94: program_vtm_irq1414();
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
        g_ac_s[0] = g_c_active; d_ac_s[0] = d_c_active;
        g_m_s[0]  = g_m_flat;  d_m_s[0]  = d_m_flat;
        g_tr_s[0] = g_trap && !env_fault;    d_tr_s[0] = d_trap && !env_fault;
        g_un_s[0] = g_unsupported; d_un_s[0] = d_unsupported;
        g_ha_s[0] = g_halted;  d_ha_s[0] = d_halted;
        g_md_s[0] = g_sup_mode; d_md_s[0] = d_sup_mode;
        g_sf_s[0] = g_sup_flags; d_sf_s[0] = d_sup_flags;
        g_m26_s[0]= g_sup_m26;  d_m26_s[0]= d_sup_m26;
        g_m27_s[0]= g_sup_m27;  d_m27_s[0]= d_sup_m27;
        g_st_s[0] = g_sup_status; d_st_s[0] = d_sup_status;

        // Precise fetch/data fault paths are checked on the pipeline alone.
        if (fault_path_mode) begin
            int guard;
            logic [14:0] m5;
            logic [14:0] m6;
            guard = 0;
            while (!d_fault && guard < 4000) begin
                @(posedge clk);
                guard = guard + 1;
            end
            @(negedge clk);
            #1;
            m5 = (d_m_flat >> 60) & 15'h7FFF;
            m6 = (d_m_flat >> 75) & 15'h7FFF;
            if (d_fault && !d_halted && (d_retired == 64'd4) &&
                (m6 == 15'd0) &&
                ((prog == 27 && m5 == 15'd0 && d_a == 48'd0) ||
                 (prog == 28 && m5 == 15'hDEAD && d_a == 48'd0))) begin
                if (prog == 27)
                    $display("PIPE_FAULT PASS prog=27 retired=%0d mode=fetch",
                             d_retired);
                else
                    $display("PIPE_FAULT PASS prog=28 retired=%0d mode=data",
                             d_retired);
            end else begin
                $display("PIPE_FAULT FAIL prog=%0d retired=%0d fault=%0d halted=%0d M5=%0h M6=%0h A=%h",
                         prog, d_retired, d_fault, d_halted, m5, m6, d_a);
                $fatal(1, "PIPE_FAULT FAIL");
            end
            $finish;
        end

        // The clear case runs some pre-clear instructions, then asserts
        // clear_i on both cores and compares the post-clear retired stream.
        // +CLEAR_CYCLE=N asserts clear after N clocks (used to hit a slow FPU
        // operation in flight); the default waits for 20 retired instructions.
        if (clear_mode) begin
            timeout = 0;
            if (clear_cycle > 0) begin
                repeat (clear_cycle) @(posedge clk);
            end else begin
                while ((g_retired < 20) || (d_retired < 20)) begin
                    @(posedge clk);
                    timeout = timeout + 1;
                    if (timeout > 8000) begin
                        $display("PIPE_LOCKSTEP FAIL prog=%0d pre-clear timeout", prog);
                        $fatal(1, "PIPE_LOCKSTEP FAIL timeout");
                    end
                end
            end
            @(negedge clk);
            env_clear = 1'b1;
            @(posedge clk);
            @(negedge clk);
            env_clear = 1'b0;
        end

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
        if (prog == 50) begin : native_half_check
            logic [14:0] m5_50;
            m5_50 = (d_m_flat >> 60) & 15'h7FFF;
            if ((m5_50 == 15'h1234) && (d_retired >= 3)) begin
                $display("PIPE_NATIVE_HALF PASS retired=%0d M5=0x%0h",
                         d_retired, m5_50);
            end else begin
                $display("PIPE_NATIVE_HALF FAIL retired=%0d M5=0x%0h",
                         d_retired, m5_50);
                $fatal(1, "PIPE_NATIVE_HALF FAIL");
            end
            $finish;
        end
        // Directed SIMH-regression checks (these programs are also lockstepped
        // against the golden core by compare_all()).
        if (prog == 90) begin : aax754_check
            if ((dmem[15'o2114][14:0] == 15'o10) &&
                (dmem[15'o1516][14:0] == 15'o2013)) begin
                $display("PIPE_AAX754 PASS mem2114=0o%o mem1516=0o%o",
                         dmem[15'o2114][14:0], dmem[15'o1516][14:0]);
            end else begin
                $display("PIPE_AAX754 FAIL mem2114=0o%o mem1516=0o%o",
                         dmem[15'o2114][14:0], dmem[15'o1516][14:0]);
                $fatal(1, "PIPE_AAX754 FAIL");
            end
        end
        if (prog == 91) begin : wtc_zero_check
            if (dmem[15'h0400] == 48'h00000000AAAA) begin
                $display("PIPE_WTCZERO PASS mem400=0x%012h", dmem[15'h0400]);
            end else begin
                $display("PIPE_WTCZERO FAIL mem400=0x%012h", dmem[15'h0400]);
                $fatal(1, "PIPE_WTCZERO FAIL");
            end
        end
        if (prog == 92) begin : wtc_aax_check
            if (dmem[15'h0300] == 48'h000000000F00) begin
                $display("PIPE_WTCAAX PASS mem300=0x%012h", dmem[15'h0300]);
            end else begin
                $display("PIPE_WTCAAX FAIL mem300=0x%012h", dmem[15'h0300]);
                $fatal(1, "PIPE_WTCAAX FAIL");
            end
        end
        if (prog == 94) begin : vtm_irq1414_check
            // M15=0o37 selects Mem[0o2064] (mask nonzero), so the 0o1415 UZA
            // falls through and 0o1416..0o1420 must store PSW 0o2013 and the
            // 0o10 PSW-save scratch word.
            if ((dmem[15'h034E][14:0] == 15'o2013) &&
                (dmem[15'h044C][14:0] == 15'o10)) begin
                $display("PIPE_IRQ1414 PASS m1516=0o%o m2114=0o%o",
                         dmem[15'h034E][14:0], dmem[15'h044C][14:0]);
            end else begin
                $display("PIPE_IRQ1414 FAIL m1516=0o%o m2114=0o%o",
                         dmem[15'h034E][14:0], dmem[15'h044C][14:0]);
                $fatal(1, "PIPE_IRQ1414 FAIL");
            end
        end
        compare_all();
        $finish;
    end

endmodule
