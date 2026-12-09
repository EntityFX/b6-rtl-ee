// tb_besm6_native_io -- directed test for the native privileged I/O block.
//
// The TB models the CPU word memory and the drum/disk zone images.  It drives
// 002/033/032 commands through the CPU-side port and checks the OS-Dubna
// register semantics from docs/Peripherals.md:
//
//   * the drum worked example: control word 001420024, zone 5, page 2;
//   * drum write-back, service words, GRP FREE wired clear;
//   * disk two-step exchange + track address, status, READY;
//   * ГРП/МГРП and ПРП/МПРП clear/mask semantics, SLAVE, ОШМ;
//   * READY/READY2, timer GRP bit 40, panel switch registers and request;
//   * 032 ext32 printer escape, 014/015 control, 040..057 hammers;
//   * Consul 0174/4174 and the OS-Dubna Videoton console 0140/4155/4173 path;
//   * the minimal 0140/4100, 0143/4143/0153 telegraph/multiplexor path.
`timescale 1ns/1ps

module tb_besm6_native_io;

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        cmd_valid;
  logic [5:0]  cmd_opcode;
  logic [14:0] aex;
  logic [47:0] acc_in;
  logic        supervisor;
  logic        enable;
  logic        ext32_en;

  logic [47:0] acc_out;
  logic        acc_we;
  logic [47:0] grp;
  logic [23:0] prp;
  logic        irq;
  logic        busy;
  logic        done;
  logic        priv_fault;
  logic        illegal;
  logic        stub;

  logic        rp_we;
  logic [2:0]  rp_index;
  logic [47:0] rp_data;
  logic        rz_we;
  logic [1:0]  rz_index;
  logic [7:0]  rz_data;

  logic        ruu_bro;
  logic        ruu_pkp;
  logic        ruu_pkl;

  logic [47:0] panel1_i, panel2_i, panel3_i, panel4_i;
  logic [47:0] panel5_i, panel6_i, panel7_i;
  logic [47:0] panel1_o, panel2_o, panel3_o, panel4_o;
  logic [47:0] panel5_o, panel6_o, panel7_o;
  logic        panel_req_i;
  logic        timer_tick_i;

  logic        mem_req;
  logic        mem_we;
  logic [16:0] mem_addr;
  logic [47:0] mem_wdata;
  logic [47:0] mem_rdata;
  logic        mem_ready;

  logic        media_req;
  logic        media_we;
  logic [1:0]  media_ctrl;
  logic [11:0] media_zone;
  logic [10:0] media_word;
  logic [47:0] media_wdata;
  logic [47:0] media_rdata;
  logic        media_ready;
  logic [3:0]  media_present_i;

  logic [7:0]  consul_rx_data_i;
  logic [1:0]  consul_rx_valid_i;
  logic [7:0]  consul_tx_data_o;
  logic [1:0]  consul_tx_unit_o;
  logic        consul_tx_we_o;

  logic [3:0]  prn_ctrl_o;
  logic        prn_unit_o;
  logic        prn_ctrl_we_o;
  logic [15:0] prn_hammer_o;
  logic [2:0]  prn_hammer_pos_o;
  logic        prn_hammer_unit_o;
  logic        prn_hammer_we_o;

  logic [15:0] mux_tx_o;
  logic        mux_tx_we_o;
  logic [15:0] mux_rx_i;
  logic        mux_rx_valid_i;

  logic [23:0] tty_out_o;
  logic        tty_out_we_o;
  logic [23:0] tty_in_i;

  logic [23:0] ready_o;
  logic [23:0] ready2_o;
  logic [23:0] oshm_o;
  logic [23:0] tableau_o;

  // Memory and device images.  Only the zones used by this TB are modelled;
  // a flat per-zone array keeps Icarus elaboration small.
  logic [47:0] mem [0:16383];
  logic [47:0] drum0_z5   [0:1031];
  logic [47:0] drum0_z160 [0:1031];
  logic [47:0] drum1_z5   [0:1031];
  logic [47:0] disk0_z3   [0:1031];

  integer errors = 0;
  integer i, j, k, n;
  logic [47:0] v;

  assign mem_ready   = mem_req;
  assign media_ready = media_req;
  assign mem_rdata   = mem[mem_addr];

  always_comb begin
    media_rdata = 48'd0;
    case (media_ctrl)
      2'd0: begin
        if (media_zone == 12'd5)
          media_rdata = drum0_z5[media_word];
        else if (media_zone == 12'd160)
          media_rdata = drum0_z160[media_word];
      end
      2'd1: begin
        if (media_zone == 12'd5)
          media_rdata = drum1_z5[media_word];
      end
      2'd2: begin
        if (media_zone == 12'd3)
          media_rdata = disk0_z3[media_word];
      end
      default: ;
    endcase
  end

  always @(posedge clk) begin
    if (mem_req && mem_we && mem_ready)
      mem[mem_addr] <= mem_wdata;
    if (media_req && media_we && media_ready) begin
      case (media_ctrl)
        2'd0: begin
          if (media_zone == 12'd5)
            drum0_z5[media_word] <= media_wdata;
          else if (media_zone == 12'd160)
            drum0_z160[media_word] <= media_wdata;
        end
        2'd1: begin
          if (media_zone == 12'd5)
            drum1_z5[media_word] <= media_wdata;
        end
        2'd2: begin
          if (media_zone == 12'd3)
            disk0_z3[media_word] <= media_wdata;
        end
        default: ;
      endcase
    end
  end

  always #5 clk = ~clk;

  besm6_native_io #(
    .EXT32_ENABLE    (1'b0),
    .PRINTER_PRESENT (1'b1),
    .CONSUL_PRESENT  (1'b1),
    .MUX_PRESENT     (1'b1),
    .TIMER_RATE_HZ   (300),
    .TIMER_DIV       (8)
  ) dut (
    .clk, .rst,
    .cmd_valid, .cmd_opcode, .aex, .acc_in, .supervisor, .enable, .ext32_en,
    .acc_out, .acc_we, .grp, .prp, .irq, .busy, .done,
    .priv_fault, .illegal, .stub,
    .rp_we, .rp_index, .rp_data, .rz_we, .rz_index, .rz_data,
    .ruu_bro, .ruu_pkp, .ruu_pkl,
    .panel1_i, .panel2_i, .panel3_i, .panel4_i,
    .panel5_i, .panel6_i, .panel7_i,
    .panel1_o, .panel2_o, .panel3_o, .panel4_o,
    .panel5_o, .panel6_o, .panel7_o,
    .panel_req_i, .timer_tick_i,
    .mem_req, .mem_we, .mem_addr, .mem_wdata, .mem_rdata, .mem_ready,
    .media_req, .media_we, .media_ctrl, .media_zone, .media_word,
    .media_wdata, .media_rdata, .media_ready, .media_present_i,
    .consul_rx_data_i, .consul_rx_valid_i,
    .consul_tx_data_o, .consul_tx_unit_o, .consul_tx_we_o,
    .prn_ctrl_o, .prn_unit_o, .prn_ctrl_we_o,
    .prn_hammer_o, .prn_hammer_pos_o, .prn_hammer_unit_o, .prn_hammer_we_o,
    .mux_tx_o, .mux_tx_we_o, .mux_rx_i, .mux_rx_valid_i,
    .tty_out_o, .tty_out_we_o, .tty_in_i,
    .ready_o, .ready2_o, .oshm_o, .tableau_o
  );

  // ---------------------------------------------------------------------------
  // Helpers.
  // ---------------------------------------------------------------------------
  task automatic check(input logic cond, input string label);
    begin
      if (!cond) begin
        errors = errors + 1;
        $display("FAIL %s (time %0t)", label, $time);
      end
    end
  endtask

  // Drive a command and leave cmd_valid high until cmd_release().
  task automatic issue(input logic [5:0] op, input logic [14:0] a,
                       input logic [47:0] d, input logic sup);
    begin
      @(negedge clk);
      cmd_opcode = op;
      aex        = a;
      acc_in     = d;
      supervisor = sup;
      enable     = 1'b1;
      cmd_valid  = 1'b1;
      @(posedge clk);
      #1;
    end
  endtask

  task automatic cmd_release();
    begin
      cmd_valid = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic cmd_write(input logic [5:0] op, input logic [14:0] a,
                           input logic [47:0] d);
    begin
      issue(op, a, d, 1'b1);
      cmd_release();
    end
  endtask

  task automatic cmd_read(input logic [5:0] op, input logic [14:0] a,
                          output logic [47:0] d);
    begin
      issue(op, a, 48'd0, 1'b1);
      d = acc_out;
      check(acc_we, "acc_we on a read command");
      cmd_release();
    end
  endtask

  task automatic wait_done();
    begin
      n = 0;
      while (!done && n < 50000) begin
        @(posedge clk);
        #1;
        n = n + 1;
      end
      check(n < 50000, "DMA completion timeout");
      @(negedge clk);
    end
  endtask

  // ---------------------------------------------------------------------------
  // Init.
  // ---------------------------------------------------------------------------
  initial begin
    cmd_valid   = 1'b0;
    cmd_opcode  = 6'o02;
    aex         = 15'd0;
    acc_in      = 48'd0;
    supervisor  = 1'b1;
    enable      = 1'b1;
    ext32_en    = 1'b0;
    panel_req_i = 1'b0;
    timer_tick_i = 1'b0;
    media_present_i = 4'b1111;
    consul_rx_data_i = 8'd0;
    consul_rx_valid_i = 2'b00;
    mux_rx_i = 16'd0;
    mux_rx_valid_i = 1'b0;
    tty_in_i = 24'd0;

    panel1_i = 48'h1111_1111_1111;
    panel2_i = 48'h2222_2222_2222;
    panel3_i = 48'h0123_4567_89AB;
    panel4_i = 48'h4444_4444_4444;
    panel5_i = 48'h5555_5555_5555;
    panel6_i = 48'h6666_6666_6666;
    panel7_i = 48'o1401200;   // TR7 boot word: drum 25 (zone 0240), page 0

    for (i = 0; i < 15'o22000; i = i + 1)
      mem[i] = 48'd0;

    // Only the zones used by this TB need a known image; an uninitialised
    // zone is never addressed, which keeps the Icarus elaboration small.
    for (i = 0; i < 1032; i = i + 1) begin
      drum0_z5[i]   = 48'd0;
      drum0_z160[i] = 48'd0;
      drum1_z5[i]   = 48'd0;
      disk0_z3[i]   = 48'd0;
    end

    repeat (3) @(posedge clk);
    rst = 1'b0;
    repeat (2) @(posedge clk);

    // -------------------------------------------------------------------------
    // Timer and panel.
    // -------------------------------------------------------------------------
    n = 0;
    while (!grp[39] && n < 60) begin
      @(posedge clk);
      #1;
      n = n + 1;
    end
    check(grp[39], "timer sets GRP bit 40");

    cmd_write(6'o02, 15'o037, 48'd0);
    check(!grp[39], "GRP clear clears the timer bit");

    cmd_write(6'o02, 15'o036, 48'h1 << 39);
    n = 0;
    while (!irq && n < 60) begin
      @(posedge clk);
      #1;
      n = n + 1;
    end
    check(irq, "timer interrupt through MGRP");
    cmd_write(6'o02, 15'o036, 48'd0);
    cmd_write(6'o02, 15'o037, 48'd0);
    check(!irq, "MGRP clear drops the timer interrupt");

    check(panel3_o == 48'h0123_4567_89AB, "panel switch 3 read-only value");
    check(panel1_o == panel1_i && panel2_o == panel2_i &&
          panel4_o == panel4_i && panel5_o == panel5_i &&
          panel6_o == panel6_i, "TR1..TR6 are read-only pass-throughs");
    check(panel7_o == 48'o1401200, "TR7 holds the pult-9 boot control word");
    panel_req_i = 1'b1;
    #1;
    check(grp[31], "panel request raises GRP bit 32");
    cmd_write(6'o02, 15'o036, 48'h1 << 31);
    #1;
    check(irq, "panel request interrupt through MGRP");
    panel_req_i = 1'b0;
    #1;
    check(!grp[31], "panel request level drops");
    check(!irq, "panel request interrupt drops");
    cmd_write(6'o02, 15'o036, 48'd0);

    // -------------------------------------------------------------------------
    // 002: BRZ, RP/RZ ports, RUU, invalid address, supervisor gate.
    // -------------------------------------------------------------------------
    cmd_write(6'o02, 15'o003, 48'hA5A5_0123_4567);
    cmd_read (6'o02, 15'o203, v);
    check(v == 48'hA5A5_0123_4567, "BRZ read back");

    issue(6'o02, 15'o022, 48'hDEAD_BEEF_0001, 1'b1);
    check(rp_we, "RP write strobe");
    check(rp_index == 3'd2, "RP index from address");
    check(rp_data == 48'hDEAD_BEEF_0001, "RP data is the accumulator");
    cmd_release();

    issue(6'o02, 15'o031, 48'h0000_0A50_0000, 1'b1);
    check(rz_we, "RZ write strobe");
    check(rz_index == 2'd1, "RZ index from address");
    check(rz_data == 8'hA5, "RZ data is ACC bits 21..28");
    cmd_release();

    issue(6'o02, 15'o121, 48'd0, 1'b1);
    check(ruu_bro, "RUU БРО from address bit 1");
    check(!ruu_pkp, "RUU ПКП clear");
    check(!ruu_pkl, "RUU ПКЛ clear");
    cmd_release();
    issue(6'o02, 15'o124, 48'd0, 1'b1);
    check(ruu_pkl, "RUU ПКЛ from address bit 4");
    cmd_release();
    issue(6'o02, 15'o122, 48'd0, 1'b1);
    check(ruu_pkp, "RUU ПКП from address bit 2");
    cmd_release();

    issue(6'o02, 15'o042, 48'd0, 1'b1);
    check(illegal, "002 invalid address pulses illegal");
    check(!acc_we, "002 invalid address has no accumulator write");
    cmd_release();

    issue(6'o02, 15'o036, 48'hFFFF_FFFF_FFFF, 1'b0);
    check(priv_fault, "002 outside supervisor raises priv_fault");
    check(!done, "privileged command rejected outside supervisor");
    cmd_release();
    cmd_read(6'o02, 15'o237, v);
    check(v[47:0] != 48'hFFFF_FFFF_FFFF, "MGRP unchanged outside supervisor");

    // -------------------------------------------------------------------------
    // ГРП/МГРП wired clear semantics.
    // -------------------------------------------------------------------------
    cmd_write(6'o33, 15'o031, 48'h0080_0040); // set GRP bits 48 and 31
    cmd_read (6'o02, 15'o237, v);
    check(v[47], "033 031 sets GRP bit 48");
    check(v[30], "033 031 sets GRP bit 31");
    check(!v[45] && !v[44] && !v[28] && !v[27],
          "drum/disk free bits reset low like SIMH cpu_reset");

    cmd_write(6'o02, 15'o037, 48'd0);
    cmd_read (6'o02, 15'o237, v);
    check(!v[47], "GRP clear drops writable bit 48");
    check(!v[30], "GRP clear drops writable bit 31");
    check(!v[45] && !v[44] && !v[28] && !v[27],
          "free bits stay low through an early GRP clear");

    cmd_write(6'o33, 15'o031, 48'h0080_0000);
    cmd_write(6'o02, 15'o037, 48'h8000_0000_0000);
    cmd_read (6'o02, 15'o237, v);
    check(v[47], "a set accumulator bit preserves a writable GRP bit");
    cmd_write(6'o02, 15'o037, 48'd0);

    cmd_write(6'o02, 15'o036, 48'h1 << 47);
    cmd_write(6'o33, 15'o031, 48'h0080_0000);
    #1;
    check(irq, "MGRP bit 48 enables the GRP bit 48 interrupt");
    cmd_write(6'o02, 15'o036, 48'd0);
    #1;
    check(!irq, "MGRP clear disables the interrupt");
    cmd_write(6'o02, 15'o037, 48'd0);

    // -------------------------------------------------------------------------
    // ПРП/МПРП, SLAVE and ОШМ.
    // -------------------------------------------------------------------------
    cmd_write(6'o33, 15'o030, 48'd0);
    cmd_write(6'o33, 15'o034, 48'd0);

    consul_rx_data_i  = 8'o101;
    consul_rx_valid_i = 2'b01;
    @(posedge clk);
    #1;
    consul_rx_valid_i = 2'b00;
    check(prp[11], "typed Consul character sets PRP bit 12");

    cmd_write(6'o33, 15'o034, 48'h800); // МПРП bit 12
    #1;
    check(grp[36], "PRP & MPRP raises GRP SLAVE");
    cmd_read(6'o33, 15'o4034, v);
    check(v[11], "PRP low half contains Consul input");
    check((v & 24'h1F) == 24'h1F, "PRP low half bits 1..5 read as 1");
    cmd_read(6'o33, 15'o4030, v);
    check((v & 24'hFFF000) == 24'd0, "PRP high half has no low-half bits");

    cmd_write(6'o02, 15'o036, 48'h1 << 36);
    #1;
    check(irq, "SLAVE is deliverable through MGRP bit 37");
    cmd_write(6'o33, 15'o030, 48'd0);
    #1;
    check(!prp[11], "033 030 clears PRP bit 12");
    check(!grp[36], "clearing PRP drops SLAVE");
    check(!irq, "clearing PRP drops the SLAVE interrupt");
    cmd_write(6'o02, 15'o036, 48'd0);

    // -------------------------------------------------------------------------
    // READY / READY2.
    // -------------------------------------------------------------------------
    cmd_read(6'o33, 15'o4031, v);
    check(v == 24'hC00000, "READY: printers ready and line-feed idle");
    cmd_read(6'o33, 15'o4102, v);
    check((v & 24'h0000A0) == 24'h0000A0, "READY2: both Consuls ready");

    // Magnetic-tape status reads (033 4103..4106).  SIMH mg_state() returns
    // the controller offline bitmap; with no tape images attached all eight
    // units are offline, i.e. 0xFF00.  The OS Dubna 0o5446 poll reads these
    // three controllers before the console/disk service.  A zero here would
    // look like "all units online" and diverge from SIMH.
    for (i = 0; i < 4; i = i + 1) begin
      cmd_read(6'o33, 15'o4103 + i, v);
      check(v == 24'h00FF00, "tape status 0o4103..4106 is offline 0xFF00");
    end
    cmd_read(6'o33, 15'o4107, v);
    check(v == 24'h000000, "tape write-check 0o4107 reads zero");

    // -------------------------------------------------------------------------
    // Drum worked example: 001420024, read zone 05, page 2.
    // -------------------------------------------------------------------------
    for (i = 0; i < 8; i = i + 1)
      drum0_z5[i] = 48'h0000_0000_0A00 + i;
    for (i = 0; i < 1024; i = i + 1)
      drum0_z5[8 + i] = 48'h0000_0000_1000 + i;
    for (i = 0; i < 1024; i = i + 1)
      mem[15'o4000 + i] = 48'h0000_0000_DEAD;

    cmd_read(6'o02, 15'o237, v);
    check(!v[45], "drum 1 free is low before any exchange");

    issue(6'o33, 15'o001, 48'o1420024, 1'b1);
    check(!grp[45], "starting 033 1 clears GRP drum 1 FREE");
    cmd_release();
    wait_done();

    cmd_read(6'o02, 15'o237, v);
    check(v[45], "GRP drum 1 FREE returns after the exchange");
    cmd_write(6'o02, 15'o037, 48'd0);
    cmd_read(6'o02, 15'o237, v);
    check(v[45], "raised drum 1 FREE survives 002 037");
    check(mem[15'o010] == drum0_z5[0], "drum service word 0 in 010");
    check(mem[15'o017] == drum0_z5[7], "drum service word 7 in 017");
    check(mem[15'o4000] == drum0_z5[8], "drum data word 0 in 04000");
    check(mem[15'o5777] == drum0_z5[1031], "drum data word 0400 in 05777");

    // Write the page back and check the media side.
    mem[15'o4000] = 48'h0000_0000_CAFE;
    issue(6'o33, 15'o001, 48'o1200024, 1'b1);
    check(!grp[45], "second 033 1 start clears the set FREE bit");
    cmd_release();
    wait_done();
    check(drum0_z5[8] == 48'h0000_0000_CAFE, "drum write-back reaches the zone");
    cmd_read(6'o02, 15'o237, v);
    check(v[45], "write-back completion raises FREE again");

    cmd_write(6'o02, 15'o037, 48'd0);
    check(grp[45], "drum FREE survives a later GRP clear");

    // Unattached drum: ОШМ bit 0100, no transfer.
    media_present_i[0] = 1'b0;
    issue(6'o33, 15'o001, 48'o1420024, 1'b1);
    cmd_release();
    cmd_read(6'o33, 15'o4035, v);
    check((v & 24'hFF) == 24'o100, "ОШМ drum 1 error bit");
    media_present_i[0] = 1'b1;
    issue(6'o33, 15'o001, 48'o1420024, 1'b1);
    cmd_release();
    wait_done();
    cmd_read(6'o33, 15'o4035, v);
    check((v & 24'hFF) == 24'd0, "a successful exchange clears ОШМ");

    // -------------------------------------------------------------------------
    // Disk two-step protocol, status and READY.
    // -------------------------------------------------------------------------
    for (i = 0; i < 8; i = i + 1)
      disk0_z3[i] = 48'h0000_0000_0B00 + i;
    for (i = 0; i < 1024; i = i + 1)
      disk0_z3[8 + i] = 48'h0000_0000_2000 + i;
    for (i = 0; i < 1024; i = i + 1)
      mem[15'o20000 + i] = 48'h0000_0000_BEEF;

    // Step 1: exchange word, page mode read, memory page 4.
    issue(6'o33, 15'o003, 48'o1500000, 1'b1);
    check(!grp[28], "disk exchange word clears GRP channel 3 FREE");
    cmd_release();

    // Step 2a: select unit 0 (one-hot bit 1).
    cmd_write(6'o33, 15'o023, 48'o2001);
    check(grp[28], "disk unit select raises channel 3 FREE");

    // Step 2b: supply track address: zone 3, track 0.
    issue(6'o33, 15'o023, 48'o4006, 1'b1);
    check(!grp[28], "track-address command clears channel 3 FREE");
    cmd_release();
    wait_done();

    cmd_read(6'o02, 15'o237, v);
    check(v[28], "channel 3 FREE returns after the disk transfer");
    check(mem[15'o20000] == disk0_z3[8], "disk data word 0 arrives");
    check(mem[15'o21777] == disk0_z3[1031], "disk data word 0400 arrives");

    cmd_write(6'o33, 15'o023, 48'o11);
    cmd_read (6'o33, 15'o4003, v);
    check(v == 24'o400, "disk status low half reports READY");
    cmd_write(6'o33, 15'o023, 48'o31);
    cmd_read (6'o33, 15'o4003, v);
    check(v == 24'o400, "disk status high half reports POWERUP");

    // -------------------------------------------------------------------------
    // 032 printer escape, printer control and hammers.
    // -------------------------------------------------------------------------
    issue(6'o33, 15'o014, 48'o4, 1'b1);
    check(prn_ctrl_we_o, "033 014 printer control strobe");
    check(prn_ctrl_o == 4'o4, "033 014 starts printer 0");
    check(prn_unit_o == 1'b0, "printer 0 selected");
    cmd_release();

    issue(6'o33, 15'o040, 48'h0000_0000_00F0, 1'b1);
    check(prn_hammer_we_o, "033 040 hammer strobe");
    check(prn_hammer_o == 16'h00F0, "hammer mask");
    check(prn_hammer_pos_o == 3'd0, "hammer position from address");
    check(prn_hammer_unit_o == 1'b0, "hammer unit 0");
    cmd_release();

    issue(6'o33, 15'o015, 48'o1, 1'b1);
    check(prn_ctrl_o == 4'o1, "033 015 line-feeds printer 1");
    check(prn_unit_o == 1'b1, "printer 1 selected");
    cmd_release();

    // -------------------------------------------------------------------------
    // Consul typewriters.
    // -------------------------------------------------------------------------
    issue(6'o33, 15'o174, 48'o101, 1'b1);
    check(consul_tx_we_o, "Consul 1 print strobe");
    check(consul_tx_data_o == 8'o101, "Consul 1 character");
    check(consul_tx_unit_o == 2'd0, "Consul 1 unit");
    cmd_release();
    check(prp[9], "Consul 1 print sets PRP DONE");

    consul_rx_data_i  = 8'o102;
    consul_rx_valid_i = 2'b10;
    @(posedge clk);
    #1;
    consul_rx_valid_i = 2'b00;
    check(prp[10], "Consul 2 input sets PRP bit 11");
    cmd_read(6'o33, 15'o4175, v);
    check(v[7:0] == 8'o102, "033 4175 reads the Consul 2 character");
    cmd_write(6'o33, 15'o030, 48'd0);
    check(!prp[10], "033 030 clears the Consul 2 input bit");
    check(!prp[9], "033 030 clears the Consul 1 done bit");

    // -------------------------------------------------------------------------
    // Videoton/Consul operator console (OS Dubna).
    //
    // The golden SIMH trace executes `033 4155(13)` for the typed operator
    // character and `033 0140` for the bit-serial console output.  The guest
    // field is 4155; C (M16/M[020]) = 0o16 with ApplyC makes the machine EA
    // 0o4173.  The core models C/ApplyC, so 4173 is the real path; 4155 is
    // the C = 0 fallback.  Both read the same Consul 1 character source.
    // -------------------------------------------------------------------------
    consul_rx_data_i  = 8'hB4;   // KOI-7 '4' with even parity, as traced
    consul_rx_valid_i = 2'b01;   // Consul 1 = operator console (T031)
    @(posedge clk);
    #1;
    consul_rx_valid_i = 2'b00;
    check(prp[11], "Consul 1 input sets PRP bit 12");
    check(ready2_o[7], "Consul 1 READY2 bit 8 is ready");
    cmd_read(6'o33, 15'o4155, v);
    check(v[7:0] == 8'hB4, "033 4155 reads the Videoton/Consul 1 character");
    check(!illegal, "033 4155 is a known read, not illegal");
    check(!stub, "033 4155 is not a stub");
    cmd_read(6'o33, 15'o4173, v);
    check(v[7:0] == 8'hB4, "033 4173 reads the operator character (C=016 path)");
    check(!illegal, "033 4173 is a known read, not illegal");
    check(!stub, "033 4173 is not a punch-card stub");
    check(prp[11], "033 4155/4173 leave PRP input pending for 033 030");
    cmd_read(6'o33, 15'o4174, v);
    check(v[7:0] == 8'hB4, "033 4174 reads the same Consul 1 source");
    cmd_write(6'o33, 15'o030, 48'd0);
    check(!prp[11], "033 030 clears the Consul 1 input bit");

    // 0140 is the 24-line bit-serial channel register, not a byte port.
    // Every 033 0140 write in the golden trace carries 0o1000 in ACC[23:0].
    issue(6'o33, 15'o140, 48'h0000_0000_0200, 1'b1);
    check(tty_out_we_o, "033 0140 console output strobe");
    check(tty_out_o == 24'h000200, "033 0140 drives the 24-bit line register");
    cmd_release();

    // -------------------------------------------------------------------------
    // Minimal telegraph and multiplexor path.
    // -------------------------------------------------------------------------
    issue(6'o33, 15'o140, 48'h00A5A5, 1'b1);
    check(tty_out_we_o, "telegraph output strobe");
    check(tty_out_o == 24'h00A5A5, "telegraph output word");
    cmd_release();
    tty_in_i = 24'h005A5A;
    cmd_read(6'o33, 15'o4100, v);
    check(v[23:0] == 24'h005A5A, "telegraph poll returns the input word");

    mux_rx_i       = 16'h1234;
    mux_rx_valid_i = 1'b1;
    @(posedge clk);
    #1;
    mux_rx_valid_i = 1'b0;
    check(prp[6], "mux input sets PRP MUX_INPUT");
    cmd_read(6'o33, 15'o4143, v);
    check(v[15:0] == 16'h1234, "033 4143 reads the mux syllable");
    cmd_write(6'o33, 15'o153, 48'd0);
    check(!prp[6], "033 0153 clears MUX_INPUT");
    issue(6'o33, 15'o143, 48'h0000_0A41, 1'b1);
    check(mux_tx_we_o, "mux send strobe");
    check(mux_tx_o == 16'h0A41, "mux send syllable");
    cmd_release();

    // -------------------------------------------------------------------------
    // ГПВЦ display board and explicit stubs.
    // -------------------------------------------------------------------------
    cmd_write(6'o33, 15'o177, 48'h00AB_CD);
    cmd_read (6'o33, 15'o4177, v);
    check(v[23:0] == 24'h00AB_CD, "ГПВЦ display board readback");

    issue(6'o33, 15'o170, 48'o123, 1'b1);
    check(stub, "punch-tape punch is an explicit stub");
    cmd_release();
    issue(6'o33, 15'o005, 48'd0, 1'b1);
    check(stub, "tape exchange is an explicit stub");
    cmd_release();
    issue(6'o33, 15'o007, 48'd0, 1'b1);
    check(illegal, "033 7 is an illegal/unimplemented address");
    cmd_release();

    // -------------------------------------------------------------------------
    // Corrected ext32 behaviour: 032 is an alias of 033, not a printer map.
    // -------------------------------------------------------------------------
    ext32_en = 1'b0;

    issue(6'o32, 15'o014, 48'o4, 1'b1);
    check(illegal, "032 with ext32 off is not decoded as 033");
    check(!prn_ctrl_we_o, "032 014 does not reach the printer handler when off");
    cmd_release();

    issue(6'o32, 15'o001, 48'o1420024, 1'b1);
    check(illegal, "032 1 with ext32 off is rejected");
    check(!busy, "032 1 with ext32 off does not start a drum exchange");
    check(grp[45], "032 1 with ext32 off leaves drum 1 FREE alone");
    cmd_release();

    ext32_en = 1'b1;

    issue(6'o32, 15'o014, 48'o4, 1'b1);
    check(prn_ctrl_we_o, "032 014 reaches the 033 printer handler with ext32 on");
    check(prn_ctrl_o == 4'o4, "032 014 carries the printer control word");
    cmd_release();

    for (i = 0; i < 1024; i = i + 1)
      mem[15'o4000 + i] = 48'd0;
    issue(6'o32, 15'o001, 48'o1420024, 1'b1);
    check(!grp[45], "032 1 with ext32 on starts the drum-1 exchange");
    check(busy, "032 1 with ext32 on makes the DMA busy");
    cmd_release();
    wait_done();
    check(mem[15'o4000] == drum0_z5[8], "032 1 transfers the drum page");
    check(mem[15'o5777] == drum0_z5[1031], "032 1 transfers the last data word");

    // -------------------------------------------------------------------------
    // Pult-9 / TR7 boot word: drum 25 (zone 0240), page 0.
    // The program container is a separate ROM/panel concern; this block only
    // supplies the read-only switch register value.
    // -------------------------------------------------------------------------
    for (i = 0; i < 8; i = i + 1)
      drum0_z160[i] = 48'h0000_0000_3A00 + i;
    for (i = 0; i < 1024; i = i + 1)
      drum0_z160[8 + i] = 48'h0000_0000_4000 + i;
    for (i = 0; i < 1024; i = i + 1)
      mem[i] = 48'd0;

    check(panel7_o == 48'o1401200, "TR7 is the 0140 1200 boot word");
    issue(6'o33, 15'o001, panel7_o, 1'b1);
    check(!grp[45], "TR7 boot word starts a drum-1 exchange");
    cmd_release();
    wait_done();
    check(mem[0] == drum0_z160[8], "TR7 boot read lands at word 0");
    check(mem[1023] == drum0_z160[1031], "TR7 boot read covers 1024 words");
    check(grp[45], "TR7 boot exchange raises drum 1 FREE");

    // -------------------------------------------------------------------------
    // Result.
    // -------------------------------------------------------------------------
    if (errors == 0)
      $display("TB_BESM6_NATIVE_IO PASS");
    else
      $display("TB_BESM6_NATIVE_IO FAIL %0d", errors);

    $finish;
  end

endmodule

