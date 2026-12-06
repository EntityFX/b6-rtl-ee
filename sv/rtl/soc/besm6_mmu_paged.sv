// Paged, faulting MMU for the BESM-6 SoC (additive; besm6_mmu is unchanged).
//
// Geometry (15-bit BESM-6 virtual address, C#/media-compatible page):
//   vaddr_i[14:10] - 5-bit virtual page number (VIRT_PAGES = 32)
//   vaddr_i[9:0]   - 10-bit page offset (PAGE_SIZE = 1024)
//   translation    - paddr = ppn * PAGE_SIZE + (vaddr % PAGE_SIZE)
//   paddr width    - PHYS_ADDR_W = {15,16,17} for 32/64/128 physical pages
//
// PTE (stored low bits of a 16-bit CSR word; upper bits read as zero):
//   [PPN_W-1:0] ppn          physical page number
//   [PPN_W]     r            read permission
//   [PPN_W+1]   w            write permission
//   [PPN_W+2]   x            execute/fetch permission
//   [PPN_W+3]   supervisor   page is supervisor-only
//   [PPN_W+4]   referenced   set by any successful fetch/read/write
//   [PPN_W+5]   modified     set by a successful write
//   [PPN_W+6]   present      1 = mapped; 0 = page fault
//
// Fault causes (`fault_cause_o`):
//   0 none, 1 not-present, 2 protection, 3 supervisor, 4 ROM write,
//   5 bad access (fetch_i and write_i asserted together).
// On any fault paddr_o is driven to zero; fault_addr_o always carries the
// current virtual address (meaningful when fault_o is high).
//
// Protection semantics:
//   * present/permission/supervisor checks use the PTE.
//   * protection_blocked_i skips the r/w/x and RZ operand-protection checks
//     (the not-present, supervisor-page and ROM-write checks still apply).
//   * supervisor_i satisfies the PTE supervisor-only restriction.  It does
//     NOT bypass r/w/x or RZ checks; use protection_blocked_i for that.
//   * ROM window [rom_base_i, rom_end_i] is a virtual-page range.  A write to
//     a page inside the window faults with FC_ROM_WRITE regardless of
//     supervisor mode and of the PTE w bit.
//
// Compatibility/reset:
//   assignment_blocked_i defaults to 1 and is the bring-up compatibility mode:
//   paddr_o = vaddr_i, no PTE lookup, no protection and no faults.  All PTEs
//   reset present=0 (unmapped), ppn=0, permissions=0.  Software initializes
//   the PTEs (and RZ if used), then clears assignment_blocked_i to enable
//   paging.  The SoC CSR holding this bit must also reset to 1.
//
// RP0..RP7 import (`rp_we_i`):
//   group g covers virtual pages 4g..4g+3.  Page 4g+j takes the physical page
//   number from rp_wdata_i[j*PPN_W +: PPN_W].  With PHYS_PAGES=32 the field is
//   5 bits (low 20 bits of rp_wdata_i used); with PHYS_PAGES=128 it is 7 bits
//   (low 28 bits used).  RP writes only the PPN field; present/permissions/
//   status are untouched, so the OS still initializes those through PTE CSR.
//
// RZ0..RZ3 import (`rz_we_i`):
//   group g is rz_wdata_i[7:0] and protects virtual pages 8g..8g+7, one bit
//   per page (bit n protects page 8g+n).  A set bit faults operand reads and
//   writes with FC_PROTECTION, matching the C# OperandProtectionMask; fetch is
//   not affected.  protection_blocked_i disables RZ checks.
//
// PTE CSR: pte_rdata_o = pte_q[pte_index_i] (zero-extended to 16 bits).  A PTE
// CSR write has priority over RP import for the same entry.
//
// PAGE_SIZE must be a power of two and VIRT_PAGES must be 32 for the 15-bit
// virtual address.  Lookup is combinational; the PTE/RZ arrays are registered.
`ifndef BESM6_MMU_PAGED_SV
`define BESM6_MMU_PAGED_SV

module besm6_mmu_paged #(
  parameter int PAGE_SIZE   = 1024,
  parameter int VIRT_PAGES  = 32,
  parameter int PHYS_PAGES  = 32,
  parameter int PHYS_ADDR_W = 15
) (
  input  logic clk,
  input  logic rst,
  input  logic clear_i,

  // Access request.
  input  logic [14:0] vaddr_i,
  input  logic        fetch_i,
  input  logic        write_i,
  input  logic        supervisor_i,

  // M17 compatibility bits.  The compatibility default is direct physical.
  input  logic        assignment_blocked_i = 1'b1,
  input  logic        protection_blocked_i = 1'b0,

  // Translation result / page fault.
  output logic [PHYS_ADDR_W-1:0] paddr_o,
  output logic                   fault_o,
  output logic [2:0]             fault_cause_o,
  output logic [14:0]            fault_addr_o,

  // PTE CSR.
  input  logic                          pte_we_i,
  input  logic [$clog2(VIRT_PAGES)-1:0] pte_index_i,
  input  logic [15:0]                   pte_wdata_i,
  output logic [15:0]                   pte_rdata_o,

  // RP assignment-group import (four pages per group).
  input  logic        rp_we_i,
  input  logic [2:0]  rp_group_i,
  input  logic [47:0] rp_wdata_i,

  // RZ protection-group import (eight pages per group).
  input  logic        rz_we_i,
  input  logic [1:0]  rz_group_i,
  input  logic [47:0] rz_wdata_i,

  // Optional ROM write-protect window over virtual pages.
  input  logic                          rom_en_i,
  input  logic [$clog2(VIRT_PAGES)-1:0] rom_base_i,
  input  logic [$clog2(VIRT_PAGES)-1:0] rom_end_i
);

  localparam int OFFSET_W = $clog2(PAGE_SIZE);
  localparam int VPN_W    = $clog2(VIRT_PAGES);
  localparam int PPN_W    = $clog2(PHYS_PAGES);
  localparam int PTE_W    = PPN_W + 7;
  localparam int RZ_GROUPS = (VIRT_PAGES + 7) / 8;

  // Stored PTE field offsets.
  localparam int P_PPN     = 0;
  localparam int P_R       = PPN_W;
  localparam int P_W       = PPN_W + 1;
  localparam int P_X       = PPN_W + 2;
  localparam int P_SUP     = PPN_W + 3;
  localparam int P_REF     = PPN_W + 4;
  localparam int P_MOD     = PPN_W + 5;
  localparam int P_PRESENT = PPN_W + 6;

  localparam logic [2:0] FC_NONE        = 3'd0;
  localparam logic [2:0] FC_NOT_PRESENT = 3'd1;
  localparam logic [2:0] FC_PROTECTION  = 3'd2;
  localparam logic [2:0] FC_SUPERVISOR  = 3'd3;
  localparam logic [2:0] FC_ROM_WRITE   = 3'd4;
  localparam logic [2:0] FC_BAD_ACCESS  = 3'd5;

  logic [PTE_W-1:0] pte_q [0:VIRT_PAGES-1];
  logic [7:0]       rz_q  [0:RZ_GROUPS-1];

  logic [VPN_W-1:0]    vpn;
  logic [OFFSET_W-1:0] offset;
  logic [PTE_W-1:0]    pte;
  logic [PPN_W-1:0]    pte_ppn;
  logic                pte_r;
  logic                pte_w;
  logic                pte_x;
  logic                pte_sup;
  logic                pte_present;
  logic                is_read;
  logic                bad_kind;
  logic                in_rom_window;
  logic                rz_protect;
  logic                hit;
  logic [PHYS_ADDR_W-1:0] direct_paddr;
  logic [PHYS_ADDR_W-1:0] translated_paddr;

  // Field extraction stays outside always_* for Icarus 12.
  assign vpn    = vaddr_i[OFFSET_W +: VPN_W];
  assign offset = vaddr_i[OFFSET_W-1:0];
  assign pte    = pte_q[vpn];

  assign pte_ppn     = pte[P_PPN +: PPN_W];
  assign pte_r       = pte[P_R];
  assign pte_w       = pte[P_W];
  assign pte_x       = pte[P_X];
  assign pte_sup     = pte[P_SUP];
  assign pte_present = pte[P_PRESENT];

  assign is_read  = ~fetch_i & ~write_i;
  assign bad_kind = fetch_i & write_i;

  assign in_rom_window = rom_en_i &&
                         (vpn >= rom_base_i) &&
                         (vpn <= rom_end_i);

  // RZ bit n of group g protects virtual page 8g+n (one bit per page).
  assign rz_protect = rz_q[vpn / 8][vpn % 8];

  assign direct_paddr     = PHYS_ADDR_W'(vaddr_i);
  assign translated_paddr = (PHYS_ADDR_W'(pte_ppn) * PAGE_SIZE) +
                            PHYS_ADDR_W'(offset);

  assign pte_rdata_o = pte_q[pte_index_i];

  always_comb begin
    fault_o       = 1'b0;
    fault_cause_o = FC_NONE;
    paddr_o       = translated_paddr;
    fault_addr_o  = vaddr_i;
    hit           = 1'b0;

    if (assignment_blocked_i) begin
      // Bring-up compatibility: direct physical, no page faults at all.
      paddr_o = direct_paddr;
    end else if (bad_kind) begin
      fault_o       = 1'b1;
      fault_cause_o = FC_BAD_ACCESS;
      paddr_o       = '0;
    end else if (!pte_present) begin
      fault_o       = 1'b1;
      fault_cause_o = FC_NOT_PRESENT;
      paddr_o       = '0;
    end else if (!supervisor_i && pte_sup) begin
      fault_o       = 1'b1;
      fault_cause_o = FC_SUPERVISOR;
      paddr_o       = '0;
    end else if (write_i && in_rom_window) begin
      fault_o       = 1'b1;
      fault_cause_o = FC_ROM_WRITE;
      paddr_o       = '0;
    end else begin
      // Permission checks (r/w/x and RZ) are skipped by protection_blocked_i.
      if (!protection_blocked_i) begin
        if (fetch_i && !pte_x) begin
          fault_o       = 1'b1;
          fault_cause_o = FC_PROTECTION;
        end else if (write_i && !pte_w) begin
          fault_o       = 1'b1;
          fault_cause_o = FC_PROTECTION;
        end else if (is_read && !pte_r) begin
          fault_o       = 1'b1;
          fault_cause_o = FC_PROTECTION;
        end else if (!fetch_i && rz_protect) begin
          fault_o       = 1'b1;
          fault_cause_o = FC_PROTECTION;
        end
      end

      if (fault_o) begin
        paddr_o = '0;
      end else begin
        hit = 1'b1;
      end
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      for (int i = 0; i < VIRT_PAGES; i++) begin
        pte_q[i] <= '0;
      end
      for (int i = 0; i < RZ_GROUPS; i++) begin
        rz_q[i] <= '0;
      end
    end else if (clear_i) begin
      for (int i = 0; i < VIRT_PAGES; i++) begin
        pte_q[i] <= '0;
      end
      for (int i = 0; i < RZ_GROUPS; i++) begin
        rz_q[i] <= '0;
      end
    end else begin
      // Successful access updates referenced/modified.
      if (hit) begin
        pte_q[vpn][P_REF] <= 1'b1;
        if (write_i) begin
          pte_q[vpn][P_MOD] <= 1'b1;
        end
      end

      // RP import: ppn only, four pages per group.
      if (rp_we_i) begin
        for (int j = 0; j < 4; j++) begin
          if ((int'(rp_group_i) * 4 + j) < VIRT_PAGES) begin
            pte_q[int'(rp_group_i) * 4 + j][P_PPN +: PPN_W] <=
              rp_wdata_i[j*PPN_W +: PPN_W];
          end
        end
      end

      // PTE CSR write wins over an RP update of the same entry.
      if (pte_we_i) begin
        pte_q[pte_index_i] <= pte_wdata_i[PTE_W-1:0];
      end

      // RZ import: eight protection bits per group.
      if (rz_we_i) begin
        if (int'(rz_group_i) < RZ_GROUPS) begin
          rz_q[rz_group_i] <= rz_wdata_i[7:0];
        end
      end
    end
  end

endmodule

`endif  // BESM6_MMU_PAGED_SV
