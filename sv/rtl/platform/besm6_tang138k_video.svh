  // ---------------------------------------------------------------------
  // Text video/UI integration (SoC clock -> pixel clock CDC inside the
  // helper) and optional TMDS wrapper.
  //
  // FAT is not parsed in the PL; "FAT OK" is the SD-ready proxy on this board
  // profile.  A future AE350/FAT owner can drive a dedicated port instead.
  // ---------------------------------------------------------------------
  generate
    if (VIDEO_ENABLE) begin : g_video_ui
      besm6_tang_video_ui #(
        .ENABLE_INPUT (ENABLE_INPUT),
        .COMPACT_PAGES(VIDEO_COMPACT),
        .WIDE128      (VIDEO_WIDE128),
        .CLK_HZ       (SOC_CLK_HZ),
        .VID_CLK_HZ   (PIX_CLK_HZ),
        .UART_BAUD    (UART_BAUD),
        .MEM_WORDS    (MEM_WORDS),
        .MEM_ADDR_W   (PHYS_ADDR_W)
      ) u_video_ui (
        .clk         (clk_soc),
        .rst         (rst_video),
        .retired_i   (soc_retired),
        .a_i         (soc_a),
        .y_i         (soc_y),
        .k_i         ({33'd0, soc_k}),
        .h_i         ({47'd0, soc_h}),
        .opcode_i    ({41'd0, soc_opcode}),
        .pte_i       ({32'd0, pte_rdata_o}),
        .m_i         (soc_m),
        .pc_i        (soc_k),
        .ea_i        (soc_ea),
        .r_i         (soc_r),
        .irq_i       (soc_irq_vector[5:0]),
        .stage_i     ({1'b0, soc_stage}),
        .c_i         (soc_c),
        .c_active_i  (soc_c_active),
        .halt_i      (halt),
        .trap_i      (trap),
        .sd_ok_i     (sd_init_done),
        .fat_ok_i    (sd_init_done & ~sd_init_error),
        .mmu_fault_i (mmu_data_fault | page_fault_o),
        .core_mode_i (PIPE_CORE),
        .print_char_i(soc_char),
        .print_we_i  (soc_char_we),
        .dbg_mem_req_o(dbg_mem_req),
        .dbg_mem_addr_o(dbg_mem_addr),
        .dbg_mem_ack_i(dbg_mem_ack),
        .dbg_mem_rdata_i(dbg_mem_rdata),
        .uart_rx_i   (uart_rx_soc),
        .key_i       (key_i),
        .ps2_clk_i   (ps2_clk_i),
        .ps2_data_i  (ps2_data_i),
        .menu_names_i    (sd_menu_visible_names),
        .menu_job_count_i(sd_menu_job_count),
        .menu_selected_i (sd_menu_selected),
        .menu_page_i     (sd_menu_page),
        .menu_state_i    (sd_menu_menu_state),
        .menu_active_i   (USE_SD_MENU && !sd_menu_done),
        .vid_clk_i   (clk_pix),
        .vid_rst_i   (rst_async),
        .pclk_o      (pclk_o),
        .hsync_o     (hsync_o),
        .vsync_o     (vsync_o),
        .de_o        (de_o),
        .rgb_o       (rgb_o),
        .page_sel_o  (page_sel_o),
        .menu_up_o       (kbd_menu_up),
        .menu_down_o     (kbd_menu_down),
        .menu_page_up_o  (kbd_menu_page_up),
        .menu_page_down_o(kbd_menu_page_down),
        .menu_home_o     (kbd_menu_home),
        .menu_end_o      (kbd_menu_end),
        .menu_enter_o    (kbd_menu_enter),
        .menu_rescan_o   (kbd_menu_rescan),
        .menu_cancel_o   (kbd_menu_cancel),
        .print_idle_o(video_print_idle),
        .term_idle_o (video_term_idle),
        .vid_ready_o (video_ready)
      );
    end else begin : g_no_video_ui
      assign pclk_o     = clk_pix;
      assign hsync_o    = 1'b1;
      assign vsync_o    = 1'b1;
      assign de_o       = 1'b0;
      assign rgb_o      = 24'd0;
      assign page_sel_o = 2'd0;
      assign kbd_menu_up        = 1'b0;
      assign kbd_menu_down      = 1'b0;
      assign kbd_menu_page_up   = 1'b0;
      assign kbd_menu_page_down = 1'b0;
      assign kbd_menu_home      = 1'b0;
      assign kbd_menu_end       = 1'b0;
      assign kbd_menu_enter     = 1'b0;
      assign kbd_menu_rescan    = 1'b0;
      assign kbd_menu_cancel    = 1'b0;
      assign video_print_idle = 1'b1;
      assign video_term_idle  = 1'b1;
      assign video_ready      = 1'b0;
      assign dbg_mem_en       = 1'b0;
      assign dbg_mem_addr     = 17'd0;
    end
  endgenerate

  generate
    if (ENABLE_HDMI) begin : g_hdmi
      besm6_hdmi_tx #(
        .PHY_IMPL(HDMI_PHY_IMPL)
      ) u_hdmi_tx (
        .pclk_i      (pclk_o),
        .pclk_5x_i   (clk_pix_5x),
        .rst_i       (rst_async),
        .de_i        (de_o),
        .hsync_i     (hsync_o),
        .vsync_i     (vsync_o),
        .rgb_i       (rgb_o),
        .tmds_d_p_o  (tmds_d_p_o),
        .tmds_d_n_o  (tmds_d_n_o),
        .tmds_clk_p_o(tmds_clk_p_o),
        .tmds_clk_n_o(tmds_clk_n_o),
        .hpd_en_o    (hpd_en_o),
        .tmds_symbol_o()
      );
    end else begin : g_no_hdmi
      assign tmds_d_p_o   = 3'd0;
      assign tmds_d_n_o   = 3'd0;
      assign tmds_clk_p_o = 1'b0;
      assign tmds_clk_n_o = 1'b0;
      assign hpd_en_o     = 1'b0;
    end
  endgenerate

