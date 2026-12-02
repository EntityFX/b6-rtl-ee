// Icarus reference harness for the same bounded workload driven by
// verilator/sim_main.cpp.  It instantiates the unmodified `besm6_core_pipe`
// with the same 32K x 48-bit memory model, boots at K=0x20/H=0 and prints a
// deterministic state/memory dump in the format consumed by verify.ps1.
//
// This file is an independent reference only.  It does not replace the
// lockstep testbench and it does not change any RTL.

`timescale 1ns/1ps

module besm6_core_pipe_ref_tb;
    import besm6_pkg::*;

    localparam int MEM_WORDS = 32768;
    localparam logic [14:0] BOOT_K = 15'h0020;

    logic clk = 1'b0;
    logic rst = 1'b1;
    logic boot_load = 1'b0;
    logic [14:0] boot_k = BOOT_K;
    logic boot_h = 1'b0;

    wire fetch_enable = !rst && !boot_load;

    logic [47:0] mem [0:MEM_WORDS-1];

    logic        fetch_req;
    logic [14:0] fetch_addr;
    logic        data_req, data_write;
    logic [14:0] data_addr;
    logic [47:0] data_wdata;
    logic [49:0] store_word;
    logic [399:0] store_flat;
    logic        store_fwd_hit;
    logic [63:0] retired;
    logic [47:0] a, y;
    logic [5:0]  r;
    logic [14:0] k, c;
    logic        h, c_active;
    logic [224:0] m_flat;
    logic        trap, unsupported, fatal, halted, fault;
    logic [1:0]  sup_mode;
    logic [14:0] sup_flags, sup_m26, sup_m27, sup_status;
    logic        sup_ret;

    wire [47:0] fetch_data = mem[fetch_addr];
    wire [47:0] data_rdata = mem[data_addr];

    integer cycles = 0;
    integer nwr = 0;
    logic [63:0] wr_retired [0:255];
    logic [14:0] wr_addr [0:255];
    logic [47:0] wr_data [0:255];

    integer n_retire = 48;
    integer max_cycles = 100000;
    string  mem_path;
    integer i;

    always #5 clk = ~clk;

    besm6_core_pipe u_dut (
        .clk(clk),
        .rst(rst),
        .boot_load_i(boot_load),
        .boot_k_i(boot_k),
        .boot_h_i(boot_h),
        .clear_i(1'b0),
        .completion_held_i(1'b0),
        .fault_i(1'b0),
        .xc_intercept_set_i(1'b0),
        .intercept_pending_o(),
        .intercept_taken_o(),
        .flush_all_i(1'b0),
        .redirect_i(1'b0),
        .redirect_k_i(15'd0),
        .redirect_h_i(1'b0),
        .ext_skip_half_i(1'b0),
        .ext_req_o(),
        .ext_opcode_o(),
        .ext_ea_o(),
        .ext_m14_o(),
        .ext_a_o(),
        .ext_r_o(),
        .ext_done_i(1'b0),
        .ext_a_i(48'd0),
        .ext_a_we_i(1'b0),
        .ext_r_i(6'd0),
        .ext_r_we_i(1'b0),
        .ext_halt_i(1'b0),
        .ext_trap_i(1'b0),
        .ext_vector_i(1'b0),
        .ext_busy_o(),
        .ext_done_o(),
        .ext_vector_valid_o(),
        .ext_vector_addr_o(),
        .ext_supervisor_o(),
        .fetch_req_o(fetch_req),
        .fetch_addr_o(fetch_addr),
        .fetch_ready_i(fetch_enable),
        .fetch_data_i(fetch_data),
        .fetch_fault_i(1'b0),
        .data_req_o(data_req),
        .data_write_o(data_write),
        .data_addr_o(data_addr),
        .data_wdata_o(data_wdata),
        .data_ready_i(1'b1),
        .data_rdata_i(data_rdata),
        .store_word_o(store_word),
        .store_buffer_flat_o(store_flat),
        .store_forward_hit_o(store_fwd_hit),
        .data_fault_i(1'b0),
        .invalidate_valid_i(1'b0),
        .invalidate_addr_i(15'd0),
        .retired_o(retired),
        .retire_o(),
        .a_o(a),
        .y_o(y),
        .r_o(r),
        .k_o(k),
        .h_o(h),
        .c_o(c),
        .c_active_o(c_active),
        .m_flat_o(m_flat),
        .pipe_unsupported_o(unsupported),
        .pipe_trap_o(trap),
        .pipe_fatal_o(fatal),
        .pipe_halted_o(halted),
        .pipe_fault_o(fault),
        .sup_mode_o(sup_mode),
        .sup_saved_flags_o(sup_flags),
        .sup_m26_o(sup_m26),
        .sup_m27_o(sup_m27),
        .sup_status_o(sup_status),
        .sup_ret_o(sup_ret),
        .irq_i(1'b0),
        .irq_vector_i(9'd0),
        .irq_ack_o(),
        .irq_return_k_o(),
        .irq_return_h_o(),
        .irq_supervisor_o(),
        .dbg_arm_valid_i(1'b0),
        .dbg_arm_xfer_i(15'd0),
        .dbg_arm_mode_i(2'd0),
        .dbg_arm_watch_i(15'd0),
        .dbg_arm_cont_i(15'd0),
        .dbg_prev_abort_o(),
        .dbg_fetch_armed_o(),
        .dbg_mem_armed_o(),
        .dbg_mode_o(),
        .dbg_watch_addr_o(),
        .dbg_hit_o(),
        .dbg_hit_cont_o()
    );

    always @(posedge clk) begin
        if (!rst && data_req && data_write) begin
            mem[data_addr] <= data_wdata;
            if (nwr < 256) begin
                wr_retired[nwr] = retired + 64'd1;
                wr_addr[nwr]    = data_addr;
                wr_data[nwr]    = data_wdata;
                nwr = nwr + 1;
            end
        end
    end

    function automatic logic [14:0] m_reg(input int index);
        m_reg = (m_flat >> ((index - 1) * 15)) & 15'h7FFF;
    endfunction

    task automatic print_state();
        integer addr;
        integer nonzero;
        logic [14:0] addr15;
        $display("STATE retired=%0d cycles=%0d K=%04h H=%0d A=%012h Y=%012h R=%02h C=%04h AC=%0d trap=%0d unsup=%0d fatal=%0d halted=%0d fault=%0d",
                 retired, cycles, k, h, a, y, r, c, c_active,
                 trap, unsupported, fatal, halted, fault);
        for (i = 1; i <= 15; i = i + 1)
            $display("M%02d=%04h", i, m_reg(i));
        $display("SUP mode=%0d flags=%04h m26=%04h m27=%04h status=%04h ret=%0d",
                 sup_mode, sup_flags, sup_m26, sup_m27, sup_status, sup_ret);

        $display("WRITES n=%0d", nwr);
        for (i = 0; i < nwr; i = i + 1)
            $display("WRITE %02d retired=%0d addr=%04h data=%012h",
                     i, wr_retired[i], wr_addr[i], wr_data[i]);

        nonzero = 0;
        for (addr = 0; addr < MEM_WORDS; addr = addr + 1)
            if (mem[addr] != 48'd0) nonzero = nonzero + 1;
        $display("MEMCOUNT n=%0d", nonzero);
        for (addr = 0; addr < MEM_WORDS; addr = addr + 1) begin
            if (mem[addr] != 48'd0) begin
                addr15 = addr;
                $display("MEM %04h %012h", addr15, mem[addr]);
            end
        end
    endtask

    initial begin
        for (i = 0; i < MEM_WORDS; i = i + 1)
            mem[i] = 48'd0;

        mem_path = "prog_alu.mem";
        if (!$value$plusargs("MEM=%s", mem_path))
            mem_path = "prog_alu.mem";
        $readmemh(mem_path, mem);

        if (!$value$plusargs("RETIRES=%d", n_retire))
            n_retire = 48;
        if (!$value$plusargs("MAXC=%d", max_cycles))
            max_cycles = 100000;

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

        while (retired < n_retire && cycles < max_cycles &&
               !halted && !trap && !unsupported && !fatal && !fault) begin
            @(posedge clk);
            cycles = cycles + 1;
            // Let nonblocking updates settle before the loop condition reads
            // `retired` again.  Without this, Icarus evaluates the condition in
            // the active region and runs one extra clock, which is a scheduling
            // artifact, not a core difference.
            #1;
        end

        #1;
        print_state();
        $finish;
    end
endmodule
