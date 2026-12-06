// Compact debug bundle for the platform-agnostic text video/UI core.
//
// The core only consumes this bundle; it does not reach into the CPU.  The
// integration wrapper is responsible for sampling the pipeline/golden core
// (or any other producer) on `clk` before driving `dbg_i`.  All fields are
// packed, so the whole bundle is one flat port for synthesis and testbenches.
//
// Layout (MSB first):
//   a            48-bit A
//   y            48-bit Y
//   k            48-bit K
//   h            48-bit H
//   opcode       48-bit instruction word / opcode
//   pte          48-bit MMU PTE (or PTE payload)
//   m            M1..M15, 15 bits each, M1 at m[14:0] (M0 is constant zero)
//   pc           15-bit PC / instruction address (K)
//   ea           15-bit effective address (data-memory EA)
//   r            6-bit R
//   irq          6-bit IRQ bitmap
//   stage        3-bit pipeline stage (PIPE core; 0 for GOLDEN)
//   c_o          15-bit change register C (the value, not the apply bit)
//   c_active     1-bit C apply/active flag (the old 1-bit `c`)
//   mmu_fault    1-bit MMU fault
`ifndef BESM6_VIDEO_PKG_SV
`define BESM6_VIDEO_PKG_SV

package besm6_video_pkg;

  typedef struct packed {
    logic [47:0]  a;
    logic [47:0]  y;
    logic [47:0]  k;
    logic [47:0]  h;
    logic [47:0]  opcode;
    logic [47:0]  pte;
    logic [224:0] m;          // M1..M15, 15 bits each; M1 in m[14:0]
    logic [14:0]  pc;
    logic [14:0]  ea;         // effective address (0 when unavailable)
    logic [5:0]   r;
    logic [5:0]   irq;
    logic [2:0]   stage;
    logic [14:0]  c_o;         // 15-bit change register C
    logic         c_active;    // apply-C flag
    logic         mmu_fault;
  } besm6_video_dbg_t;

endpackage

`endif  // BESM6_VIDEO_PKG_SV
