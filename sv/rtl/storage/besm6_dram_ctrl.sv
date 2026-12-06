// Self-contained DRAM controller for the BESM-6 SoC split.
//
// The block owns one 48-bit DRAM data path with an explicit RAS/CAS command
// interface (cs_n/ras_n/cas_n/we_n/ba/a/dq/dqm).  It is deliberately generic:
// an abstract or SRAM-like device may accept a command whenever rdy_i is high.
// While rdy_i is low the controller holds the current command and address
// stable, so a slow device can insert wait states without losing a command.
//
// Row policy is closed-row: every system transaction is
//   IDLE -> ACTIVATE -> tRCD -> COLUMN rd/wr -> (tRAS from ACT) -> PRECHARGE
//        -> tRP -> IDLE
// so a row activate, a column access and a precharge are always visible on the
// pins.  System address map: ba = addr[14:13], row = addr[12:5] (A[7:0]),
// column = addr[4:0] (A[4:0]).  Reads sample dq_i exactly tCAS cycles after the
// read command is accepted.  The abstract testbench model drives read data from
// a tCAS-deep pipeline, therefore capturing too early returns stale data.
//
// Timing (tRCD/tRAS/tRP/tCAS), the refresh interval, refresh enable and the
// DMA starvation limit are parameters that also load CSR registers at reset.
// Software may rewrite them through csr_we_i/csr_addr_i/csr_wdata_i:
//   0x0 tRCD          0x1 tRAS          0x2 tRP           0x3 tCAS
//   0x4 refresh int.  0x5 refresh enable 0x6 DMA starve limit
//   0x7 status read: {11'b0, ref_bank, refresh_active, refresh_pending, dma_starved}
//   0x8 refresh_count 0x9 refresh_row   0xA dma_starve
// A zero timing value is clamped to one so a bad CSR write cannot deadlock the
// sequencer.
//
// Arbitration has two system requesters plus refresh.  The baseline priority is
// fixed: refresh > CPU > DMA.  A starvation counter observes how long DMA has
// been waiting; once it reaches the configured limit DMA is promoted above CPU
// for the next transaction (refresh still wins).  Set the limit to 0 for a
// "promote immediately" test and to a large value for strict fixed priority.
// Only one transaction is outstanding on either system port at a time.
//
// Refresh is a CBR-style burst: four REF commands, one per bank, covering one
// row.  refresh_row advances after the fourth bank, refresh_count counts
// completed row refreshes.  Refresh is only started from IDLE, i.e. at a
// transaction boundary, never in the middle of a column burst.
//
// Reset is asynchronous and defines every state element.  There is no initial
// block and no $readmemh.  Soft clear_i aborts the current transaction, clears
// the refresh/starvation bookkeeping and then performs a quiesce sequence
// (wait tRAS, precharge all four banks, wait tRP) before returning to IDLE, so
// a mid-transaction clear cannot leave a row open.  CSR configuration is kept,
// which lets a supervisor restart the memory system without losing programmed
// timings.
`ifndef BESM6_DRAM_CTRL_SV
`define BESM6_DRAM_CTRL_SV

module besm6_dram_ctrl #(
  parameter integer T_RCD            = 3,
  parameter integer T_RAS            = 8,
  parameter integer T_RP             = 3,
  parameter integer T_CAS            = 2,
  parameter integer REFRESH_INTERVAL = 128,
  parameter integer REFRESH_ENABLE   = 1,
  parameter integer STARVE_LIMIT     = 16,
  parameter integer RDY_TIMEOUT      = 1024
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // CSR timing / refresh / arbitration configuration.
  input  logic        csr_we_i,
  input  logic [3:0]  csr_addr_i,
  input  logic [15:0] csr_wdata_i,
  output logic [15:0] csr_rdata_o,

  // CPU system port (single outstanding).
  input  logic        cpu_req_i,
  input  logic        cpu_write_i,
  input  logic [14:0] cpu_addr_i,
  input  logic [47:0] cpu_wdata_i,
  output logic        cpu_ready_o,
  output logic [47:0] cpu_rdata_o,
  output logic        cpu_error_o,

  // DMA system port (single outstanding).
  input  logic        dma_req_i,
  input  logic        dma_write_i,
  input  logic [14:0] dma_addr_i,
  input  logic [47:0] dma_wdata_i,
  output logic        dma_ready_o,
  output logic [47:0] dma_rdata_o,
  output logic        dma_error_o,

  // DRAM command/data interface.
  output logic        cs_n,
  output logic        ras_n,
  output logic        cas_n,
  output logic        we_n,
  output logic [1:0]  ba,
  output logic [13:0] a,
  output logic [47:0] dq_o,
  input  logic [47:0] dq_i,
  output logic [5:0]  dqm,
  input  logic        rdy_i,

  // Observability / refresh bookkeeping.
  output logic        refresh_active_o,
  output logic        refresh_pending_o,
  output logic [7:0]  refresh_row_o,
  output logic [15:0] refresh_count_o,
  output logic [15:0] dma_starve_o,
  output logic        dma_starved_o
);
  // ---------------------------------------------------------------------
  // Sequencer states.
  // ---------------------------------------------------------------------
  localparam logic [3:0] S_IDLE     = 4'd0;
  localparam logic [3:0] S_ACT      = 4'd1;
  localparam logic [3:0] S_WAIT_RCD = 4'd2;
  localparam logic [3:0] S_COL_RD   = 4'd3;
  localparam logic [3:0] S_COL_WR   = 4'd4;
  localparam logic [3:0] S_WAIT_CAS = 4'd5;
  localparam logic [3:0] S_WAIT_RAS = 4'd6;
  localparam logic [3:0] S_PRE      = 4'd7;
  localparam logic [3:0] S_WAIT_RP  = 4'd8;
  localparam logic [3:0] S_REF      = 4'd9;
  localparam logic [3:0] S_CLR_WAIT = 4'd10;
  localparam logic [3:0] S_CLR_PRE  = 4'd11;

  // Reset values for the CSR-backed configuration, clamped to a legal minimum.
  localparam logic [15:0] DEF_TRCD = (T_RCD < 1) ? 16'd1 : T_RCD;
  localparam logic [15:0] DEF_TRAS = (T_RAS < 1) ? 16'd1 : T_RAS;
  localparam logic [15:0] DEF_TRP  = (T_RP  < 1) ? 16'd1 : T_RP;
  localparam logic [15:0] DEF_TCAS = (T_CAS < 1) ? 16'd1 : T_CAS;
  localparam logic [15:0] DEF_RINT = (REFRESH_INTERVAL < 1) ? 16'd1
                                                             : REFRESH_INTERVAL;
  localparam logic [15:0] DEF_SLIM = STARVE_LIMIT;
  localparam logic        DEF_REN  = (REFRESH_ENABLE != 0);
  localparam logic [15:0] TIMEOUT  = (RDY_TIMEOUT < 1) ? 16'd1 : RDY_TIMEOUT;

  logic [3:0]  state;
  logic [31:0] cyc;
  logic [31:0] act_mark;

  // Configuration registers.
  logic [15:0] cfg_trcd;
  logic [15:0] cfg_tras;
  logic [15:0] cfg_trp;
  logic [15:0] cfg_tcas;
  logic [15:0] cfg_ref_interval;
  logic        cfg_ref_enable;
  logic [15:0] cfg_starve_limit;

  // Latched transaction.
  logic        txn_active;
  logic        cur_is_dma;
  logic        cur_write;
  logic [1:0]  cur_ba;
  logic [7:0]  cur_row;
  logic [4:0]  cur_col;
  logic [47:0] cur_wdata;
  logic [47:0] latched_rdata;

  // Sequencer counters.
  logic [15:0] rcd_cnt;
  logic [15:0] cas_cnt;
  logic [15:0] rp_cnt;
  logic [15:0] rdy_wait;

  // Refresh and arbitration bookkeeping.
  logic [15:0] refresh_timer;
  logic        refresh_pending;
  logic [1:0]  ref_bank;
  logic [1:0]  clear_bank;
  logic [7:0]  refresh_row;
  logic [15:0] refresh_count;
  logic [15:0] dma_starve;
  logic [3:0]  bank_open;

  // ---------------------------------------------------------------------
  // CSR read multiplexer (status is live, configuration echoes back).
  // ---------------------------------------------------------------------
  always_comb begin
    case (csr_addr_i)
      4'h0:    csr_rdata_o = cfg_trcd;
      4'h1:    csr_rdata_o = cfg_tras;
      4'h2:    csr_rdata_o = cfg_trp;
      4'h3:    csr_rdata_o = cfg_tcas;
      4'h4:    csr_rdata_o = cfg_ref_interval;
      4'h5:    csr_rdata_o = {15'd0, cfg_ref_enable};
      4'h6:    csr_rdata_o = cfg_starve_limit;
      4'h7:    csr_rdata_o = {11'd0, ref_bank, refresh_active_o,
                              refresh_pending, dma_starved_o};
      4'h8:    csr_rdata_o = refresh_count;
      4'h9:    csr_rdata_o = {8'd0, refresh_row};
      4'hA:    csr_rdata_o = dma_starve;
      default: csr_rdata_o = 16'd0;
    endcase
  end

  // ---------------------------------------------------------------------
  // CSR write port.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      cfg_trcd         <= DEF_TRCD;
      cfg_tras         <= DEF_TRAS;
      cfg_trp          <= DEF_TRP;
      cfg_tcas         <= DEF_TCAS;
      cfg_ref_interval <= DEF_RINT;
      cfg_ref_enable   <= DEF_REN;
      cfg_starve_limit <= DEF_SLIM;
    end else if (csr_we_i && !clear_i) begin
      case (csr_addr_i)
        4'h0: cfg_trcd         <= (csr_wdata_i == 16'd0) ? 16'd1
                                                         : csr_wdata_i;
        4'h1: cfg_tras         <= (csr_wdata_i == 16'd0) ? 16'd1
                                                         : csr_wdata_i;
        4'h2: cfg_trp          <= (csr_wdata_i == 16'd0) ? 16'd1
                                                         : csr_wdata_i;
        4'h3: cfg_tcas         <= (csr_wdata_i == 16'd0) ? 16'd1
                                                         : csr_wdata_i;
        4'h4: cfg_ref_interval <= (csr_wdata_i == 16'd0) ? 16'd1
                                                         : csr_wdata_i;
        4'h5: cfg_ref_enable   <= csr_wdata_i[0];
        4'h6: cfg_starve_limit <= csr_wdata_i;
        default: ; // read-only / reserved
      endcase
    end
  end

  // ---------------------------------------------------------------------
  // Arbitration.  Baseline fixed priority is refresh > CPU > DMA.  DMA is
  // promoted once its starvation counter reaches the configured limit.
  // ---------------------------------------------------------------------
  logic dma_promoted;
  logic pick_dma;
  logic pick_cpu;
  logic refresh_due;
  logic start_cpu;
  logic start_dma;

  assign dma_promoted  = (dma_starve >= cfg_starve_limit);
  assign pick_dma      = dma_req_i && (!cpu_req_i || dma_promoted);
  assign pick_cpu      = cpu_req_i && !pick_dma;
  assign refresh_due   = refresh_pending ||
                         (cfg_ref_enable &&
                          ((refresh_timer + 16'd1) >= cfg_ref_interval));
  assign start_cpu     = (state == S_IDLE) && !refresh_due && pick_cpu;
  assign start_dma     = (state == S_IDLE) && !refresh_due && pick_dma;

  assign refresh_active_o  = (state == S_REF);
  assign refresh_pending_o = refresh_pending;
  assign refresh_row_o     = refresh_row;
  assign refresh_count_o   = refresh_count;
  assign dma_starve_o      = dma_starve;
  assign dma_starved_o     = (dma_starve >= cfg_starve_limit);

  // ---------------------------------------------------------------------
  // Command decode.  cs_n is only asserted in the five command states; every
  // wait state drives a NOP so a stalled device never sees a repeated command.
  // ---------------------------------------------------------------------
  always_comb begin
    cs_n  = 1'b1;
    ras_n = 1'b1;
    cas_n = 1'b1;
    we_n  = 1'b1;
    ba    = cur_ba;
    a     = 14'd0;
    dq_o  = 48'd0;
    dqm   = 6'd0;

    case (state)
      S_ACT: begin
        cs_n  = 1'b0;
        ras_n = 1'b0;              // RAS low, CAS high, WE high = ACTIVATE
        cas_n = 1'b1;
        we_n  = 1'b1;
        ba    = cur_ba;
        a     = {6'd0, cur_row};
      end
      S_COL_RD: begin
        cs_n  = 1'b0;
        ras_n = 1'b1;              // RAS high, CAS low, WE high = READ
        cas_n = 1'b0;
        we_n  = 1'b1;
        ba    = cur_ba;
        a     = {9'd0, cur_col};
      end
      S_COL_WR: begin
        cs_n  = 1'b0;
        ras_n = 1'b1;              // RAS high, CAS low, WE low = WRITE
        cas_n = 1'b0;
        we_n  = 1'b0;
        ba    = cur_ba;
        a     = {9'd0, cur_col};
        dq_o  = cur_wdata;
        dqm   = 6'b000000;         // active-low byte mask: all bytes valid
      end
      S_PRE: begin
        cs_n  = 1'b0;
        ras_n = 1'b0;              // RAS low, CAS high, WE low = PRECHARGE
        cas_n = 1'b1;
        we_n  = 1'b0;
        ba    = cur_ba;
      end
      S_CLR_PRE: begin
        cs_n  = 1'b0;
        ras_n = 1'b0;              // recovery precharge after soft clear
        cas_n = 1'b1;
        we_n  = 1'b0;
        ba    = clear_bank;
      end
      S_REF: begin
        cs_n  = 1'b0;
        ras_n = 1'b0;              // RAS low, CAS low, WE high = REFRESH
        cas_n = 1'b0;
        we_n  = 1'b1;
        ba    = ref_bank;
        a     = {6'd0, refresh_row};
      end
      default: begin
        cs_n  = 1'b1;
        ras_n = 1'b1;
        cas_n = 1'b1;
        we_n  = 1'b1;
      end
    endcase
  end

  // ---------------------------------------------------------------------
  // Command wait / timeout.
  // ---------------------------------------------------------------------
  logic cmd_wait;
  logic rdy_timeout;

  assign cmd_wait = (state == S_ACT) || (state == S_COL_RD) ||
                    (state == S_COL_WR) || (state == S_PRE) ||
                    (state == S_REF) || (state == S_CLR_PRE);
  assign rdy_timeout = cmd_wait && !rdy_i && (rdy_wait >= (TIMEOUT - 16'd1));

  // ---------------------------------------------------------------------
  // Main sequencer, refresh timer and starvation counter.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state           <= S_IDLE;
      cyc             <= 32'd0;
      act_mark        <= 32'd0;
      txn_active      <= 1'b0;
      cur_is_dma      <= 1'b0;
      cur_write       <= 1'b0;
      cur_ba          <= 2'd0;
      cur_row         <= 8'd0;
      cur_col         <= 5'd0;
      cur_wdata       <= 48'd0;
      latched_rdata   <= 48'd0;
      rcd_cnt         <= 16'd0;
      cas_cnt         <= 16'd0;
      rp_cnt          <= 16'd0;
      rdy_wait        <= 16'd0;
      refresh_timer   <= 16'd0;
      refresh_pending <= 1'b0;
      ref_bank        <= 2'd0;
      clear_bank      <= 2'd0;
      refresh_row     <= 8'd0;
      refresh_count   <= 16'd0;
      dma_starve      <= 16'd0;
      bank_open       <= 4'd0;
      cpu_ready_o     <= 1'b0;
      cpu_rdata_o     <= 48'd0;
      cpu_error_o     <= 1'b0;
      dma_ready_o     <= 1'b0;
      dma_rdata_o     <= 48'd0;
      dma_error_o     <= 1'b0;
    end else if (clear_i) begin
      state           <= S_CLR_WAIT;
      clear_bank      <= 2'd0;
      txn_active      <= 1'b0;
      rdy_wait        <= 16'd0;
      rcd_cnt         <= 16'd0;
      cas_cnt         <= 16'd0;
      rp_cnt          <= 16'd0;
      refresh_timer   <= 16'd0;
      refresh_pending <= 1'b0;
      ref_bank        <= 2'd0;
      refresh_row     <= 8'd0;
      refresh_count   <= 16'd0;
      dma_starve      <= 16'd0;
      bank_open       <= 4'd0;
      cpu_ready_o     <= 1'b0;
      dma_ready_o     <= 1'b0;
      cpu_error_o     <= 1'b0;
      dma_error_o     <= 1'b0;
    end else begin
      cyc <= cyc + 32'd1;

      // Ready pulses are one cycle wide; defaults are overridden below.
      cpu_ready_o <= 1'b0;
      dma_ready_o <= 1'b0;
      cpu_error_o <= 1'b0;
      dma_error_o <= 1'b0;

      // Refresh interval timer.  It freezes while a refresh is already
      // pending so a long transaction cannot accumulate multiple requests.
      if (cfg_ref_enable && !refresh_pending) begin
        if ((refresh_timer + 16'd1) >= cfg_ref_interval) begin
          refresh_timer   <= 16'd0;
          refresh_pending <= 1'b1;
        end else begin
          refresh_timer <= refresh_timer + 16'd1;
        end
      end

      // DMA starvation counter: counts cycles DMA waits without being served
      // and resets on a DMA grant.  A DMA transaction that is already running
      // does not count against itself.
      if (start_dma)
        dma_starve <= 16'd0;
      else if (dma_req_i && !(txn_active && cur_is_dma) &&
               (dma_starve != 16'hFFFF))
        dma_starve <= dma_starve + 16'd1;

      // Command wait watchdog (rdy_i stuck low).
      if (cmd_wait && !rdy_i)
        rdy_wait <= rdy_wait + 16'd1;
      else
        rdy_wait <= 16'd0;

      if (rdy_timeout) begin
        // Abort the transaction and report an error to its owner.  The DRAM
        // state is unknown at this point, so the shadow open-bank map is
        // cleared and the next transaction starts with a fresh activate.
        // A timeout during a refresh burst has no system owner and only
        // aborts the refresh.
        state       <= S_IDLE;
        txn_active  <= 1'b0;
        bank_open   <= 4'd0;
        rdy_wait    <= 16'd0;
        if (txn_active) begin
          if (cur_is_dma) begin
            dma_ready_o <= 1'b1;
            dma_error_o <= 1'b1;
            dma_rdata_o <= 48'd0;
          end else begin
            cpu_ready_o <= 1'b1;
            cpu_error_o <= 1'b1;
            cpu_rdata_o <= 48'd0;
          end
        end
      end else begin
        case (state)
          S_IDLE: begin
            if (refresh_due) begin
              // Refresh has absolute priority at a transaction boundary.
              state         <= S_REF;
              ref_bank      <= 2'd0;
              refresh_timer <= 16'd0;
            end else if (start_cpu) begin
              cur_is_dma  <= 1'b0;
              cur_write   <= cpu_write_i;
              cur_ba      <= cpu_addr_i[14:13];
              cur_row     <= cpu_addr_i[12:5];
              cur_col     <= cpu_addr_i[4:0];
              cur_wdata   <= cpu_wdata_i;
              txn_active  <= 1'b1;
              rdy_wait    <= 16'd0;
              state       <= S_ACT;
            end else if (start_dma) begin
              cur_is_dma  <= 1'b1;
              cur_write   <= dma_write_i;
              cur_ba      <= dma_addr_i[14:13];
              cur_row     <= dma_addr_i[12:5];
              cur_col     <= dma_addr_i[4:0];
              cur_wdata   <= dma_wdata_i;
              txn_active  <= 1'b1;
              rdy_wait    <= 16'd0;
              state       <= S_ACT;
            end
          end

          S_ACT: begin
            if (rdy_i) begin
              act_mark             <= cyc;
              bank_open[cur_ba]    <= 1'b1;
              rdy_wait             <= 16'd0;
              if (cfg_trcd <= 16'd1) begin
                state <= cur_write ? S_COL_WR : S_COL_RD;
              end else begin
                rcd_cnt <= cfg_trcd - 16'd2;
                state   <= S_WAIT_RCD;
              end
            end
          end

          S_WAIT_RCD: begin
            if (rcd_cnt == 16'd0)
              state <= cur_write ? S_COL_WR : S_COL_RD;
            else
              rcd_cnt <= rcd_cnt - 16'd1;
          end

          S_COL_RD: begin
            if (rdy_i) begin
              cas_cnt  <= cfg_tcas - 16'd1;
              rdy_wait <= 16'd0;
              state    <= S_WAIT_CAS;
            end
          end

          S_WAIT_CAS: begin
            if (cas_cnt == 16'd0) begin
              latched_rdata <= dq_i;
              state         <= S_WAIT_RAS;
            end else begin
              cas_cnt <= cas_cnt - 16'd1;
            end
          end

          S_COL_WR: begin
            if (rdy_i) begin
              rdy_wait <= 16'd0;
              state    <= S_WAIT_RAS;
            end
          end

          S_WAIT_RAS: begin
            // PRE must be accepted no earlier than act_mark + tRAS.
            if ((cyc - act_mark) >= (cfg_tras - 32'd1))
              state <= S_PRE;
          end

          S_PRE: begin
            if (rdy_i) begin
              bank_open[cur_ba] <= 1'b0;
              rp_cnt            <= cfg_trp - 16'd1;
              rdy_wait          <= 16'd0;
              state             <= S_WAIT_RP;
              if (txn_active) begin
                txn_active <= 1'b0;
                if (cur_is_dma) begin
                  dma_ready_o <= 1'b1;
                  dma_rdata_o <= cur_write ? 48'd0 : latched_rdata;
                  dma_error_o <= 1'b0;
                end else begin
                  cpu_ready_o <= 1'b1;
                  cpu_rdata_o <= cur_write ? 48'd0 : latched_rdata;
                  cpu_error_o <= 1'b0;
                end
              end
            end
          end

          S_WAIT_RP: begin
            if (rp_cnt == 16'd0)
              state <= S_IDLE;
            else
              rp_cnt <= rp_cnt - 16'd1;
          end

          S_REF: begin
            if (rdy_i) begin
              rdy_wait <= 16'd0;
              if (ref_bank == 2'd3) begin
                ref_bank        <= 2'd0;
                refresh_row     <= refresh_row + 8'd1;
                refresh_count   <= refresh_count + 16'd1;
                refresh_pending <= 1'b0;
                refresh_timer   <= 16'd0;
                state           <= S_IDLE;
              end else begin
                ref_bank <= ref_bank + 2'd1;
              end
            end
          end

          S_CLR_WAIT: begin
            // Wait out tRAS so any row that was active before the soft clear
            // can be precharged legally.  act_mark is intentionally not reset
            // by clear_i.
            if ((cyc - act_mark) >= (cfg_tras - 32'd1))
              state <= S_CLR_PRE;
          end

          S_CLR_PRE: begin
            // Precharge every bank once.  Precharging an already closed bank
            // is a no-op on real parts, so this unconditionally quiesces the
            // device without relying on the shadow open-bank map.
            if (rdy_i) begin
              rdy_wait <= 16'd0;
              if (clear_bank == 2'd3) begin
                rp_cnt <= cfg_trp - 16'd1;
                state  <= S_WAIT_RP;
              end else begin
                clear_bank <= clear_bank + 2'd1;
              end
            end
          end

          default: state <= S_IDLE;
        endcase
      end
    end
  end
endmodule

`endif  // BESM6_DRAM_CTRL_SV
