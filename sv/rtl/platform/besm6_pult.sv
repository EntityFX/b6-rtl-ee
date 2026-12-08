// besm6_pult -- BESM-6 operator panel: switch registers, pult program 9.
//
// This block is the standalone front-panel side of the OS Dubna boot path.  It
// contains no CPU state and no memory; the integration wires its panel outputs
// into the CPU read path and its request/boot outputs into the native I/O and
// start logic (see docs/pult.md and docs/os-dubna-boot-plan.md, 1.3-1.5/3.5).
//
// ---------------------------------------------------------------------------
// Switch registers TR1..TR7
// ---------------------------------------------------------------------------
// The real machine has seven 48-bit switch registers at physical words 1..7.
// This block keeps them in registers that reset to the documented boot values
// of BUILD/boot_dubna-25.b6 (drum 25).  A host/debug port (sw_*) can deposit a
// new value, matching SIMH `d 1..7 value`; a CPU store to 1..7 must NOT change
// a switch (it flushes the write cache), so no CPU write port exists here.
//
// TR7 defaults to 48'o0000000001401200, the КУС of drum 25 (unit field 5 =
// drum 25, cylinder 0, read, page mode).  Drum 25 starts at zone 0240 of
// dubdrum2.bin; the "zone 0240" in the gap plan is that image offset, not a
// separate field of the control word.
//
// ---------------------------------------------------------------------------
// Panel read mux (physical addresses 0..7)
// ---------------------------------------------------------------------------
// panel*_o / panel_rdata_o present the word the CPU must see for physical
// addresses 1..7.  With program 0 the switches are read.  With program 9,
// addresses 1..6 are the hardwired bootstrap words and address 7 is TR7 (the
// drum КУС), exactly like SIMH pult[9].  Address 0 is the black hole: 0,
// panel_hit_o = 0.
//
// ---------------------------------------------------------------------------
// Hardwired program 9
// ---------------------------------------------------------------------------
// Six words plus the word-0 mask 0176 (bits 1..6 hardwired, bit 7 = TR7):
//
//   mask 0176
//   1: VTM -31(1), XTA 7      0240 77741(1) | 010 7
//   2: EXT 2, VTM 60000(2)    033 2 | 0240 60000(2)
//   3: ATI, VLM 3(2)          040 0 | 0370 3(2)
//   4: ARX 6, VLM 2(1)        013 6 | 0370 2(1)
//   5: STOP 1, UJ 5           0330 1 | 0300 5
//   6: =10004                 increment: +1 memory page (12th bit) and +1 zone
//
// Only programs 0 (switches) and 9 are modelled; any other program selection
// falls back to the switch registers.
//
// Words 1..5 are the low 48 bits of the SIMH literals in BESM6/besm6_mmu.c,
// pult[9].  Word 6 is 0000000000010004 in the besm6/simh fork cited by the OS
// documentation.  Upstream simh/simh currently has 0000000000010001, which
// cannot advance the drum zone (native I/O decodes the zone from bits 9:2);
// 10004 is the functional value and matches the corpus plan.  See docs/pult.md.
//
// The ROM is exposed directly (rom_addr_i/rom_rdata_o/rom_hit_o) and a start
// interface drives the CPU to physical address 1 (boot_k_o/boot_h_o/boot_go_o).
// This is the preferred, faithful path: the CPU itself executes program 9 over
// the native 033 drum DMA.  A small page-load sequencer is available only as a
// documented fallback (BOOT_SEQUENCER = 1); it performs the same 32-page load
// from drum 25 and jumps to 1000, but bypasses the CPU.
//
// ---------------------------------------------------------------------------
// PAGES
// ---------------------------------------------------------------------------
// PAGES = 32 is the faithful pult-9 loop (M1 = -31).  PAGES = 35 is the
// experimental reading of "Д=035 ЗОН": it widens the loop constant and the
// fallback sequencer.  It is NOT a hardware option.  Read as decimal 35, the
// load crosses from drum 25 (unit 5, 32 tracks) into drum 26; read as octal
// 035 = 29 it still fits.  The open question is documented in docs/pult.md.
//
// No initial block, no $readmemh/$readmemb, no plusargs, explicit reset.
`ifndef BESM6_PULT_SV
`define BESM6_PULT_SV

module besm6_pult #(
  // Faithful pult-9 loop count is 32; 35 is the documented experiment.
  parameter int unsigned PAGES = 32,
  // Switch-register defaults: BUILD/boot_dubna-25.b6 (drum 25 boot).
  parameter logic [47:0] TR1_DEFAULT = 48'o2000000040000364,
  parameter logic [47:0] TR2_DEFAULT = 48'o0730000000000001,
  parameter logic [47:0] TR3_DEFAULT = 48'o0000000000000000,
  parameter logic [47:0] TR4_DEFAULT = 48'o0000000077777777,
  parameter logic [47:0] TR5_DEFAULT = 48'o0000000100000000,
  parameter logic [47:0] TR6_DEFAULT = 48'o7417777700000160,
  parameter logic [47:0] TR7_DEFAULT = 48'o0000000001401200,
  // Fallback sequencer only.  START_ZONE is drum 25 track 0 in the image.
  parameter bit BOOT_SEQUENCER = 1'b0,
  parameter logic [11:0] START_ZONE = 12'o240,
  parameter logic [14:0] SEQ_JUMP_ADDR = 15'o1000
) (
  input  logic        clk,
  input  logic        rst,

  // Switch-register host/debug port.  sw_sel_i is 1..7; out-of-range writes
  // are ignored.  This is not a CPU port (a CPU store to 1..7 flushes БРЗ).
  input  logic        sw_we_i,
  input  logic [2:0]  sw_sel_i,
  input  logic [47:0] sw_data_i,

  output logic [47:0] tr1_o,
  output logic [47:0] tr2_o,
  output logic [47:0] tr3_o,
  output logic [47:0] tr4_o,
  output logic [47:0] tr5_o,
  output logic [47:0] tr6_o,
  output logic [47:0] tr7_o,

  // Panel read mux.  panel_addr_i is the physical address (0..7).
  input  logic [2:0]  panel_addr_i,
  output logic [47:0] panel_rdata_o,
  output logic        panel_hit_o,
  // Per-address view, for a SoC that muxes separate panel wires.
  output logic [47:0] panel1_o,
  output logic [47:0] panel2_o,
  output logic [47:0] panel3_o,
  output logic [47:0] panel4_o,
  output logic [47:0] panel5_o,
  output logic [47:0] panel6_o,
  output logic [47:0] panel7_o,

  // Operator request button.  panel_req_o is the level to OR into ГРП bit 32
  // (native I/O panel_req_i).  The latch stays set until req_clear_i or reset.
  input  logic        req_button_i,
  input  logic        req_clear_i,
  output logic        panel_req_o,

  // Panel program selection: 0 = switches, 9 = hardwired drum bootstrap.
  input  logic [3:0]  program_i,

  // Start the faithful ROM+CPU path.  boot_go_o is a one-cycle pulse; the CPU
  // must load K = boot_k_o, H = boot_h_o and run.  Program 9 starts at
  // physical word 1.
  input  logic        boot_start_i,
  output logic [14:0] boot_k_o,
  output logic        boot_h_o,
  output logic        boot_go_o,

  // Direct ROM view (address 0 = mask 0176, 1..6 = bootstrap words).
  input  logic [2:0]  rom_addr_i,
  output logic [47:0] rom_rdata_o,
  output logic        rom_hit_o,

  // -------------------------------------------------------------------------
  // Fallback page-load sequencer (BOOT_SEQUENCER = 1).  With the parameter at
  // 0 every seq_* output is tied low and the inputs are ignored.
  // -------------------------------------------------------------------------
  input  logic        seq_start_i,
  output logic        seq_busy_o,
  output logic        seq_done_o,
  output logic        seq_jump_o,
  output logic [14:0] seq_jump_addr_o,
  // Read one zone (8 service words + 1024 data words) from the drum image.
  output logic        seq_media_req_o,
  output logic [11:0] seq_media_zone_o,
  output logic [10:0] seq_media_word_o,
  input  logic [47:0] seq_media_rdata_i,
  input  logic        seq_media_ready_i,
  // Write each word to memory: service words to 020..027, data to page*1024.
  output logic        seq_mem_we_o,
  output logic [16:0] seq_mem_addr_o,
  output logic [47:0] seq_mem_wdata_o,
  input  logic        seq_mem_ready_i
);

  // ---------------------------------------------------------------------------
  // Hardwired program 9 image.
  // ---------------------------------------------------------------------------
  localparam logic [47:0] ROM_MASK = 48'h00000000007E;  // 0176: words 1..6 wired
  // VTM -(PAGES-1)(1): long opcode 0240, r=1, address field = -(PAGES-1).
  localparam logic [14:0] W1_ADDR =
      15'((-(PAGES - 1)) & 15'h7FFF);
  localparam logic [47:0] ROM_W1 = {24'h1A0000 | {9'd0, W1_ADDR}, 24'h008007};
  localparam logic [47:0] ROM_W2 = 48'h01B0022A6000;  // 033 2, 0240 60000(2)
  localparam logic [47:0] ROM_W3 = 48'h0200002F8003;  // 040 0, 0370 3(2)
  localparam logic [47:0] ROM_W4 = 48'h00B0061F8002;  // 013 6, 0370 2(1)
  localparam logic [47:0] ROM_W5 = 48'h0D80010C0005;  // 0330 1, 0300 5
  localparam logic [47:0] ROM_W6 = 48'h000000001004;  // =10004

  function automatic logic [47:0] rom_word(input logic [2:0] idx);
    begin
      case (idx)
        3'd0:    rom_word = ROM_MASK;
        3'd1:    rom_word = ROM_W1;
        3'd2:    rom_word = ROM_W2;
        3'd3:    rom_word = ROM_W3;
        3'd4:    rom_word = ROM_W4;
        3'd5:    rom_word = ROM_W5;
        3'd6:    rom_word = ROM_W6;
        default: rom_word = 48'd0;
      endcase
    end
  endfunction

  assign rom_rdata_o = rom_word(rom_addr_i);
  assign rom_hit_o   = (rom_addr_i <= 3'd6);

  // ---------------------------------------------------------------------------
  // Switch registers TR1..TR7.
  // ---------------------------------------------------------------------------
  logic [47:0] tr_q [1:7];

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      tr_q[1] <= TR1_DEFAULT;
      tr_q[2] <= TR2_DEFAULT;
      tr_q[3] <= TR3_DEFAULT;
      tr_q[4] <= TR4_DEFAULT;
      tr_q[5] <= TR5_DEFAULT;
      tr_q[6] <= TR6_DEFAULT;
      tr_q[7] <= TR7_DEFAULT;
    end else if (sw_we_i && (sw_sel_i != 3'd0)) begin
      tr_q[sw_sel_i] <= sw_data_i;
    end
  end

  assign tr1_o = tr_q[1];
  assign tr2_o = tr_q[2];
  assign tr3_o = tr_q[3];
  assign tr4_o = tr_q[4];
  assign tr5_o = tr_q[5];
  assign tr6_o = tr_q[6];
  assign tr7_o = tr_q[7];

  // ---------------------------------------------------------------------------
  // Panel read mux.  Program 9 overlays 1..6 with the ROM; 7 stays TR7.
  // ---------------------------------------------------------------------------
  wire program9 = (program_i == 4'd9);

  function automatic logic [47:0] panel_word(input logic [2:0] addr);
    begin
      if ((addr == 3'd0))
        panel_word = 48'd0;                 // black hole
      else if (program9 && (addr <= 3'd6))
        panel_word = rom_word(addr);        // hardwired bootstrap
      else
        panel_word = tr_q[addr];            // switches (addr 1..7)
    end
  endfunction

  assign panel_rdata_o = panel_word(panel_addr_i);
  assign panel_hit_o   = (panel_addr_i != 3'd0);
  assign panel1_o      = panel_word(3'd1);
  assign panel2_o      = panel_word(3'd2);
  assign panel3_o      = panel_word(3'd3);
  assign panel4_o      = panel_word(3'd4);
  assign panel5_o      = panel_word(3'd5);
  assign panel6_o      = panel_word(3'd6);
  assign panel7_o      = panel_word(3'd7);

  // ---------------------------------------------------------------------------
  // Operator request ("запрос"): sticky until explicitly cleared.
  // ---------------------------------------------------------------------------
  logic req_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      req_q <= 1'b0;
    else if (req_button_i)
      req_q <= 1'b1;
    else if (req_clear_i)
      req_q <= 1'b0;
  end

  assign panel_req_o = req_q;

  // ---------------------------------------------------------------------------
  // Faithful ROM+CPU start interface.
  // ---------------------------------------------------------------------------
  logic boot_go_q;

  assign boot_k_o = program9 ? 15'd1 : 15'd0;
  assign boot_h_o = 1'b0;
  assign boot_go_o = boot_go_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      boot_go_q <= 1'b0;
    else
      boot_go_q <= boot_start_i && program9;
  end

  // ---------------------------------------------------------------------------
  // Optional page-load sequencer (documented fallback).
  // ---------------------------------------------------------------------------
  generate
    if (BOOT_SEQUENCER) begin : g_seq
      localparam logic [1:0] S_IDLE  = 2'd0;
      localparam logic [1:0] S_READ  = 2'd1;
      localparam logic [1:0] S_WRITE = 2'd2;

      logic [1:0]  state_q;
      logic        busy_q;
      logic        done_q;
      logic        jump_q;
      logic [6:0]  page_q;
      logic [10:0] word_q;
      logic [47:0] data_q;
      logic [16:0] addr_tmp;

      assign seq_busy_o      = busy_q;
      assign seq_done_o      = done_q;
      assign seq_jump_o      = jump_q;
      assign seq_jump_addr_o = SEQ_JUMP_ADDR;

      assign seq_media_req_o  = busy_q && (state_q == S_READ);
      assign seq_media_zone_o = START_ZONE + {5'd0, page_q};
      assign seq_media_word_o = word_q;

      assign seq_mem_we_o = busy_q && (state_q == S_WRITE);

      always_comb begin
        if (word_q < 11'd8)
          addr_tmp = 17'd16 + {6'd0, word_q};            // 020..027
        else
          addr_tmp = (page_q * 17'd1024) + {6'd0, word_q} - 17'd8;
        seq_mem_addr_o  = addr_tmp;
        seq_mem_wdata_o = data_q;
      end

      always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
          state_q <= S_IDLE;
          busy_q  <= 1'b0;
          done_q  <= 1'b0;
          jump_q  <= 1'b0;
          page_q  <= 7'd0;
          word_q  <= 11'd0;
          data_q  <= 48'd0;
        end else begin
          jump_q <= 1'b0;
          case (state_q)
            S_IDLE: begin
              if (seq_start_i) begin
                busy_q  <= 1'b1;
                done_q  <= 1'b0;
                page_q  <= 7'd0;
                word_q  <= 11'd0;
                state_q <= S_READ;
              end
            end

            S_READ: begin
              if (seq_media_ready_i) begin
                data_q  <= seq_media_rdata_i;
                state_q <= S_WRITE;
              end
            end

            S_WRITE: begin
              if (seq_mem_ready_i) begin
                if (word_q == 11'd1031) begin
                  if (page_q == 7'(PAGES - 1)) begin
                    busy_q  <= 1'b0;
                    done_q  <= 1'b1;
                    jump_q  <= 1'b1;
                    state_q <= S_IDLE;
                  end else begin
                    page_q  <= page_q + 7'd1;
                    word_q  <= 11'd0;
                    state_q <= S_READ;
                  end
                end else begin
                  word_q  <= word_q + 11'd1;
                  state_q <= S_READ;
                end
              end
            end

            default: state_q <= S_IDLE;
          endcase
        end
      end
    end else begin : g_no_seq
      // Keep the fallback inputs referenced when the sequencer is compiled out.
      wire unused_seq = &{seq_start_i, seq_media_rdata_i,
                          seq_media_ready_i, seq_mem_ready_i};
      assign seq_busy_o      = 1'b0;
      assign seq_done_o      = 1'b0;
      assign seq_jump_o      = 1'b0;
      assign seq_jump_addr_o = 15'd0;
      assign seq_media_req_o = 1'b0;
      assign seq_media_zone_o = 12'd0;
      assign seq_media_word_o = 11'd0;
      assign seq_mem_we_o    = 1'b0;
      assign seq_mem_addr_o  = 17'd0;
      assign seq_mem_wdata_o = 48'd0;
    end
  endgenerate

endmodule

`endif  // BESM6_PULT_SV
