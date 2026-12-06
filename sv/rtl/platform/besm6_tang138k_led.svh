  // ---------------------------------------------------------------------
  // LEDs / observability.
  // ---------------------------------------------------------------------
  logic [26:0] heartbeat_q;
  always_ff @(posedge clk_soc or posedge rst) begin
    if (rst)
      heartbeat_q <= 27'd0;
    else
      heartbeat_q <= heartbeat_q + 27'd1;
  end

  assign boot_done_o = boot_done;
  assign boot_error_o = boot_error;
  assign soc_halt_o = halt;
  assign soc_trap_o = trap;

  assign led_o[0] = boot_done;
  assign led_o[1] = boot_error;
  assign led_o[2] = heartbeat_q[26];
  assign led_o[3] = sd_init_done;
  assign led_o[4] = sd_init_error;
  assign led_o[5] = media_store_busy;
  // While the SD menu owns the boot phase, LED6/LED7 show "menu ready" and
  // "menu error" instead of the SoC halt/trap and MMU-fault flags.  They return
  // to the normal meaning at handover (or immediately when SD_MENU=0).
  assign led_o[6] = USE_SD_MENU ? (sd_menu_done ? (halt | trap) : sd_menu_ready)
                                : (halt | trap);
  assign led_o[7] = USE_SD_MENU ? (sd_menu_done ? mmu_data_fault : sd_menu_error)
                                : mmu_data_fault;

  // Card-detect/write-protect are not routed to the FPGA on this dockboard;
  // the media_present path already gates the attach.  The clock stub/lock bits
  // are kept observable for a future board status LED.
  logic unused_board;
  assign unused_board = pll_locked ^ clock_stub ^ video_print_idle ^
                        video_term_idle ^ video_ready;
