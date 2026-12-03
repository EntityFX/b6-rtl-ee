// Page map and protection for the BESM-6 SoC.
//
// Geometry (fixed by the 15-bit BESM-6 virtual address):
//   vaddr[14:10] - 5-bit virtual page number (32 pages reachable)
//   vaddr[9:0]   - 10-bit page offset (1024 words per page)
//   page entry   - {supervisor, execute, write, read, ppn[8:0]} = 13 bits
//   paddr        - {ppn[8:0], offset[9:0]} = 19 bits
//
// The table physically holds 64 entries because the CSR port (and a future
// 16-bit virtual address or second map) can address all of them.  A 15-bit
// virtual address with a 10-bit offset can only select entries 0..31; entries
// 32..63 are reserved/unreachable from vaddr_i and may be left zero.  The
// look-up index is zero-extended vaddr[14:10], so implementing the full
// 64-entry store never changes the architectural mapping.
//
// Lookup is COMBINATIONAL by choice: the page array is registered, the
// protection/fault decision and address composition settle in the same cycle
// as vaddr_i.  There is no page-walk, no TLB and no timing/DRAM claim.
//
// An entry is "mapped" iff at least one of its permission/supervisor bits is
// set.  Reset/clear writes all entries to zero, therefore every page starts
// unmapped and no `initial` contents exist in the synthesizable path.
//
// Supervisor semantics:
//   * supervisor_i = 1 bypasses the per-page read/write/execute and
//     supervisor-only checks (early-boot/OS access), but a page must still be
//     mapped and a configured ROM page still rejects writes.
//   * A page with entry.supervisor set is accessible only while
//     supervisor_i = 1; user access faults with FC_SUPERVISOR even if the
//     read/write/execute bits would otherwise allow it.
//
// ROM window:
//   rom_en_i enables an inclusive page-number window [rom_base_i, rom_end_i].
//   Any write to a page inside that window faults with FC_ROM_WRITE,
//   independent of supervisor mode and of the entry write bit.
//
// Fault priority (first match wins):
//   1. bypass_i                        -> no fault at all
//   2. entry unmapped                  -> FC_UNMAPPED
//   3. user access to supervisor page -> FC_SUPERVISOR
//   4. reserved access kind (2'b11)    -> FC_BAD_ACCESS
//   5. write inside ROM window         -> FC_ROM_WRITE
//   6. access kind permission          -> FC_READ / FC_WRITE / FC_EXEC
//
// On any fault paddr_o and sys_addr_o are driven to zero so a speculative
// consumer cannot act on an untranslated address; they are valid only when
// fault_o is low.
//
// Address 0 is deliberately NOT special here.  The BESM-6 zero-operand rule
// (read returns 0, writes are ignored, M0 is constant zero) belongs to the CPU
// LSU / besm6_memory_if and must not be duplicated in the MMU.  With bypass_i
// set, vaddr 0 passes through as paddr 0 (identity); with bypass_i clear it is
// translated through page 0 like any other virtual address.
`ifndef BESM6_MMU_SV
`define BESM6_MMU_SV

module besm6_mmu #(
  // Physical word-address width presented at paddr_o.  The default 15 keeps
  // the original 32K-word SoC interface; 16/17 select the 64K/128K memory
  // profiles of the parameterized memory controller.
  parameter int PADDR_W = 15
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,        // soft clear, same effect as rst for the map

  // CSR page-entry write port.  csr_addr_i selects 0..63.
  // csr_wdata_i = {supervisor, execute, write, read, ppn[8:0]}.
  input  logic        csr_we_i,
  input  logic [5:0]  csr_addr_i,
  input  logic [12:0] csr_wdata_i,

  // Early bring-up bypass: identity translation, no protection faults.
  input  logic        bypass_i,

  // Access request.
  input  logic [14:0] vaddr_i,
  input  logic [1:0]  access_i,       // AK_FETCH / AK_READ / AK_WRITE
  input  logic        supervisor_i,

  // ROM write-protect window configuration.
  input  logic        rom_en_i,
  input  logic [5:0]  rom_base_i,
  input  logic [5:0]  rom_end_i,

  // Result.  paddr_o is the low PADDR_W bits of the 19-bit page-frame address
  // (PADDR_W defaults to the historical 15 bits); sys_addr_o is the
  // zero-extended 24-bit system address.  A larger PADDR_W exposes more
  // physical word-address bits to a wider memory controller without changing
  // the 15-bit virtual address or the default module geometry.
  output logic [PADDR_W-1:0] paddr_o,
  output logic [23:0] sys_addr_o,
  output logic        fault_o,
  output logic [2:0]  fault_code_o
);

  localparam int PAGE_COUNT   = 64;
  localparam int PPN_W        = 9;
  localparam int OFFSET_W     = 10;
  localparam int FULL_PADDR_W = PPN_W + OFFSET_W;  // 19-bit page-frame address

  localparam logic [1:0] AK_FETCH = 2'd0;
  localparam logic [1:0] AK_READ  = 2'd1;
  localparam logic [1:0] AK_WRITE = 2'd2;

  localparam logic [2:0] FC_NONE       = 3'd0;
  localparam logic [2:0] FC_UNMAPPED   = 3'd1;
  localparam logic [2:0] FC_SUPERVISOR = 3'd2;
  localparam logic [2:0] FC_ROM_WRITE  = 3'd3;
  localparam logic [2:0] FC_WRITE      = 3'd4;
  localparam logic [2:0] FC_READ       = 3'd5;
  localparam logic [2:0] FC_EXEC       = 3'd6;
  localparam logic [2:0] FC_BAD_ACCESS = 3'd7;

  // Entry bit positions in csr_wdata_i and in the stored array.
  localparam int E_PPN = 0;   // [8:0]
  localparam int E_R   = 9;
  localparam int E_W   = 10;
  localparam int E_X   = 11;
  localparam int E_SUP = 12;

  logic [12:0] page_q [0:PAGE_COUNT-1];

  logic [5:0]          page_sel;
  logic [12:0]         entry;
  logic [OFFSET_W-1:0]      offset;
  logic [FULL_PADDR_W-1:0]  full_addr;
  logic [PADDR_W-1:0]       paddr_low;
  logic [23:0]         sys_full;
  logic                entry_sup;
  logic                entry_x;
  logic                entry_w;
  logic                entry_r;
  logic                mapped;
  logic                in_rom_window;

  // Lookup and field extraction stay outside always_* : Icarus 12 only warns
  // ("constant selects ... all bits will be included") for part-selects in an
  // always_comb process, so the fields are explicit wires.
  assign page_sel = {1'b0, vaddr_i[14:10]};
  assign entry    = page_q[page_sel];
  assign offset   = vaddr_i[9:0];
  assign full_addr = {entry[PPN_W-1:0], offset};
  assign paddr_low = full_addr[PADDR_W-1:0];
  assign sys_full  = {{(24-FULL_PADDR_W){1'b0}}, full_addr};

  assign entry_sup = entry[E_SUP];
  assign entry_x   = entry[E_X];
  assign entry_w   = entry[E_W];
  assign entry_r   = entry[E_R];
  assign mapped    = entry_sup | entry_x | entry_w | entry_r;

  assign in_rom_window = rom_en_i &&
                         (page_sel >= rom_base_i) &&
                         (page_sel <= rom_end_i);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      for (int i = 0; i < PAGE_COUNT; i++) begin
        page_q[i] <= 13'd0;
      end
    end else if (clear_i) begin
      for (int i = 0; i < PAGE_COUNT; i++) begin
        page_q[i] <= 13'd0;  // unmapped: no permissions, ppn 0
      end
    end else if (csr_we_i) begin
      page_q[csr_addr_i] <= csr_wdata_i;
    end
  end

  always_comb begin
    fault_o      = 1'b0;
    fault_code_o = FC_NONE;
    paddr_o      = paddr_low;
    sys_addr_o   = sys_full;

    if (bypass_i) begin
      // Identity map: vaddr 0 passes through unchanged.
      paddr_o    = vaddr_i;
      sys_addr_o = {9'd0, vaddr_i};
    end else if (!mapped) begin
      fault_o      = 1'b1;
      fault_code_o = FC_UNMAPPED;
      paddr_o      = {PADDR_W{1'b0}};
      sys_addr_o   = 24'd0;
    end else if (!supervisor_i && entry_sup) begin
      fault_o      = 1'b1;
      fault_code_o = FC_SUPERVISOR;
      paddr_o      = {PADDR_W{1'b0}};
      sys_addr_o   = 24'd0;
    end else if (access_i > AK_WRITE) begin
      // Reserved access encoding never succeeds, even in supervisor mode.
      fault_o      = 1'b1;
      fault_code_o = FC_BAD_ACCESS;
      paddr_o      = {PADDR_W{1'b0}};
      sys_addr_o   = 24'd0;
    end else if (access_i == AK_WRITE && in_rom_window) begin
      fault_o      = 1'b1;
      fault_code_o = FC_ROM_WRITE;
      paddr_o      = {PADDR_W{1'b0}};
      sys_addr_o   = 24'd0;
    end else begin
      if (!supervisor_i) begin
        case (access_i)
          AK_FETCH: begin
            if (!entry_x) begin
              fault_o      = 1'b1;
              fault_code_o = FC_EXEC;
            end
          end
          AK_READ: begin
            if (!entry_r) begin
              fault_o      = 1'b1;
              fault_code_o = FC_READ;
            end
          end
          AK_WRITE: begin
            if (!entry_w) begin
              fault_o      = 1'b1;
              fault_code_o = FC_WRITE;
            end
          end
          default: begin
            fault_o      = 1'b1;
            fault_code_o = FC_BAD_ACCESS;
          end
        endcase
      end

      if (fault_o) begin
        paddr_o    = {PADDR_W{1'b0}};
        sys_addr_o = 24'd0;
      end
    end
  end

endmodule

`endif  // BESM6_MMU_SV
