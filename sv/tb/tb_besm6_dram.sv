// Directed testbench for besm6_dram_ctrl.
//
// The DUT is paired with an abstract 4-bank x 256-row x 32-column DRAM model
// (48-bit words).  The model decodes the RAS/CAS/WE command pins, enforces
// tRCD, tRAS, tRP and tCAS, drives read data from a tCAS-deep pipeline, counts
// commands/refresh bursts and flags protocol violations.
//
// Covered here:
//   * reset state: all command pins deasserted, both ports idle;
//   * row activate + column read + precharge on the pins;
//   * column write followed by read-back, same row/different row/different bank;
//   * CSR-programmed timings (tRCD/tRAS/tRP/tCAS) at run time;
//   * refresh injection through a short CSR refresh interval, with refresh
//     activity, refresh_count/refresh_row advancement and data retention;
//   * CPU vs DMA arbitration (baseline CPU priority, DMA starvation promotion);
//   * rdy_i wait states from the model (stall generator);
//   * timing-violation detection exercised on a second, intentionally abused
//     model instance (tRCD, tRAS, tRP and refresh-while-open checks).
//
// No initial block or $readmemh is needed in the RTL controller; this bench is
// simulation-only and is not part of the synthesizable file list.
`ifndef TB_BESM6_DRAM_SV
`define TB_BESM6_DRAM_SV

// ---------------------------------------------------------------------------
// Abstract DRAM device model.  Single 48-bit data path, four banks, eight-bit
// row, five-bit column.  A command is accepted on a rising clock edge when
// cs_n is low and rdy_o is high; rdy_o is deasserted for a short interval after
// every STALL_EVERY-th accepted command to exercise the controller's wait logic.
// ---------------------------------------------------------------------------
module besm6_dram_model #(
  parameter integer MEM_WORDS   = 32768,
  parameter integer MAX_CAS     = 8,
  parameter integer STALL_EVERY = 0,
  parameter integer STALL_CYCLES = 2,
  parameter integer BAD_LABEL   = 0
) (
  input  logic        clk,
  input  logic        rst,
  input  integer      cfg_trcd,
  input  integer      cfg_tras,
  input  integer      cfg_trp,
  input  integer      cfg_tcas,
  input  logic        cs_n,
  input  logic        ras_n,
  input  logic        cas_n,
  input  logic        we_n,
  input  logic [1:0]  ba,
  input  logic [13:0] a,
  input  logic [47:0] dq_o,
  output logic [47:0] dq_i,
  input  logic [5:0]  dqm,
  output logic        rdy_o,
  output integer      viol_count,
  output integer      ref_count,
  output integer      act_count,
  output integer      rd_count,
  output integer      wr_count,
  output integer      pre_count,
  output logic [3:0]  bank_open_o,
  output integer      last_act_cycle_o
);
  localparam integer ROWS = 256;
  localparam integer COLS = 32;

  logic [47:0] mem [0:MEM_WORDS-1];
  logic [47:0] rd_pipe [0:MAX_CAS-1];
  logic [MAX_CAS-1:0] rd_vld;

  logic [3:0]  open_bank;
  logic [7:0]  open_row [0:3];
  integer      last_act [0:3];
  integer      last_col [0:3];
  integer      last_pre [0:3];
  integer      last_pre_any;
  integer      mcyc;
  integer      accepts;
  logic [15:0] stall_cnt;
  integer      idx;
  integer      b;
  logic [47:0] tmp_word;
  logic        cmd_act;
  logic        cmd_rd;
  logic        cmd_wr;
  logic        cmd_pre;
  logic        cmd_ref;
  logic        accept;

  assign rdy_o        = (stall_cnt == 16'd0);
  assign bank_open_o  = open_bank;
  assign last_act_cycle_o = last_act[0];

  assign cmd_act = (cs_n == 1'b0) && (ras_n == 1'b0) &&
                   (cas_n == 1'b1) && (we_n == 1'b1);
  assign cmd_rd  = (cs_n == 1'b0) && (ras_n == 1'b1) &&
                   (cas_n == 1'b0) && (we_n == 1'b1);
  assign cmd_wr  = (cs_n == 1'b0) && (ras_n == 1'b1) &&
                   (cas_n == 1'b0) && (we_n == 1'b0);
  assign cmd_pre = (cs_n == 1'b0) && (ras_n == 1'b0) &&
                   (cas_n == 1'b1) && (we_n == 1'b0);
  assign cmd_ref = (cs_n == 1'b0) && (ras_n == 1'b0) &&
                   (cas_n == 1'b0) && (we_n == 1'b1);
  assign accept  = (cs_n == 1'b0) && (rdy_o == 1'b1);

  always_comb begin
    if ((cfg_tcas >= 1) && (cfg_tcas <= MAX_CAS) &&
        rd_vld[cfg_tcas-1])
      dq_i = rd_pipe[cfg_tcas-1];
    else
      dq_i = 48'd0;
  end

  task automatic note_violation(input string what);
    begin
      viol_count = viol_count + 1;
      if (BAD_LABEL != 0)
        $display("DRAM_BAD_VIOL t=%0t cmd=%s bank=%0d a=%04h",
                 $time, what, ba, a);
      else
        $display("DRAM_VIOL t=%0t cmd=%s bank=%0d a=%04h",
                 $time, what, ba, a);
    end
  endtask

  always @(posedge clk or posedge rst) begin
    if (rst) begin
      open_bank     <= 4'd0;
      last_pre_any  <= -1000;
      mcyc          <= 0;
      accepts       <= 0;
      stall_cnt     <= 16'd0;
      viol_count    <= 0;
      ref_count     <= 0;
      act_count     <= 0;
      rd_count      <= 0;
      wr_count      <= 0;
      pre_count     <= 0;
      rd_vld        <= '0;
      for (int i = 0; i < 4; i = i + 1) begin
        open_row[i] <= 8'd0;
        last_act[i] <= -1000;
        last_col[i] <= -1000;
        last_pre[i] <= -1000;
      end
      for (int i = 0; i < MAX_CAS; i = i + 1)
        rd_pipe[i] <= 48'd0;
      for (int i = 0; i < MEM_WORDS; i = i + 1)
        mem[i] = 48'd0;
    end else begin
      mcyc <= mcyc + 1;

      // tCAS read-data pipeline.
      for (int i = MAX_CAS - 1; i > 0; i = i - 1) begin
        rd_pipe[i] <= rd_pipe[i-1];
        rd_vld[i]  <= rd_vld[i-1];
      end
      rd_vld[0] <= 1'b0;

      if (stall_cnt != 16'd0)
        stall_cnt <= stall_cnt - 16'd1;

      if (accept) begin
        accepts <= accepts + 1;

        if (cmd_act) begin
          act_count <= act_count + 1;
          if (open_bank[ba]) begin
            note_violation("ACT_WHILE_OPEN");
          end else begin
            if ((mcyc - last_pre[ba]) < cfg_trp)
              note_violation("ACT_BEFORE_tRP");
          end
          open_bank[ba] <= 1'b1;
          open_row[ba]  <= a[7:0];
          last_act[ba]  <= mcyc;
        end else if (cmd_rd || cmd_wr) begin
          if (cmd_rd) rd_count <= rd_count + 1;
          else        wr_count <= wr_count + 1;

          if (!open_bank[ba]) begin
            note_violation(cmd_rd ? "RD_CLOSED_BANK" : "WR_CLOSED_BANK");
          end else begin
            if ((mcyc - last_act[ba]) < cfg_trcd)
              note_violation(cmd_rd ? "RD_BEFORE_tRCD" : "WR_BEFORE_tRCD");
            if ((mcyc - last_col[ba]) < cfg_tcas)
              note_violation(cmd_rd ? "RD_BEFORE_tCAS" : "WR_BEFORE_tCAS");
          end
          last_col[ba] <= mcyc;

          idx = ba * (ROWS * COLS) + open_row[ba] * COLS + a[4:0];
          if (idx < MEM_WORDS) begin
            if (cmd_rd) begin
              rd_pipe[0] <= mem[idx];
              rd_vld[0]  <= 1'b1;
            end else begin
              if (dqm == 6'b000000) begin
                mem[idx] <= dq_o;
              end else begin
                tmp_word = mem[idx];
                for (b = 0; b < 6; b = b + 1)
                  if (!dqm[b])
                    tmp_word[b*8 +: 8] = dq_o[b*8 +: 8];
                mem[idx] <= tmp_word;
              end
            end
          end
        end else if (cmd_pre) begin
          pre_count <= pre_count + 1;
          // Precharging an already closed bank is legal (no-op); only tRAS
          // on a genuinely open row is checked.
          if (open_bank[ba] && ((mcyc - last_act[ba]) < cfg_tras))
            note_violation("PRE_BEFORE_tRAS");
          open_bank[ba] <= 1'b0;
          last_pre[ba]  <= mcyc;
          last_pre_any  <= mcyc;
        end else if (cmd_ref) begin
          ref_count <= ref_count + 1;
          if (open_bank != 4'd0)
            note_violation("REF_WHILE_OPEN");
          if ((mcyc - last_pre_any) < cfg_trp)
            note_violation("REF_BEFORE_tRP");
        end else begin
          note_violation("UNKNOWN_COMMAND");
        end

        if ((STALL_EVERY > 0) && ((accepts % STALL_EVERY) == 0))
          stall_cnt <= STALL_CYCLES[15:0];
      end
    end
  end
endmodule

// ---------------------------------------------------------------------------
// Top-level directed bench.
// ---------------------------------------------------------------------------
module tb_besm6_dram;
  localparam integer SRC_CPU = 0;
  localparam integer SRC_DMA = 1;

  localparam integer DEF_TRCD = 3;
  localparam integer DEF_TRAS = 8;
  localparam integer DEF_TRP  = 3;
  localparam integer DEF_TCAS = 2;

  logic        clk = 1'b0;
  logic        rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear_i;
  logic        csr_we_i;
  logic [3:0]  csr_addr_i;
  logic [15:0] csr_wdata_i;
  logic [15:0] csr_rdata_i;

  logic        cpu_req_i;
  logic        cpu_write_i;
  logic [14:0] cpu_addr_i;
  logic [47:0] cpu_wdata_i;
  logic        cpu_ready_i;
  logic [47:0] cpu_rdata_i;
  logic        cpu_error_i;

  logic        dma_req_i;
  logic        dma_write_i;
  logic [14:0] dma_addr_i;
  logic [47:0] dma_wdata_i;
  logic        dma_ready_i;
  logic [47:0] dma_rdata_i;
  logic        dma_error_i;

  logic        dram_cs_n;
  logic        dram_ras_n;
  logic        dram_cas_n;
  logic        dram_we_n;
  logic [1:0]  dram_ba;
  logic [13:0] dram_a;
  logic [47:0] dram_dq_o;
  logic [47:0] dram_dq_i;
  logic [5:0]  dram_dqm;
  logic        dram_rdy;

  logic        refresh_active_i;
  logic        refresh_pending_i;
  logic [7:0]  refresh_row_i;
  logic [15:0] refresh_count_i;
  logic [15:0] dma_starve_i;
  logic        dma_starved_i;

  // Model configuration mirrors whatever the bench programs into the CSR.
  integer m_trcd;
  integer m_tras;
  integer m_trp;
  integer m_tcas;

  integer viol_i;
  integer ref_i;
  integer act_i;
  integer rd_i;
  integer wr_i;
  integer pre_i;
  logic [3:0] open_i;
  integer last_act_i;

  besm6_dram_ctrl dut (
    .clk(clk), .rst(rst), .clear_i(clear_i),
    .csr_we_i(csr_we_i), .csr_addr_i(csr_addr_i),
    .csr_wdata_i(csr_wdata_i), .csr_rdata_o(csr_rdata_i),
    .cpu_req_i(cpu_req_i), .cpu_write_i(cpu_write_i),
    .cpu_addr_i(cpu_addr_i), .cpu_wdata_i(cpu_wdata_i),
    .cpu_ready_o(cpu_ready_i), .cpu_rdata_o(cpu_rdata_i),
    .cpu_error_o(cpu_error_i),
    .dma_req_i(dma_req_i), .dma_write_i(dma_write_i),
    .dma_addr_i(dma_addr_i), .dma_wdata_i(dma_wdata_i),
    .dma_ready_o(dma_ready_i), .dma_rdata_o(dma_rdata_i),
    .dma_error_o(dma_error_i),
    .cs_n(dram_cs_n), .ras_n(dram_ras_n), .cas_n(dram_cas_n),
    .we_n(dram_we_n), .ba(dram_ba), .a(dram_a),
    .dq_o(dram_dq_o), .dq_i(dram_dq_i), .dqm(dram_dqm),
    .rdy_i(dram_rdy),
    .refresh_active_o(refresh_active_i),
    .refresh_pending_o(refresh_pending_i),
    .refresh_row_o(refresh_row_i),
    .refresh_count_o(refresh_count_i),
    .dma_starve_o(dma_starve_i),
    .dma_starved_o(dma_starved_i)
  );

  besm6_dram_model #(
    .STALL_EVERY(5), .STALL_CYCLES(2)
  ) u_model (
    .clk(clk), .rst(rst),
    .cfg_trcd(m_trcd), .cfg_tras(m_tras),
    .cfg_trp(m_trp), .cfg_tcas(m_tcas),
    .cs_n(dram_cs_n), .ras_n(dram_ras_n), .cas_n(dram_cas_n),
    .we_n(dram_we_n), .ba(dram_ba), .a(dram_a),
    .dq_o(dram_dq_o), .dq_i(dram_dq_i), .dqm(dram_dqm),
    .rdy_o(dram_rdy),
    .viol_count(viol_i), .ref_count(ref_i),
    .act_count(act_i), .rd_count(rd_i), .wr_count(wr_i),
    .pre_count(pre_i), .bank_open_o(open_i),
    .last_act_cycle_o(last_act_i)
  );

  // ---------------------------------------------------------------------
  // Intentionally abused checker instance: direct pins, no controller.
  // ---------------------------------------------------------------------
  logic        bad_cs_n;
  logic        bad_ras_n;
  logic        bad_cas_n;
  logic        bad_we_n;
  logic [1:0]  bad_ba;
  logic [13:0] bad_a;
  logic [47:0] bad_dq_o;
  logic [47:0] bad_dq_i;
  logic [5:0]  bad_dqm;
  logic        bad_rdy;
  integer      bad_viol;
  integer      bad_ref;
  integer      bad_act;
  integer      bad_rd;
  integer      bad_wr;
  integer      bad_pre;
  logic [3:0]  bad_open;
  integer      bad_last_act;
  integer      bad_trcd;
  integer      bad_tras;
  integer      bad_trp;
  integer      bad_tcas;

  besm6_dram_model #(
    .STALL_EVERY(0), .STALL_CYCLES(0), .BAD_LABEL(1)
  ) u_bad_model (
    .clk(clk), .rst(rst),
    .cfg_trcd(bad_trcd), .cfg_tras(bad_tras),
    .cfg_trp(bad_trp), .cfg_tcas(bad_tcas),
    .cs_n(bad_cs_n), .ras_n(bad_ras_n), .cas_n(bad_cas_n),
    .we_n(bad_we_n), .ba(bad_ba), .a(bad_a),
    .dq_o(bad_dq_o), .dq_i(bad_dq_i), .dqm(bad_dqm),
    .rdy_o(bad_rdy),
    .viol_count(bad_viol), .ref_count(bad_ref),
    .act_count(bad_act), .rd_count(bad_rd),
    .wr_count(bad_wr), .pre_count(bad_pre),
    .bank_open_o(bad_open), .last_act_cycle_o(bad_last_act)
  );

  integer errors = 0;
  integer checks = 0;
  integer first_src;
  integer refresh_cycles = 0;
  integer max_starve = 0;

  always @(posedge clk) begin
    if (refresh_active_i)
      refresh_cycles = refresh_cycles + 1;
    if (dma_starve_i > max_starve)
      max_starve = dma_starve_i;
  end

  task automatic check(input string label, input logic cond);
    begin
      checks = checks + 1;
      if (!cond) begin
        errors = errors + 1;
        $display("FAIL %s", label);
      end
    end
  endtask

  task automatic check48(input string label, input logic [47:0] got,
                         input logic [47:0] exp);
    begin
      checks = checks + 1;
      if (got !== exp) begin
        errors = errors + 1;
        $display("FAIL %s got=%012h exp=%012h", label, got, exp);
      end
    end
  endtask

  task automatic csr_write(input [3:0] addr, input [15:0] data);
    begin
      @(negedge clk);
      csr_we_i    = 1'b1;
      csr_addr_i  = addr;
      csr_wdata_i = data;
      @(posedge clk); #1;
      @(negedge clk);
      csr_we_i    = 1'b0;
      csr_addr_i  = 4'd0;
      csr_wdata_i = 16'd0;
    end
  endtask

  task automatic drive_req(input int src, input logic wr,
                           input [14:0] addr, input [47:0] data);
    begin
      if (src == SRC_CPU) begin
        cpu_req_i   = 1'b1;
        cpu_write_i = wr;
        cpu_addr_i  = addr;
        cpu_wdata_i = data;
      end else begin
        dma_req_i   = 1'b1;
        dma_write_i = wr;
        dma_addr_i  = addr;
        dma_wdata_i = data;
      end
    end
  endtask

  task automatic release_req(input int src);
    begin
      if (src == SRC_CPU)
        cpu_req_i = 1'b0;
      else
        dma_req_i = 1'b0;
    end
  endtask

  task automatic do_write(input int src, input [14:0] addr,
                          input [47:0] data);
    logic [47:0] got;
    logic        err;
    logic        done;
    begin
      @(negedge clk);
      drive_req(src, 1'b1, addr, data);
      got  = 48'd0;
      err  = 1'b0;
      done = 1'b0;
      @(posedge clk); #1;
      while (!done) begin
        if (src == SRC_CPU) begin
          if (cpu_ready_i) begin
            got  = cpu_rdata_i;
            err  = cpu_error_i;
            done = 1'b1;
          end
        end else begin
          if (dma_ready_i) begin
            got  = dma_rdata_i;
            err  = dma_error_i;
            done = 1'b1;
          end
        end
        if (!done) begin
          @(posedge clk); #1;
        end
      end
      checks = checks + 1;
      if (err) begin
        errors = errors + 1;
        $display("FAIL write_error src=%0d addr=%04h", src, addr);
      end
      if (got !== 48'd0) begin
        errors = errors + 1;
        $display("FAIL write_rdata src=%0d addr=%04h got=%012h", src, addr, got);
      end
      if (first_src < 0)
        first_src = src;
      @(negedge clk);
      release_req(src);
    end
  endtask

  task automatic do_read(input int src, input [14:0] addr,
                         input [47:0] exp);
    logic [47:0] got;
    logic        err;
    logic        done;
    begin
      @(negedge clk);
      drive_req(src, 1'b0, addr, 48'd0);
      got  = 48'd0;
      err  = 1'b0;
      done = 1'b0;
      @(posedge clk); #1;
      while (!done) begin
        if (src == SRC_CPU) begin
          if (cpu_ready_i) begin
            got  = cpu_rdata_i;
            err  = cpu_error_i;
            done = 1'b1;
          end
        end else begin
          if (dma_ready_i) begin
            got  = dma_rdata_i;
            err  = dma_error_i;
            done = 1'b1;
          end
        end
        if (!done) begin
          @(posedge clk); #1;
        end
      end
      checks = checks + 1;
      if (err) begin
        errors = errors + 1;
        $display("FAIL read_error src=%0d addr=%04h", src, addr);
      end
      check48("read_data", got, exp);
      if (first_src < 0)
        first_src = src;
      @(negedge clk);
      release_req(src);
    end
  endtask

  task automatic bad_issue(input logic ras, input logic cas, input logic we,
                           input logic [1:0] bank, input logic [13:0] addr);
    begin
      @(negedge clk);
      bad_cs_n  = 1'b0;
      bad_ras_n = ras;
      bad_cas_n = cas;
      bad_we_n  = we;
      bad_ba    = bank;
      bad_a     = addr;
      @(posedge clk); #1;
      bad_cs_n = 1'b1;
      bad_ras_n = 1'b1;
      bad_cas_n = 1'b1;
      bad_we_n = 1'b1;
    end
  endtask

  initial begin
    clear_i     = 1'b0;
    csr_we_i    = 1'b0;
    csr_addr_i  = 4'd0;
    csr_wdata_i = 16'd0;

    cpu_req_i   = 1'b0;
    cpu_write_i = 1'b0;
    cpu_addr_i  = 15'd0;
    cpu_wdata_i = 48'd0;
    dma_req_i   = 1'b0;
    dma_write_i = 1'b0;
    dma_addr_i  = 15'd0;
    dma_wdata_i = 48'd0;

    m_trcd = DEF_TRCD;
    m_tras = DEF_TRAS;
    m_trp  = DEF_TRP;
    m_tcas = DEF_TCAS;

    bad_cs_n  = 1'b1;
    bad_ras_n = 1'b1;
    bad_cas_n = 1'b1;
    bad_we_n  = 1'b1;
    bad_ba    = 2'd0;
    bad_a     = 14'd0;
    bad_dq_o  = 48'd0;
    bad_dqm   = 6'd0;
    bad_trcd  = 4;
    bad_tras  = 10;
    bad_trp   = 4;
    bad_tcas  = 3;

    first_src = -1;

    repeat (4) @(posedge clk);
    rst = 1'b0;
    #1;

    // ---- Reset state -----------------------------------------------------
    check("reset_cs_n", dram_cs_n === 1'b1);
    check("reset_cpu_ready", cpu_ready_i === 1'b0);
    check("reset_dma_ready", dma_ready_i === 1'b0);
    check("reset_refresh", refresh_active_i === 1'b0);
    check("reset_ref_count", refresh_count_i === 16'd0);
    check("reset_starve", dma_starve_i === 16'd0);
    check("reset_open", open_i === 4'd0);

    // Program explicit timings through CSR and mirror them into the model.
    csr_write(4'h0, DEF_TRCD[15:0]);
    csr_write(4'h1, DEF_TRAS[15:0]);
    csr_write(4'h2, DEF_TRP[15:0]);
    csr_write(4'h3, DEF_TCAS[15:0]);
    csr_write(4'h5, 16'd0);            // refresh off for the basic tests
    csr_write(4'h6, 16'd100);          // strict CPU priority
    m_trcd = DEF_TRCD;
    m_tras = DEF_TRAS;
    m_trp  = DEF_TRP;
    m_tcas = DEF_TCAS;

    // CSR read-back of the programmed timing values.
    @(negedge clk);
    csr_addr_i = 4'h0; #1;
    check("csr_trcd", csr_rdata_i === DEF_TRCD[15:0]);
    csr_addr_i = 4'h3; #1;
    check("csr_tcas", csr_rdata_i === DEF_TCAS[15:0]);

    // ---- Row activate / column write / precharge, then read-back --------
    do_write(SRC_CPU, 15'h0000, 48'h1234_5678_9ABC);
    do_write(SRC_CPU, 15'h001F, 48'h0FED_CBA9_8765);
    do_write(SRC_CPU, 15'h0020, 48'h1111_2222_3333);
    do_write(SRC_CPU, 15'h2000, 48'h4444_5555_6666);
    do_write(SRC_CPU, 15'h6000, 48'h7777_8888_9999);

    do_read(SRC_CPU, 15'h0000, 48'h1234_5678_9ABC);
    do_read(SRC_CPU, 15'h001F, 48'h0FED_CBA9_8765);
    do_read(SRC_CPU, 15'h0020, 48'h1111_2222_3333);
    do_read(SRC_CPU, 15'h2000, 48'h4444_5555_6666);
    do_read(SRC_CPU, 15'h6000, 48'h7777_8888_9999);

    check("basic_act_count", act_i == 10);
    check("basic_pre_count", pre_i == 10);
    check("basic_wr_count", wr_i == 5);
    check("basic_rd_count", rd_i == 5);
    check("basic_no_viol", viol_i == 0);
    check("basic_all_closed", open_i == 4'd0);

    // ---- Refresh injection ----------------------------------------------
    do_write(SRC_CPU, 15'h0040, 48'hA5A5_5A5A_00FF);
    refresh_cycles = 0;
    csr_write(4'h4, 16'd4);            // very short interval
    csr_write(4'h5, 16'd1);            // refresh on
    repeat (300) @(posedge clk);
    check("refresh_seen", refresh_cycles > 0);
    check("refresh_model_count", ref_i >= 8);
    check("refresh_multiple_of_bank", (ref_i % 4) == 0);
    check("refresh_ctrl_count", refresh_count_i == (ref_i / 4));
    check("refresh_row_advanced", refresh_row_i > 8'd0);
    check("refresh_no_viol", viol_i == 0);

    csr_write(4'h5, 16'd0);            // refresh off again
    // Let any already-pending refresh drain at a transaction boundary.
    while (refresh_pending_i)
      @(posedge clk);
    do_read(SRC_CPU, 15'h0040, 48'hA5A5_5A5A_00FF);
    check("refresh_data_retention", viol_i == 0);

    // ---- CPU vs DMA arbitration: baseline CPU priority -------------------
    csr_write(4'h6, 16'd100);
    first_src = -1;
    max_starve = 0;
    fork
      do_write(SRC_CPU, 15'h0080, 48'hC0C0_1111_2222);
      do_write(SRC_DMA, 15'h00A0, 48'hD0D0_3333_4444);
    join
    check("arb_cpu_first", first_src == SRC_CPU);
    check("arb_starve_counted", max_starve > 0);
    do_read(SRC_CPU, 15'h0080, 48'hC0C0_1111_2222);
    do_read(SRC_DMA, 15'h00A0, 48'hD0D0_3333_4444);

    // ---- DMA starvation promotion ---------------------------------------
    csr_write(4'h6, 16'd0);            // promote DMA immediately
    check("dma_promoted_flag", dma_starved_i === 1'b1);
    first_src = -1;
    fork
      do_write(SRC_CPU, 15'h00C0, 48'hE0E0_5555_6666);
      do_write(SRC_DMA, 15'h00E0, 48'hF0F0_7777_8888);
    join
    check("arb_dma_first", first_src == SRC_DMA);
    do_read(SRC_CPU, 15'h00C0, 48'hE0E0_5555_6666);
    do_read(SRC_DMA, 15'h00E0, 48'hF0F0_7777_8888);

    csr_write(4'h6, 16'd100);
    check("arb_no_viol", viol_i == 0);

    // ---- Intentionally illegal sequence must be detected ----------------
    bad_issue(1'b0, 1'b1, 1'b1, 2'd1, 14'h0010);  // ACT bank1
    bad_issue(1'b1, 1'b0, 1'b1, 2'd1, 14'h0001);  // RD one cycle later, tRCD
    bad_issue(1'b1, 1'b0, 1'b1, 2'd1, 14'h0002);  // second RD, tCAS spacing
    bad_issue(1'b0, 1'b0, 1'b1, 2'd1, 14'h0010);  // REF while row still open
    bad_issue(1'b0, 1'b1, 1'b0, 2'd1, 14'h0000);  // PRE too early, tRAS
    bad_issue(1'b0, 1'b0, 1'b1, 2'd1, 14'h0010);  // REF right after PRE, tRP
    check("violation_detected", bad_viol >= 5);
    $display("DRAM_BAD_CHECKS violations=%0d", bad_viol);
    check("final_no_viol", viol_i == 0);
    check("final_all_closed", open_i == 4'd0);

    // ---- Final report ----------------------------------------------------
    if (errors == 0)
      $display("TB_BESM6_DRAM PASS checks=%0d refresh=%0d act=%0d rd=%0d wr=%0d pre=%0d",
               checks, refresh_count_i, act_i, rd_i, wr_i, pre_i);
    else
      $display("TB_BESM6_DRAM FAIL errors=%0d checks=%0d", errors, checks);
    $finish;
  end
endmodule

`endif  // TB_BESM6_DRAM_SV
