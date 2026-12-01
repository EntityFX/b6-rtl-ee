// MONSYS bootstrap ROM / loader.
//
// Holds the two constant blocks that the C# reference
// (Besm6.Runtime.Loading.MonsysBootstrapper) writes into guest memory before
// starting the CPU:
//
//   * 12 loader words at 1032..1043 (octal 2010..2023), the code executed from
//     K = 1032, left half (H = 0);
//   * a 9-word table at 1536..1544 (octal 3000..3010), referenced by that
//     loader code.
//
// The reset vector is exported directly as K = 1032, H = 0, matching
// Cpu.StartAt(1032).
//
// Two ways for a SoC to use the contents:
//
//   1. Alias / overlay: the synchronous read port (rd_*) and the combinational
//      overlay port (ov_*) both decode the same constant image.  A SoC can mux
//      rd_rdata_o into the memory read path when rd_hit_o is asserted, so the
//      ROM overlays (or substitutes for) stale RAM during cold start.
//   2. Loader copy: pulse copy_start_i once; the FSM walks the 12 + 9 words in
//      ascending address order and presents them on the copy port with a
//      valid/ready handshake.  Any RAM/slave can write them.  busy_o is high
//      while the walk is in progress; done_o is a sticky level that stays set
//      until the next copy_start_i.
//
// The copy stream holds copy_valid_o, copy_addr_o and copy_wdata_o stable while
// copy_ready_i is low, so slow memories and multi-cycle writes are supported.
//
// Synthesis notes: the image is built from localparam constants and a case
// function.  There is no initial block, no $readmemh/$readmemb, no
// $value$plusargs and no simulator-only construct.  All registers have an
// explicit reset.
`ifndef BESM6_BOOT_ROM_SV
`define BESM6_BOOT_ROM_SV

module besm6_boot_rom (
  input  logic        clk,
  input  logic        rst,

  // Synchronous ROM read port: request with rd_req_i/rd_addr_i, then sample
  // rd_rdata_o and rd_hit_o on the cycle after the request, when rd_ready_o
  // pulses for one cycle.  rd_hit_o is 0 for addresses outside the two blocks
  // (rd_rdata_o is 0 then).
  input  logic        rd_req_i,
  input  logic [14:0] rd_addr_i,
  output logic        rd_ready_o,
  output logic [47:0] rd_rdata_o,
  output logic        rd_hit_o,

  // Reset vector for the CPU bootstrap load (K left half, H = 0).
  output logic [14:0] reset_k_o,
  output logic        reset_h_o,

  // Combinational overlay/alias view of the same image.  ov_hit_o marks the
  // two blocks; ov_rdata_o is 0 when ov_hit_o is 0.
  input  logic [14:0] ov_addr_i,
  output logic [47:0] ov_rdata_o,
  output logic        ov_hit_o,

  // Loader copy interface (12 loader words + 9 table words, ascending).
  input  logic        copy_start_i,
  output logic        copy_busy_o,
  output logic        copy_done_o,
  output logic        copy_valid_o,
  output logic [14:0] copy_addr_o,
  output logic [47:0] copy_wdata_o,
  input  logic        copy_ready_i
);
  // ---------------------------------------------------------------------
  // Constant image.
  // ---------------------------------------------------------------------
  localparam logic [14:0] LOADER_BASE = 15'd1032;  // 0o2010
  localparam logic [14:0] TABLE_BASE  = 15'd1536;  // 0o3000
  localparam int unsigned LOADER_WORDS = 12;
  localparam int unsigned TABLE_WORDS  = 9;
  localparam int unsigned COPY_WORDS   = LOADER_WORDS + TABLE_WORDS;
  localparam logic [4:0]  LAST_INDEX   = 5'(COPY_WORDS - 1);
  localparam logic [14:0] RESET_K      = LOADER_BASE;

  // Loader code, ascending address.
  localparam logic [47:0] LOADER_00 = 48'h1A7FFB038602;  // 1032 vtm -5(1), *70 3002
  localparam logic [47:0] LOADER_01 = 48'h0080FF000608;  // 1033 xta 377, atx 3010
  localparam logic [47:0] LOADER_02 = 48'h0080F3000040;  // 1034 xta 363, atx 100
  localparam logic [47:0] LOADER_03 = 48'hFA5701090000;  // 1035 vtm 53401(17), utc
  localparam logic [47:0] LOADER_04 = 48'h138608090000;  // 1036 *70 3010(1), utc
  localparam logic [47:0] LOADER_05 = 48'h1F840C02200F;  // 1037 vlm 2014(1), ita 17
  localparam logic [47:0] LOADER_06 = 48'h0001CE0381CF;  // 1038 atx 716, *70 717
  localparam logic [47:0] LOADER_07 = 48'h00800F02000E;  // 1039 xta 17, ati 16
  localparam logic [47:0] LOADER_08 = 48'hE0000200B601;  // 1040 atx 2(16), arx 3001
  localparam logic [47:0] LOADER_09 = 48'h00000F008600;  // 1041 atx 17, xta 3000
  localparam logic [47:0] LOADER_10 = 48'hE00000DA03BB;  // 1042 atx (16), vtm 1673(15)
  localparam logic [47:0] LOADER_11 = 48'hFC0000090000;  // 1043 uj (17), utc

  // Table data, ascending address.  Values are the decimal literals written by
  // MonsysBootstrapper.Boot().
  localparam logic [47:0] TABLE_00 = 48'hA6EC35D2386C;  // 1536 183533445462124
  localparam logic [47:0] TABLE_01 = 48'h000000000008;  // 1537 8
  localparam logic [47:0] TABLE_02 = 48'h80C000011081;  // 1538 141562122145921
  localparam logic [47:0] TABLE_03 = 48'h000000010000;  // 1539 65536
  localparam logic [47:0] TABLE_04 = 48'h00C000011007;  // 1540 824633790471
  localparam logic [47:0] TABLE_05 = 48'h000000011000;  // 1541 69632
  localparam logic [47:0] TABLE_06 = 48'h00C000011008;  // 1542 824633790472
  localparam logic [47:0] TABLE_07 = 48'h000000011001;  // 1543 69633
  localparam logic [47:0] TABLE_08 = 48'h00C00001101D;  // 1544 824633790493

  // Read-only lookup, also the synthesizable ROM decode.  Default 0 keeps
  // out-of-range reads harmless and gives the zero-operand convention for
  // address 0.
  function automatic logic [47:0] rom_word(input logic [14:0] addr);
    begin
      case (addr)
        15'd1032: rom_word = LOADER_00;
        15'd1033: rom_word = LOADER_01;
        15'd1034: rom_word = LOADER_02;
        15'd1035: rom_word = LOADER_03;
        15'd1036: rom_word = LOADER_04;
        15'd1037: rom_word = LOADER_05;
        15'd1038: rom_word = LOADER_06;
        15'd1039: rom_word = LOADER_07;
        15'd1040: rom_word = LOADER_08;
        15'd1041: rom_word = LOADER_09;
        15'd1042: rom_word = LOADER_10;
        15'd1043: rom_word = LOADER_11;
        15'd1536: rom_word = TABLE_00;
        15'd1537: rom_word = TABLE_01;
        15'd1538: rom_word = TABLE_02;
        15'd1539: rom_word = TABLE_03;
        15'd1540: rom_word = TABLE_04;
        15'd1541: rom_word = TABLE_05;
        15'd1542: rom_word = TABLE_06;
        15'd1543: rom_word = TABLE_07;
        15'd1544: rom_word = TABLE_08;
        default:  rom_word = 48'd0;
      endcase
    end
  endfunction

  function automatic logic rom_hit(input logic [14:0] addr);
    begin
      rom_hit = ((addr >= LOADER_BASE) && (addr <= 15'd1043)) ||
                ((addr >= TABLE_BASE)  && (addr <= 15'd1544));
    end
  endfunction

  // Loader copy walk: index 0..11 -> 1032..1043, index 12..20 -> 1536..1544.
  function automatic logic [14:0] copy_addr(input logic [4:0] index);
    begin
      if (index < 5'd12)
        copy_addr = LOADER_BASE + {10'd0, index};
      else
        copy_addr = TABLE_BASE + {10'd0, index} - 15'd12;
    end
  endfunction

  // ---------------------------------------------------------------------
  // Reset vector.
  // ---------------------------------------------------------------------
  assign reset_k_o = RESET_K;
  assign reset_h_o = 1'b0;

  // ---------------------------------------------------------------------
  // Synchronous read port and combinational overlay port.
  // ---------------------------------------------------------------------
  logic        rd_ready_q;
  logic [47:0] rd_rdata_q;
  logic        rd_hit_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      rd_ready_q <= 1'b0;
      rd_rdata_q <= 48'd0;
      rd_hit_q   <= 1'b0;
    end else begin
      rd_ready_q <= rd_req_i;
      if (rd_req_i) begin
        rd_rdata_q <= rom_word(rd_addr_i);
        rd_hit_q   <= rom_hit(rd_addr_i);
      end else begin
        rd_hit_q   <= 1'b0;
      end
    end
  end

  assign rd_ready_o = rd_ready_q;
  assign rd_rdata_o = rd_rdata_q;
  assign rd_hit_o   = rd_hit_q;

  assign ov_rdata_o = rom_word(ov_addr_i);
  assign ov_hit_o   = rom_hit(ov_addr_i);

  // ---------------------------------------------------------------------
  // Optional copy loader.
  // ---------------------------------------------------------------------
  logic        busy_q;
  logic        done_q;
  logic        valid_q;
  logic [4:0]  index_q;
  logic [14:0] copy_addr_c;

  assign copy_addr_c = copy_addr(index_q);
  assign copy_addr_o = copy_addr_c;
  assign copy_wdata_o = rom_word(copy_addr_c);
  assign copy_busy_o = busy_q;
  assign copy_done_o = done_q;
  assign copy_valid_o = valid_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      busy_q  <= 1'b0;
      done_q  <= 1'b0;
      valid_q <= 1'b0;
      index_q <= 5'd0;
    end else if (copy_start_i && !busy_q) begin
      busy_q  <= 1'b1;
      done_q  <= 1'b0;
      valid_q <= 1'b1;
      index_q <= 5'd0;
    end else if (busy_q && valid_q && copy_ready_i) begin
      if (index_q == LAST_INDEX) begin
        busy_q  <= 1'b0;
        valid_q <= 1'b0;
        done_q  <= 1'b1;
      end else begin
        index_q <= index_q + 5'd1;
      end
    end
  end

endmodule

`endif  // BESM6_BOOT_ROM_SV
