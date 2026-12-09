// besm6_native_io -- native BESM-6 privileged I/O platform.
//
// This block is the standalone device side of OS Dubna's privileged I/O:
// instructions 002 ("рег"), 033 ("увв") and 032 in the "set cpu ext32" mode.
// 032 is NOT a separate printer protocol: when ext32_en is high it is decoded
// by exactly the same 033 device map (SIMH `case 032: goto ext`).  The block
// owns the interrupt registers ГРП/МГРП and ПРП/МПРП, the drums and the disk
// controllers, the ready registers, the interval timer bit and the panel
// request input.  It contains no CPU state, no fetch/decode and no host/file
// backend.
//
// ---------------------------------------------------------------------------
// CPU-side interface
// ---------------------------------------------------------------------------
// A command is a one-cycle cmd_valid pulse with opcode, Aex, accumulator,
// supervisor and enable.  Values are taken as octal opcodes:
//
//   cmd_opcode == 6'o02  -> 002 «рег»
//   cmd_opcode == 6'o33  -> 033 «увв»
//   cmd_opcode == 6'o32  -> 032, an alias of 033 while ext32_mode is high
//
// ext32_mode = EXT32_ENABLE | ext32_en.  OS Dubna drives ext32_en (its
// SIMH configuration uses `set cpu ext32`).  With the mode low, 032 takes
// the unsupported/KADOPAM path and raises illegal.
//
// 002/033/032 are supervisor-only.  A command with supervisor low has no
// effect and raises priv_fault.  A command while busy is high is dropped;
// software must wait for done or poll busy.
//
// acc_out/acc_we_o are registered: one cycle after an accepted read command
// acc_we_o is high and acc_out holds the result (zero for a documented stub
// read, as in SIMH, and never a silent success for an invalid 033 address).
// done_o is a one-cycle completion pulse: with acc_we_o for an immediate
// command, or at the end of a DMA for a drum/disk transfer.
//
// ---------------------------------------------------------------------------
// Register model
// ---------------------------------------------------------------------------
// 002 (Aex & 0377):
//   0..7      WO  БРЗ, eight 48-bit cache lines (write-through stub)
//   020..027  WO  РП write port (rp_*_o); unpacking belongs to the MMU
//   030..033  WO  РЗ write port (rz_*_o); only bits 21..28 are used
//   036       WO  МГРП
//   037       WO  ГРП clear: GRP &= ACC | GRP_WIRED_BITS
//   0100..0137 WO РУУ mode bits from the address (БРО/ПКП/ПКЛ)
//   0140..0177 WO  watchdog reset: not implemented, no-op + stub_o
//   0200..0207 RO  БРЗ
//   0237      RO  ГРП (including the wired SLAVE and PANEL_REQ bits)
//
// 033 (Aex & 04177, bit 04000 = read):
//   implemented: 1/2 drums, 3/4 disk exchange, 014/015 printer control,
//   023/024 disk commands, 026 ДРМ (stored), 030 ПРП clear, 031 simulate ГРП,
//   034 МПРП, 040..057 printer hammers, 070/071 ES printer КУС (stub),
//   0140 telegraph output, 0142 ПРП simulate, 0143 mux send, 0147/0177
//   display board, 0153 mux clear, 0174/0175 Consul print;
//   reads: 4003/4004 disk status, 4030/4034 ПРП halves, 4031 READY,
//   4035 ОШМ, 4100 telegraph poll, 4102 READY2, 4143 mux read,
//   4155/4173 Videoton/Consul operator input, 4174/4175 Consul read,
//   4177 display board.  Unsupported 033 addresses return 0 on read / no-op
//   on write and pulse stub_o (real but stubbed) or illegal_o (unmapped).
//
// 033 4155 / 033 4173 are the OS Dubna operator-console input read.  The
// golden SIMH trace shows the guest executes `033 4155(13)` (R13 = 0) with
// the address modifier C = M16 = M[020] = 0o16 and ApplyC ("RUU_MOD_RK")
// set, so the real effective address is 0o4155 + 0o16 = 0o4173.  The trace
// labels the event by the instruction field, 4155.  Both readings are the
// same one-character Consul 1 source: 4173 is the real OS path, 4155 is the
// C = 0 fallback.  A read returns cons_rx0_q and, like 033 4174, does not
// clear the PRP input-pending bit: the OS clears it with `033 030`.
//
// ---------------------------------------------------------------------------
// Storage ports
// ---------------------------------------------------------------------------
// mem_* is the CPU word memory port: 17-bit word address (128K words, the OS
// Dubna `set cpu mem=128` configuration), one outstanding word.  Service
// words and DMA data both use it.
//
// media_* is the device-image port.  The TB (or a later host wrapper) models
// the drum/disk images.  A zone is 8 service words followed by 1024 data
// words, exactly the SIMH file layout; media_ctrl selects drum 0/1 or disk
// controller 0/1 and media_word is the 0..01037 offset inside the zone.
// A read transfer is media -> mem, a write transfer is mem -> media.
//
// The DMA is a word-at-a-time state machine.  A 1024-word page plus service
// words takes about 2064 handshakes.
//
// ---------------------------------------------------------------------------
// Interrupts
// ---------------------------------------------------------------------------
// grp_o is the ГРП value software reads.  It is grp_q with two wired levels
// OR-ed in:
//   * bit 37 (GRP_SLAVE) while PRP & MPRP is non-zero;
//   * bit 32 (GRP_PANEL_REQ) while panel_req_i is high.
// irq_o is |(grp_o & mgrp_q).  Wired ГРП bits (drum/channel free and done)
// survive a 002 037 clear, as on the real machine.
//
// The interval timer sets bit 40 at TIMER_RATE_HZ.  With TIMER_DIV = 0 the
// rate is supplied externally on timer_tick_i; with TIMER_DIV != 0 the block
// divides clk itself (TIMER_DIV = clk_hz / TIMER_RATE_HZ).  The board picks
// 250 or 300 Hz; OS Dubna is built for 300 Hz.
//
// No initial block, $readmemh, host time call or simulation system task.
`ifndef BESM6_NATIVE_IO_SV
`define BESM6_NATIVE_IO_SV

module besm6_native_io #(
  // 032 acts as 033 when ext32_en_i is high (SIMH "set cpu ext32", the OS
  // Dubna printer driver).  EXT32_ENABLE hard-wires the mode for builds that
  // do not expose the control.
  parameter bit EXT32_ENABLE  = 1'b0,
  // Device presence advertised through READY / READY2.
  parameter bit PRINTER_PRESENT = 1'b1,
  parameter bit CONSUL_PRESENT  = 1'b1,
  parameter bit MUX_PRESENT     = 1'b0,
  // Interval timer: 300 Hz for OS Dubna (250 Hz is the other machine rate).
  parameter int TIMER_RATE_HZ = 300,
  // 0: use timer_tick_i.  Otherwise divide clk by TIMER_DIV.
  parameter int TIMER_DIV = 0
) (
  input  logic        clk,
  input  logic        rst,

  // -------------------------------------------------------------------------
  // Privileged command interface (002 / 033 / 032).
  // -------------------------------------------------------------------------
  input  logic        cmd_valid,
  input  logic [5:0]  cmd_opcode,     // 6'o02, 6'o33, 6'o32
  input  logic [14:0] aex,
  input  logic [47:0] acc_in,
  input  logic        supervisor,
  input  logic        enable,
  // Runtime "set cpu ext32": 032 is decoded exactly as 033 when high.
  input  logic        ext32_en,

  output logic [47:0] acc_out,
  output logic        acc_we,

  // -------------------------------------------------------------------------
  // Architectural interrupt registers.
  // -------------------------------------------------------------------------
  output logic [47:0] grp,            // includes SLAVE and PANEL_REQ
  output logic [23:0] prp,
  output logic        irq,            // |(grp & mgrp)
  output logic        busy,
  output logic        done,

  // Command diagnostics (one-cycle pulses).
  output logic        priv_fault,     // command without supervisor
  output logic        illegal,        // unmapped 002/033 address
  output logic        stub,           // documented no-op / stub access

  // -------------------------------------------------------------------------
  // RP / RZ write ports (the real registers live in the MMU).
  // -------------------------------------------------------------------------
  output logic        rp_we,
  output logic [2:0]  rp_index,
  output logic [47:0] rp_data,
  output logic        rz_we,
  output logic [1:0]  rz_index,
  output logic [7:0]  rz_data,        // ACC bits 21..28

  // RUУ mode bits written by 002 0100..0137 (from the address).
  output logic        ruu_bro,
  output logic        ruu_pkp,
  output logic        ruu_pkl,

  // -------------------------------------------------------------------------
  // Panel: TR1..TR7, the seven read-only 48-bit switch registers, and the
  // request button.  The core multiplexes panelN_o for ordinary loads of
  // physical words 1..7.  The pult-9 program container is a separate ROM.
  // -------------------------------------------------------------------------
  input  logic [47:0] panel1_i,
  input  logic [47:0] panel2_i,
  input  logic [47:0] panel3_i,
  input  logic [47:0] panel4_i,
  input  logic [47:0] panel5_i,
  input  logic [47:0] panel6_i,
  input  logic [47:0] panel7_i,
  output logic [47:0] panel1_o,
  output logic [47:0] panel2_o,
  output logic [47:0] panel3_o,
  output logic [47:0] panel4_o,
  output logic [47:0] panel5_o,
  output logic [47:0] panel6_o,
  output logic [47:0] panel7_o,
  input  logic        panel_req_i,

  // Interval timer enable.  Ignored when TIMER_DIV != 0 and the internal
  // divider is running.
  input  logic        timer_tick_i,

  // CPU interrupt acknowledge.  The CPU's external-request input is edge
  // sensitive (it latches one entry per 0->1 edge and expects the controller
  // to drop its request on ack).  GRP/MGRP are levels held until software
  // clears them, so the controller re-arms the line for one cycle after each
  // ack; a still-pending cause then presents a fresh edge, exactly like the
  // per-instruction `GRP & MGRP` test in SIMH and the C# pending mask.
  input  logic        irq_ack_i = 1'b0,

  // -------------------------------------------------------------------------
  // Word-memory DMA port (service words and data).
  // -------------------------------------------------------------------------
  output logic        mem_req,
  output logic        mem_we,
  output logic [16:0] mem_addr,
  output logic [47:0] mem_wdata,
  input  logic [47:0] mem_rdata,
  input  logic        mem_ready,

  // -------------------------------------------------------------------------
  // Device-image port (drum/disk zones).  media_present_i:
  //   bit 0 drum 1, bit 1 drum 2, bit 2 disk controller 3, bit 3 = 4.
  // -------------------------------------------------------------------------
  output logic        media_req,
  output logic        media_we,
  output logic [1:0]  media_ctrl,
  output logic [11:0] media_zone,
  output logic [10:0] media_word,
  output logic [47:0] media_wdata,
  input  logic [47:0] media_rdata,
  input  logic        media_ready,
  input  logic [3:0]  media_present_i,

  // -------------------------------------------------------------------------
  // Host-side terminal / printer / panel-device ports.
  // -------------------------------------------------------------------------
  input  logic [7:0]  consul_rx_data_i,
  input  logic [1:0]  consul_rx_valid_i,  // one-cycle pulse per line
  output logic [7:0]  consul_tx_data_o,
  output logic [1:0]  consul_tx_unit_o,
  output logic        consul_tx_we_o,

  output logic [3:0]  prn_ctrl_o,
  output logic        prn_unit_o,
  output logic        prn_ctrl_we_o,
  output logic [15:0] prn_hammer_o,
  output logic [2:0]  prn_hammer_pos_o,
  output logic        prn_hammer_unit_o,
  output logic        prn_hammer_we_o,

  output logic [15:0] mux_tx_o,
  output logic        mux_tx_we_o,
  input  logic [15:0] mux_rx_i,
  input  logic        mux_rx_valid_i,

  output logic [23:0] tty_out_o,
  output logic        tty_out_we_o,
  input  logic [23:0] tty_in_i,

  output logic [23:0] ready_o,
  output logic [23:0] ready2_o,
  output logic [23:0] oshm_o,
  output logic [23:0] tableau_o
);

  // ---------------------------------------------------------------------------
  // Bit positions (BESM-6 numbers bits 1..48; index = bit-1).
  // ---------------------------------------------------------------------------
  localparam int GRP_DRUM1_FREE = 45;
  localparam int GRP_DRUM2_FREE = 44;
  localparam int GRP_SLAVE      = 36;
  localparam int GRP_CHAN3_DONE = 35;
  localparam int GRP_CHAN4_DONE = 34;
  localparam int GRP_CHAN5_DONE = 33;
  localparam int GRP_CHAN6_DONE = 32;
  localparam int GRP_PANEL_REQ  = 31;
  localparam int GRP_TIMER      = 39;
  localparam int GRP_SLOW_CLK   = 9;    // SIMH non-standard slow clock
  localparam int GRP_CHAN3_FREE = 28;
  localparam int GRP_CHAN4_FREE = 27;
  localparam int GRP_CHAN5_FREE = 26;
  localparam int GRP_CHAN6_FREE = 25;
  localparam int GRP_CHAN7_FREE = 24;

  localparam int PRP_VU1_END     = 21;
  localparam int PRP_VU2_END     = 20;
  localparam int PRP_PCARD1_PUNCH = 17;
  localparam int PRP_PCARD2_PUNCH = 16;
  localparam int PRP_PTAPE1_PUNCH = 15;
  localparam int PRP_PTAPE2_PUNCH = 14;

  localparam int PRP_CONS1_INPUT = 11;
  localparam int PRP_CONS2_INPUT = 10;
  localparam int PRP_CONS1_DONE  = 9;
  localparam int PRP_CONS2_DONE  = 8;
  localparam int PRP_MUX_INPUT   = 6;
  localparam int PRP_MUX_DONE    = 5;

  // Wired bits that a 002 037 / 033 030 clear must preserve.
  localparam logic [47:0] GRP_WIRED_MASK =
      (48'h1 << GRP_DRUM1_FREE) | (48'h1 << GRP_DRUM2_FREE) |
      (48'h1 << GRP_CHAN3_DONE) | (48'h1 << GRP_CHAN4_DONE) |
      (48'h1 << GRP_CHAN5_DONE) | (48'h1 << GRP_CHAN6_DONE) |
      (48'h1 << GRP_CHAN3_FREE) | (48'h1 << GRP_CHAN4_FREE) |
      (48'h1 << GRP_CHAN5_FREE) | (48'h1 << GRP_CHAN6_FREE) |
      (48'h1 << GRP_CHAN7_FREE);

  localparam logic [23:0] PRP_WIRED_MASK =
      (24'h1 << PRP_VU1_END) | (24'h1 << PRP_VU2_END) |
      (24'h1 << PRP_PCARD1_PUNCH) | (24'h1 << PRP_PCARD2_PUNCH) |
      (24'h1 << PRP_PTAPE1_PUNCH) | (24'h1 << PRP_PTAPE2_PUNCH);

  // ---------------------------------------------------------------------------
  // 002 / 033 instruction control words.
  // ---------------------------------------------------------------------------
  localparam logic [47:0] DRUM_READ_SYSDATA = 48'o4000000;
  localparam logic [47:0] DRUM_PAGE_MODE     = 48'o1000000;
  localparam logic [47:0] DRUM_READ          = 48'o400000;
  localparam logic [47:0] DRUM_PAGE          = 48'o370000;
  localparam logic [47:0] DRUM_BLOCK         = 48'o740000000;
  localparam logic [47:0] DRUM_PARAGRAF      = 48'o6000;
  localparam logic [47:0] DRUM_ZONE_MASK     = 48'o1774;
  localparam logic [47:0] DRUM_SECTOR_MASK   = 48'o3;

  localparam logic [47:0] DISK_READ_SYSDATA = 48'o4000000;
  localparam logic [47:0] DISK_PAGE_MODE    = 48'o1000000;
  localparam logic [47:0] DISK_READ         = 48'o400000;
  localparam logic [47:0] DISK_PAGE         = 48'o370000;
  localparam logic [47:0] DISK_BLOCK        = 48'o740000000;
  localparam logic [47:0] DISK_HALFPAGE     = 48'o4000;

  // ---------------------------------------------------------------------------
  // Address decode.
  // ---------------------------------------------------------------------------
  logic [7:0]  a002;
  logic [6:0]  a033;
  logic        rd002;
  logic        rd033;
  logic        do_002;
  logic        do_033;

  assign a002  = aex[7:0];
  assign a033  = aex[6:0];
  assign rd002 = aex[7];       // 002 read bit 0200
  assign rd033 = aex[11];      // 033 read bit 04000

  // Device selectors: 033 1 / 033 2 are drums 1/2, 033 3 / 033 4 (and
  // 033 23 / 033 24) are disk controllers 3/4.  The address LSB is inverted
  // with respect to the unit number on both controllers.
  wire drum_sel = ~a033[0];    // 0 = drum 1, 1 = drum 2
  wire disk_sel = ~a033[0];    // 0 = controller 3, 1 = controller 4

  wire cmd_accept = cmd_valid && enable && supervisor && !busy;
  wire ext32_mode = EXT32_ENABLE || ext32_en;
  assign do_002 = cmd_accept && (cmd_opcode == 6'o02);
  assign do_033 = cmd_accept &&
                  ((cmd_opcode == 6'o33) ||
                   (ext32_mode && (cmd_opcode == 6'o32)));

  assign priv_fault = cmd_valid && enable && !supervisor;

  // ---------------------------------------------------------------------------
  // Architectural state.
  // ---------------------------------------------------------------------------
  logic [47:0] brz_q [0:7];
  logic [47:0] grp_q;
  logic [47:0] mgrp_q;
  logic [23:0] prp_q;
  logic [23:0] mprp_q;
  logic [7:0]  oshm_q;

  logic [47:0] acc_q;
  logic        acc_we_q;
  logic        done_q;
  logic        illegal_q;
  logic        stub_q;

  logic        ruu_bro_q;
  logic        ruu_pkp_q;
  logic        ruu_pkl_q;

  // Consul receive registers and pending flags.
  logic [7:0]  cons_rx0_q;
  logic [7:0]  cons_rx1_q;

  // Printer / display / terminal device state.
  logic [3:0]  prn_ctrl_q [0:1];
  logic [23:0] tableau_q;
  logic [23:0] es_drm_q;
  logic [15:0] mux_rx_q;
  logic [23:0] tty_out_q;
  logic [7:0]  plot_q;

  // Printer output strobes.
  logic        prn_ctrl_we_q;
  logic        prn_hammer_we_q;
  logic [15:0] prn_hammer_q;
  logic [2:0]  prn_hammer_pos_q;
  logic        prn_hammer_unit_q;
  logic        prn_unit_q;

  // Terminal output strobes.
  logic [7:0]  consul_tx_data_q;
  logic [1:0]  consul_tx_unit_q;
  logic        consul_tx_we_q;
  logic [15:0] mux_tx_q;
  logic        mux_tx_we_q;
  logic        tty_out_we_q;

  // Disk controller state (two-step protocol).
  logic [47:0] disk_op_q [0:1];
  logic [16:0] disk_mem_q [0:1];
  logic        disk_page_q [0:1];
  logic        disk_armed_q [0:1];
  logic [1:0]  disk_group_q [0:1];
  logic [2:0]  disk_unit_q [0:1];
  logic        disk_unit_sel_q [0:1];
  logic        disk_format_q [0:1];
  logic [23:0] disk_status_q [0:1];

  // Timer divider and the SIMH-compatible slow-clock bit.  SIMH raises
  // GRP_SLOW_CLK on every fourth timer tick; the OS Dubna boot uses the
  // timer/slow-clock GRP bits in its wait loops.
  logic [31:0] tdiv_q;
  logic [1:0]  slow_div_q;
  wire timer_div_tick = (TIMER_DIV > 0) &&
                        (tdiv_q >= (TIMER_DIV - 1));
  wire timer_tick = timer_tick_i || timer_div_tick;

  // ---------------------------------------------------------------------------
  // DMA engine.
  // ---------------------------------------------------------------------------
  localparam logic [1:0] D_IDLE = 2'd0;
  localparam logic [1:0] D_SRC  = 2'd1;
  localparam logic [1:0] D_DST  = 2'd2;

  logic [1:0]  d_state;
  logic        d_src_media;
  logic        d_phase;         // 0 service words, 1 data words
  logic [10:0] d_idx;
  logic [1:0]  d_media_ctrl;
  logic [11:0] d_zone;
  logic [10:0] d_svc_off;
  logic [10:0] d_svc_count;
  logic [16:0] d_svc_base;
  logic [10:0] d_data_off;
  logic [10:0] d_data_count;
  logic [16:0] d_data_base;
  logic [47:0] d_word;

  wire [10:0]  d_cur_off   = (d_phase == 1'b0 ? d_svc_off : d_data_off) + d_idx;
  wire [16:0]  d_cur_mem   = (d_phase == 1'b0 ? d_svc_base : d_data_base) + d_idx;
  wire [10:0]  d_cur_count = (d_phase == 1'b0 ? d_svc_count : d_data_count);
  wire         d_last      = ((d_idx + 11'd1) == d_cur_count);

  assign busy = (d_state != D_IDLE);

  always_comb begin
    mem_req    = 1'b0;
    mem_we     = 1'b0;
    mem_addr   = d_cur_mem;
    mem_wdata  = 48'd0;
    media_req  = 1'b0;
    media_we   = 1'b0;
    media_ctrl = d_media_ctrl;
    media_zone = d_zone;
    media_word = d_cur_off;
    media_wdata = 48'd0;

    case (d_state)
      D_SRC: begin
        if (d_src_media) begin
          media_req = 1'b1;
          media_we  = 1'b0;
        end else begin
          mem_req  = 1'b1;
          mem_we   = 1'b0;
        end
      end
      D_DST: begin
        if (d_src_media) begin
          mem_req   = 1'b1;
          mem_we    = 1'b1;
          mem_wdata = d_word;
        end else begin
          media_req   = 1'b1;
          media_we    = 1'b1;
          media_wdata = d_word;
        end
      end
      default: ;
    endcase
  end

  // ---------------------------------------------------------------------------
  // Read data selection.
  // ---------------------------------------------------------------------------
  logic [47:0] rd_val;
  logic        rd_known;
  logic [23:0] ready_w;
  logic [23:0] ready2_w;

  assign ready_w  = PRINTER_PRESENT ? 24'hC00000
                                    : (24'hC00000 | 24'h0C0000);
  assign ready2_w = CONSUL_PRESENT ? 24'h0000A0 : 24'h000000;
  wire [23:0] disk_status0_w = disk_status_q[0];
  wire [23:0] disk_status1_w = disk_status_q[1];

  always_comb begin
    rd_val   = 48'd0;
    rd_known = 1'b0;
    if (rd033) begin
      case (a033)
        7'o03: begin rd_val = {24'd0, disk_status0_w}; rd_known = 1'b1; end
        7'o04: begin rd_val = {24'd0, disk_status1_w}; rd_known = 1'b1; end
        7'o30: begin rd_val = {24'd0, prp_q & 24'hFFF000}; rd_known = 1'b1; end        7'o31: begin rd_val = {24'd0, ready_w}; rd_known = 1'b1; end
        7'o34: begin rd_val = {24'd0, (prp_q & 24'h000FFF) | 24'h00001F};
                      rd_known = 1'b1; end
        7'o35: begin rd_val = {40'd0, oshm_q}; rd_known = 1'b1; end
        7'o100: begin rd_val = {24'd0, tty_in_i}; rd_known = 1'b1; end
        7'o102: begin rd_val = {24'd0, ready2_w}; rd_known = 1'b1; end
        7'o143: begin rd_val = {32'd0, mux_rx_q}; rd_known = 1'b1; end
        // OS Dubna operator console: the Videoton/Consul input character.
        // The instruction field is 4155; C (M16/M[020]) = 0o16 and ApplyC
        // make the real effective address 0o4173 (C# ModifiedInstructionAddress
        // is modelled by besm6_address_unit).  Accept both: 4173 is the real
        // OS path, 4155 is the C = 0 fallback.  Same one-character source and
        // PRP behaviour as the parallel Consul read 033 4174.
        7'o155: begin rd_val = {40'd0, cons_rx0_q}; rd_known = 1'b1; end
        7'o173: begin rd_val = {40'd0, cons_rx0_q}; rd_known = 1'b1; end
        7'o174: begin rd_val = {40'd0, cons_rx0_q}; rd_known = 1'b1; end
        7'o175: begin rd_val = {40'd0, cons_rx1_q}; rd_known = 1'b1; end
        7'o177: begin rd_val = {24'd0, tableau_q}; rd_known = 1'b1; end
        7'o160, 7'o161, 7'o162, 7'o163,
        7'o164, 7'o165, 7'o166, 7'o167: begin
                rd_val = 48'h0000000FFFFF; // card punch check, all ones
                rd_known = 1'b1;
                end
        // Magnetic-tape status (033 4103..4106).  SIMH `mg_state()` returns
        // the controller's offline bitmap; with no tape images attached to the
        // native SoC all eight units are offline, i.e. 0xFF00 (BITS(8) << 8).
        // `Aex - 04103` selects controller 0..3, so all four reads are the
        // same word.  033 4107 (write-check) reads zero in SIMH.
        7'o103, 7'o104, 7'o105, 7'o106: begin
                rd_val = 48'h0000_0000_FF00;
                rd_known = 1'b1;
                end
        7'o107: begin
                rd_val = 48'd0;
                rd_known = 1'b1;
                end
        // Documented stub reads; they return zero but are not illegal.
        7'o00, 7'o12, 7'o14, 7'o15, 7'o27,
        7'o70, 7'o71,
        7'o115, 7'o117, 7'o150, 7'o154,
        7'o170, 7'o171, 7'o172: begin
                rd_val = 48'd0;
                rd_known = 1'b1;
                end
        default: ;   // invalid 033 read address -> zero, illegal pulse
      endcase
    end else if (rd002) begin
      if (a002 >= 8'o200 && a002 <= 8'o207) begin
        rd_val   = brz_q[a002[2:0]];
        rd_known = 1'b1;
      end else if (a002 == 8'o237) begin
        rd_val   = grp_q |
                   ({(47'd0), (|(prp_q & mprp_q))} << GRP_SLAVE) |
                   ({(47'd0), panel_req_i} << GRP_PANEL_REQ);
        rd_known = 1'b1;
      end
    end
  end

  // ---------------------------------------------------------------------------
  // Outputs.
  // ---------------------------------------------------------------------------
  assign panel1_o = panel1_i;
  assign panel2_o = panel2_i;
  assign panel3_o = panel3_i;
  assign panel4_o = panel4_i;
  assign panel5_o = panel5_i;
  assign panel6_o = panel6_i;
  assign panel7_o = panel7_i;

  assign acc_out     = acc_q;
  assign acc_we      = acc_we_q;
  assign prp         = prp_q;
  assign grp         = grp_q |
                       ({(47'd0), (|(prp_q & mprp_q))} << GRP_SLAVE) |
                       ({(47'd0), panel_req_i} << GRP_PANEL_REQ);
  logic irq_level;
  logic irq_rearm_q;
  assign irq_level = |(grp & mgrp_q);
  // Force one low cycle after an ack so a held level produces a new 0->1
  // edge for the CPU's sticky request latch.
  assign irq       = irq_level && !irq_rearm_q;
  assign done        = done_q;
  assign illegal     = illegal_q;
  assign stub        = stub_q;

  assign rp_we    = do_002 && (a002 >= 8'o020) && (a002 <= 8'o027);
  assign rp_index = a002[2:0];
  assign rp_data  = acc_in;
  assign rz_we    = do_002 && (a002 >= 8'o030) && (a002 <= 8'o033);
  assign rz_index = a002[1:0];
  assign rz_data  = acc_in[27:20];

  assign ruu_bro = ruu_bro_q;
  assign ruu_pkp = ruu_pkp_q;
  assign ruu_pkl = ruu_pkl_q;

  assign consul_tx_data_o = consul_tx_data_q;
  assign consul_tx_unit_o = consul_tx_unit_q;
  assign consul_tx_we_o   = consul_tx_we_q;

  assign prn_ctrl_o        = prn_ctrl_q[prn_unit_q];
  assign prn_unit_o        = prn_unit_q;
  assign prn_ctrl_we_o     = prn_ctrl_we_q;
  assign prn_hammer_o      = prn_hammer_q;
  assign prn_hammer_pos_o  = prn_hammer_pos_q;
  assign prn_hammer_unit_o = prn_hammer_unit_q;
  assign prn_hammer_we_o   = prn_hammer_we_q;

  assign mux_tx_o    = mux_tx_q;
  assign mux_tx_we_o = mux_tx_we_q;
  assign tty_out_o    = tty_out_q;
  assign tty_out_we_o = tty_out_we_q;

  assign ready_o  = ready_w;
  assign ready2_o = ready2_w;
  assign oshm_o   = {16'd0, oshm_q};
  assign tableau_o = tableau_q;

  // ---------------------------------------------------------------------------
  // Control logic.
  // ---------------------------------------------------------------------------
  integer i;

  always_ff @(posedge clk) begin
    if (rst) begin
      // SIMH cpu_reset() clears GRP (the DRUM/DISK attach code may set the
      // stateless FREE bits earlier, but the machine reset that follows
      // clears them).  A FREE bit is raised only by a completed exchange;
      // starting an exchange lowers it again.  Do not pre-seed them here.
      grp_q          <= 48'd0;
      mgrp_q         <= 48'd0;
      irq_rearm_q    <= 1'b0;
      prp_q          <= 24'd0;
      mprp_q         <= 24'd0;
      oshm_q         <= 8'd0;

      acc_q          <= 48'd0;
      acc_we_q       <= 1'b0;
      done_q         <= 1'b0;
      illegal_q      <= 1'b0;
      stub_q         <= 1'b0;

      ruu_bro_q      <= 1'b0;
      ruu_pkp_q      <= 1'b0;
      ruu_pkl_q      <= 1'b0;

      for (i = 0; i < 8; i = i + 1)
        brz_q[i] <= 48'd0;
      cons_rx0_q <= 8'd0;
      cons_rx1_q <= 8'd0;
      for (i = 0; i < 2; i = i + 1) begin
        prn_ctrl_q[i]  <= 4'd0;
        disk_op_q[i]   <= 48'd0;
        disk_mem_q[i]  <= 17'd0;
        disk_page_q[i] <= 1'b0;
        disk_armed_q[i] <= 1'b0;
        disk_group_q[i] <= 2'd0;
        disk_unit_q[i]  <= 3'd0;
        disk_unit_sel_q[i] <= 1'b0;
        disk_format_q[i]   <= 1'b0;
        disk_status_q[i]   <= 24'd0;
      end

      tableau_q      <= 24'd0;
      es_drm_q       <= 24'd0;
      mux_rx_q       <= 16'd0;
      tty_out_q      <= 24'd0;
      plot_q         <= 8'd0;

      prn_ctrl_we_q    <= 1'b0;
      prn_hammer_we_q  <= 1'b0;
      prn_hammer_q     <= 16'd0;
      prn_hammer_pos_q <= 3'd0;
      prn_hammer_unit_q <= 1'b0;
      prn_unit_q       <= 1'b0;

      consul_tx_data_q <= 8'd0;
      consul_tx_unit_q <= 2'd0;
      consul_tx_we_q   <= 1'b0;
      mux_tx_q         <= 16'd0;
      mux_tx_we_q      <= 1'b0;
      tty_out_we_q     <= 1'b0;

      tdiv_q         <= 32'd0;
      slow_div_q     <= 2'd0;

      d_state        <= D_IDLE;
      d_src_media    <= 1'b1;
      d_phase        <= 1'b0;
      d_idx          <= 11'd0;
      d_media_ctrl   <= 2'd0;
      d_zone         <= 12'd0;
      d_svc_off      <= 11'd0;
      d_svc_count    <= 11'd0;
      d_svc_base     <= 17'd0;
      d_data_off     <= 11'd0;
      d_data_count   <= 11'd0;
      d_data_base    <= 17'd0;
      d_word         <= 48'd0;
    end else begin
      // Default one-cycle strobes.
      acc_we_q        <= 1'b0;
      done_q          <= 1'b0;
      illegal_q       <= 1'b0;
      stub_q          <= 1'b0;
      prn_ctrl_we_q   <= 1'b0;
      prn_hammer_we_q <= 1'b0;
      consul_tx_we_q  <= 1'b0;
      mux_tx_we_q     <= 1'b0;
      tty_out_we_q    <= 1'b0;

      // Re-arm the edge-sensitive CPU request after every acknowledge while
      // a level cause is still present (see irq_ack_i).
      irq_rearm_q     <= irq_ack_i && irq_level;

      // Interval timer.
      if (TIMER_DIV > 0) begin
        if (timer_div_tick)
          tdiv_q <= 32'd0;
        else
          tdiv_q <= tdiv_q + 32'd1;
      end
      if (timer_tick) begin
        grp_q[GRP_TIMER] <= 1'b1;
        slow_div_q <= slow_div_q + 2'd1;
        if (slow_div_q == 2'd3)
          grp_q[GRP_SLOW_CLK] <= 1'b1;
      end

      // Host terminal input: one character per line.
      if (consul_rx_valid_i[0]) begin
        cons_rx0_q     <= consul_rx_data_i;
        prp_q[PRP_CONS1_INPUT] <= 1'b1;
      end
      if (consul_rx_valid_i[1]) begin
        cons_rx1_q     <= consul_rx_data_i;
        prp_q[PRP_CONS2_INPUT] <= 1'b1;
      end
      if (mux_rx_valid_i) begin
        mux_rx_q <= mux_rx_i;
        prp_q[PRP_MUX_INPUT] <= 1'b1;
      end
      // The multiplexer is always ready to send (a level in the real unit).
      if (MUX_PRESENT)
        prp_q[PRP_MUX_DONE] <= 1'b1;

      // -----------------------------------------------------------------------
      // Command execution.
      // -----------------------------------------------------------------------
      if (cmd_accept) begin
        done_q <= 1'b1;   // immediate commands complete; DMA start clears it

        if (do_002) begin
          // ----- 002 «рег» ---------------------------------------------------
          if (!rd002) begin
            if (a002 <= 8'o7) begin
              brz_q[a002[2:0]] <= acc_in;
            end else if (a002 >= 8'o020 && a002 <= 8'o027) begin
              // RP write is exported on rp_*_o.
            end else if (a002 >= 8'o030 && a002 <= 8'o033) begin
              // RZ write is exported on rz_*_o.
            end else if (a002 == 8'o036) begin
              mgrp_q <= acc_in;
            end else if (a002 == 8'o037) begin
              grp_q <= grp_q & (acc_in | GRP_WIRED_MASK);
            end else if (a002 >= 8'o100 && a002 <= 8'o137) begin
              ruu_bro_q <= a002[0];
              ruu_pkp_q <= a002[1];
              ruu_pkl_q <= a002[2];
            end else if (a002 == 8'o035) begin
              plot_q  <= acc_in[7:0];
              stub_q  <= 1'b1;
            end else if (a002 >= 8'o140 && a002 <= 8'o177) begin
              stub_q  <= 1'b1;  // watchdog reset, not implemented
            end else begin
              illegal_q <= 1'b1;
            end
          end else begin
            if (a002 >= 8'o200 && a002 <= 8'o207) begin
              acc_q    <= brz_q[a002[2:0]];
              acc_we_q <= 1'b1;
            end else if (a002 == 8'o237) begin
              acc_q    <= grp_q |
                          ({(47'd0), (|(prp_q & mprp_q))} << GRP_SLAVE) |
                          ({(47'd0), panel_req_i} << GRP_PANEL_REQ);
              acc_we_q <= 1'b1;
            end else begin
              illegal_q <= 1'b1; // 002 invalid address: no effect
            end
          end

        end else if (do_033) begin
          // ----- 033 «увв» (and 032 ext32) -----------------------------------
          if (rd033) begin
            acc_q    <= rd_val;
            acc_we_q <= 1'b1;   // stub/invalid reads return zero, never X
            if (!rd_known)
              illegal_q <= 1'b1;
          end else begin
            case (a033)
              // -----------------------------------------------------------------
              // Mass storage.
              // -----------------------------------------------------------------
              7'o00: begin
                stub_q <= 1'b1;   // drum printer solenoids
              end

              7'o01, 7'o02: begin
                // Drum 1 / 2 exchange.
                if (!media_present_i[drum_sel]) begin
                  oshm_q <= oshm_q | (8'o100 >> drum_sel);
                end else begin
                  oshm_q <= oshm_q & ~(8'o100 >> drum_sel);
                  grp_q[(drum_sel == 1'b0) ? GRP_DRUM1_FREE : GRP_DRUM2_FREE] <= 1'b0;

                  d_media_ctrl <= {1'b0, drum_sel};
                  d_src_media  <= acc_in[17];   // DRUM_READ
                  d_phase      <= 1'b0;
                  d_idx        <= 11'd0;
                  d_state      <= D_SRC;
                  done_q       <= 1'b0;

                  if (acc_in[18]) begin   // DRUM_PAGE_MODE
                    d_zone       <= acc_in[9:2];       // unit | cylinder, >>2
                    d_svc_count  <= 11'd8;
                    d_svc_off    <= 11'd0;
                    d_svc_base   <= (drum_sel == 1'b0) ? 17'o10 : 17'o20;
                    d_data_off   <= 11'd8;
                    d_data_count <= acc_in[20] ? 11'd0 : 11'd1024;
                    d_data_base  <= ((acc_in & DRUM_PAGE) >> 2) |
                                    ((acc_in & DRUM_BLOCK) >> 8);
                  end else begin
                    d_zone       <= acc_in[9:2];
                    d_svc_count  <= 11'd2;
                    d_svc_off    <= (acc_in[1:0] == 2'd0) ? 11'd0 :
                                    (acc_in[1:0] == 2'd1) ? 11'd2 :
                                    (acc_in[1:0] == 2'd2) ? 11'd4 : 11'd6;
                    d_svc_base   <= ((drum_sel == 1'b0) ? 17'o10 : 17'o20) +
                                    (acc_in[1:0] == 2'd0 ? 17'd0 :
                                     acc_in[1:0] == 2'd1 ? 17'd2 :
                                     acc_in[1:0] == 2'd2 ? 17'd4 : 17'd6);
                    d_data_off   <= 11'd8 +
                                    (acc_in[1:0] == 2'd0 ? 11'd0 :
                                     acc_in[1:0] == 2'd1 ? 11'd256 :
                                     acc_in[1:0] == 2'd2 ? 11'd512 : 11'd768);
                    d_data_count <= acc_in[20] ? 11'd0 : 11'd256;
                    d_data_base  <= (((acc_in & DRUM_PAGE) |
                                      (acc_in & DRUM_PARAGRAF)) >> 2) |
                                    ((acc_in & DRUM_BLOCK) >> 8);
                  end
                end
              end

              7'o03, 7'o04: begin
                // Disk exchange control word: arm controller, perform nothing.
                disk_op_q[disk_sel]   <= acc_in;
                disk_armed_q[disk_sel] <= 1'b1;
                disk_page_q[disk_sel] <= acc_in[18];
                if (acc_in[18])
                  disk_mem_q[disk_sel] <= ((acc_in & DISK_PAGE) >> 2) |
                                         ((acc_in & DISK_BLOCK) >> 8);
                else
                  disk_mem_q[disk_sel] <= (((acc_in & DISK_PAGE) |
                                           (acc_in & DISK_HALFPAGE)) >> 2) |
                                         ((acc_in & DISK_BLOCK) >> 8);
                oshm_q[2 + disk_sel] <= 1'b0;
                grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b0;
              end

              7'o05, 7'o06: begin
                stub_q <= 1'b1;   // magnetic tape, not modelled
              end

              // -----------------------------------------------------------------
              // Punch-tape / card / plotter stubs.
              // -----------------------------------------------------------------
              7'o07: begin
                illegal_q <= 1'b1; // unimplemented in SIMH
              end
              7'o10, 7'o11, 7'o12, 7'o13: begin
                stub_q <= 1'b1;    // punch-tape reader
              end
              7'o14, 7'o15: begin
                // Printer motor / line-feed control.
                prn_ctrl_q[a033[0]] <= acc_in[3:0];
                prn_unit_q          <= a033[0];
                prn_ctrl_we_q       <= 1'b1;
              end
              7'o23, 7'o24: begin
                // ----- Disk controller commands -------------------------------
                if (acc_in[11]) begin
                  // Supply track address: this performs the armed exchange.
                  if (!media_present_i[2 + disk_sel]) begin
                    oshm_q[2 + disk_sel] <= 1'b1;
                    grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b1;
                  end else if (!disk_armed_q[disk_sel]) begin
                    illegal_q <= 1'b1; // step 2 without the exchange word
                  end else begin
                    oshm_q[2 + disk_sel] <= 1'b0;
                    grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b0;

                    d_media_ctrl <= {1'b1, disk_sel};
                    d_src_media  <= disk_op_q[disk_sel][17];  // DISK_READ
                    d_phase      <= 1'b0;
                    d_idx        <= 11'd0;
                    d_state      <= D_SRC;
                    done_q       <= 1'b0;

                    d_zone       <= (acc_in >> 1) & 12'h3FF;
                    if (disk_page_q[disk_sel]) begin
                      d_svc_count  <= 11'd8;
                      d_svc_off    <= 11'd0;
                      d_svc_base   <= (disk_sel == 1'b0) ? 17'o30 : 17'o40;
                      d_data_off   <= 11'd8;
                      d_data_count <= disk_op_q[disk_sel][20] ? 11'd0 : 11'd1024;
                    end else begin
                      d_svc_count  <= 11'd4;
                      d_svc_off    <= acc_in[0] ? 11'd4 : 11'd0;
                      d_svc_base   <= ((disk_sel == 1'b0) ? 17'o30 : 17'o40) +
                                      (acc_in[0] ? 17'd4 : 17'd0);
                      d_data_off   <= 11'd8 + (acc_in[0] ? 11'd512 : 11'd0);
                      d_data_count <= disk_op_q[disk_sel][20] ? 11'd0 : 11'd512;
                    end
                    d_data_base <= disk_mem_q[disk_sel];
                    disk_armed_q[disk_sel] <= 1'b0;
                  end
                end else if (acc_in[10]) begin
                  // Unit selection: one-hot, inverted order (bit 8 -> unit 0).
                  if (acc_in[7])      disk_unit_q[disk_sel] <= 3'd7;
                  else if (acc_in[6]) disk_unit_q[disk_sel] <= 3'd6;
                  else if (acc_in[5]) disk_unit_q[disk_sel] <= 3'd5;
                  else if (acc_in[4]) disk_unit_q[disk_sel] <= 3'd4;
                  else if (acc_in[3]) disk_unit_q[disk_sel] <= 3'd3;
                  else if (acc_in[2]) disk_unit_q[disk_sel] <= 3'd2;
                  else if (acc_in[1]) disk_unit_q[disk_sel] <= 3'd1;
                  else if (acc_in[0]) disk_unit_q[disk_sel] <= 3'd0;
                  disk_unit_sel_q[disk_sel] <= 1'b1;
                  grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b1;
                end else if (acc_in[8] &&
                             ((acc_in & 48'o1774) == 48'o1400)) begin
                  // Group (линейка) selection.
                  disk_group_q[disk_sel] <= acc_in[1:0];
                  disk_unit_sel_q[disk_sel] <= 1'b0;
                  grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b1;
                end else if (acc_in == 48'o11050) begin
                  // Release the group.
                  disk_group_q[disk_sel] <= 2'd0;
                  disk_unit_sel_q[disk_sel] <= 1'b0;
                  grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b0;
                end else begin
                  case (acc_in & 48'o77)
                    48'o000: ;                     // undocumented, ignored
                    48'o001, 48'o002: ;            // seek: no transfer
                    48'o003, 48'o004: ;            // read/write: no transfer
                    48'o043, 48'o044: ;            // spare-track variants
                    48'o005: disk_format_q[disk_sel] <= 1'b1;
                    48'o006: ;                     // compare
                    48'o007, 48'o047: begin
                      // Read header: modelled as an immediate completion.
                      grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b1;
                    end
                    48'o010: disk_status_q[disk_sel] <= 24'd0;
                    48'o011: begin
                      if (!disk_unit_sel_q[disk_sel])
                        disk_status_q[disk_sel] <= 24'hFFFFFF;
                      else
                        disk_status_q[disk_sel] <=
                            media_present_i[2 + disk_sel] ? 24'o400 : 24'd0;
                    end
                    48'o031: begin
                      disk_status_q[disk_sel] <=
                          media_present_i[2 + disk_sel] ? 24'o400 : 24'o1000;
                    end
                    48'o050: ;                     // release drive
                    default: begin
                      stub_q <= 1'b1;
                      grp_q[(disk_sel == 1'b0) ? GRP_CHAN3_FREE : GRP_CHAN4_FREE] <= 1'b1;
                    end
                  endcase
                end
              end

              7'o26: begin
                es_drm_q <= acc_in[23:0];
                stub_q   <= 1'b1;
              end

              // -----------------------------------------------------------------
              // Interrupt registers.
              // -----------------------------------------------------------------
              7'o30: begin
                prp_q <= prp_q & (acc_in[23:0] | PRP_WIRED_MASK);
              end
              7'o31: begin
                grp_q <= grp_q | ((acc_in & 48'hFFFFFF) << 24);
              end
              7'o32, 7'o33: begin
                illegal_q <= 1'b1;  // simulate КМБ->КВУ: unimplemented
              end
              7'o34: begin
                mprp_q <= acc_in[23:0];
              end
              7'o35: begin
                illegal_q <= 1'b1;  // exchange simulation: unimplemented
              end

              // -----------------------------------------------------------------
              // Printer.
              // -----------------------------------------------------------------
              7'o40, 7'o41, 7'o42, 7'o43,
              7'o44, 7'o45, 7'o46, 7'o47: begin
                prn_hammer_q      <= acc_in[15:0];
                prn_hammer_pos_q  <= a033[2:0];
                prn_hammer_unit_q <= 1'b0;
                prn_hammer_we_q   <= 1'b1;
              end
              7'o50, 7'o51, 7'o52, 7'o53,
              7'o54, 7'o55, 7'o56, 7'o57: begin
                prn_hammer_q      <= acc_in[15:0];
                prn_hammer_pos_q  <= a033[2:0];
                prn_hammer_unit_q <= 1'b1;
                prn_hammer_we_q   <= 1'b1;
              end
              7'o70, 7'o71: begin
                stub_q <= 1'b1;   // ES-7032/7033 КУС, not modelled
              end

              // -----------------------------------------------------------------
              // Tape / terminal peripheral space.
              // -----------------------------------------------------------------
              7'o140: begin
                tty_out_q    <= acc_in[23:0];
                tty_out_we_q <= 1'b1;
              end
              7'o141: begin
                stub_q <= 1'b1;   // tape formatting
              end
              7'o142: begin
                // Software-set PRP bits (current SIMH behaviour).
                prp_q <= prp_q | acc_in[23:0];
              end
              7'o143: begin
                mux_tx_q    <= acc_in[15:0];
                mux_tx_we_q <= 1'b1;
              end
              7'o147, 7'o177: begin
                tableau_q <= acc_in[23:0];
              end
              7'o150, 7'o151, 7'o152, 7'o154, 7'o155: begin
                stub_q <= 1'b1;   // card reader / plotter / card punch motor
              end
              7'o153: begin
                // Clear the terminal interface receive register.
                mux_rx_q <= 16'd0;
                prp_q[PRP_MUX_INPUT] <= 1'b0;
              end
              7'o160, 7'o161, 7'o162, 7'o163,
              7'o164, 7'o165, 7'o166, 7'o167: begin
                stub_q <= 1'b1;   // card punch solenoids
              end
              7'o170, 7'o171: begin
                stub_q <= 1'b1;   // punch-tape punch
              end
              7'o172, 7'o173: begin
                plot_q <= acc_in[7:0];
                stub_q <= 1'b1;   // plotter
              end
              7'o174, 7'o175: begin
                consul_tx_data_q <= acc_in[7:0];
                consul_tx_unit_q <= {1'b0, a033[0]};
                consul_tx_we_q   <= 1'b1;
                prp_q[(a033[0] == 1'b0) ? PRP_CONS1_DONE : PRP_CONS2_DONE] <= 1'b1;
              end
              7'o176: begin
                stub_q <= 1'b1;   // ТМГУ input acknowledge, not modelled
              end
              7'o100, 7'o101, 7'o102, 7'o103,
              7'o104, 7'o105, 7'o106, 7'o107,
              7'o110, 7'o111, 7'o112, 7'o113,
              7'o114, 7'o115, 7'o116, 7'o117,
              7'o120, 7'o121, 7'o122, 7'o123,
              7'o124, 7'o125, 7'o126, 7'o127,
              7'o130, 7'o131, 7'o132, 7'o133,
              7'o134, 7'o135, 7'o136, 7'o137: begin
                stub_q <= 1'b1;   // tape transport control
              end

              default: begin
                illegal_q <= 1'b1;
              end
            endcase
          end
        end else begin
          // 032 when ext32 is disabled, or an opcode that is not 002/033/032.
          illegal_q <= 1'b1;
        end
      end

      // -----------------------------------------------------------------------
      // DMA state machine.
      // -----------------------------------------------------------------------
      case (d_state)
        D_IDLE: ;
        D_SRC: begin
          if (d_src_media ? media_ready : mem_ready) begin
            d_word  <= d_src_media ? media_rdata : mem_rdata;
            d_state <= D_DST;
          end
        end
        D_DST: begin
          if (d_src_media ? mem_ready : media_ready) begin
            if (d_last) begin
              if (d_phase == 1'b0 && d_data_count != 11'd0) begin
                d_phase <= 1'b1;
                d_idx   <= 11'd0;
                d_state <= D_SRC;
              end else begin
                d_state <= D_IDLE;
                done_q  <= 1'b1;
                case (d_media_ctrl)
                  2'd0: grp_q[GRP_DRUM1_FREE] <= 1'b1;
                  2'd1: grp_q[GRP_DRUM2_FREE] <= 1'b1;
                  2'd2: grp_q[GRP_CHAN3_FREE] <= 1'b1;
                  2'd3: grp_q[GRP_CHAN4_FREE] <= 1'b1;
                endcase
              end
            end else begin
              d_idx   <= d_idx + 11'd1;
              d_state <= D_SRC;
            end
          end
        end
        default: d_state <= D_IDLE;
      endcase
    end
  end

  // TIMER_RATE_HZ is documentation for the board divider; the logic uses
  // timer_tick_i or TIMER_DIV (clk_hz / TIMER_RATE_HZ).

endmodule

`endif  // BESM6_NATIVE_IO_SV


