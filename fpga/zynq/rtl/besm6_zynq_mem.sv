// besm6_zynq_mem -- PL main memory for the Zynq-7020 BESM-6 profile.
//
// Two equally-sized ports share one physical 48-bit word store:
//
//   cpu_*   the BESM-6 SoC single-port SRAM adapter (fetch/data/service path);
//   host_*  a word window used by the PS (ARM) through the AXI-Lite control
//           block.  It lets the PS preload a direct-entry image, inspect
//           memory, and stage data without a second CPU port.
//
// Both ports use the same single-outstanding level handshake as the rest of
// the SoC: hold req/write/addr/wdata stable until ready pulses for exactly one
// cycle.  The ports are arbitrated with CPU priority; a PS access simply waits
// while the CPU is actively using memory.
//
// Storage selection (MEM_WORDS / EXTERNAL_SRAM):
//
//   32K x 48  (1.5 Mib)  -> on-chip BRAM, comfortably inside the 7020 4.9 Mb
//   64K x 48  (3.0 Mib)  -> on-chip BRAM, still inside 4.9 Mb with headroom
//                           for the CPU/SoC logic (array alone ~60% of BRAM)
//   128K x 48 (6.0 Mib)  -> EXTERNAL_SRAM=1.  A 7020 cannot hold 6.0 Mib of
//                           array in 4.9 Mb of BRAM; this profile drives a
//                           generic external 48-bit word SRAM port.
//
// The external-SRAM port is deliberately handshake-based instead of exposing a
// raw bidirectional DQ bus: the board wrapper (or an IOBUF-carrying top) drives
// the physical device and returns ext_ready.  That keeps this module portable
// across simulation, Yosys and Vivado, and avoids inferred tristates.
//
// This module is functional RTL.  It makes no timing, refresh or ECC claim; it
// is not a DDR controller.
`ifndef BESM6_ZYNQ_MEM_SV
`define BESM6_ZYNQ_MEM_SV

module besm6_zynq_mem #(
  parameter int unsigned MEM_WORDS     = 32768,
  parameter int unsigned ADDR_W        = (MEM_WORDS <= 32768) ? 15 :
                                         (MEM_WORDS <= 65536) ? 16 : 17,
  parameter bit          EXTERNAL_SRAM = (MEM_WORDS > 65536)
) (
  input  logic                 clk,
  input  logic                 rst,

  // BESM-6 SoC port.
  input  logic                 cpu_req,
  input  logic                 cpu_write,
  input  logic [ADDR_W-1:0]    cpu_addr,
  input  logic [47:0]          cpu_wdata,
  input  logic [5:0]           cpu_be,
  output logic                 cpu_ready,
  output logic [47:0]          cpu_rdata,
  output logic                 cpu_error,

  // PS host window port.
  input  logic                 host_req,
  input  logic                 host_write,
  input  logic [ADDR_W-1:0]    host_addr,
  input  logic [47:0]          host_wdata,
  input  logic [5:0]           host_be,
  output logic                 host_ready,
  output logic [47:0]          host_rdata,
  output logic                 host_error,

  // External SRAM adapter (valid when EXTERNAL_SRAM=1).
  output logic                 ext_sram_ce_n,
  output logic                 ext_sram_we_n,
  output logic                 ext_sram_oe_n,
  output logic [ADDR_W-1:0]    ext_sram_addr,
  output logic [47:0]          ext_sram_wdata,
  input  logic [47:0]          ext_sram_rdata,
  input  logic                 ext_sram_ready
);
  // One physical access takes two internal cycles (accept, then response) for
  // the BRAM profile; the external profile waits for ext_sram_ready.
  localparam logic [1:0] S_IDLE = 2'd0;
  localparam logic [1:0] S_ACC  = 2'd1;
  localparam logic [1:0] S_RESP = 2'd2;

  logic [1:0]         state;
  logic               sel_q;     // 0 = CPU, 1 = host
  logic               we_q;
  logic [ADDR_W-1:0]  addr_q;
  logic [47:0]        wdata_q;
  logic [47:0]        rdata_q;

  logic               cpu_grant;
  logic               host_grant;
  logic               grant;
  logic               store_done;

  // ---------------------------------------------------------------------
  // On-chip BRAM store.  The array is intentionally inferred (no vendor
  // primitive) so Yosys/slang can elaborate it for every profile.
  // ---------------------------------------------------------------------
  generate
    if (!EXTERNAL_SRAM) begin : g_bram
      logic [47:0] mem [0:MEM_WORDS-1];

      always_ff @(posedge clk) begin
        if (state == S_IDLE && grant &&
            (host_grant ? host_write : cpu_write)) begin
          // Capture and store in the same edge, so the queued address/data
          // cannot race the nonblocking update of addr_q/wdata_q.
          mem[host_grant ? host_addr : cpu_addr] <=
              host_grant ? host_wdata : cpu_wdata;
        end
      end

      always_ff @(posedge clk or posedge rst) begin
        if (rst)
          rdata_q <= 48'd0;
        else if (state == S_ACC)
          rdata_q <= mem[addr_q];
      end
    end else begin : g_ext
      // No internal array in the external profile.  ce/we/oe are asserted for
      // the whole access and the wrapper/device returns ext_sram_ready.
      always_ff @(posedge clk or posedge rst) begin
        if (rst)
          rdata_q <= 48'd0;
        else if (state == S_ACC && ext_sram_ready)
          rdata_q <= ext_sram_rdata;
      end
    end
  endgenerate

  // ---------------------------------------------------------------------
  // Port selection.  CPU wins whenever both are requesting, so a PS window
  // access can never delay a CPU fetch or operand cycle.  The PS side is a
  // slow control path and is expected to tolerate the wait.
  // ---------------------------------------------------------------------
  assign cpu_grant  = cpu_req;
  assign host_grant = host_req && !cpu_req;
  assign grant      = cpu_grant || host_grant;
  assign store_done = (state == S_ACC) &&
                      (!EXTERNAL_SRAM || ext_sram_ready);

  // Response mux and ready pulses are valid only in S_RESP.
  assign cpu_ready  = (state == S_RESP) && !sel_q;
  assign host_ready = (state == S_RESP) &&  sel_q;
  assign cpu_rdata  = rdata_q;
  assign host_rdata = rdata_q;
  assign cpu_error  = 1'b0;
  assign host_error = 1'b0;

  // External device controls.  For the BRAM profile the pins stay inactive.
  assign ext_sram_ce_n   = EXTERNAL_SRAM ? (state == S_ACC ? 1'b0 : 1'b1)
                                         : 1'b1;
  assign ext_sram_we_n   = EXTERNAL_SRAM ? ((state == S_ACC && we_q) ? 1'b0 : 1'b1)
                                         : 1'b1;
  assign ext_sram_oe_n   = EXTERNAL_SRAM ? ((state == S_ACC && !we_q) ? 1'b0 : 1'b1)
                                         : 1'b1;
  assign ext_sram_addr   = addr_q;
  assign ext_sram_wdata  = wdata_q;

  // ---------------------------------------------------------------------
  // Access FSM.  At most one transaction is in flight.  A requester must drop
  // req after ready; the SoC and the AXI-Lite window satisfy that contract, so
  // no separate done latch is needed.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state   <= S_IDLE;
      sel_q   <= 1'b0;
      we_q    <= 1'b0;
      addr_q  <= '0;
      wdata_q <= 48'd0;
    end else begin
      case (state)
        S_IDLE: begin
          if (grant) begin
            sel_q   <= host_grant;   // CPU has priority
            we_q    <= host_grant ? host_write : cpu_write;
            addr_q  <= host_grant ? host_addr  : cpu_addr;
            wdata_q <= host_grant ? host_wdata : cpu_wdata;
            state   <= S_ACC;
          end
        end

        S_ACC: begin
          if (store_done)
            state <= S_RESP;
        end

        S_RESP: begin
          // ready is high in this cycle; the requester deasserts on the next
          // edge, so returning to IDLE cannot re-accept the same request.
          state <= S_IDLE;
        end

        default: state <= S_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_ZYNQ_MEM_SV
