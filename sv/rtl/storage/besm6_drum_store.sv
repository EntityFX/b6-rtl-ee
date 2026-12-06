// Drum backend for the BESM-6 media address map.
//
// besm6_media exposes the 24 drum controllers (units 0..23) as the first
// 24*32768 words of its 21-bit external media address space.  This module is
// that drum range's storage backend.
//
// Two implementations share one word interface:
//
//   * simulation (`BESM6_SIM`): a full behavioural array of DRUM_BANKS *
//     DRUM_WORDS words (24 * 32768 * 48 bit = 37.7 Mbit).  This models the
//     intended DDR3 drum store without requiring a vendor DDR3 controller.
//
//   * synthesis (no `BESM6_SIM`): a BSRAM fallback of BSRAM_BANKS * DRUM_WORDS
//     words.  The GW5AST-138 has 6.12 Mbit of BSRAM; 32K main memory uses
//     about 96 blocks, so one 32K-word drum bank (1.5 Mbit, another ~96
//     blocks) still fits.  With BSRAM_BANKS < DRUM_BANKS, accesses to the
//     missing banks are either an explicit error (ALIAS_BANKS=0) or aliased
//     modulo BSRAM_BANKS (ALIAS_BANKS=1).  ALIAS_BANKS=1 is a prototype mode,
//     not a faithful 24-drum machine.
//
// The interface is deliberately controller-agnostic: a future DDR3 wrapper
// (Gowin DDR3 Memory Controller IP, or another controller) can replace the
// synthesis storage while keeping the same req/ready/addr/wdata/rdata/error
// contract.  The DDR3 path must add a page/line cache to hide controller
// latency; the BSRAM fallback is single-cycle (registered read).
`ifndef BESM6_DRUM_STORE_SV
`define BESM6_DRUM_STORE_SV

module besm6_drum_store #(
  parameter int MEDIA_ADDR_W = 21,
  parameter int DRUM_WORDS   = 32768,
  parameter int DRUM_BANKS   = 24,
  parameter int BSRAM_BANKS  = 1,
  parameter bit ALIAS_BANKS  = 1'b0
) (
  input  logic                    clk,
  input  logic                    rst,

  input  logic                    rd_req_i,
  input  logic [MEDIA_ADDR_W-1:0] rd_addr_i,
  output logic                    rd_ready_o,
  output logic [47:0]             rd_rdata_o,
  output logic                    rd_error_o,

  input  logic                    wr_req_i,
  input  logic [MEDIA_ADDR_W-1:0] wr_addr_i,
  input  logic [47:0]             wr_wdata_i,
  output logic                    wr_ready_o,
  output logic                    wr_error_o,

  input  logic                    flush_i,
  output logic                    flush_done_o
);
  localparam int WORD_W = (DRUM_WORDS <= 1) ? 1 : $clog2(DRUM_WORDS);
  localparam int BANK_W = MEDIA_ADDR_W - WORD_W;
  localparam int STORE_WORDS = (BSRAM_BANKS > 0) ? BSRAM_BANKS * DRUM_WORDS : 1;

  // Address decode: drum bank in the high bits, word in the low bits.
  function automatic logic [BANK_W-1:0] addr_bank(input logic [MEDIA_ADDR_W-1:0] a);
    addr_bank = a[WORD_W +: BANK_W];
  endfunction
  function automatic logic [WORD_W-1:0] addr_word(input logic [MEDIA_ADDR_W-1:0] a);
    addr_word = a[WORD_W-1:0];
  endfunction

  logic [BANK_W-1:0] rd_bank, wr_bank;
  logic [WORD_W-1:0] rd_word, wr_word;
  logic              rd_bad, wr_bad;
  logic [BANK_W-1:0] rd_bank_eff, wr_bank_eff;
  int                rd_idx, wr_idx;

  assign rd_bank = addr_bank(rd_addr_i);
  assign rd_word = addr_word(rd_addr_i);
  assign wr_bank = addr_bank(wr_addr_i);
  assign wr_word = addr_word(wr_addr_i);

`ifdef BESM6_SIM
  // Full behavioural drum store: 24 banks as the intended DDR3 image.
  (* ram_style = "block" *) logic [47:0] mem [0:DRUM_BANKS*DRUM_WORDS-1];
  assign rd_bad = (rd_bank >= DRUM_BANKS);
  assign wr_bad = (wr_bank >= DRUM_BANKS);
  assign rd_bank_eff = rd_bank;
  assign wr_bank_eff = wr_bank;
`else
  // BSRAM fallback.  Only BSRAM_BANKS banks exist on chip.
  (* ram_style = "block" *) logic [47:0] mem [0:STORE_WORDS-1];
  assign rd_bad = (rd_bank >= DRUM_BANKS) ||
                  (!ALIAS_BANKS && (rd_bank >= BSRAM_BANKS));
  assign wr_bad = (wr_bank >= DRUM_BANKS) ||
                  (!ALIAS_BANKS && (wr_bank >= BSRAM_BANKS));
  assign rd_bank_eff = (rd_bank < BSRAM_BANKS) ? rd_bank :
                       (ALIAS_BANKS ? (rd_bank % BSRAM_BANKS) : '0);
  assign wr_bank_eff = (wr_bank < BSRAM_BANKS) ? wr_bank :
                       (ALIAS_BANKS ? (wr_bank % BSRAM_BANKS) : '0);
`endif

  always_comb begin
`ifdef BESM6_SIM
    rd_idx = rd_bank_eff * DRUM_WORDS + rd_word;
    wr_idx = wr_bank_eff * DRUM_WORDS + wr_word;
`else
    // With BSRAM_BANKS=0 there is no storage; keep the index in range and let
    // rd_bad/wr_bad report the error.
    rd_idx = (BSRAM_BANKS > 0) ? (rd_bank_eff * DRUM_WORDS + rd_word) : 0;
    wr_idx = (BSRAM_BANKS > 0) ? (wr_bank_eff * DRUM_WORDS + wr_word) : 0;
`endif
  end

  logic rd_ready_q;
  logic [47:0] rd_rdata_q;
  logic rd_error_q;
  logic wr_ready_q;
  logic wr_error_q;
  logic flush_done_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_ready_q   <= 1'b0;
      rd_rdata_q   <= 48'd0;
      rd_error_q   <= 1'b0;
      wr_ready_q   <= 1'b0;
      wr_error_q   <= 1'b0;
      flush_done_q <= 1'b0;
    end else begin
      rd_ready_q   <= 1'b0;
      wr_ready_q   <= 1'b0;
      flush_done_q <= 1'b0;

      if (rd_req_i) begin
        rd_rdata_q <= mem[rd_idx];
        rd_error_q <= rd_bad;
        rd_ready_q <= 1'b1;
      end

      if (wr_req_i) begin
        if (!wr_bad)
          mem[wr_idx] <= wr_wdata_i;
        wr_error_q <= wr_bad;
        wr_ready_q <= 1'b1;
      end

      if (flush_i)
        flush_done_q <= 1'b1;
    end
  end

  assign rd_ready_o = rd_ready_q;
  assign rd_rdata_o = rd_rdata_q;
  assign rd_error_o = rd_error_q;
  assign wr_ready_o = wr_ready_q;
  assign wr_error_o = wr_error_q;
  assign flush_done_o = flush_done_q;
endmodule

`endif  // BESM6_DRUM_STORE_SV
