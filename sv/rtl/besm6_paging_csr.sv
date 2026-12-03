// besm6_paging_csr - PTE / RP / RZ CSR window for the paged MMU.
//
// The block is a one-cycle memory-mapped CSR service intended for the
// peripheral bridge's 0xFF0800 "math" request window (8-bit offset, 48-bit
// data).  It is independent of the MMU implementation.
//
// Register map (byte offsets inside the 0xFF0800 window):
//   0x00..0x1F  PTE[0..31]   RW, low 16 bits used:
//                            {present, modified, referenced, sup, x, w, r, ppn}
//   0x20..0x27  RP[0..7]     RW, 48-bit raw assignment-group word
//   0x28..0x2B  RZ[0..3]     RW, low 8 bits used (one protection bit/page)
//   0x30        CONTROL      bit0 assignment_blocked (reset 1)
//                            bit1 protection_blocked (reset 0)
//                            bit2 write-1 clear fault latch
//   0x31        FAULT_CAUSE  RO {valid, cause[2:0]}
//   0x32        FAULT_ADDR   RO virtual address[14:0]
//   other       reserved, reads 0 and writes are ignored.
//
// A PTE/RP/RZ write is a one-cycle pulse derived from the request window.
// The paged MMU gives the PTE CSR priority over an RP import for the same
// entry.  The RP/RZ shadow registers here exist only for CSR read-back; the
// authoritative copies live in the MMU.
`ifndef BESM6_PAGING_CSR_SV
`define BESM6_PAGING_CSR_SV

module besm6_paging_csr #(
  // PPN width of the paged MMU (5/6/7 for 32/64/128 physical pages).  The
  // fetch and data MMUs normally have identical PTE copies because every CSR
  // write is mirrored; only referenced/modified are per-instance, so PTE reads
  // OR exactly those two status bits.
  parameter int PPN_W = 5
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // Bridge request window (held req, one-cycle done accepted).
  input  logic        req_i,
  input  logic        write_i,
  input  logic [7:0]  addr_i,
  input  logic [47:0] wdata_i,
  output logic        done_o,
  output logic [47:0] rdata_o,

  // PTE CSR.
  output logic        pte_we_o,
  output logic [4:0]  pte_index_o,
  output logic [15:0] pte_wdata_o,
  input  logic [15:0] pte_rdata_i,     // fetch-copy PTE
  input  logic [15:0] pte_rdata_b_i,   // data-copy PTE

  // RP assignment-group import.
  output logic        rp_we_o,
  output logic [2:0]  rp_group_o,
  output logic [47:0] rp_wdata_o,

  // RZ protection-group import.
  output logic        rz_we_o,
  output logic [1:0]  rz_group_o,
  output logic [47:0] rz_wdata_o,

  // Control bits exported to the MMU.
  output logic        assignment_blocked_o,
  output logic        protection_blocked_o,

  // Page-fault latch for the swap handler.
  input  logic        fault_i,
  input  logic [2:0]  fault_cause_i,
  input  logic [14:0] fault_addr_i,
  output logic        fault_valid_o,
  output logic [2:0]  fault_cause_o,
  output logic [14:0] fault_addr_o
);
  logic        req_d_q;
  logic        fire;
  logic        assignment_blocked_q;
  logic        protection_blocked_q;
  logic        fault_valid_q;
  logic [2:0]  fault_cause_q;
  logic [14:0] fault_addr_q;

  logic [47:0] rp_q [0:7];
  logic [7:0]  rz_q [0:3];

  // PTE status bits are per-MMU-instance.  OR the referenced/modified bits on
  // read so a swap handler sees a data-side write even though it reads the
  // fetch-copy table.  A PTE CSR write updates both copies, which is the
  // defined way to clear settled status bits.
  localparam logic [15:0] REF_MASK = 16'd1 << (PPN_W + 4);
  localparam logic [15:0] MOD_MASK = 16'd1 << (PPN_W + 5);
  localparam logic [15:0] STATUS_MASK = REF_MASK | MOD_MASK;
  logic [15:0] pte_read_c;

  always_comb begin
    pte_read_c = (pte_rdata_i & ~STATUS_MASK) |
                 ((pte_rdata_i | pte_rdata_b_i) & STATUS_MASK);
  end

  assign fire = req_i && !req_d_q;
  assign done_o = fire;

  assign pte_we_o    = fire && write_i && (addr_i < 8'h20);
  assign pte_index_o = addr_i[4:0];
  assign pte_wdata_o = wdata_i[15:0];

  assign rp_we_o    = fire && write_i && (addr_i >= 8'h20) &&
                      (addr_i < 8'h28);
  assign rp_group_o = addr_i[2:0];
  assign rp_wdata_o = wdata_i;

  assign rz_we_o    = fire && write_i && (addr_i >= 8'h28) &&
                      (addr_i < 8'h2C);
  assign rz_group_o = addr_i[1:0];
  assign rz_wdata_o = wdata_i;

  assign assignment_blocked_o = assignment_blocked_q;
  assign protection_blocked_o = protection_blocked_q;
  assign fault_valid_o        = fault_valid_q;
  assign fault_cause_o        = fault_cause_q;
  assign fault_addr_o         = fault_addr_q;

  always_comb begin
    rdata_o = 48'd0;
    if (addr_i < 8'h20)
      rdata_o = {32'd0, pte_read_c};
    else if ((addr_i >= 8'h20) && (addr_i < 8'h28))
      rdata_o = rp_q[addr_i[2:0]];
    else if ((addr_i >= 8'h28) && (addr_i < 8'h2C))
      rdata_o = {40'd0, rz_q[addr_i[1:0]]};
    else if (addr_i == 8'h30)
      rdata_o = {61'd0, fault_valid_q, protection_blocked_q,
                 assignment_blocked_q};
    else if (addr_i == 8'h31)
      rdata_o = {44'd0, fault_valid_q, fault_cause_q};
    else if (addr_i == 8'h32)
      rdata_o = {33'd0, fault_addr_q};
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      req_d_q               <= 1'b0;
      assignment_blocked_q  <= 1'b1;
      protection_blocked_q  <= 1'b0;
      fault_valid_q         <= 1'b0;
      fault_cause_q         <= 3'd0;
      fault_addr_q          <= 15'd0;
      for (int i = 0; i < 8; i = i + 1)
        rp_q[i] <= 48'd0;
      for (int i = 0; i < 4; i = i + 1)
        rz_q[i] <= 8'd0;
    end else if (clear_i) begin
      req_d_q               <= 1'b0;
      assignment_blocked_q  <= 1'b1;
      protection_blocked_q  <= 1'b0;
      fault_valid_q         <= 1'b0;
      fault_cause_q         <= 3'd0;
      fault_addr_q          <= 15'd0;
      for (int i = 0; i < 8; i = i + 1)
        rp_q[i] <= 48'd0;
      for (int i = 0; i < 4; i = i + 1)
        rz_q[i] <= 8'd0;
    end else begin
      req_d_q <= req_i;

      if (fire && write_i) begin
        if (addr_i < 8'h20) begin
          // PTE write handled by the MMU; no local shadow needed.
        end else if ((addr_i >= 8'h20) && (addr_i < 8'h28)) begin
          rp_q[addr_i[2:0]] <= wdata_i;
        end else if ((addr_i >= 8'h28) && (addr_i < 8'h2C)) begin
          rz_q[addr_i[1:0]] <= wdata_i[7:0];
        end else if (addr_i == 8'h30) begin
          assignment_blocked_q <= wdata_i[0];
          protection_blocked_q <= wdata_i[1];
          if (wdata_i[2])
            fault_valid_q <= 1'b0;
        end
      end

      if (fault_i) begin
        fault_valid_q <= 1'b1;
        fault_cause_q <= fault_cause_i;
        fault_addr_q  <= fault_addr_i;
      end
    end
  end

endmodule

`endif  // BESM6_PAGING_CSR_SV
