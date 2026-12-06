// Inferred single-port 48-bit block memory for the BESM-6 SoC.
//
// This is the on-chip B-SRAM backend used by the Tang Mega 138K 32K and 64K
// word profiles.  It deliberately contains no vendor primitive and no
// simulation task: a synthesizer infers block RAM from the registered read
// array.  The requested 48-bit word is 1.5 Mb at 32K words and 3.0 Mb at 64K
// words; the part has 6.12 Mb of B-SRAM, so both fit with room for the rest of
// the design.  128K words (6.29 Mb) does not fit and must not select this
// backend (see besm6_mem_ddr3.sv / besm6_mem_extsram.sv).
//
// Handshake: req_i is held until ready_o; the array accepts one request at a
// time and returns ready_o exactly one cycle later.  Read data is registered
// with the same edge as ready_o.  BESM-6 words are full 48-bit words, so the
// byte-enable metadata from the memory controller is not applied here (the
// controller documents be/size as metadata on this path).
`ifndef BESM6_MEM_BSRAM_SV
`define BESM6_MEM_BSRAM_SV

module besm6_mem_bsram #(
  parameter int WORDS  = 32768,
  parameter int ADDR_W = 15
) (
  input  logic                 clk,
  input  logic                 rst,
  input  logic                 req_i,
  input  logic                 write_i,
  input  logic [ADDR_W-1:0]    addr_i,
  input  logic [47:0]          wdata_i,
  output logic                 ready_o,
  output logic [47:0]          rdata_o,
  output logic                 error_o
);
  (* ram_style = "block" *) logic [47:0] mem [0:WORDS-1];
  logic        ready_q;
  logic [47:0] rdata_q;

  // Canonical inferred single-port RAM: no reset on the array, registered
  // read.  Yosys memory_libmap maps a 48-bit word to 3 x SPX9 (or equivalent)
  // BSRAM blocks; putting the array inside an async-reset always_ff instead
  // makes synthesis fall back to ~49K flip-flops per 1024 words.
  always_ff @(posedge clk) begin
    if (req_i && write_i)
      mem[addr_i] <= wdata_i;
    if (req_i && !write_i)
      rdata_q <= mem[addr_i];
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      ready_q <= 1'b0;
    else
      ready_q <= req_i;
  end

  assign ready_o = ready_q;
  assign rdata_o = rdata_q;
  assign error_o = 1'b0;
endmodule

`endif  // BESM6_MEM_BSRAM_SV
