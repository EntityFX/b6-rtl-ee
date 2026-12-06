  // ---------------------------------------------------------------------
  // Reset synchroniser + power-on stretch, replicated per distribution
  // region.
  //
  // The 486Tang port showed that Gowin does not replicate a reset net on its
  // own: one reset synchronizer output dominated the routed delay.  Keep the
  // logic identical but build eight independent synchronizer copies, all
  // clocked by clk_soc and asynchronously asserted by rst_async.  Because the
  // copies see the same clock and the same raw reset they release on the same
  // edge; only the physical net that reaches each subsystem changes.
  //
  //   rst_copy[0..3]  SoC reset copies (soc_rst + menu_hold)
  //   rst_copy[4]     memory (BSRAM/DDR3/ext SRAM) reset
  //   rst_copy[5]     SD menu / loader / media-store reset
  //   rst_copy[6]     video/UI reset
  //   rst_copy[7]     media router / drum reset
  //
  // `rst` stays as the local compatibility name used by the few top-level
  // registers and by the soc_rst OR; it is no longer handed to the large
  // subsystems directly.
  // ---------------------------------------------------------------------
  localparam int RST_COPIES = 8;
  logic [RST_COPIES-1:0] rst_copy;

  genvar rst_gi;
  generate
    for (rst_gi = 0; rst_gi < RST_COPIES; rst_gi++) begin : g_rst_sync
      (* keep = "true" *) besm6_reset_sync u_sync (
        .clk       (clk_soc),
        .rst_async (rst_async),
        .rst_o     (rst_copy[rst_gi])
      );
    end
  endgenerate

  wire rst       = rst_copy[0];   // top-level local registers / soc_rst base
  wire rst_mem   = rst_copy[4];
  wire rst_menu  = rst_copy[5];
  wire rst_video = rst_copy[6];
  wire rst_aux   = rst_copy[7];

