// Standalone testbench for the external besm6_media service block.
//
// It connects only the common service bus, a simple 32Kx48 RAM, the external
// media-memory port and the simulation backing store
// (besm6_media_mem_sim.sv).  No CPU/core/extracode dispatcher is instantiated:
// this checks the external wrapper in isolation.
//
// The media attachment config is loaded through plusargs by the
// simulation-only `BESM6_SIM_PRELOAD` block, and the image words are loaded
// by the simulation memory model, so the compile command must define the
// macro:
//   iverilog -g2012 -DBESM6_SIM_PRELOAD -s besm6_media_tb \
//     sv/rtl/besm6_media.sv sv/tb/besm6_ram.sv \
//     sv/tb/besm6_media_mem_sim.sv sv/tb/besm6_media_tb.sv
// Media plusargs:
//   +DRUM0=<hex> +DRUM1=<hex> +DRUM16=<hex> +DRUM17=<hex> +DISK=<hex>
//   +DISK_UNIT=24 +MAP_DRUM=17 +TAPE_ID=<hex>
//
// The disk fixture is the full dense 288-zone image (294912 words); drum
// fixtures are the full 32768-word controller images.  This is what the
// Dhrystone/MONSYS boot path needs: *70 unit 17 with physIo and sectIo is
// routed through the C# MapDrumToDisk(17, 24) policy to disk zone
// tract + (17 - 17) * 32, sector selected.
//
// Covered:
//   *71  terminal output "HI" on char_o/char_we_o and explicit refusals
//   *70  drum 0/1/16/17 read/write, control word from A and from memory,
//        physIo drum 17+ -> disk 24 (full and sector), disk zone 287 (288-zone
//        dense geometry), disk read/write (unit 24), refusals for units,
//        zones and hosted disk seek no-op
//   *57  ASSIGN (unit from M[13]=M15 octal)/FIND/VOLUME_OPEN/RELEASE and
//        explicit refusals, including M[13]=23/40 unit refusals
//   media port word poke/peek including the top of a 288-zone disk and a
//        32768-word aux drum
//
// This is a functional RTL check.  It is not synthesis, timing, OS boot or a
// historical controller qualification.
`timescale 1ns/1ps

module besm6_media_tb;

  logic clk;
  logic rst;
  logic clear_i;
  logic start_i;
  logic [6:0]  opcode_i;
  logic [14:0] ea_i;
  logic [47:0] a_i;
  logic [5:0]  r_i;
  logic [14:0] m14_i;
  logic [224:0] m_flat;

  logic busy_o;
  logic done_o;
  logic [47:0] a_o;
  logic a_we_o;
  logic [47:0] y_o;
  logic y_we_o;
  logic [5:0]  r_o;
  logic r_we_o;
  logic [14:0] m14_o;
  logic m14_we_o;
  logic halt_o;
  logic trap_o;
  logic unsupported_o;
  logic [7:0]  char_o;
  logic char_we_o;

  logic mem_req_o;
  logic mem_write_o;
  logic [14:0] mem_addr_o;
  logic [47:0] mem_wdata_o;
  logic [47:0] mem_rdata_i;
  logic mem_ready_i;

  logic        mem_rd_req;
  logic [20:0] mem_rd_addr;
  logic        mem_rd_ready;
  logic [47:0] mem_rd_rdata;
  logic        mem_rd_error;
  logic        mem_wr_req;
  logic [20:0] mem_wr_addr;
  logic [47:0] mem_wr_wdata;
  logic        mem_wr_ready;
  logic        mem_wr_error;

  logic media_we_i;
  logic [1:0] media_sel_i;
  logic [5:0] media_drum_unit_i;
  logic [18:0] media_addr_i;
  logic [47:0] media_wdata_i;
  logic [47:0] media_rdata_o;
  logic media_config_we_i;
  logic [5:0] media_unit_i;
  logic [47:0] media_tape_id_i;
  logic media_present_i;
  logic media_writable_i;

  localparam logic [6:0] OP_S57 = 7'd47;
  localparam logic [6:0] OP_S70 = 7'd56;
  localparam logic [6:0] OP_S71 = 7'd57;

  localparam logic [47:0] TAPE_ID = 48'hB6FBB3E73009;  // MONSYS volume id
  localparam logic [47:0] MAPPED_CTRL = 48'h80C000011081; // mem[0o3002]

  integer errors;
  integer cases;
  integer i;
  integer transfer_count;
  logic last_result_we;

  always @(posedge clk) begin
    if (!rst && (mem_req_o || mem_rd_req || mem_wr_req))
      transfer_count = transfer_count + 1;
  end

  // Collected terminal bytes.
  logic [7:0] chars [0:15];
  integer chars_n;

  always #5 clk = ~clk;

  besm6_ram u_ram (
    .clk(clk),
    .rst(rst),
    .req_i(mem_req_o),
    .write_i(mem_write_o),
    .addr_i(mem_addr_o),
    .wdata_i(mem_wdata_o),
    .fetch_addr_i(15'd0),
    .ready_o(mem_ready_i),
    .rdata_o(mem_rdata_i),
    .fetch_data_o()
  );

  // Simulation-only backing store: external media memory plus the historical
  // +DRUM*/+DISK preload and the device-side poke/peek path.
  besm6_media_mem_sim u_media_mem (
    .clk(clk),
    .rst(rst),
    .rd_req_i(mem_rd_req),
    .rd_addr_i(mem_rd_addr),
    .rd_ready_o(mem_rd_ready),
    .rd_rdata_o(mem_rd_rdata),
    .rd_error_o(mem_rd_error),
    .wr_req_i(mem_wr_req),
    .wr_addr_i(mem_wr_addr),
    .wr_wdata_i(mem_wr_wdata),
    .wr_ready_o(mem_wr_ready),
    .wr_error_o(mem_wr_error),
    .media_we_i(media_we_i),
    .media_sel_i(media_sel_i),
    .media_drum_unit_i(media_drum_unit_i),
    .media_addr_i(media_addr_i),
    .media_wdata_i(media_wdata_i),
    .media_rdata_o(media_rdata_o)
  );

  besm6_media dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .start_i(start_i),
    .opcode_i(opcode_i),
    .ea_i(ea_i),
    .a_i(a_i),
    .r_i(r_i),
    .m14_i(m14_i),
    .m_flat_i(m_flat),
    .busy_o(busy_o),
    .done_o(done_o),
    .a_o(a_o),
    .a_we_o(a_we_o),
    .y_o(y_o),
    .y_we_o(y_we_o),
    .r_o(r_o),
    .r_we_o(r_we_o),
    .m14_o(m14_o),
    .m14_we_o(m14_we_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .char_o(char_o),
    .char_we_o(char_we_o),
    .mem_req_o(mem_req_o),
    .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o),
    .mem_wdata_o(mem_wdata_o),
    .mem_rdata_i(mem_rdata_i),
    .mem_ready_i(mem_ready_i),
    .mem_rd_req_o(mem_rd_req),
    .mem_rd_addr_o(mem_rd_addr),
    .mem_rd_ready_i(mem_rd_ready),
    .mem_rd_rdata_i(mem_rd_rdata),
    .mem_rd_error_i(mem_rd_error),
    .mem_wr_req_o(mem_wr_req),
    .mem_wr_addr_o(mem_wr_addr),
    .mem_wr_wdata_o(mem_wr_wdata),
    .mem_wr_ready_i(mem_wr_ready),
    .mem_wr_error_i(mem_wr_error),
    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i)
  );

  always_ff @(posedge clk) begin
    if (char_we_o && chars_n < 16) begin
      chars[chars_n] <= char_o;
      chars_n <= chars_n + 1;
    end
  end

  task automatic check48(input [255:0] name,
                         input logic [47:0] expected,
                         input logic [47:0] actual);
    if (expected !== actual) begin
      $display("MEDIA_TB FAIL %0s expected=%012h actual=%012h",
               name, expected, actual);
      errors = errors + 1;
    end else begin
      $display("MEDIA_CHECK %0s = %012h", name, actual);
    end
  endtask

  task automatic fail_text(input [255:0] name);
    $display("MEDIA_TB FAIL %0s", name);
    errors = errors + 1;
  endtask

  // M[13] (decimal 13 = octal 15) drives the E57 ASSIGN disk unit, as in
  // HostedStorageService.Files.cs (`cpu.GetM(13)`).
  task automatic set_m13(input logic [14:0] value);
    // m_flat_o stores M1 at bit 0, so M13 is (13-1)*15 = 180.
    m_flat[180 +: 15] = value;
  endtask

  task automatic run_op(input logic [6:0] op, input logic [14:0] ea,
                        input logic [47:0] a,
                        output logic ok, output logic [47:0] result,
                        output logic trap_seen, output logic unsup_seen);
    integer guard;
    @(negedge clk);
    start_i = 1'b1;
    opcode_i = op;
    ea_i = ea;
    a_i = a;
    m14_i = ea;
    r_i = 6'd0;
    @(negedge clk);
    start_i = 1'b0;
    guard = 0;
    while (!done_o && !trap_o && !unsupported_o && guard < 200000) begin
      @(negedge clk);
      guard = guard + 1;
    end
    ok = done_o && !trap_o && !unsupported_o;
    result = a_o;
    last_result_we = a_we_o;
    trap_seen = trap_o;
    unsup_seen = unsupported_o;
    cases = cases + 1;
    @(negedge clk);
  endtask

  task automatic expect_ok(input logic [6:0] op, input logic [14:0] ea,
                           input logic [47:0] a, input [255:0] name,
                           output logic [47:0] result);
    logic ok;
    logic trap_seen;
    logic unsup_seen;
    run_op(op, ea, a, ok, result, trap_seen, unsup_seen);
    if (!ok) begin
      $display("MEDIA_TB FAIL %0s done=%b trap=%b unsupported=%b",
               name, done_o, trap_seen, unsup_seen);
      errors = errors + 1;
    end else begin
      $display("MEDIA_OK %0s", name);
    end
  endtask

  task automatic expect_fail(input logic [6:0] op, input logic [14:0] ea,
                             input logic [47:0] a, input [255:0] name);
    logic ok;
    logic [47:0] result;
    logic trap_seen;
    logic unsup_seen;
    run_op(op, ea, a, ok, result, trap_seen, unsup_seen);
    if (ok) begin
      $display("MEDIA_TB FAIL %0s unexpected done with A=%012h", name, result);
      errors = errors + 1;
    end else if (!trap_seen && !unsup_seen) begin
      $display("MEDIA_TB FAIL %0s no trap/unsupported diagnostic", name);
      errors = errors + 1;
    end else begin
      $display("MEDIA_FAIL_OK %0s trap=%b unsupported=%b",
               name, trap_seen, unsup_seen);
    end
  endtask

  task automatic media_poke(input logic [1:0] sel, input logic [18:0] addr,
                            input logic [47:0] value);
    @(negedge clk);
    media_sel_i = sel;
    media_addr_i = addr;
    media_wdata_i = value;
    media_we_i = 1'b1;
    @(negedge clk);
    media_we_i = 1'b0;
  endtask

  task automatic media_peek(input logic [1:0] sel, input logic [18:0] addr,
                            output logic [47:0] value);
    media_sel_i = sel;
    media_addr_i = addr;
    #1;
    value = media_rdata_o;
  endtask

  initial begin
    // Inputs first: the first clock edge must not see X on the service bus.
    clk = 1'b0;
    rst = 1'b1;
    clear_i = 1'b0;
    start_i = 1'b0;
    opcode_i = 7'd0;
    ea_i = 15'd0;
    a_i = 48'd0;
    r_i = 6'd0;
    m14_i = 15'd0;
    m_flat = 225'd0;
    set_m13(15'd24);
    media_we_i = 1'b0;
    media_sel_i = 2'd0;
    media_drum_unit_i = 6'd16;
    media_addr_i = 19'd0;
    media_wdata_i = 48'd0;
    media_config_we_i = 1'b0;
    media_unit_i = 6'd24;
    media_tape_id_i = 48'd0;
    media_present_i = 1'b1;
    media_writable_i = 1'b1;
    chars_n = 0;
    errors = 0;
    cases = 0;
    transfer_count = 0;
    last_result_we = 1'b0;

    // Control words and test data.  The RAM zeroes itself at time 0; poking
    // after #2 keeps these values explicit and visible in the trace.
    #2;
    // *71 flags=4 (terminal output), start=end=0o0440 (0x120), regs 0.
    u_ram.mem[15'h0100] = (48'd4 << 39) | (48'h120 << 24) | 48'h120;
    // *71 with start_reg != 0: register-relative base is not on this bus.
    u_ram.mem[15'h0110] = (48'd1 << 44) | (48'd4 << 39) |
                          (48'h120 << 24) | 48'h120;
    // "HI" followed by NUL.
    u_ram.mem[15'h0120] = 48'h484900000000;
    // *71 flags=1 (puncher) is not modelled.
    u_ram.mem[15'h0130] = (48'd1 << 39) | (48'h120 << 24) | 48'h120;
    // *70 disk read, unit 24, zone 0, page 3 (memory 0x0C00).
    u_ram.mem[15'h01C0] = (48'd1 << 39) | (48'd24 << 12) | (48'd3 << 30);
    // *57 0o77777 VOLUME_OPEN disc word at info_addr+1.
    u_ram.mem[15'h01D1] = 48'hB2F8E1B00000;   // E57 disc-local

    // Pattern for the drum write (page 2) and disk write (page 4).
    for (i = 0; i < 1024; i = i + 1) begin
      u_ram.mem[15'h0800 + i] = 48'hA5A500000000 + i;
      u_ram.mem[15'h1000 + i] = 48'h5A5A00000000 + i;
    end
    // Drum 16/17 write sources and mapped physIo write source.
    for (i = 0; i < 1024; i = i + 1) begin
      u_ram.mem[15'h2C00 + i] = 48'h1616A5000000 + i;
      u_ram.mem[15'h4400 + i] = 48'h1717B5000000 + i;
      u_ram.mem[15'h3C00 + i] = 48'h1717C5000000 + i;
    end

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);

    // -- media maintenance port --------------------------------------------
    media_poke(2'd0, 19'd300, 48'h123456789ABC);
    begin : media_port_check
      logic [47:0] value;
      media_peek(2'd0, 19'd300, value);
      check48("media_port_drum", 48'h123456789ABC, value);
    end

    // -- *71 terminal output ----------------------------------------------
    begin : e71_output
      logic [47:0] result;
      @(negedge clk);
      chars_n = 0;
      expect_ok(OP_S71, 15'h0100, 48'd0, "e71_terminal_output", result);
      if (chars_n !== 2) begin
        $display("MEDIA_TB FAIL e71_chars length=%0d", chars_n);
        errors = errors + 1;
      end else begin
        check48("e71_char0", 48'h48, {40'd0, chars[0]});
        check48("e71_char1", 48'h49, {40'd0, chars[1]});
      end
    end

    // -- *70 drum read (unit 0, tract 0, page 1) -------------------------
    begin : e70_drum_read
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd1 << 30), "e70_drum_read", result);
      for (i = 0; i < 8; i = i + 1)
        check48("e70_drum_fixture", 48'hD00000000000 + i,
                u_ram.mem[15'h0400 + i]);
      check48("e70_drum_port_word", 48'h123456789ABC,
              u_ram.mem[15'h0400 + 300]);
      check48("e70_drum_zero_after_fixture", 48'h0,
              u_ram.mem[15'h0400 + 8]);
      check48("e70_drum_last_word", 48'h0, u_ram.mem[15'h07FF]);
    end

    // -- *70 drum write (unit 0, tract 1, page 2) and readback -----------
    begin : e70_drum_write
      logic [47:0] result;
      logic [47:0] value;
      expect_ok(OP_S70, 15'd0,
                (48'd2 << 30) | 48'd1, "e70_drum_write", result);
      media_peek(2'd0, 19'd1024, value);
      check48("e70_drum_media0", 48'hA5A500000000, value);
      media_peek(2'd0, 19'd1025, value);
      check48("e70_drum_media1", 48'hA5A500000001, value);
      media_peek(2'd0, 19'd2047, value);
      check48("e70_drum_media_last", 48'hA5A5000003FF, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd5 << 30) | 48'd1,
                "e70_drum_readback", result);
      check48("e70_drum_readback0", 48'hA5A500000000,
              u_ram.mem[15'h1400]);
      check48("e70_drum_readback_last", 48'hA5A5000003FF,
              u_ram.mem[15'h1400 + 1023]);
    end

    // ── *70 drum 1 read (real 32768-word fixture) ──────────────────────
    begin : e70_drum1
      logic [47:0] result;
      logic [47:0] value;
      // tract 1 covers dense words 1024..2047; word 1179 is word 155 there.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd1 << 12) | (48'd21 << 30) | 48'd1,
                "e70_drum1_read", result);
      check48("e70_drum1_word1024", 48'h272927293B9F,
              u_ram.mem[15'h5400]);
      check48("e70_drum1_word1179", 48'h494C45CA0A0A,
              u_ram.mem[15'h5400 + 155]);
      media_peek(2'd1, 19'd0, value);
      check48("e70_drum1_word0", 48'h2A4E414D4581, value);
      media_peek(2'd1, 19'd1, value);
      check48("e70_drum1_word1", 48'h444852595354, value);
    end

    // ── *70 drum sector and raw-sector transactions ─────────────────────
    begin : e70_drum_sector
      logic [47:0] result;
      logic [47:0] value;
      for (i = 0; i < 256; i = i + 1)
        u_ram.mem[15'h1C00 + i] = 48'hC0DE00000000 + i;
      // tract 2, sector 1, page 7, sectIo
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd7 << 30) | (48'd1 << 6) | 48'd2,
                "e70_drum_sector_write", result);
      media_peek(2'd0, 19'd2304, value);
      check48("e70_drum_sector_media0", 48'hC0DE00000000, value);
      media_peek(2'd0, 19'd2559, value);
      check48("e70_drum_sector_media_last", 48'hC0DE000000FF, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 39) | (48'd8 << 30) |
                (48'd1 << 6) | 48'd2,
                "e70_drum_sector_read", result);
      check48("e70_drum_sector_read0", 48'hC0DE00000000,
              u_ram.mem[15'h2000]);
      check48("e70_drum_sector_read_last", 48'hC0DE000000FF,
              u_ram.mem[15'h2000 + 255]);

      // rawSect + sectIo: raw12=(tract 3 << 2)|sector 2, page 9
      for (i = 0; i < 256; i = i + 1)
        u_ram.mem[15'h2400 + i] = 48'hBEEF00000000 + i;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 35) | (48'd9 << 30) | 48'd14,
                "e70_drum_raw_sector_write", result);
      media_peek(2'd0, 19'd3584, value);
      check48("e70_drum_raw_sector_media0", 48'hBEEF00000000, value);
      media_peek(2'd0, 19'd3584 + 255, value);
      check48("e70_drum_raw_sector_media_last", 48'hBEEF000000FF, value);
    end

    // -- *70 other C# drum units -------------------------------------------
    // Units 2 and 18 are real controllers in this RTL (all C# drum units
    // 0..23 are attached).  Use writes from a high page so the accepted
    // transfer cannot clobber the low memory control words used below.
    begin : e70_other_drum_units
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0, (48'd2 << 12) | (48'd20 << 30),
                "e70_unit2_write", result);
      expect_ok(OP_S70, 15'd0, (48'd18 << 12) | (48'd21 << 30),
                "e70_unit18_write", result);
    end

    // -- *57 mount protocol -----------------------------------------------
    begin : e57_mount
      logic [47:0] result;
      // E57 ASSIGN takes the disk unit from M[13], not from the device port.
      set_m13(15'd24);
      expect_fail(OP_S57, 15'o2100, 48'h123456789ABC,
                  "e57_assign_wrong_id");
      expect_ok(OP_S57, 15'o2100, TAPE_ID, "e57_assign", result);
      check48("e57_assign_unit", 48'd24, result);
      expect_ok(OP_S57, 15'o10, TAPE_ID, "e57_find", result);
      check48("e57_find_unit", 48'd24, result);

      // A second attached unit is selected by changing M[13] only.
      set_m13(15'd25);
      expect_ok(OP_S57, 15'o2100, TAPE_ID, "e57_assign_m13_25", result);
      check48("e57_assign_m13_25_unit", 48'd25, result);
      expect_ok(OP_S57, 15'o10, TAPE_ID, "e57_find_after_unit25", result);
      check48("e57_find_after_unit25_a", 48'd25, result);

      // External configuration and ASSIGN cannot drive attachment state in
      // different processes: configuration wins the edge, ASSIGN waits.
      @(negedge clk);
      start_i = 1'b1; opcode_i = OP_S57; ea_i = 15'o2100; a_i = TAPE_ID;
      @(negedge clk);
      start_i = 1'b0; media_config_we_i = 1'b1;
      media_unit_i = 6'd24; media_tape_id_i = TAPE_ID;
      media_present_i = 1'b1; media_writable_i = 1'b1;
      @(posedge clk); #1;
      check48("e57_config_precedes_assign", 48'd24, {42'd0, dut.disk_unit_q});
      check48("e57_assign_waits_for_config", 48'd0, {47'd0, done_o});
      @(negedge clk); media_config_we_i = 1'b0;
      @(posedge clk); #1;
      @(posedge clk); #1;
      check48("e57_assign_after_config_done", 48'd1, {47'd0, done_o});
      check48("e57_assign_after_config_unit", 48'd25, {42'd0, dut.disk_unit_q});
      @(negedge clk);

      // Units outside the attached 24..39 disk bank are explicit refusals,
      // never a mount on the previously configured unit.
      set_m13(15'd23);
      expect_fail(OP_S57, 15'o2100, TAPE_ID, "e57_assign_m13_23_refused");
      set_m13(15'd40);
      expect_fail(OP_S57, 15'o2100, TAPE_ID, "e57_assign_m13_40_refused");

      // Restore unit 24 for the later E70 disk checks.
      set_m13(15'd24);
      expect_ok(OP_S57, 15'o2100, TAPE_ID, "e57_assign_restore_24", result);
      check48("e57_assign_restore_24_unit", 48'd24, result);
    end

    // -- *70 disk read via a memory control word (unit 24, zone 0) -------
    begin : e70_disk_read
      logic [47:0] result;
      expect_ok(OP_S70, 15'h01C0, 48'd0, "e70_disk_read_control_mem", result);
      check48("e70_disk_fixture0", 48'hEA0000090000, u_ram.mem[15'h0C00]);
      check48("e70_disk_fixture1", 48'hEE7C060C7FC1, u_ram.mem[15'h0C01]);
      check48("e70_disk_fixture15", 48'h00034040F71, u_ram.mem[15'h0C0F]);
      check48("e70_disk_last_word", 48'h0, u_ram.mem[15'h0FFF]);
    end

    // -- *70 disk write (unit 24, zone 3, page 4) and readback -----------
    begin : e70_disk_write
      logic [47:0] result;
      logic [47:0] value;
      expect_ok(OP_S70, 15'd0,
                (48'd24 << 12) | (48'd4 << 30) | 48'd3,
                "e70_disk_write", result);
      media_peek(2'd2, 19'd3072, value);
      check48("e70_disk_media0", 48'h5A5A00000000, value);
      media_peek(2'd2, 19'd3073, value);
      check48("e70_disk_media1", 48'h5A5A00000001, value);
      media_peek(2'd2, 19'd4095, value);
      check48("e70_disk_media_last", 48'h5A5A000003FF, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd6 << 30) | 48'd3,
                "e70_disk_readback", result);
      check48("e70_disk_readback0", 48'h5A5A00000000,
              u_ram.mem[15'h1800]);
      check48("e70_disk_readback_last", 48'h5A5A000003FF,
              u_ram.mem[15'h1800 + 1023]);
    end

    // -- *70 MapDrumToDisk: unit 17 physIo+sectIo reads disk zone 1/2 -----
    begin : e70_physio_read
      logic [47:0] result;
      logic [47:0] value;
      // The real boot control word: unit 17, read, physIo, sectIo,
      // tract 1, sector 2, page 0 -> 256 words into memory 0.
      u_ram.mem[15'o3002] = MAPPED_CTRL;
      expect_ok(OP_S70, 15'o3002, 48'd0, "e70_physio_unit17_read", result);
      check48("e70_physio_mem0", 48'hB6FBA9D2FC8A, u_ram.mem[15'h0000]);
      check48("e70_physio_mem1", 48'h948BC0090113, u_ram.mem[15'h0001]);
      check48("e70_physio_mem_last", 48'hC00001101D,
              u_ram.mem[15'h00FF]);
      media_peek(2'd2, 19'd1536, value);
      check48("e70_physio_disk_word0", 48'hB6FBA9D2FC8A, value);
    end

    // -- *70 MapDrumToDisk write and readback (zone 2, sector 3) ---------
    begin : e70_physio_write
      logic [47:0] result;
      logic [47:0] value;
      logic [47:0] original_disk_word;
      media_peek(2'd2, 19'd2816, original_disk_word);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 38) | (48'd17 << 12) |
                (48'd15 << 30) | (48'd3 << 6) | 48'd2,
                "e70_physio_unit17_write", result);
      check48("e70_physio_write_media0", 48'h1717C5000000,
              u_media_mem.physio_mem[2816]);
      check48("e70_physio_write_media_last", 48'h1717C50000FF,
              u_media_mem.physio_mem[2816 + 255]);
      media_peek(2'd2, 19'd2816, value);
      check48("e70_physio_write_does_not_modify_mounted_disk", original_disk_word, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 39) | (48'd1 << 38) |
                (48'd17 << 12) | (48'd16 << 30) | (48'd3 << 6) | 48'd2,
                "e70_physio_unit17_readback", result);
      check48("e70_physio_readback0", 48'h1717C5000000,
              u_ram.mem[15'h4000]);
      check48("e70_physio_readback_last", 48'h1717C50000FF,
              u_ram.mem[15'h4000 + 255]);
    end

    // -- *70 drum 16: read full tract, write/readback, physIo below map ---
    begin : e70_drum16
      logic [47:0] result;
      logic [47:0] value;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd16 << 12) | (48'd10 << 30) | 48'd1,
                "e70_drum16_read", result);
      check48("e70_drum16_read0", 48'h161600000400, u_ram.mem[15'h2800]);
      check48("e70_drum16_read_last", 48'h1616000007FF,
              u_ram.mem[15'h2800 + 1023]);

      expect_ok(OP_S70, 15'd0,
                (48'd16 << 12) | (48'd11 << 30) | 48'd5,
                "e70_drum16_write", result);
      media_peek(2'd3, 19'd5120, value);
      check48("e70_drum16_write_media0", 48'h1616A5000000, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd16 << 12) | (48'd12 << 30) | 48'd5,
                "e70_drum16_readback", result);
      check48("e70_drum16_readback0", 48'h1616A5000000,
              u_ram.mem[15'h3000]);
      check48("e70_drum16_readback_last", 48'h1616A50003FF,
              u_ram.mem[15'h3000 + 1023]);

      // physIo below the MapDrumToDisk threshold (16 < 17) stays on drum 16.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd1 << 38) | (48'd16 << 12) |
                (48'd20 << 30) | 48'd1,
                "e70_drum16_physio_not_mapped", result);
      check48("e70_drum16_physio_word0", 48'h161600000400,
              u_ram.mem[15'h5000]);
    end

    // -- *70 drum 17 (no physIo): read/write/readback --------------------
    begin : e70_drum17
      logic [47:0] result;
      logic [47:0] value;
      media_drum_unit_i = 6'd17;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd17 << 12) | (48'd13 << 30) | 48'd2,
                "e70_drum17_read", result);
      check48("e70_drum17_read0", 48'h171700000800, u_ram.mem[15'h3400]);
      check48("e70_drum17_read_last", 48'h171700000BFF,
              u_ram.mem[15'h3400 + 1023]);

      expect_ok(OP_S70, 15'd0,
                (48'd17 << 12) | (48'd17 << 30) | 48'd3,
                "e70_drum17_write", result);
      media_peek(2'd3, 19'd3072, value);
      check48("e70_drum17_write_media0", 48'h1717B5000000, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd17 << 12) | (48'd18 << 30) | 48'd3,
                "e70_drum17_readback", result);
      check48("e70_drum17_readback0", 48'h1717B5000000,
              u_ram.mem[15'h4800]);
      check48("e70_drum17_readback_last", 48'h1717B50003FF,
              u_ram.mem[15'h4800 + 1023]);
    end

    // -- *70 full 288-zone disk: zone 287 and out-of-range zones ---------
    begin : e70_disk_zone287
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd14 << 30) | 48'd287,
                "e70_disk_zone287_read", result);
      check48("e70_disk_zone287_word0", 48'h83312E864220,
              u_ram.mem[15'h3800]);
      check48("e70_disk_zone287_word256", 48'h45206C694354,
              u_ram.mem[15'h3800 + 256]);
      check48("e70_disk_zone287_last", 48'hFFFFFF000000,
              u_ram.mem[15'h3800 + 1023]);
    end
    expect_fail(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | 48'd288,
                "e70_zone288_refused");
    expect_fail(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | 48'd4095,
                "e70_zone4095_refused");
    expect_fail(OP_S70, 15'd0, (48'd1 << 39) | (48'd40 << 12),
                "e70_unit40_refused");

    // -- *70 refusals and hosted disk seek no-op --------------------------
    expect_fail(OP_S70, 15'd0, (48'd1 << 39) | (48'd25 << 12),
                "e70_unit25_not_mounted");
    begin : e70_disk_seek
      integer before_transfers;
      logic [47:0] result;
      before_transfers = transfer_count;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd1 << 40),
                "e70_disk_seek_noop", result);
      check48("e70_disk_seek_no_memory_io", before_transfers, transfer_count);
      check48("e70_disk_seek_preserves_a", 48'd0, {47'd0, last_result_we});
      // C# returns before mounting/range checks, even for unit 55 and zone 4095.
      before_transfers = transfer_count;
      expect_ok(OP_S70, 15'd0,
                (48'd55 << 12) | (48'd1 << 40) | 48'd4095,
                "e70_unmounted_disk_seek_noop", result);
      check48("e70_unmounted_seek_no_memory_io", before_transfers, transfer_count);
      check48("e70_unmounted_seek_preserves_a", 48'd0, {47'd0, last_result_we});
      // The failing example jobs obtain the seek control word from memory.
      u_ram.mem[15'h01C2] = 48'h0180000180A0;
      before_transfers = transfer_count;
      expect_ok(OP_S70, 15'h01C2, 48'h123456789ABC,
                "e70_seek_control_in_memory", result);
      check48("e70_seek_control_read_only", before_transfers + 1, transfer_count);
      check48("e70_seek_control_preserves_a", 48'd0, {47'd0, last_result_we});
    end
    begin : e70_read_only
      logic [47:0] result;
      expect_ok(OP_S57, 15'o2000, TAPE_ID, "e57_assign_read_only", result);
      check48("e57_assign_read_only_unit", 48'd24, result);
      expect_fail(OP_S70, 15'd0,
                  (48'd24 << 12) | (48'd4 << 30) | 48'd1,
                  "e70_disk_read_only_write");
    end

    // -- media port: top of the 288-zone disk and a 32K-word drum --------
    begin : media_port_full_range
      logic [47:0] value;
      media_drum_unit_i = 6'd16;
      media_poke(2'd2, 19'd294911, 48'hDEADBEEF0001);
      media_peek(2'd2, 19'd294911, value);
      check48("media_port_disk_top", 48'hDEADBEEF0001, value);
      media_poke(2'd3, 19'd32767, 48'h1616F0000001);
      media_peek(2'd3, 19'd32767, value);
      check48("media_port_drum16_top", 48'h1616F0000001, value);
      media_drum_unit_i = 6'd17;
      media_poke(2'd3, 19'd32767, 48'h1717F0000001);
      media_peek(2'd3, 19'd32767, value);
      check48("media_port_drum17_top", 48'h1717F0000001, value);
    end

    // -- *70 drum 16 reads the poked top word through the service bus ----
    begin : e70_drum16_top
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd16 << 12) | (48'd20 << 30) | 48'd31,
                "e70_drum16_top_read", result);
      check48("e70_drum16_top_word", 48'h1616F0000001,
              u_ram.mem[15'h5000 + 1023]);
    end

    // -- *57 0o77777 VOLUME_OPEN ------------------------------------------
    begin : e57_volume
      logic [47:0] result;
      expect_ok(OP_S57, 15'o77777, 48'hD38EA0800000 | 48'h1D0,
                "e57_volume_open", result);
      check48("e57_volume_a", 48'd0, result);
      expect_fail(OP_S57, 15'o77777,
                  48'hD38EA0800000 ^ 48'h00100000 | 48'h1D0,
                  "e57_bad_key_refused");
      expect_fail(OP_S57, 15'o77777,
                  48'hD38EA0800000 | (48'd3 << 15) | 48'h1D0,
                  "e57_file_open_refused");
    end

    // -- explicit refusals: E71 modes and *57 control ---------------------
    expect_fail(OP_S71, 15'h0110, 48'd0, "e71_start_reg_refused");
    expect_fail(OP_S71, 15'h0130, 48'd0, "e71_puncher_refused");
    expect_fail(OP_S57, 15'o1, 48'd0, "e57_gusev_refused");
    begin : e57_hosted_controls
      logic [47:0] result;
      expect_ok(OP_S57, 15'o3, 48'h123456789ABC, "e57_delay_noop", result);
      check48("e57_delay_preserves_a", 48'd0, {47'd0, last_result_we});
      expect_ok(OP_S57, 15'o5, 48'h123456789ABC, "e57_forex_zero", result);
      check48("e57_forex_a", 48'd0, result);
      check48("e57_forex_writes_a", 48'd1, {47'd0, last_result_we});
    end

    // -- release and post-release refusal ---------------------------------
    begin : e57_release
      logic [47:0] result;
      expect_ok(OP_S57, 15'o4000, 48'h800000000000, "e57_release", result);
      check48("e57_release_a", 48'd0, result);
      expect_ok(OP_S57, 15'o10, TAPE_ID, "e57_find_after_release", result);
      check48("e57_find_after_release_a", 48'd0, result);
      expect_ok(OP_S70, 15'd0, MAPPED_CTRL,
                "e70_physio_after_release", result);
      check48("e70_physio_after_release_word", 48'hB6FBA9D2FC8A, u_ram.mem[0]);
      u_ram.mem[15'h5000] = 48'hABCDEF123456;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 38) | (48'd17 << 12) |
                (48'd20 << 30) | (48'd2 << 6) | 48'd1,
                "e70_physio_write_after_release", result);
      check48("e70_physio_clone_writable_after_release", 48'hABCDEF123456,
              u_media_mem.physio_mem[1536]);
      check48("e70_physio_clone_does_not_modify_disk", 48'hB6FBA9D2FC8A,
              u_media_mem.disk_mem[1536]);
      expect_fail(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd24 << 12), "e70_disk_after_release");
    end

    if (errors == 0)
      $display("MEDIA_TB PASS cases=%0d", cases);
    else
      $display("MEDIA_TB FAIL errors=%0d cases=%0d", errors, cases);
    $finish;
  end

endmodule
