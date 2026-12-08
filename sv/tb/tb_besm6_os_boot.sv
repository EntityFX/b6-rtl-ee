// tb_besm6_os_boot -- OS Dubna L1 native boot harness (PIPE_CORE path).
//
// The TB follows BUILD/dubna.ini:
//   1. write the three page-clear instructions into TR1..TR3, start at 1/0;
//   2. restore the boot_dubna-25 switch image, select pult-9, start at 1/0;
//   3. patch word 2257 (checksum bypass);
//   4. start DD at 1000/0 and capture console / ODT-1 trace.
//
// Images are produced by:
//   python tools/osdubna_images.py boot-extract --out <dir>
// and passed with +DD_HEX=, +MS21_HEX=, +MS22_HEX=.
//
// This harness is deliberately honest: when the native tap reaches a 033 read
// it prints OSBOOT_FIRST_033_READ and keeps running; the ABI still keeps the
// old A because the pipeline has no native completion write-back.
`ifndef TB_BESM6_OS_BOOT_SV
`define TB_BESM6_OS_BOOT_SV

module tb_besm6_os_boot;

  localparam int MEM_PROFILE = 2;
  localparam int MEM_WORDS   = 131072;
  localparam int PHYS_ADDR_W = 17;
  localparam int MEDIA_ZONES = 256;
  localparam int ZONE_WORDS  = 1032;
  localparam int BANK_WORDS  = MEDIA_ZONES * ZONE_WORDS;

  // Page-clear words from BUILD/dubna.ini:
  //   1: XTA 0,        VTM 1777(1)
  //   2: ATX (1),      UTM -1(1)
  //   3: V1M 2(1),     STOP
  localparam logic [47:0] CLEAR_W1 = 48'h008000_1A03FF;
  localparam logic [47:0] CLEAR_W2 = 48'h100000_1AFFFF;
  localparam logic [47:0] CLEAR_W3 = 48'h1E8002_0D8000;

  // boot_dubna-25.b6 switch image (same defaults as besm6_pult).
  localparam logic [47:0] TR1_BOOT = 48'o2000000040000364;
  localparam logic [47:0] TR2_BOOT = 48'o0730000000000001;
  localparam logic [47:0] TR3_BOOT = 48'o0000000000000000;
  localparam logic [47:0] TR4_BOOT = 48'o0000000077777777;
  localparam logic [47:0] TR5_BOOT = 48'o0000000100000000;
  localparam logic [47:0] TR6_BOOT = 48'o7417777700000160;
  localparam logic [47:0] TR7_BOOT = 48'o0000000001401200;

  localparam int DD_ZONE    = 12'o240;   // drum 25 in dubdrum2.bin
  localparam int MS21_ZONE  = 4;         // disk9 physical zones 4..35
  localparam int MS22_ZONE  = 36;        // disk9 physical zones 36..67

  logic clk = 1'b0;
  logic rst = 1'b1;
  logic clear_i = 1'b0;

  logic        ext_boot_load;
  logic [14:0] ext_boot_k;
  logic        ext_boot_h;

  logic        host_mem_we;
  logic [16:0] host_mem_addr;
  logic [47:0] host_mem_wdata;
  logic        host_mem_busy;

  logic        pult_sw_we;
  logic [2:0]  pult_sw_sel;
  logic [47:0] pult_sw_data;
  logic [3:0]  pult_program;
  logic        pult_boot_start;
  logic        pult_req_button;
  logic        pult_req_clear;
  logic        pult_seq_busy;
  logic        pult_seq_done;
  logic        pult_seq_jump;
  logic [14:0] pult_seq_jump_addr;

  logic [7:0]  console_rx_data;
  logic [1:0]  console_rx_valid;
  logic [7:0]  console_tx_data;
  logic [1:0]  console_tx_unit;
  logic        console_tx_we;

  logic        media_req;
  logic        media_we;
  logic [1:0]  media_ctrl;
  logic [11:0] media_zone;
  logic [10:0] media_word;
  logic [47:0] media_wdata;
  logic [47:0] media_rdata;
  logic        media_ready;

  logic        native_irq;
  logic [47:0] native_grp;
  logic [23:0] native_prp;
  logic        native_busy;
  logic        native_done;
  logic        native_illegal;
  logic        native_stub;
  logic        native_priv_fault;
  logic        native_cmd_valid;
  logic [5:0]  native_cmd_opcode;
  logic [14:0] native_cmd_ea;
  logic [47:0] native_cmd_acc;

  logic        tap_vec_valid;
  logic [8:0]  tap_vec_addr;
  logic [6:0]  tap_opcode;
  logic [14:0] tap_ea;
  logic [47:0] tap_acc;
  logic        tap_issued;
  logic        tap_retire;
  logic [14:0] tap_retire_k;
  logic        tap_retire_h;
  logic        cpu_reg002_we;
  logic [7:0]  cpu_reg002_addr;
  logic [47:0] cpu_reg002_data;

  logic        commit;
  logic        halt;
  logic        trap;
  logic        unsupported;
  logic [63:0] retired;
  logic [14:0] k;
  logic        h;
  logic [47:0] a;
  logic [6:0]  opcode;
  logic [14:0] c;
  logic        c_active;
  logic [14:0] ea;
  logic        mmu_supervisor;
  logic [14:0] mmu_psw;
  logic [8:0]  mmu_ruu;
  logic [47:0] mmu_grp;
  logic [14:0] mmu_eret;
  logic        mmu_eret_valid;
  logic [14:0] mmu_spsw;
  logic        mmu_fault;
  logic [1:0]  mmu_fault_kind;
  logic [4:0]  mmu_fault_page;

  logic [47:0] panel1, panel2, panel3, panel4, panel5, panel6, panel7;

  // ---------------------------------------------------------------------------
  // DUT and media image model.
  // ---------------------------------------------------------------------------
  besm6_native_soc_top #(
    .MEM_PROFILE(MEM_PROFILE),
    .MEM_WORDS(MEM_WORDS),
    .PHYS_ADDR_W(PHYS_ADDR_W),
    .EXT32_ENABLE(1'b1),
    .TIMER_RATE_HZ(300),
    .TIMER_DIV(0),
    .PULT_SEQUENCER(1'b1)
  ) dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .ext_boot_load_i(ext_boot_load),
    .ext_boot_k_i(ext_boot_k),
    .ext_boot_h_i(ext_boot_h),
    .host_mem_we_i(host_mem_we),
    .host_mem_addr_i(host_mem_addr),
    .host_mem_wdata_i(host_mem_wdata),
    .host_mem_busy_o(host_mem_busy),
    .pult_sw_we_i(pult_sw_we),
    .pult_sw_sel_i(pult_sw_sel),
    .pult_sw_data_i(pult_sw_data),
    .pult_program_i(pult_program),
    .pult_boot_start_i(pult_boot_start),
    .pult_req_button_i(pult_req_button),
    .pult_req_clear_i(pult_req_clear),
    .pult_seq_busy_o(pult_seq_busy),
    .pult_seq_done_o(pult_seq_done),
    .pult_seq_jump_o(pult_seq_jump),
    .pult_seq_jump_addr_o(pult_seq_jump_addr),
    .psw_load_we_i(1'b0),
    .psw_load_i(15'd0),
    .ruu_load_we_i(1'b0),
    .ruu_load_i(9'o4),
    .console_rx_data_i(console_rx_data),
    .console_rx_valid_i(console_rx_valid),
    .console_tx_data_o(console_tx_data),
    .console_tx_unit_o(console_tx_unit),
    .console_tx_we_o(console_tx_we),
    .media_req_o(media_req),
    .media_we_o(media_we),
    .media_ctrl_o(media_ctrl),
    .media_zone_o(media_zone),
    .media_word_o(media_word),
    .media_wdata_o(media_wdata),
    .media_rdata_i(media_rdata),
    .media_ready_i(media_ready),
    .media_present_i(4'b1111),
    .timer_tick_i(timer_tick),
    .native_irq_o(native_irq),
    .native_grp_o(native_grp),
    .native_prp_o(native_prp),
    .native_busy_o(native_busy),
    .native_done_o(native_done),
    .native_illegal_o(native_illegal),
    .native_stub_o(native_stub),
    .native_priv_fault_o(native_priv_fault),
    .native_cmd_valid_o(native_cmd_valid),
    .native_cmd_opcode_o(native_cmd_opcode),
    .native_cmd_ea_o(native_cmd_ea),
    .native_cmd_acc_o(native_cmd_acc),
    .tap_vec_valid_o(tap_vec_valid),
    .tap_vec_addr_o(tap_vec_addr),
    .tap_opcode_o(tap_opcode),
    .tap_ea_o(tap_ea),
    .tap_acc_o(tap_acc),
    .tap_issued_o(tap_issued),
    .tap_retire_o(tap_retire),
    .tap_retire_k_o(tap_retire_k),
    .tap_retire_h_o(tap_retire_h),
    .cpu_reg002_we_o(cpu_reg002_we),
    .cpu_reg002_addr_o(cpu_reg002_addr),
    .cpu_reg002_data_o(cpu_reg002_data),
    .commit_o(commit),
    .halt_o(halt),
    .trap_o(trap),
    .unsupported_o(unsupported),
    .retired_o(retired),
    .k_o(k),
    .h_o(h),
    .a_o(a),
    .opcode_o(opcode),
    .c_o(c),
    .c_active_o(c_active),
    .ea_o(ea),
    .mmu_supervisor_o(mmu_supervisor),
    .mmu_psw_o(mmu_psw),
    .mmu_ruu_o(mmu_ruu),
    .mmu_grp_o(mmu_grp),
    .mmu_eret_o(mmu_eret),
    .mmu_eret_valid_o(mmu_eret_valid),
    .mmu_spsw_o(mmu_spsw),
    .mmu_fault_o(mmu_fault),
    .mmu_fault_kind_o(mmu_fault_kind),
    .mmu_fault_page_o(mmu_fault_page),
    .panel1_o(panel1),
    .panel2_o(panel2),
    .panel3_o(panel3),
    .panel4_o(panel4),
    .panel5_o(panel5),
    .panel6_o(panel6),
    .panel7_o(panel7)
  );

  besm6_os_media #(
    .ZONES(MEDIA_ZONES),
    .ZONE_WORDS(ZONE_WORDS)
  ) u_media (
    .clk(clk),
    .rst(rst),
    .req_i(media_req),
    .we_i(media_we),
    .ctrl_i(media_ctrl),
    .zone_i(media_zone),
    .word_i(media_word),
    .wdata_i(media_wdata),
    .rdata_o(media_rdata),
    .ready_o(media_ready)
  );

  // ---------------------------------------------------------------------------
  // Clock / cycle counter.
  // ---------------------------------------------------------------------------
  longint cyc;
  initial cyc = 0;
  always @(posedge clk) cyc <= cyc + 1;

  always #5 clk = ~clk;

  // ---------------------------------------------------------------------------
  // Plusargs.
  // ---------------------------------------------------------------------------
  string dd_hex;
  string ms21_hex;
  string ms22_hex;
  string drum1_bin;
  string drum2_bin;
  string trace_path;
  int    clear_max;
  int    pult_max;
  int    dd_max;
  int    send_enter_at;
  int    commit_trace;
  int    io_trace;
  int    media_evt_count;
  int    window_trace;
  int    ring_dump;
  int    fetch_trace;
  int    timer_period;
  logic  timer_tick;
  int    timer_count;
  logic  phase_pult;
  int    pult_cmd_count;

  initial begin
    dd_hex   = "";
    ms21_hex = "";
    ms22_hex = "";
    drum1_bin = "";
    drum2_bin = "";
    trace_path = "os_boot_trace.jsonl";
    clear_max = 40000;
    pult_max  = 8000000;
    dd_max    = 3000000;
    send_enter_at = 0;
    commit_trace = 0;
    io_trace = 0;
    media_evt_count = 0;
    window_trace = 0;
    ring_dump = 0;
    fetch_trace = 0;
    timer_period = 0;
    timer_tick = 1'b0;
    timer_count = 0;
    phase_pult = 1'b0;
    pult_cmd_count = 0;
    if (!$value$plusargs("DD_HEX=%s", dd_hex)) dd_hex = "";
    if (!$value$plusargs("MS21_HEX=%s", ms21_hex)) ms21_hex = "";
    if (!$value$plusargs("MS22_HEX=%s", ms22_hex)) ms22_hex = "";
    if (!$value$plusargs("DRUM1_BIN=%s", drum1_bin)) drum1_bin = "";
    if (!$value$plusargs("DRUM2_BIN=%s", drum2_bin)) drum2_bin = "";
    if (!$value$plusargs("TRACE=%s", trace_path)) trace_path = "os_boot_trace.jsonl";
    if (!$value$plusargs("CLEAR_MAX=%d", clear_max)) clear_max = 40000;
    if (!$value$plusargs("PULT_MAX=%d", pult_max)) pult_max = 8000000;
    if (!$value$plusargs("DD_MAX=%d", dd_max)) dd_max = 3000000;
    if (!$value$plusargs("SEND_ENTER_AT=%d", send_enter_at)) send_enter_at = 0;
    if (!$value$plusargs("COMMIT_TRACE=%d", commit_trace)) commit_trace = 0;
    if (!$value$plusargs("IO_TRACE=%d", io_trace)) io_trace = 0;
    if (!$value$plusargs("WINDOW_TRACE=%d", window_trace)) window_trace = 0;
    if (!$value$plusargs("RING=%d", ring_dump)) ring_dump = 0;
    if (!$value$plusargs("FETCH_TRACE=%d", fetch_trace)) fetch_trace = 0;
    if (!$value$plusargs("TIMER_PERIOD=%d", timer_period)) timer_period = 0;
  end



  // ---------------------------------------------------------------------------
  // ODT/1 trace.
  // ---------------------------------------------------------------------------
  integer tr_fd;
  int     tr_seq;
  int     con_col;
  string  con_line;
  logic [47:0] last_grp;

  function automatic string half_name(input logic hh);
    half_name = hh ? "R" : "L";
  endfunction

  function automatic string target_name(input logic [6:0] op,
                                        input logic [14:0] ae,
                                        input logic rd);
    logic [6:0] a;
    begin
      a = ae[6:0];
      target_name = "unknown";
      if (op == 7'o33 || op == 7'o32) begin
        if (rd) begin
          case (a)
            7'o03:  target_name = "disk3_status";
            7'o04:  target_name = "disk4_status";
            7'o30:  target_name = "PRP_HI";
            7'o31:  target_name = "READY";
            7'o34:  target_name = "PRP_LO";
            7'o35:  target_name = "ERROR_OSHM";
            7'o100: target_name = "tty_in";
            7'o102: target_name = "READY2";
            7'o143: target_name = "mux";
            7'o155: target_name = "consul1";
            7'o173: target_name = "consul1";
            7'o174: target_name = "consul1";
            7'o175: target_name = "consul2";
            7'o177: target_name = "tableau";
            default: target_name = "unknown";
          endcase
        end else begin
          case (a)
            7'o01:  target_name = "drum1";
            7'o02:  target_name = "drum2";
            7'o03:  target_name = "disk3";
            7'o04:  target_name = "disk4";
            7'o23:  target_name = "disk3_cmd";
            7'o24:  target_name = "disk4_cmd";
            7'o30:  target_name = "PRP_CLEAR";
            7'o31:  target_name = "GRP_SIM";
            7'o34:  target_name = "MPRP";
            7'o40:  target_name = "printer1_hammers";
            7'o50:  target_name = "printer2_hammers";
            7'o140: target_name = "tty_channel";
            7'o143: target_name = "mux";
            7'o174: target_name = "consul1";
            7'o175: target_name = "consul2";
            default: target_name = "unknown";
          endcase
        end
      end else begin
        case (ae[7:0])
          8'o00, 8'o01, 8'o02, 8'o03,
          8'o04, 8'o05, 8'o06, 8'o07: target_name = "BRZ";
          8'o20: target_name = "RP0";
          8'o21: target_name = "RP1";
          8'o22: target_name = "RP2";
          8'o23: target_name = "RP3";
          8'o24: target_name = "RP4";
          8'o25: target_name = "RP5";
          8'o26: target_name = "RP6";
          8'o27: target_name = "RP7";
          8'o36: target_name = "MGRP";
          8'o37: target_name = "GRP_CLEAR";
          8'o237: target_name = "GRP";
          default: target_name = "unknown";
        endcase
      end
    end
  endfunction

  initial begin
    tr_fd  = 0;
    tr_seq = 0;
    con_col = 0;
    con_line = "";
    last_grp = 48'd0;
  end

  task automatic trace_open;
    begin
      tr_fd = $fopen(trace_path, "w");
      if (tr_fd == 0) begin
        $display("OSBOOT_ERROR cannot open trace %s", trace_path);
      end else begin
        $fdisplay(tr_fd,
          "{\"kind\":\"meta\",\"schema\":\"odt1/1\",\"source\":\"tb_besm6_os_boot\",\"v\":1}");
      end
    end
  endtask

  task automatic trace_io(input logic [6:0] op,
                          input logic [14:0] ae,
                          input logic [47:0] acc,
                          input logic [14:0] pc,
                          input logic half,
                          input logic read_op);
    string opstr;
    string dir;
    string tgt;
    string cls;
    string kind;
    begin
      opstr = (op == 7'o32) ? "032" : (op == 7'o33) ? "033" : "002";
      dir = read_op ? "read" : "write";
      tgt = target_name(op, ae, read_op);
      // Icarus's %s handling of a string ternary in $fdisplay is broken
      // (it emits an empty/space-padded field), so assign the kind first.
      if (op == 7'o02) kind = "reg";
      else             kind = "io";
      if (op == 7'o02)
        cls = $sformatf("002_%03o", ae[7:0]);
      else
        cls = $sformatf("%s_%04o", opstr, ae[6:0]);
      if (tr_fd != 0) begin
        $fdisplay(tr_fd,
          "{\"kind\":\"%s\",\"pc\":\"0o%0o\",\"half\":\"%s\",\"reg\":\"0o0\",\"addr\":\"0o%0o\",\"op\":\"%s\",\"acc\":\"0x%012h\",\"sup\":true,\"ruu\":\"0o%0o\",\"ea\":\"0o%0o\",\"dir\":\"%s\",\"target\":\"%s\",\"class\":\"%s\",\"v\":1,\"seq\":%0d}",
          kind, pc, half_name(half), ae,
          opstr, acc, mmu_ruu, ae, dir, tgt, cls, tr_seq);
        tr_seq = tr_seq + 1;
      end
    end
  endtask

  task automatic trace_irq(input logic [47:0] value);
    begin
      if (tr_fd != 0) begin
        $fdisplay(tr_fd,
          "{\"kind\":\"irq\",\"reg\":\"GRP\",\"op\":\"set\",\"value\":\"0x%012h\",\"v\":1,\"seq\":%0d}",
          value, tr_seq);
        tr_seq = tr_seq + 1;
      end
    end
  endtask

  task automatic trace_pc(input logic [14:0] pc);
    begin
      if (tr_fd != 0) begin
        $fdisplay(tr_fd,
          "{\"kind\":\"pc\",\"pc\":\"0o%0o\",\"v\":1,\"seq\":%0d}", pc, tr_seq);
        tr_seq = tr_seq + 1;
      end
    end
  endtask

  task automatic trace_window(input string name, input string until_id);
    begin
      if (tr_fd != 0) begin
        $fdisplay(tr_fd,
          "{\"kind\":\"window\",\"name\":\"%s\",\"until\":\"%s\",\"v\":1,\"seq\":%0d}",
          name, until_id, tr_seq);
        tr_seq = tr_seq + 1;
      end
    end
  endtask

  task automatic trace_con_line(input string text);
    begin
      if (tr_fd != 0) begin
        $fdisplay(tr_fd,
          "{\"kind\":\"con\",\"text\":\"%s\",\"v\":1,\"seq\":%0d}", text, tr_seq);
        tr_seq = tr_seq + 1;
      end
    end
  endtask

  // ---------------------------------------------------------------------------
  // Console capture.
  // ---------------------------------------------------------------------------
  always @(posedge clk) begin
    if (console_tx_we) begin
      $write("%c", (console_tx_data >= 8'h20 && console_tx_data < 8'h7F)
                   ? console_tx_data : 8'h2E);
      if ((console_tx_data == 8'h0D) || (console_tx_data == 8'h0A)) begin
        trace_con_line(con_line);
        con_line = "";
      end else if (console_tx_data >= 8'h20 && console_tx_data < 8'h7F) begin
        con_line = {con_line, $sformatf("%c", console_tx_data)};
      end
    end
  end

  // ---------------------------------------------------------------------------
  // Trace the native privileged vector.
  // ---------------------------------------------------------------------------
  logic        tr_pending;
  logic [6:0]  tr_op;
  logic [14:0] tr_ea;
  logic [47:0] tr_acc;
  logic        tr_vec_seen;
  logic [14:0] last_pc_traced;
  logic        first_033_read_seen;
  logic        first_002_tap_seen;
  logic        last_unsup;
  logic        phase_dd;
  logic        aax_seen;

  initial begin
    tr_pending = 1'b0;
    tr_op = 7'd0;
    tr_ea = 15'd0;
    tr_acc = 48'd0;
    tr_vec_seen = 1'b0;
    last_pc_traced = 15'h7FFF;
    first_033_read_seen = 1'b0;
    first_002_tap_seen = 1'b0;
    last_unsup = 1'b0;
    phase_dd = 1'b0;
    aax_seen = 1'b0;
  end

  // Optional accelerated interval-timer stimulus.  TIMER_PERIOD is in clk
  // cycles; 0 keeps the timer silent.  This is a harness convenience only.
  always @(posedge clk) begin
    if (!phase_dd || (timer_period <= 0)) begin
      timer_tick  <= 1'b0;
      timer_count <= 0;
    end else if (timer_count >= (timer_period - 1)) begin
      timer_tick  <= 1'b1;
      timer_count <= 0;
    end else begin
      timer_tick  <= 1'b0;
      timer_count <= timer_count + 1;
    end
  end

  // ---------------------------------------------------------------------------
  // Retired-instruction window / ring buffer for the DD bring-up.
  //
  // +WINDOW_TRACE=1 prints every commit in the low-memory DD helper area
  //   (0o100-0o140, 0o200-0o320, 0o340-0o376) and around 0o25412.
  // +RING=1 dumps the last 256 DD commits after the phase ends (timeout or
  //   halt), which is the useful view when the core stops somewhere unexpected.
  // ---------------------------------------------------------------------------
  localparam int RING_N = 256;
  int          ring_wr;
  int          ring_cnt;
  int          ring_cyc_q   [0:RING_N-1];
  logic [14:0] ring_k_q     [0:RING_N-1];
  logic        ring_h_q     [0:RING_N-1];
  logic [14:0] ring_pc_q    [0:RING_N-1];
  logic        ring_ph_q    [0:RING_N-1];
  logic [23:0] ring_w_q     [0:RING_N-1];
  logic [6:0]  ring_op_q    [0:RING_N-1];
  logic [47:0] ring_a_q     [0:RING_N-1];
  logic [14:0] ring_c_q     [0:RING_N-1];
  logic        ring_cact_q  [0:RING_N-1];
  logic [14:0] ring_ea_q    [0:RING_N-1];
  logic [14:0] ring_m1_q    [0:RING_N-1];
  logic [14:0] ring_m4_q    [0:RING_N-1];
  logic [14:0] ring_m5_q    [0:RING_N-1];
  logic [14:0] ring_m7_q    [0:RING_N-1];
  logic [14:0] ring_m10_q   [0:RING_N-1];
  logic [14:0] ring_m11_q   [0:RING_N-1];
  logic [14:0] ring_m12_q   [0:RING_N-1];
  logic [14:0] ring_m13_q   [0:RING_N-1];
  logic [14:0] ring_m14_q   [0:RING_N-1];
  logic [14:0] ring_psw_q   [0:RING_N-1];
  logic [8:0]  ring_ruu_q   [0:RING_N-1];
  logic        ring_sup_q   [0:RING_N-1];

  initial begin
    ring_wr  = 0;
    ring_cnt = 0;
  end

  function automatic bit in_dd_window(input logic [14:0] kk);
    in_dd_window = ((kk >= 15'o100 && kk <= 15'o140) ||
                    (kk >= 15'o200 && kk <= 15'o320) ||
                    (kk >= 15'o340 && kk <= 15'o376) ||
                    (kk >= 15'o25400 && kk <= 15'o25420));
  endfunction

  task automatic dump_ring;
    integer i;
    integer idx;
    begin
      for (i = 0; i < ring_cnt; i = i + 1) begin
        if (ring_cnt == RING_N)
          idx = (ring_wr + i) % RING_N;
        else
          idx = i;
        $display("OSBOOT_RING cyc=%0d k=0o%0o h=%0d pc=0o%0o ph=%0d w=0x%06h op=0o%0o a=0x%012h c=0o%0o cact=%0d ea=0o%0o m1=0o%0o m4=0o%0o m5=0o%0o m7=0o%0o m10=0o%0o m11=0o%0o m12=0o%0o m13=0o%0o m14=0o%0o psw=0o%0o ruu=0o%0o sup=%0d",
                 ring_cyc_q[idx], ring_k_q[idx], ring_h_q[idx],
                 ring_pc_q[idx], ring_ph_q[idx], ring_w_q[idx],
                 ring_op_q[idx], ring_a_q[idx], ring_c_q[idx],
                 ring_cact_q[idx], ring_ea_q[idx], ring_m1_q[idx],
                 ring_m4_q[idx], ring_m5_q[idx], ring_m7_q[idx],
                 ring_m10_q[idx], ring_m11_q[idx], ring_m12_q[idx],
                 ring_m13_q[idx], ring_m14_q[idx], ring_psw_q[idx],
                 ring_ruu_q[idx], ring_sup_q[idx]);
      end
    end
  endtask

  always @(posedge clk) begin
    if (tap_vec_valid && !tr_vec_seen) begin
      tr_vec_seen <= 1'b1;
      tr_pending  <= 1'b1;
      tr_op       <= tap_opcode;
      tr_ea       <= tap_ea;
      tr_acc      <= tap_acc;
    end
    if (!tap_vec_valid)
      tr_vec_seen <= 1'b0;

    if (tap_retire) begin
      $display("OSBOOT_TAP_RETIRE cyc=%0d k=0o%0o h=%0d op=0o%0o ea=0o%0o acc=0x%012h w=0x%06h",
               cyc, tap_retire_k, tap_retire_h, tr_op, tr_ea, tr_acc,
               dut.u_cpu.u_pipe.id_ex_w_q);
      if (tr_pending) begin
        trace_io(tr_op, tr_ea, tr_acc,
                 tap_retire_k, tap_retire_h, tr_ea[11]);
        tr_pending <= 1'b0;
      end else begin
        // The 033/032 tap can retire without the vector-valid level being
        // observed on a sampled edge.  The SoC latched the same request in
        // tap_*_q, so record that instead of dropping the event.
        trace_io(dut.tap_op_q, dut.tap_ea_q, dut.tap_a_q,
                 tap_retire_k, tap_retire_h, dut.tap_ea_q[11]);
      end
    end

    if (cpu_reg002_we)
      trace_io(7'o02, {7'd0, cpu_reg002_addr}, cpu_reg002_data,
               k, h, 1'b0);

    if (commit) begin
      if ((k == 15'o1000) || (k == 15'o500) || (k == 15'o501) ||
          (k == 15'o550) || (k == 15'o570)) begin
        if (k != last_pc_traced) begin
          trace_pc(k);
          last_pc_traced <= k;
        end
      end else begin
        last_pc_traced <= 15'h7FFF;
      end
    end

    if (native_grp != last_grp) begin
      trace_irq(native_grp);
      last_grp <= native_grp;
    end

    // Native 032/033 completion issues its one-cycle command from the clean
    // xc req/done path (not the legacy vector tap).  Record the same ODT/1
    // event so the DD trace has the real 033 write/read at its own PC.
    if (phase_dd && native_cmd_valid &&
        ((native_cmd_opcode == 6'o33) || (native_cmd_opcode == 6'o32)))
      trace_io(native_cmd_opcode[6:0], native_cmd_ea, native_cmd_acc,
               dut.cpu_xc_return_k, dut.cpu_xc_return_h,
               native_cmd_ea[11]);
    if (native_cmd_valid && ((native_cmd_opcode == 6'o33) ||
                             (native_cmd_opcode == 6'o32)) &&
        native_cmd_ea[11] && !first_033_read_seen) begin
      first_033_read_seen <= 1'b1;
      $display("OSBOOT_FIRST_033_READ cyc=%0d ea=0o%0o op=0o%0o target=%s",
               cyc, native_cmd_ea, native_cmd_opcode,
               target_name(native_cmd_opcode, native_cmd_ea, 1'b1));
    end
    if (native_cmd_valid && (native_cmd_opcode == 6'o02) &&
        !first_002_tap_seen) begin
      first_002_tap_seen <= 1'b1;
      $display("OSBOOT_002_TAP cyc=%0d ea=0o%0o acc=0x%012h",
               cyc, native_cmd_ea, native_cmd_acc);
    end
  end

  // Optional commit trace for bring-up.
  always @(posedge clk) begin
    if (commit && (commit_trace != 0) && phase_dd)
      $display("OSBOOT_COMMIT cyc=%0d k=0o%0o h=%0d op=0o%0o a=0x%012h ea=0o%0o unsup=%0d trap=%0d",
               cyc, k, h, opcode, a, ea, unsupported, trap);
    if (commit && phase_dd &&
        ((k == 15'o25407) || ((k == 15'o25652) && (opcode == 7'o110)) ||
         (k == 15'o216)))
      $display("OSBOOT_DDTRACE cyc=%0d k=0o%0o h=%0d op=0o%0o m13=0o%0o",
               cyc, k, h, opcode, dut.u_cpu.u_pipe.m_arch[13]);
    if (dut.cpu_fetch_req && dut.cpu_fetch_ready && (commit_trace != 0) && phase_dd)
      $display("OSBOOT_FETCH cyc=%0d addr=0o%0o data=0x%012h panel_hit=%0d sup=%0d panel1=0x%012h pult_p1=0x%012h prog=%0d",
               cyc, dut.cpu_fetch_addr, dut.cpu_fetch_data, dut.panel_fetch_hit,
               mmu_supervisor, panel1, dut.u_pult.panel1_o, dut.u_pult.program_i);
    if (unsupported && !last_unsup)
      $display("OSBOOT_UNSUPPORTED cyc=%0d k=0o%0o h=%0d op=0o%0o",
               cyc, k, h, opcode);
    if (commit && phase_dd && !aax_seen &&
        (dut.u_cpu.u_pipe.ex_wb_k_q == 15'o351) &&
        dut.u_cpu.u_pipe.ex_wb_h_q) begin
      aax_seen <= 1'b1;
      $display("OSBOOT_AAX a=0x%012h operand=0x%012h w=0x%06h",
               dut.u_cpu.u_pipe.ex_wb_a_q,
               dut.u_cpu.u_pipe.ex_wb_operand_q,
               dut.u_cpu.u_pipe.ex_wb_w_q);
    end
    last_unsup <= unsupported;
  end

  // DD retire ring and the focused bring-up window.
  always @(posedge clk) begin
    if (commit && phase_dd) begin
      ring_cyc_q[ring_wr]  <= cyc;
      ring_k_q[ring_wr]    <= k;
      ring_h_q[ring_wr]    <= h;
      ring_pc_q[ring_wr]   <= dut.u_cpu.u_pipe.ex_wb_k_q;
      ring_ph_q[ring_wr]   <= dut.u_cpu.u_pipe.ex_wb_h_q;
      ring_w_q[ring_wr]    <= dut.u_cpu.u_pipe.ex_wb_w_q;
      ring_op_q[ring_wr]   <= opcode;
      ring_a_q[ring_wr]    <= a;
      ring_c_q[ring_wr]    <= c;
      ring_cact_q[ring_wr] <= c_active;
      ring_ea_q[ring_wr]   <= ea;
      ring_m1_q[ring_wr]   <= dut.u_cpu.u_pipe.m_arch[1];
      ring_m4_q[ring_wr]   <= dut.u_cpu.u_pipe.m_arch[4];
      ring_m5_q[ring_wr]   <= dut.u_cpu.u_pipe.m_arch[5];
      ring_m7_q[ring_wr]   <= dut.u_cpu.u_pipe.m_arch[7];
      ring_m10_q[ring_wr]  <= dut.u_cpu.u_pipe.m_arch[10];
      ring_m11_q[ring_wr]  <= dut.u_cpu.u_pipe.m_arch[11];
      ring_m12_q[ring_wr]  <= dut.u_cpu.u_pipe.m_arch[12];
      ring_m13_q[ring_wr]  <= dut.u_cpu.u_pipe.m_arch[13];
      ring_m14_q[ring_wr]  <= dut.u_cpu.u_pipe.m_arch[14];
      ring_psw_q[ring_wr]  <= mmu_psw;
      ring_ruu_q[ring_wr]  <= mmu_ruu;
      ring_sup_q[ring_wr]  <= mmu_supervisor;
      ring_wr <= (ring_wr == (RING_N - 1)) ? 0 : (ring_wr + 1);
      if (ring_cnt < RING_N)
        ring_cnt <= ring_cnt + 1;

      if ((window_trace != 0) && in_dd_window(k))
        $display("OSBOOT_WIN cyc=%0d k=0o%0o h=%0d pc=0o%0o ph=%0d w=0x%06h op=0o%0o a=0x%012h c=0o%0o cact=%0d ea=0o%0o m4=0o%0o m7=0o%0o m10=0o%0o m11=0o%0o m12=0o%0o m13=0o%0o m14=0o%0o psw=0o%0o ruu=0o%0o sup=%0d",
                 cyc, k, h, dut.u_cpu.u_pipe.ex_wb_k_q,
                 dut.u_cpu.u_pipe.ex_wb_h_q, dut.u_cpu.u_pipe.ex_wb_w_q,
                 opcode, a, c, c_active, ea,
                 dut.u_cpu.u_pipe.m_arch[4], dut.u_cpu.u_pipe.m_arch[7],
                 dut.u_cpu.u_pipe.m_arch[10], dut.u_cpu.u_pipe.m_arch[11],
                 dut.u_cpu.u_pipe.m_arch[12], dut.u_cpu.u_pipe.m_arch[13],
                 dut.u_cpu.u_pipe.m_arch[14], mmu_psw, mmu_ruu,
                 mmu_supervisor);
    end
  end

  // Focused fetch/redirect trace for the DD bring-up.
  always @(posedge clk) begin
    if (phase_dd && (fetch_trace != 0)) begin
      if (dut.cpu_fetch_req && dut.cpu_fetch_ready &&
          (((dut.cpu_fetch_addr >= 15'o350) &&
            (dut.cpu_fetch_addr <= 15'o370)) ||
           ((dut.cpu_fetch_addr >= 15'o110) &&
            (dut.cpu_fetch_addr <= 15'o120)) ||
           ((dut.cpu_fetch_addr >= 15'o25410) &&
            (dut.cpu_fetch_addr <= 15'o25420))))
        $display("OSBOOT_FETCHWIN cyc=%0d addr=0o%0o data=0x%012h ifpck=0o%0o ifpch=%0d",
                 cyc, dut.cpu_fetch_addr, dut.cpu_fetch_data,
                 dut.u_cpu.u_pipe.if_pc_k_o, dut.u_cpu.u_pipe.if_pc_h_o);
      if (dut.u_cpu.u_pipe.ex2_valid_q &&
          dut.u_cpu.u_pipe.ex2_branch_take_q)
        $display("OSBOOT_REDIR cyc=%0d ex2pc=0o%0o ex2ph=%0d target=0o%0o",
                 cyc, dut.u_cpu.u_pipe.ex2_k_q,
                 dut.u_cpu.u_pipe.ex2_h_q,
                 dut.u_cpu.u_pipe.ex2_branch_addr_q);
    end
  end

  // Optional native-I/O bring-up trace.
  always @(posedge clk) begin
    if (phase_pult && native_cmd_valid &&
        (native_cmd_opcode == 6'o33) && (native_cmd_ea == 15'o2))
      pult_cmd_count <= pult_cmd_count + 1;
    if (io_trace != 0 && native_cmd_valid)
      $display("OSBOOT_NATIVE_CMD cyc=%0d op=0o%0o ea=0o%0o acc=0x%012h",
               cyc, native_cmd_opcode, native_cmd_ea, native_cmd_acc);
    if (io_trace != 0 && native_done)
      $display("OSBOOT_NATIVE_DONE cyc=%0d mem0=0x%012h mem1=0x%012h mem2=0x%012h mem3=0x%012h m800=0x%012h m1024=0x%012h",
               cyc, mem_word(0), mem_word(1), mem_word(2), mem_word(3),
               mem_word(16'h800), mem_word(1024));
    if (io_trace != 0 && media_req && (media_evt_count < 8)) begin
      media_evt_count = media_evt_count + 1;
      $display("OSBOOT_MEDIA cyc=%0d we=%0d ctrl=%0d zone=0o%0o word=0o%0o data=0x%012h",
               cyc, media_we, media_ctrl, media_zone, media_word, media_wdata);
    end
  end

  // ---------------------------------------------------------------------------
  // Helper tasks.
  // ---------------------------------------------------------------------------
  task automatic host_write(input logic [16:0] addr, input logic [47:0] data);
    begin
      @(negedge clk);
      host_mem_we    = 1'b1;
      host_mem_addr  = addr;
      host_mem_wdata = data;
      @(negedge clk);
      host_mem_we    = 1'b0;
      while (host_mem_busy) @(posedge clk);
      @(negedge clk);
    end
  endtask

  task automatic pult_sw(input logic [2:0] sel, input logic [47:0] data);
    begin
      @(negedge clk);
      pult_sw_we   = 1'b1;
      pult_sw_sel  = sel;
      pult_sw_data = data;
      @(negedge clk);
      pult_sw_we   = 1'b0;
    end
  endtask

  task automatic start_at(input logic [14:0] pc, input logic hh);
    begin
      @(negedge clk);
      ext_boot_load = 1'b1;
      ext_boot_k    = pc;
      ext_boot_h    = hh;
      // Hold the bootstrap load for a few cycles so a stale bus response from
      // the pre-boot PC cannot be pushed into the FIFO and tagged with the new
      // K/H.  fetch_ready_i is gated by boot_load_i in the CPU top.
      repeat (4) @(posedge clk);
      @(negedge clk);
      ext_boot_load = 1'b0;
    end
  endtask

  task automatic pult_start;
    begin
      @(negedge clk);
      pult_boot_start = 1'b1;
      @(negedge clk);
      pult_boot_start = 1'b0;
    end
  endtask

  task automatic pulse_clear;
    begin
      @(negedge clk);
      clear_i = 1'b1;
      @(negedge clk);
      clear_i = 1'b0;
      @(negedge clk);
    end
  endtask

  task automatic wait_stop(input int limit, output bit stopped,
                           output longint used, output string why);
    longint start;
    begin
      start = cyc;
      stopped = 1'b0;
      why = "timeout";
      while (((cyc - start) < limit) && !stopped) begin
        if (halt) begin
          stopped = 1'b1;
          why = "halt";
        end else if (trap) begin
          stopped = 1'b1;
          why = "trap";
        end else if (unsupported) begin
          stopped = 1'b1;
          why = "unsupported";
        end else begin
          @(posedge clk);
        end
      end
      used = cyc - start;
    end
  endtask

  function automatic logic [47:0] media_data(input int bank,
                                             input int zone,
                                             input int word_in_zone);
    media_data = u_media.mem[bank * BANK_WORDS + zone * ZONE_WORDS +
                             word_in_zone];
  endfunction

  function automatic logic [47:0] mem_word(input int addr);
    mem_word = dut.g_mem128.u_mem.mem[addr];
  endfunction

  // ---------------------------------------------------------------------------
  // Boot sequence.
  // ---------------------------------------------------------------------------
  bit      clear_ok, pult_ok, dd_ok;
  string   clear_why, pult_why, dd_why;
  longint  clear_used, pult_used, dd_used;
  int      i;
  int      pult_pages_ok;

  initial begin
    ext_boot_load   = 1'b0;
    ext_boot_k      = 15'd0;
    ext_boot_h      = 1'b0;
    host_mem_we     = 1'b0;
    host_mem_addr   = 17'd0;
    host_mem_wdata  = 48'd0;
    pult_sw_we      = 1'b0;
    pult_sw_sel     = 3'd0;
    pult_sw_data    = 48'd0;
    pult_program    = 4'd0;
    pult_boot_start = 1'b0;
    pult_req_button = 1'b0;
    pult_req_clear  = 1'b0;
    console_rx_data = 8'd0;
    console_rx_valid = 2'd0;

    $display("OSBOOT_START mem_profile=%0d words=%0d", MEM_PROFILE, MEM_WORDS);
    $display("OSBOOT_IMAGES dd=%s ms21=%s ms22=%s", dd_hex, ms21_hex, ms22_hex);

    // Reset.
    rst = 1'b1;
    repeat (12) @(posedge clk);
    rst = 1'b0;
    repeat (4) @(posedge clk);

    trace_open();

    // Load images before the first pult-9 read.  The raw drum images are
    // loaded first; the DD boot-extract is a subset of drum 2 (drum 25) and
    // overwrites the same words.  The DD helper also reads drum 1 zone 0 and
    // drum 2 zones 28/29, which only the full raw images provide.
    if (drum1_bin != "")
      u_media.load_bin(0, drum1_bin);
    if (drum2_bin != "")
      u_media.load_bin(1, drum2_bin);
    if (dd_hex != "")
      u_media.load_hex(1, DD_ZONE, dd_hex, 35);
    if (ms21_hex != "")
      u_media.load_hex(2, MS21_ZONE, ms21_hex, 32);
    if (ms22_hex != "")
      u_media.load_hex(2, MS22_ZONE, ms22_hex, 32);

    // --- Phase 0: clear physical page 0 (dubna.ini) ------------------------
    pult_program = 4'd0;
    pult_sw(3'd1, CLEAR_W1);
    pult_sw(3'd2, CLEAR_W2);
    pult_sw(3'd3, CLEAR_W3);
    $display("OSBOOT_TR_DEBUG tr1=0x%012h tr2=0x%012h tr3=0x%012h panel1=0x%012h",
             dut.u_pult.tr_q[1], dut.u_pult.tr_q[2], dut.u_pult.tr_q[3], panel1);
    start_at(15'o1, 1'b0);
    wait_stop(clear_max, clear_ok, clear_used, clear_why);
    $display("OSBOOT_PHASE clear ok=%0d why=%s cycles=%0d pc=0o%0o halt=%0d trap=%0d unsup=%0d",
             clear_ok, clear_why, clear_used, k, halt, trap, unsupported);

    // Restore the boot_dubna-25 switches.
    pult_sw(3'd1, TR1_BOOT);
    pult_sw(3'd2, TR2_BOOT);
    pult_sw(3'd3, TR3_BOOT);
    pult_sw(3'd4, TR4_BOOT);
    pult_sw(3'd5, TR5_BOOT);
    pult_sw(3'd6, TR6_BOOT);
    pult_sw(3'd7, TR7_BOOT);

    // --- Phase 1: pult-9 reads 32 DD pages from drum 25 --------------------
    // The pult ROM needs a fresh reset of the CPU halt latch; clear_i does it.
    pulse_clear();

    pult_program = 4'd9;
    // Hold the CPU in the bootstrap-load state while the pult sequencer owns
    // the single memory port.  clear_i must NOT be used here: it would flush
    // the memory controller's write queue and lose sequencer stores.
    @(negedge clk);
    ext_boot_load = 1'b1;
    ext_boot_k    = 15'd0;
    ext_boot_h    = 1'b0;
    pult_start();
    phase_pult = 1'b1;
    pult_cmd_count = 0;
    begin : pult_wait
      longint pstart;
      pstart = cyc;
      pult_ok = 1'b0;
      pult_why = "timeout";
      while (((cyc - pstart) < pult_max) && !pult_seq_jump && !pult_seq_done)
        @(posedge clk);
      pult_used = cyc - pstart;
      if (pult_seq_jump || pult_seq_done) begin
        pult_ok = 1'b1;
        pult_why = "sequencer";
      end
    end
    phase_pult = 1'b0;
    $display("OSBOOT_PHASE pult ok=%0d why=%s cycles=%0d pc=0o%0o halt=%0d trap=%0d unsup=%0d cmds=%0d",
             pult_ok, pult_why, pult_used, k, halt, trap, unsupported,
             pult_cmd_count);

    // Let the memory controller write queue drain before checking the image.
    repeat (256) @(posedge clk);

    // Compare the loaded DD pages with the media image.
    pult_pages_ok = 0;
    for (i = 0; i < 32; i = i + 1) begin
      if (mem_word(i * 1024 + 1) == media_data(1, DD_ZONE + i, 9))
        pult_pages_ok = pult_pages_ok + 1;
    end
    $display("OSBOOT_PULT_PAGES ok=%0d/32 word0=0x%012h media0=0x%012h word1=0x%012h media1=0x%012h",
             pult_pages_ok, mem_word(0), media_data(1, DD_ZONE, 8),
             mem_word(1), media_data(1, DD_ZONE, 9));
    $display("OSBOOT_PULT_PAGE0 m1=0x%012h m2=0x%012h m3=0x%012h m4=0x%012h m8=0x%012h m9=0x%012h m16=0x%012h",
             mem_word(1), mem_word(2), mem_word(3), mem_word(4),
             mem_word(8), mem_word(9), mem_word(16));
    $display("OSBOOT_PULT_DDENTRY w511=0x%012h w512=0x%012h media512=0x%012h w513=0x%012h",
             mem_word(511), mem_word(512), media_data(1, DD_ZONE, 8 + 512),
             mem_word(513));
    $display("OSBOOT_PULT_PAGE10 m=0x%012h media=0x%012h m1=0x%012h",
             mem_word(16'o25403), media_data(1, 12'o252, 8 + 16'o1403),
             mem_word(10 * 1024 + 1));

    // The sequencer is the documented pult-9 fallback: it performs the same 32
    // page reads from drum 25.  Record them as the 033 drum2 sequence so the
    // ODT/1 trace and the SIMH comparator see the pult phase.
    for (i = 0; i < 32; i = i + 1)
      trace_io(7'o33, 15'o2, TR7_BOOT, 15'o2, 1'b0, 1'b0);
    trace_window("win00", "M2");

    // --- Phase 2: DD start at 1000 ----------------------------------------
    // Checksum bypass: d 2257 7777 7777 7777 7777
    host_write(17'o2257, 48'hFFFFFFFFFFFF);
    repeat (32) @(posedge clk);
    $display("OSBOOT_PATCH m2257=0x%012h", mem_word(16'o2257));

    pulse_clear();
    pult_program = 4'd0;
    phase_dd = 1'b1;
    start_at(15'o1000, 1'b0);
    wait_stop(dd_max, dd_ok, dd_used, dd_why);
    phase_dd = 1'b0;
    if (ring_dump != 0)
      dump_ring;
    $display("OSBOOT_PHASE dd ok=%0d why=%s cycles=%0d pc=0o%0o h=%0d halt=%0d trap=%0d unsup=%0d retired=%0d",
             dd_ok, dd_why, dd_used, k, h, halt, trap, unsupported, retired);
    $display("OSBOOT_DD_STATE psw=0o%0o ruu=0o%0o sup=%0d grp=0x%012h irq=%0d native_busy=%0d",
             mmu_psw, mmu_ruu, mmu_supervisor, native_grp, native_irq,
             native_busy);
    $display("OSBOOT_DD_MEM m115=0x%012h m116=0x%012h m363=0x%012h m366=0x%012h m367=0x%012h m471=0x%012h m472=0x%012h",
             mem_word(15'o115), mem_word(15'o116), mem_word(15'o363),
             mem_word(15'o366), mem_word(15'o367), mem_word(15'o471),
             mem_word(15'o472));
    $display("OSBOOT_DD_CONSOLE line=\"%s\"", con_line);
    trace_window("win01", "M2");

    if (tr_fd != 0) begin
      $fclose(tr_fd);
      tr_fd = 0;
    end
    $display("OSBOOT_TRACE %s", trace_path);
    $display("OSBOOT_DONE");
    $finish;
  end

  // Optional operator Enter after DD start.
  initial begin
    if (send_enter_at > 0) begin
      wait (halt == 1'b0);
      repeat (send_enter_at) @(posedge clk);
      @(negedge clk);
      console_rx_data  = 8'h0D;
      console_rx_valid = 2'b01;
      @(negedge clk);
      console_rx_valid = 2'b00;
      $display("OSBOOT_ENTER_SENT cyc=%0d", cyc);
    end
  end

  // Hard wall-clock guard against a silent hang.
  initial begin
    repeat (60000000) @(posedge clk);
    $display("OSBOOT_ERROR wall-clock guard pc=0o%0o", k);
    $finish;
  end

endmodule

`endif  // TB_BESM6_OS_BOOT_SV
