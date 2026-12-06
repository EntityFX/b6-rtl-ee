  // ---------------------------------------------------------------------
  // FAT/.JOB menu boot gate (SD_MENU=1).
  //
  // The menu loader and the hosted SoC share one physical UART and one SD
  // card.  While the menu owns them the SoC is held in reset; at handover
  // `sd_menu_done` releases the SoC, switches the UART back to the SoC and
  // lets the media attachment edge fire once.  With SD_MENU=0 these signals
  // collapse to the legacy always-on behaviour.
  // ---------------------------------------------------------------------
  logic       sd_menu_done;
  logic       sd_menu_done_d;
  logic       sd_menu_tx;
  logic       sd_menu_media_init_done;
  logic       sd_menu_media_init_error;
  logic [1:0] sd_menu_owner;
  logic [3:0] sd_menu_loader_state;
  logic [2:0] sd_menu_menu_state;
  logic [7:0] sd_menu_job_count;
  logic [7:0] sd_menu_selected;
  logic [7:0] sd_menu_page;
  logic [8*88-1:0] sd_menu_visible_names;
  logic       sd_menu_ready;
  logic       sd_menu_error;
  logic       sd_menu_busy;

  // PS/2-derived menu pulses from the always-on video/keyboard wrapper.  They
  // are in the SoC clock domain and are ORed with the loader's own UART decode.
  logic       kbd_menu_up;
  logic       kbd_menu_down;
  logic       kbd_menu_page_up;
  logic       kbd_menu_page_down;
  logic       kbd_menu_home;
  logic       kbd_menu_end;
  logic       kbd_menu_enter;
  logic       kbd_menu_rescan;
  logic       kbd_menu_cancel;

  wire menu_hold = USE_SD_MENU && !sd_menu_done;
  wire soc_rst   = rst_copy[0] | menu_hold;
  // Four independent, functionally identical SoC reset copies.  The SoC top
  // hands a different copy to each submodule group; see besm6_soc_complete_top.
  wire [3:0] soc_rst_rep = {
    rst_copy[3] | menu_hold,
    rst_copy[2] | menu_hold,
    rst_copy[1] | menu_hold,
    rst_copy[0] | menu_hold
  };
  wire uart_rx_soc = USE_SD_MENU ? (sd_menu_done ? uart_rx_i : 1'b1)
                                 : uart_rx_i;

