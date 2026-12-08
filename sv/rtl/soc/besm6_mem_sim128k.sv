// besm6_mem_sim128k -- SIMULATION-ONLY 131072 x 48 word memory backend.
//
// This module is a behavioral stand-in for the 128K-word (OS Dubna) machine
// memory.  It is NOT a board backend and must never be synthesized into a
// bitstream: the Tang Mega 138K does not have 6.29 Mb of spare B-SRAM and the
// production 128K profile belongs on external SRAM or the SOM DDR3 (see
// besm6_mem_extsram.sv, besm6_mem_ddr3.sv and docs/mem128-sim.md).  A
// `SYNTHESIS` build therefore trips an explicit $error instead of silently
// turning this array into on-chip RAM.
//
// Interface: identical to besm6_mem_bsram / besm6_mem_extsram -- one
// synchronous single port with the held req/ready handshake used by
// besm6_mem_controller:
//
//   * req_i is sampled on posedge clk; every cycle with req_i high performs
//     one access (the controller deasserts req_i after ready_o).
//   * ready_o is req_i delayed by one clock; rdata_o is the registered word
//     for a read issued in the request cycle.  Read latency is exactly one
//     clock from the request edge to the cycle in which ready_o is high.
//   * write_i selects a store.  be_i is an active-high byte-enable mask over
//     the six 8-bit lanes: be[0] = wdata[7:0] ... be[5] = wdata[47:40].
//     Disabled lanes keep their previous value.  The BESM-6 CPU always emits
//     6'h3F (full word), so a full-word store is bit-identical to
//     besm6_mem_bsram.  With APPLY_BYTE_ENABLES = 0 the mask is ignored and
//     every store is a full 48-bit word.
//   * error_o is registered together with ready_o.  It is raised only when a
//     request addresses a word at or above WORDS; such a request is not
//     aliased onto a lower address and returns rdata_o = 0.  With the default
//     WORDS = 131072 / ADDR_W = 17 the whole 17-bit space is implemented, so
//     error_o never rises.
//
// Simulation conveniences:
//   * ZERO_INIT zero-fills the array at time 0 (no X propagation).
//   * INIT_FILE / INIT_BASE / INIT_WORDS preload a contiguous $readmemh image;
//     +SIM128K_INIT=<path> overrides INIT_FILE at run time.
//   * DUMP_FILE (parameter) or +SIM128K_DUMP=<path> writes the whole array
//     with $writememh at $finish.  dump_to_file(path) does the same on demand
//     and preload_from_file(path, base, count) loads an image at run time.
//
// This module is included in no synthesis file list and has no vendor
// primitive.  It is compiled only by testbenches.
`ifndef BESM6_MEM_SIM128K_SV
`define BESM6_MEM_SIM128K_SV

module besm6_mem_sim128k #(
  // Physical word capacity and its address width.  The defaults are the
  // OS Dubna profile: 131072 words, 17-bit physical addressing.
  parameter int    WORDS              = 131072,
  parameter int    ADDR_W             = 17,
  // 1 = apply be_i on stores, 0 = every store writes the full 48-bit word.
  parameter bit    APPLY_BYTE_ENABLES = 1'b1,
  // 1 = clear the array at time 0 so unwritten words read 0, not X.
  parameter bit    ZERO_INIT          = 1'b1,
  // Contiguous preload window for INIT_FILE.  INIT_WORDS words starting at
  // word address INIT_BASE are loaded; the rest of the array is untouched.
  parameter int    INIT_BASE          = 0,
  parameter int    INIT_WORDS         = WORDS,
  parameter string INIT_FILE          = "",
  parameter string DUMP_FILE          = "",
  // 0 = ignore +SIM128K_DUMP / DUMP_FILE (use on guard instances that share
  // the same plusargs as the main array).
  parameter bit    DUMP_ON_FINISH     = 1'b1
) (
  input  logic                 clk,
  input  logic                 rst,
  input  logic                 req_i,
  input  logic                 write_i,
  input  logic [ADDR_W-1:0]    addr_i,
  input  logic [47:0]          wdata_i,
  input  logic [5:0]           be_i = 6'h3F,
  output logic                 ready_o,
  output logic [47:0]          rdata_o,
  output logic                 error_o
);
  // The declaration guard keeps an invalid parameter from elaborting the
  // array as zero-length; the initial check below reports it.
  localparam int ARRAY_WORDS = (WORDS > 0) ? WORDS : 1;
  localparam int LOAD_WORDS  = (INIT_WORDS <= 0)  ? 0 :
                               (INIT_WORDS > WORDS) ? WORDS : INIT_WORDS;
  localparam int LOAD_BASE   = (INIT_BASE < 0) ? 0 :
                               (INIT_BASE >= WORDS) ? (WORDS - 1) : INIT_BASE;

  (* ram_style = "block" *) logic [47:0] mem [0:ARRAY_WORDS-1];

  logic                 ready_q;
  logic [47:0]          rdata_q;
  logic                 error_q;
  logic                 in_range;
  logic [31:0]          addr_cmp;
  logic [ADDR_W-1:0]    safe_addr;
  logic [5:0]           store_be;
  logic [47:0]          store_mask;
  logic [47:0]          store_word;

  localparam logic [31:0] WORDS_CMP = WORDS;

  assign addr_cmp  = {{(32 - ADDR_W){1'b0}}, addr_i};
  assign in_range  = (addr_cmp < WORDS_CMP);
  assign safe_addr = in_range ? addr_i : {ADDR_W{1'b0}};
  assign store_be  = APPLY_BYTE_ENABLES ? be_i : 6'h3F;

  // Merge enabled byte lanes over the stored word.  For be = 6'h3F this is
  // exactly wdata_i, matching the full-word B-SRAM backend.
  always_comb begin
    store_mask = 48'd0;
    for (int b = 0; b < 6; b = b + 1) begin
      if (store_be[b])
        store_mask = store_mask | (48'hFF << (8 * b));
    end
  end
  assign store_word = (wdata_i & store_mask) |
                      (mem[safe_addr] & ~store_mask);

  // Single synchronous port.  A store and a load never share a cycle.
  always_ff @(posedge clk) begin
    if (req_i && write_i && in_range)
      mem[addr_i] <= store_word;
    else if (req_i && !write_i)
      rdata_q <= in_range ? mem[safe_addr] : 48'd0;
  end

  // ready_o/error_o are the one-cycle-later completion of the request.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      ready_q <= 1'b0;
      error_q <= 1'b0;
    end else begin
      ready_q <= req_i;
      error_q <= req_i && !in_range;
    end
  end

  assign ready_o = ready_q;
  assign rdata_o = rdata_q;
  assign error_o = error_q;

  // ---------------------------------------------------------------------
  // Simulation-only tasks and file I/O.
  // ---------------------------------------------------------------------
  // Overwrite `count` words starting at `base` from a $readmemh image.
  // Out-of-array windows are clamped; zero `count` is ignored.
  task automatic preload_from_file(input string path,
                                   input int    base,
                                   input int    count);
    int lo;
    int hi;
    begin
      if ((path != "") && (count > 0)) begin
        lo = (base < 0) ? 0 : base;
        hi = base + count - 1;
        if (hi >= WORDS) hi = WORDS - 1;
        if (lo <= hi)
          $readmemh(path, mem, lo, hi);
      end
    end
  endtask

  task automatic dump_to_file(input string path);
    begin
      if (path != "")
        $writememh(path, mem);
    end
  endtask

`ifndef SYNTHESIS
  string init_path;
  string dump_path;

  // Array/image initialisation and plusarg overrides.  This is deliberately
  // one block so the plusarg is resolved before $readmemh runs.
  initial begin
    if (WORDS <= 0)
      $error("besm6_mem_sim128k: WORDS must be positive");
    if ((ADDR_W < 1) || (ADDR_W > 30))
      $error("besm6_mem_sim128k: ADDR_W must be in 1..30");
    else if (WORDS > (1 << ADDR_W))
      $error("besm6_mem_sim128k: WORDS=%0d does not fit ADDR_W=%0d",
             WORDS, ADDR_W);

    if (ZERO_INIT) begin
      for (int i = 0; i < ARRAY_WORDS; i = i + 1)
        mem[i] = 48'd0;
    end

    init_path = INIT_FILE;
    if ($value$plusargs("SIM128K_INIT=%s", init_path)) begin
      // plusarg path wins over the elaboration-time parameter
    end
    if ((init_path != "") && (LOAD_WORDS > 0)) begin
      $display("besm6_mem_sim128k: preload %0d words at %0d from %s",
               LOAD_WORDS, LOAD_BASE, init_path);
      preload_from_file(init_path, LOAD_BASE, LOAD_WORDS);
    end

    dump_path = DUMP_ON_FINISH ? DUMP_FILE : "";
    if (DUMP_ON_FINISH &&
        $value$plusargs("SIM128K_DUMP=%s", dump_path)) begin
      // plusarg path wins over the elaboration-time parameter
    end
  end

  // Automatic full-array dump at $finish when a path was configured.
  final begin
    if (dump_path != "") begin
      $display("besm6_mem_sim128k: dump %0d words to %s", ARRAY_WORDS,
               dump_path);
      $writememh(dump_path, mem);
    end
  end
`endif  // SYNTHESIS

`ifdef SYNTHESIS
  // Fail closed if this file is ever pulled into a board build.
  initial begin
    $error("besm6_mem_sim128k is simulation-only; use besm6_mem_extsram or besm6_mem_ddr3 for a board build");
  end
`endif

endmodule

`endif  // BESM6_MEM_SIM128K_SV
