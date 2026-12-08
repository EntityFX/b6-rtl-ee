// Real BESM-6 MMU: РП (assignment/page) registers and РЗ (protection) register.
//
// This is the *architectural* BESM-6 memory mapper, not the generic R/W/X
// paged MMU in besm6_mmu.sv / besm6_mmu_paged.sv.  It reproduces the rules in
// docs/Memory_Mapping.md (source of truth) and the 002 «рег» programming
// details in docs/Peripherals.md:
//
//   * 32 virtual pages of 1 Kword, 15-bit effective address.
//   * Eight 48-bit РП registers, four 10-bit physical page numbers each, for
//     32 unpacked page descriptors.  РП is WRITE-ONLY.
//   * One 32-bit РЗ register, one "closed to data" bit per virtual page.
//     РЗ is WRITE-ONLY.
//   * Instruction fetch: supervisor fetch is ALWAYS physical and never
//     checked.  User fetch is mapped and protected by "РП entry == 0".
//   * Data: mapped iff !БлП, independent of supervisor/user.  Protection is
//     the РЗ bit unless БлЗ, and applies to the supervisor too; the
//     supervisor + БлП + address < 010 (ТО-8) switch-register exemption is
//     reproduced.
//   * Address bit 16 ("already physical" tag) is exposed as the optional
//     phys_in / paddr_phys pair.  Unmapped addresses only reach the low 32K,
//     exactly like the hardware's 16-bit tagged address.
//
// Out of scope here (separate modules or future work): the свёртка parity
// tags, the БРЗ write-back cache and the БРС prefetch buffer.
//
// Programming port (002 «рег»):
//   reg_sel 6'o20..6'o27 -> РП0..РП7 (four packed descriptors per write)
//   reg_sel 6'o30..6'o33 -> РЗ byte 0..3 (accumulator bits 21..28)
//   other reg_sel values are ignored (write-only, no read-back path).
//
// РП packing (Peripherals.md, "Packing of the page registers"):
//   for page j = 0..3 of the quartet:
//     ppn[4:0] <- reg_data[5*j +: 5]     (acc bits 5j+1 .. 5j+5)
//     ppn[5]   <- reg_data[28 + j]       (acc bit 29+j)
//     ppn[6]   <- reg_data[32 + j]       (acc bit 33+j)
//     ppn[7]   <- reg_data[36 + j]       (acc bit 37+j)
//     ppn[8]   <- reg_data[40 + j]       (acc bit 41+j)
//     ppn[9]   <- reg_data[44 + j]       (acc bit 45+j)
//   The high-bit positions depend on j only, not on the РП group index.
//
// РЗ packing (Memory_Mapping.md, "Packing of the protection register"):
//   reg 6'o30+g installs reg_data[20 +: 8] (acc bits 21..28) as РЗ bits
//   8g..8g+7.  Accumulator bit 21 is the *least* significant bit, so it is
//   the protection bit of page 8g.
//
// Physical page number storage is always 10 bits (the hardware field width);
// translation consumes the low PPN_W = PADDR_W - 10 of them.  With the default
// PADDR_W = 17 (128 Kwords) that is 7 bits (128 pages); PADDR_W = 19 gives the
// real 512K/9-bit machine, and PADDR_W = 20 exposes all 10 page bits.
//
// Lookup is combinational; only the РП/РЗ register file is clocked.
`ifndef BESM6_MMU_RP_SV
`define BESM6_MMU_RP_SV

module besm6_mmu_rp #(
  // Physical word-address width.  Default 17 = 128 Kwords (PPN_W = 7).
  parameter int PADDR_W = 17
) (
  input  logic clk,
  input  logic rst,
  input  logic clear,          // soft clear of РП/РЗ, same effect as rst

  // 002 «рег» programming port (write-only).
  input  logic        reg_we,
  input  logic [5:0]  reg_sel,   // 6'o20..6'o27 = РП0..РП7, 6'o30..6'o33 = РЗ
  input  logic [47:0] reg_data,  // accumulator word

  // Translation request.
  input  logic [14:0] vaddr,       // 15-bit effective address
  input  logic        is_fetch,    // 1 = instruction fetch, 0 = data
  input  logic        is_write,    // meaningful when is_fetch = 0
  input  logic        supervisor,  // RUU РежЭ | РежПр
  input  logic        mmap_disable,// БлП (data mapping off)
  input  logic        prot_disable,// БлЗ (data protection off)
  input  logic        phys_in,     // bit-16 "already physical" tag (optional)

  // Result.
  output logic [PADDR_W-1:0] paddr,
  output logic               paddr_phys,  // 1 = paddr is already physical
  output logic               fault,
  output logic [1:0]         fault_kind,  // FK_NONE / FK_INSN_PROT / FK_OPRND_PROT
  output logic [4:0]         fault_page
);

  localparam int OFFSET_W = 10;
  localparam int PPN_W    = PADDR_W - OFFSET_W;
  // Architectural physical-page field is 10 bits wide (see Memory_Mapping.md).
  localparam int PPN_STORE_W = 10;
  // Effective page-number mask: the hardware masks the packed field to the
  // physical size at write time.  We keep the raw 10 bits but mask here so the
  // zero-descriptor protection and translation agree with PADDR_W.
  localparam logic [9:0] PPN_MASK = 10'h3FF >> (10 - PPN_W);

  localparam logic [1:0] FK_NONE       = 2'd0;
  localparam logic [1:0] FK_INSN_PROT  = 2'd1;
  localparam logic [1:0] FK_OPRND_PROT = 2'd2;

  // РП is 8 x 48 bits; the unpacked copy (TLB[32]) is what translation reads.
  logic [PPN_STORE_W-1:0] tlb_q [0:31];
  // РЗ is 32 bits, one closed-to-data bit per virtual page.
  logic [31:0]            rz_q;

  logic [4:0]        vpn;
  logic [9:0]        offset;
  logic [PPN_W-1:0]  page_frame;
  logic              data_mapped;
  logic              mapped;
  logic              rz_closed;
  logic              prot_exempt;

  assign vpn        = vaddr[14:10];
  assign offset     = vaddr[9:0];
  assign page_frame = tlb_q[vpn][PPN_W-1:0];

  // Data is mapped iff БлП is clear, regardless of mode.  A pre-resolved
  // (bit-16) address always bypasses mapping.
  assign data_mapped = ~mmap_disable & ~phys_in;

  // Instruction fetch is mapped iff not supervisor; БлП has no effect on
  // fetch.  A pre-resolved address bypasses that too.
  assign mapped = is_fetch ? (~supervisor & ~phys_in) : data_mapped;

  // РЗ is indexed by the page of the incoming 15-bit address.  When mapping
  // is off this is a physical page (low 32K); when on, the virtual page.  The
  // numeric bits are the same, so one index serves both, matching the
  // hardware rule "the check is on addr >> 10".
  assign rz_closed = rz_q[vpn];

  // ТО-8 erratum: supervisor + БлП + address < 010 (physical words 0..7,
  // the switch registers) is exempt from protection.
  assign prot_exempt = supervisor & mmap_disable & (vaddr < 15'd8);

  always_comb begin
    fault      = 1'b0;
    fault_kind = FK_NONE;
    fault_page = vpn;
    paddr_phys = ~mapped;
    paddr      = mapped ? {page_frame, offset} : PADDR_W'(vaddr);

    if (is_fetch) begin
      // Supervisor fetch always executes from physical memory and is never
      // checked.  User fetch is non-executable iff its effective РП entry is
      // zero (the hardware masks the field to the physical size).
      if (!supervisor && !phys_in &&
          ((tlb_q[vpn] & PPN_MASK) == 10'd0)) begin
        fault      = 1'b1;
        fault_kind = FK_INSN_PROT;
        fault_page = vpn;
        paddr      = '0;
      end
    end else begin
      // Data protection: РЗ unless БлЗ, with the ТО-8 exemption.  Applies to
      // the supervisor exactly as to the user.
      if (!prot_disable && !prot_exempt && rz_closed) begin
        fault      = 1'b1;
        fault_kind = FK_OPRND_PROT;
        fault_page = vpn;
        paddr      = '0;
      end
    end
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      for (int i = 0; i < 32; i++) begin
        tlb_q[i] <= '0;
      end
      rz_q <= '0;
    end else if (clear) begin
      for (int i = 0; i < 32; i++) begin
        tlb_q[i] <= '0;
      end
      rz_q <= '0;
    end else if (reg_we) begin
      if (reg_sel >= 6'o20 && reg_sel <= 6'o27) begin
        // Four page descriptors per write.  The scattered high-bit positions
        // depend on the descriptor index j, not on the РП group.
        for (int j = 0; j < 4; j++) begin
          tlb_q[(int'(reg_sel) - 6'o20) * 4 + j][0  +: 5] <= reg_data[5*j +: 5];
          tlb_q[(int'(reg_sel) - 6'o20) * 4 + j][5]        <= reg_data[28 + j];
          tlb_q[(int'(reg_sel) - 6'o20) * 4 + j][6]        <= reg_data[32 + j];
          tlb_q[(int'(reg_sel) - 6'o20) * 4 + j][7]        <= reg_data[36 + j];
          tlb_q[(int'(reg_sel) - 6'o20) * 4 + j][8]        <= reg_data[40 + j];
          tlb_q[(int'(reg_sel) - 6'o20) * 4 + j][9]        <= reg_data[44 + j];
        end
      end else if (reg_sel >= 6'o30 && reg_sel <= 6'o33) begin
        // Accumulator bits 21..28 -> РЗ byte g (pages 8g..8g+7, bit 21 = page
        // 8g).  reg_data[20 +: 8] is exactly those eight bits.
        rz_q[(int'(reg_sel) - 6'o30) * 8 +: 8] <= reg_data[20 +: 8];
      end
      // Any other reg_sel is not a decoded РП/РЗ register: ignored.
    end
  end

endmodule

`endif  // BESM6_MMU_RP_SV
