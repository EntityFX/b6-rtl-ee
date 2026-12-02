// Simulation-only PS-side AXI4-Lite media service.
//
// This is NOT synthesizable and is not part of the PL RTL.  It stands in for
// the ARM/DDR media backing store during static smoke checks: one 64-bit beat
// per 48-bit word at byte address {word,3'b000}.  It deliberately models only
// what the PL media bridge needs to complete a transaction.
`ifndef BESM6_ZYNQ_MEDIA_STUB_SV
`define BESM6_ZYNQ_MEDIA_STUB_SV

module besm6_zynq_media_stub #(
  parameter int unsigned AXI_ADDR_W = 24,
  parameter int unsigned AXI_DATA_W = 64,
  parameter int unsigned WORDS      = 65536
) (
  input  logic                       clk,
  input  logic                       rst,

  input  logic [AXI_ADDR_W-1:0]      s_axi_awaddr,
  input  logic                       s_axi_awvalid,
  output logic                       s_axi_awready,
  input  logic [AXI_DATA_W-1:0]      s_axi_wdata,
  input  logic [(AXI_DATA_W/8)-1:0]  s_axi_wstrb,
  input  logic                       s_axi_wvalid,
  output logic                       s_axi_wready,
  output logic [1:0]                 s_axi_bresp,
  output logic                       s_axi_bvalid,
  input  logic                       s_axi_bready,
  input  logic [AXI_ADDR_W-1:0]      s_axi_araddr,
  input  logic                       s_axi_arvalid,
  output logic                       s_axi_arready,
  output logic [AXI_DATA_W-1:0]      s_axi_rdata,
  output logic [1:0]                 s_axi_rresp,
  output logic                       s_axi_rvalid,
  input  logic                       s_axi_rready
);
  localparam int unsigned INDEX_W = $clog2(WORDS);

  localparam logic [1:0] S_IDLE = 2'd0;
  localparam logic [1:0] S_WR   = 2'd1;
  localparam logic [1:0] S_B    = 2'd2;
  localparam logic [1:0] S_RD   = 2'd3;

  logic [1:0]  state;
  logic [AXI_ADDR_W-1:0] awaddr_q;
  logic [AXI_DATA_W-1:0] wdata_q;
  logic [(AXI_DATA_W/8)-1:0] wstrb_q;
  logic [AXI_DATA_W-1:0] rdata_q;
  logic        aw_done, w_done;

  logic [AXI_DATA_W-1:0] mem [0:WORDS-1];

  assign s_axi_awready = (state == S_IDLE);
  assign s_axi_wready  = (state == S_WR) && !w_done;
  assign s_axi_bvalid  = (state == S_B);
  assign s_axi_bresp   = 2'b00;
  assign s_axi_arready = (state == S_IDLE);
  assign s_axi_rvalid  = (state == S_RD);
  assign s_axi_rresp   = 2'b00;
  assign s_axi_rdata   = rdata_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state   <= S_IDLE;
      awaddr_q <= '0;
      wdata_q  <= '0;
      wstrb_q  <= '0;
      rdata_q  <= '0;
      aw_done  <= 1'b0;
      w_done   <= 1'b0;
      for (int i = 0; i < WORDS; i++)
        mem[i] <= '0;
    end else begin
      case (state)
        S_IDLE: begin
          aw_done <= 1'b0;
          w_done  <= 1'b0;
          if (s_axi_awvalid) begin
            awaddr_q <= s_axi_awaddr;
            aw_done  <= 1'b1;
            state    <= S_WR;
          end else if (s_axi_arvalid) begin
            rdata_q <= mem[s_axi_araddr[2 +: INDEX_W] % WORDS];
            state   <= S_RD;
          end
        end

        S_WR: begin
          if (s_axi_wvalid) begin
            wdata_q <= s_axi_wdata;
            wstrb_q <= s_axi_wstrb;
            w_done  <= 1'b1;
          end
          if ((aw_done || s_axi_awvalid) && (w_done || s_axi_wvalid)) begin
            for (int b = 0; b < (AXI_DATA_W/8); b++) begin
              if (s_axi_wstrb[b])
                mem[awaddr_q[2 +: INDEX_W] % WORDS][8*b +: 8] <=
                    s_axi_wdata[8*b +: 8];
            end
            state <= S_B;
          end
        end

        S_B: begin
          if (s_axi_bready)
            state <= S_IDLE;
        end

        S_RD: begin
          if (s_axi_rready)
            state <= S_IDLE;
        end

        default: state <= S_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_ZYNQ_MEDIA_STUB_SV
