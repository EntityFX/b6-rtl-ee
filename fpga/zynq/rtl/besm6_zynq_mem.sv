// besm6_zynq_mem -- Zynq PL main-memory wrapper around the shared BESM-6
// memory backends.
//
// The shared layer provides the actual storage:
//   * besm6_mem_bsram    -- inferred 48-bit block RAM for 32K/64K words;
//   * besm6_mem_extsram  -- external 48-bit word SRAM adapter for 128K words.
//
// This file adds only what is Zynq-specific: a second word port for the PS
// (ARM) main-memory window.  The SoC's single-port SRAM adapter is the other
// port.  A small arbiter selects one request at a time (CPU priority plus a
// PS starvation escape) and forwards it to the shared backend; the shared
// backend's one-cycle ready/rdata/error response is routed back to the
// selected port.
//
// The shared backends are single-outstanding: the selected requester must hold
// req/addr/wdata stable until ready pulses.  Both the SoC memory controller
// and the AXI window follow that contract.
//
// Memory profile note (7020):
//   32K x 48 = 1.5 Mb -> BRAM
//   64K x 48 = 3.0 Mb -> BRAM (about 61% of the 4.9 Mb budget; the rest of the
//                        SoC must still fit, so this is a resource warning,
//                        not a fit claim)
//   128K x 48 = 6.29 Mb -> EXTERNAL_SRAM=1.  It cannot fit in 7020 BRAM.
`ifndef BESM6_ZYNQ_MEM_SV
`define BESM6_ZYNQ_MEM_SV

module besm6_zynq_mem #(
  parameter int unsigned MEM_WORDS     = 32768,
  parameter int unsigned PHYS_ADDR_W   = 15,
  parameter bit          EXTERNAL_SRAM = (MEM_WORDS > 65536)
) (
  input  logic                       clk,
  input  logic                       rst,

  // BESM-6 SoC port.
  input  logic                       cpu_req,
  input  logic                       cpu_write,
  input  logic [PHYS_ADDR_W-1:0]     cpu_addr,
  input  logic [47:0]                cpu_wdata,
  input  logic [5:0]                 cpu_be,
  output logic                       cpu_ready,
  output logic [47:0]                cpu_rdata,
  output logic                       cpu_error,

  // PS host window port.
  input  logic                       host_req,
  input  logic                       host_write,
  input  logic [PHYS_ADDR_W-1:0]     host_addr,
  input  logic [47:0]                host_wdata,
  input  logic [5:0]                 host_be,
  output logic                       host_ready,
  output logic [47:0]                host_rdata,
  output logic                       host_error,

  // External SRAM pins (shared besm6_mem_extsram pin set).
  output logic [PHYS_ADDR_W-1:0]     ext_sram_addr,
  output logic [47:0]                ext_sram_dq_o,
  input  logic [47:0]                ext_sram_dq_i,
  output logic                       ext_sram_dq_oe,
  output logic [5:0]                 ext_sram_be_n,
  output logic                       ext_sram_cs_n,
  output logic                       ext_sram_oe_n,
  output logic                       ext_sram_we_n
);
  // Backend interface.
  logic                 be_req;
  logic                 be_write;
  logic [PHYS_ADDR_W-1:0] be_addr;
  logic [47:0]          be_wdata;
  logic                 be_ready;
  logic [47:0]          be_rdata;
  logic                 be_error;

  // Arbiter state.
  logic                 active_q;   // backend access in flight
  logic                 sel_q;      // 0 = CPU, 1 = host
  logic [7:0]           host_age_q;
  logic                 host_starved;
  logic                 sel;
  logic                 grant;

  assign host_starved = (host_age_q >= 8'd32);
  assign sel   = (cpu_req && !host_starved) ? 1'b0 : 1'b1;
  assign grant = cpu_req | host_req;

  // Forward only the selected request, and only in the accept cycle.  The
  // shared backends register the access at that edge and raise ready the next
  // cycle, so holding be_req for the whole transaction is unnecessary and
  // would make the external adapter restart.
  assign be_req   = grant && !active_q;
  assign be_write = (sel == 1'b0) ? cpu_write : host_write;
  assign be_addr  = (sel == 1'b0) ? cpu_addr  : host_addr;
  assign be_wdata = (sel == 1'b0) ? cpu_wdata : host_wdata;

  // Completion is routed to the port that owns the in-flight access.
  assign cpu_ready  = active_q && !sel_q && be_ready;
  assign host_ready = active_q &&  sel_q && be_ready;
  assign cpu_rdata  = be_rdata;
  assign host_rdata = be_rdata;
  assign cpu_error  = active_q && !sel_q && be_error;
  assign host_error = active_q &&  sel_q && be_error;

  // ---------------------------------------------------------------------
  // Shared storage backend.
  // ---------------------------------------------------------------------
  generate
    if (!EXTERNAL_SRAM) begin : g_bsram
      besm6_mem_bsram #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_store (
        .clk(clk),
        .rst(rst),
        .req_i(be_req),
        .write_i(be_write),
        .addr_i(be_addr),
        .wdata_i(be_wdata),
        .ready_o(be_ready),
        .rdata_o(be_rdata),
        .error_o(be_error)
      );

      // External pins idle in the BRAM profile.
      assign ext_sram_addr  = '0;
      assign ext_sram_dq_o  = 48'd0;
      assign ext_sram_dq_oe = 1'b0;
      assign ext_sram_be_n  = 6'h3F;
      assign ext_sram_cs_n  = 1'b1;
      assign ext_sram_oe_n  = 1'b1;
      assign ext_sram_we_n  = 1'b1;
    end else begin : g_extsram
      besm6_mem_extsram #(
        .WORDS(MEM_WORDS),
        .ADDR_W(PHYS_ADDR_W)
      ) u_store (
        .clk(clk),
        .rst(rst),
        .req_i(be_req),
        .write_i(be_write),
        .addr_i(be_addr),
        .wdata_i(be_wdata),
        .ready_o(be_ready),
        .rdata_o(be_rdata),
        .error_o(be_error),
        .sram_addr_o(ext_sram_addr),
        .sram_dq_o(ext_sram_dq_o),
        .sram_dq_i(ext_sram_dq_i),
        .sram_dq_oe_o(ext_sram_dq_oe),
        .sram_be_n_o(ext_sram_be_n),
        .sram_cs_n_o(ext_sram_cs_n),
        .sram_oe_n_o(ext_sram_oe_n),
        .sram_we_n_o(ext_sram_we_n)
      );
    end
  endgenerate

  // ---------------------------------------------------------------------
  // Arbiter state and PS starvation age.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      active_q   <= 1'b0;
      sel_q      <= 1'b0;
      host_age_q <= 8'd0;
    end else begin
      if (!active_q && grant) begin
        active_q <= 1'b1;
        sel_q    <= sel;
      end else if (active_q && be_ready) begin
        active_q <= 1'b0;
      end

      if (!host_req)
        host_age_q <= 8'd0;
      else if (!active_q && grant && (sel == 1'b1))
        host_age_q <= 8'd0;
      else if (host_age_q != 8'hFF)
        host_age_q <= host_age_q + 8'd1;
    end
  end
endmodule

`endif  // BESM6_ZYNQ_MEM_SV
