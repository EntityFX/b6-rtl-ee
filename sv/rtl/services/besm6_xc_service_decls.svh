  // -------------------------------------------------------------------------
  // Service instances (external blocks; never part of the CPU).
  // -------------------------------------------------------------------------
  logic        math_start, math_busy, math_done, math_a_we, math_y_we;
  logic [47:0] math_a, math_y;
  logic [5:0]  math_r;
  logic [47:0] rtc_date_word, rtc_seconds;
  logic        math_r_we, math_m14_we, math_halt, math_trap, math_unsup;
  logic [14:0] math_m14;
  logic [7:0]  math_char;
  logic        math_char_we, math_mem_req, math_mem_write;
  logic [14:0] math_mem_addr;
  logic [47:0] math_mem_wdata;

  logic        print_start, print_busy, print_done, print_a_we, print_y_we;
  logic        print_finish_i, print_finish_now, print_clear, print_stop_q;
  logic        print_finish_resume;
  logic [47:0] print_a, print_y;
  logic [5:0]  print_r;
  logic        print_r_we, print_m14_we, print_halt, print_trap, print_unsup;
  logic [14:0] print_m14;
  logic [7:0]  print_char;
  logic        print_char_we, print_mem_req, print_mem_write;
  logic [14:0] print_mem_addr;
  logic [47:0] print_mem_wdata;

  logic        media_start, media_busy, media_done, media_a_we, media_y_we;
  logic [47:0] media_a, media_y;
  logic [5:0]  media_r;
  logic        media_r_we, media_m14_we, media_halt, media_trap, media_unsup;
  logic [14:0] media_m14;
  logic [7:0]  media_char;
  logic        media_char_we, media_mem_req, media_mem_write;
  logic [14:0] media_mem_addr;
  logic [47:0] media_mem_wdata;
  // Media E71 terminal output asks the print service to flush its pending
  // deferred *64 line before the first terminal byte (C# _finishPrint).
  logic        media_print_flush_req;
`ifndef BESM6_MEDIA_PRINT_FLUSH
  // Legacy/minimal media stub without the optional E71 flush ports: no
  // request can be produced, so the print flush path stays inactive.
  assign media_print_flush_req = 1'b0;
`endif

