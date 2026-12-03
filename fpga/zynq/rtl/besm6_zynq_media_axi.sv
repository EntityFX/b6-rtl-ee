// besm6_zynq_media_axi -- media backing-store bridge to the PS.
//
// The RTL media controller (`besm6_media`) already externalises its 48-bit
// word store through the single-outstanding `mem_rd_*` / `mem_wr_*` ports.
// In the Zynq profile the PS owns SD/FAT, so this bridge turns those word
// requests into AXI4-Lite transactions in PS address space, one 48-bit word
// per 64-bit beat:
//
//   byte address = {word_addr, 3'b000}
//   wstrb        = 8'h3F          (low six byte lanes carry the 48-bit word)
//
// The same master also serves a PS-side register window (MEDIA_ADDR /
// MEDIA_DATA in the control block), so the ARM can preload or dump media
// images without touching the CPU.
//
// AXI-Lite is deliberately used here because the project brief asks for a
// register/AXI-Lite PS interface.  On a real Zynq-7020 the PL master reaches
// PS DDR through S_AXI_HP (AXI3), so the block design inserts the standard
// AXI-Lite-to-AXI3 protocol converter; see fpga/zynq/README.md.
//
// Latency: the PS service is expected to answer.  There is no timeout in this
// bridge because a timeout would fabricate storage contents; a missing service
// stalls the media command instead.
`ifndef BESM6_ZYNQ_MEDIA_AXI_SV
`define BESM6_ZYNQ_MEDIA_AXI_SV

module besm6_zynq_media_axi #(
  parameter int unsigned MEDIA_ADDR_W = 21,
  parameter int unsigned AXI_ADDR_W   = 32,
  parameter int unsigned AXI_DATA_W   = 64,
  parameter int unsigned WIN_STARVE   = 16,
  // Byte offset added to every media word address.  On Zynq this is the
  // physical DDR base reserved for the media image (set by the block design
  // / device tree); 0 is convenient for bare-metal and simulation.
  parameter logic [AXI_ADDR_W-1:0] BASE_ADDR = '0
) (
  input  logic                          clk,
  input  logic                          rst,

  // Media controller word port (single outstanding per direction).
  input  logic                          media_rd_req,
  input  logic [MEDIA_ADDR_W-1:0]       media_rd_addr,
  output logic                          media_rd_ready,
  output logic [47:0]                   media_rd_rdata,
  output logic                          media_rd_error,

  input  logic                          media_wr_req,
  input  logic [MEDIA_ADDR_W-1:0]       media_wr_addr,
  input  logic [47:0]                   media_wr_wdata,
  output logic                          media_wr_ready,
  output logic                          media_wr_error,

  // PS register window (MEDIA_ADDR / MEDIA_DATA).
  input  logic                          win_req,
  input  logic                          win_write,
  input  logic [MEDIA_ADDR_W-1:0]       win_addr,
  input  logic [47:0]                   win_wdata,
  output logic                          win_ready,
  output logic [47:0]                   win_rdata,
  output logic                          win_error,

  // AXI4-Lite master to the PS memory service.
  output logic [AXI_ADDR_W-1:0]         m_axi_awaddr,
  output logic                          m_axi_awvalid,
  input  logic                          m_axi_awready,
  output logic [AXI_DATA_W-1:0]         m_axi_wdata,
  output logic [(AXI_DATA_W/8)-1:0]     m_axi_wstrb,
  output logic                          m_axi_wvalid,
  input  logic                          m_axi_wready,
  input  logic [1:0]                    m_axi_bresp,
  input  logic                          m_axi_bvalid,
  output logic                          m_axi_bready,
  output logic [AXI_ADDR_W-1:0]         m_axi_araddr,
  output logic                          m_axi_arvalid,
  input  logic                          m_axi_arready,
  input  logic [AXI_DATA_W-1:0]         m_axi_rdata,
  input  logic [1:0]                    m_axi_rresp,
  input  logic                          m_axi_rvalid,
  output logic                          m_axi_rready
);
  localparam logic [1:0] SEL_NONE = 2'd0;
  localparam logic [1:0] SEL_MRD  = 2'd1;
  localparam logic [1:0] SEL_MWR  = 2'd2;
  localparam logic [1:0] SEL_WIN  = 2'd3;

  localparam logic [2:0] A_IDLE  = 3'd0;
  localparam logic [2:0] A_WRITE = 3'd1;
  localparam logic [2:0] A_BRESP = 3'd2;
  localparam logic [2:0] A_READ  = 3'd3;
  localparam logic [2:0] A_RRESP = 3'd4;
  localparam logic [2:0] A_DONE  = 3'd5;

  logic [2:0]         state;
  logic [1:0]         sel_q;
  logic               we_q;
  logic [MEDIA_ADDR_W-1:0] addr_q;
  logic [47:0]        wdata_q;
  logic [47:0]        rdata_q;
  logic               resp_error;

  logic               win_age_hit;
  logic [4:0]         win_age;

  logic               mrd_ok, mwr_ok, win_ok;
  logic [1:0]         sel;

  logic               aw_done, w_done;
  logic               aw_hs, w_hs, ar_hs;
  logic               br_hs, rr_hs;

  // ---------------------------------------------------------------------
  // Arbitration: media reads, then media writes, then the PS window, but a
  // window request that has waited WIN_STARVE cycles is promoted so the ARM
  // cannot be locked out by a continuous tape stream.
  // ---------------------------------------------------------------------
  assign mrd_ok = media_rd_req;
  assign mwr_ok = media_wr_req;
  assign win_ok = win_req;

  always_comb begin
    sel = SEL_NONE;
    if (win_age_hit && win_ok)
      sel = SEL_WIN;
    else if (mrd_ok)
      sel = SEL_MRD;
    else if (mwr_ok)
      sel = SEL_MWR;
    else if (win_ok)
      sel = SEL_WIN;
  end

  assign win_age_hit = (win_age >= WIN_STARVE[4:0]);

  // ---------------------------------------------------------------------
  // AXI-Lite channel handshakes and responses.
  // ---------------------------------------------------------------------
  assign aw_hs = m_axi_awvalid && m_axi_awready;
  assign w_hs  = m_axi_wvalid  && m_axi_wready;
  assign ar_hs = m_axi_arvalid && m_axi_arready;
  assign br_hs = m_axi_bready  && m_axi_bvalid;
  assign rr_hs = m_axi_rready  && m_axi_rvalid;

  assign m_axi_awaddr  = BASE_ADDR + (AXI_ADDR_W'(addr_q) << 3);
  assign m_axi_awvalid = (state == A_WRITE) && !aw_done;
  assign m_axi_wdata   = {{(AXI_DATA_W-48){1'b0}}, wdata_q};
  assign m_axi_wstrb   = 8'h3F;
  assign m_axi_wvalid  = (state == A_WRITE) && !w_done;
  assign m_axi_bready  = (state == A_BRESP);

  assign m_axi_araddr  = BASE_ADDR + (AXI_ADDR_W'(addr_q) << 3);
  assign m_axi_arvalid = (state == A_READ);

  assign m_axi_rready  = (state == A_RRESP);

  // ---------------------------------------------------------------------
  // Source-facing completion pulses (one cycle, in A_DONE).
  // ---------------------------------------------------------------------
  assign media_rd_ready = (state == A_DONE) && (sel_q == SEL_MRD);
  assign media_wr_ready = (state == A_DONE) && (sel_q == SEL_MWR);
  assign win_ready      = (state == A_DONE) && (sel_q == SEL_WIN);

  assign media_rd_rdata = rdata_q;
  assign win_rdata      = rdata_q;
  assign media_rd_error = media_rd_ready && resp_error;
  assign media_wr_error = media_wr_ready && resp_error;
  assign win_error      = win_ready      && resp_error;

  // ---------------------------------------------------------------------
  // FSM.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state      <= A_IDLE;
      sel_q      <= SEL_NONE;
      we_q       <= 1'b0;
      addr_q     <= '0;
      wdata_q    <= 48'd0;
      rdata_q    <= 48'd0;
      resp_error <= 1'b0;
      aw_done    <= 1'b0;
      w_done     <= 1'b0;
      win_age    <= 5'd0;
    end else begin
      case (state)
        A_IDLE: begin
          aw_done <= 1'b0;
          w_done  <= 1'b0;
          if (sel != SEL_NONE) begin
            sel_q  <= sel;
            we_q   <= (sel == SEL_MWR) ||
                      ((sel == SEL_WIN) && win_write);
            addr_q <= (sel == SEL_MRD) ? media_rd_addr :
                      (sel == SEL_MWR) ? media_wr_addr :
                                         win_addr;
            wdata_q <= ((sel == SEL_MWR) ? media_wr_wdata : win_wdata);
            if ((sel == SEL_MWR) || ((sel == SEL_WIN) && win_write))
              state <= A_WRITE;
            else
              state <= A_READ;
          end
        end

        A_WRITE: begin
          if (aw_hs) aw_done <= 1'b1;
          if (w_hs)  w_done  <= 1'b1;
          if ((aw_done || aw_hs) && (w_done || w_hs))
            state <= A_BRESP;
        end

        A_BRESP: begin
          if (m_axi_bvalid) begin
            resp_error <= (m_axi_bresp != 2'b00);
            state      <= A_DONE;
          end
        end

        A_READ: begin
          if (ar_hs)
            state <= A_RRESP;
        end

        A_RRESP: begin
          if (m_axi_rvalid) begin
            rdata_q    <= m_axi_rdata[47:0];
            resp_error <= (m_axi_rresp != 2'b00);
            state      <= A_DONE;
          end
        end

        A_DONE: begin
          // Hold the ready pulse for exactly one cycle.  The source must drop
          // req on the following edge, exactly like the rest of the SoC.
          state <= A_IDLE;
        end

        default: state <= A_IDLE;
      endcase

      // Window starvation age.
      if (!win_req)
        win_age <= 5'd0;
      else if (state == A_IDLE && sel == SEL_WIN)
        win_age <= 5'd0;
      else if (win_age != 5'h1F)
        win_age <= win_age + 5'd1;
    end
  end
endmodule

`endif  // BESM6_ZYNQ_MEDIA_AXI_SV
