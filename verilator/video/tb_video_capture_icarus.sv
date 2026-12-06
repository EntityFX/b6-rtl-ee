// tb_video_capture_icarus -- independent Icarus control for the Verilator path.
//
// This testbench is new and additive.  It instantiates the same
// video_capture_top / video_scene modules as the Verilator harness, so the
// directed scene is identical by construction.  The RTL and clocking are real
// Icarus simulation: every SoC and pixel edge is executed.
//
// Frames are buffered in a binary RGB array and written as P6 only after a
// complete frame.  The existing Icarus capture bench is untouched.
//
// Simulator only.  No board or timing sign-off is claimed.
`timescale 1ns/1ps
`ifndef TB_VIDEO_CAPTURE_ICARUS_SV
`define TB_VIDEO_CAPTURE_ICARUS_SV

module tb_video_capture_icarus #(
  parameter bit WIDE128     = 1'b1,
  parameter int H_VISIBLE   = 640,
  parameter int H_FRONT     = 16,
  parameter int H_SYNC      = 96,
  parameter int H_BACK      = 48,
  parameter int V_VISIBLE   = 480,
  parameter int V_FRONT     = 10,
  parameter int V_SYNC      = 2,
  parameter int V_BACK      = 33,
  parameter int CLK_HZ      = 10_000_000,
  parameter int VID_CLK_HZ  = 1_000_000,
  parameter int UART_BAUD   = 1_000_000,
  parameter int KEY_DEBOUNCE = 8
) ();

  localparam int H_TOTAL = H_VISIBLE + H_FRONT + H_SYNC + H_BACK;
  localparam int V_TOTAL = V_VISIBLE + V_FRONT + V_SYNC + V_BACK;
  localparam int FRAME_CLKS = H_TOTAL * V_TOTAL;
  localparam int PIXELS = H_VISIBLE * V_VISIBLE;

  logic clk = 1'b0;
  logic vid_clk = 1'b0;
  logic rst = 1'b1;
  logic [2:0] scene = 3'd0;

  always #50 clk = ~clk;        // 10 MHz SoC clock
  always #5  vid_clk = ~vid_clk; // 100 MHz pixel clock

  logic        pclk_o;
  logic        hsync_o;
  logic        vsync_o;
  logic        de_o;
  logic [23:0] rgb_o;
  logic        vid_ready_o;
  logic [1:0]  page_sel_o;
  logic        mem_view_o;
  logic        print_idle_o;
  logic        term_idle_o;
  logic        scene_done_o;

  video_capture_top #(
    .WIDE128     (WIDE128),
    .H_VISIBLE   (H_VISIBLE),
    .H_FRONT     (H_FRONT),
    .H_SYNC      (H_SYNC),
    .H_BACK      (H_BACK),
    .V_VISIBLE   (V_VISIBLE),
    .V_FRONT     (V_FRONT),
    .V_SYNC      (V_SYNC),
    .V_BACK      (V_BACK),
    .CLK_HZ      (CLK_HZ),
    .VID_CLK_HZ  (VID_CLK_HZ),
    .UART_BAUD   (UART_BAUD),
    .KEY_DEBOUNCE(KEY_DEBOUNCE)
  ) dut (
    .clk        (clk),
    .vid_clk    (vid_clk),
    .rst        (rst),
    .scene_i    (scene),
    .pclk_o     (pclk_o),
    .hsync_o    (hsync_o),
    .vsync_o    (vsync_o),
    .de_o       (de_o),
    .rgb_o      (rgb_o),
    .vid_ready_o(vid_ready_o),
    .page_sel_o (page_sel_o),
    .mem_view_o (mem_view_o),
    .print_idle_o(print_idle_o),
    .term_idle_o(term_idle_o),
    .scene_done_o(scene_done_o)
  );

  // Binary frame buffer: one 24-bit pixel per visible location.
  logic [23:0] frame_buf [0:PIXELS-1];

  task automatic measure_timing(
    output int hperiod, output int hlow,
    output int vperiod, output int vlow
  );
    time t0, t1, t2;
    begin
      @(posedge hsync_o); t0 = $time;
      @(negedge hsync_o); t1 = $time;
      @(posedge hsync_o); t2 = $time;
      hperiod = int'((t2 - t0) / 10);
      hlow    = int'((t2 - t1) / 10);

      @(negedge vsync_o); t0 = $time;
      @(posedge vsync_o); t1 = $time;
      @(negedge vsync_o); t2 = $time;
      vperiod = int'((t2 - t0) / 10);
      vlow    = int'((t1 - t0) / 10);
    end
  endtask

  int hperiod, hlow, vperiod, vlow;
  int de_count, nz_count, blank_nz, x_count;
  int guard;
  string out_path;

  initial begin
    if (!$value$plusargs("SCENE=%d", scene))
      scene = 3'd0;
    if (!$value$plusargs("OUT=%s", out_path))
      out_path = "artifacts/video_verilator/scene_icarus.ppm";

    $display("VIDEO_ICARUS start scene=%0d geometry=%0dx%0d",
             scene, H_VISIBLE, V_VISIBLE);
    $fflush();

    // Eight full SoC cycles of reset, then release at the SoC negedge.
    repeat (8) begin
      @(posedge clk);
      @(negedge clk);
    end
    rst = 1'b0;

    guard = 0;
    while (!vid_ready_o && guard < 60_000_000) begin
      @(posedge vid_clk);
      guard = guard + 1;
      if ((guard & 32'h000FFFFF) == 0) begin
        $display("VIDEO_ICARUS waiting vid_ready vid_clk=%0d", guard);
        $fflush();
      end
    end
    if (!vid_ready_o) begin
      $display("VIDEO_ICARUS FAIL: vid_ready timeout");
      $finish;
    end

    guard = 0;
    while (!scene_done_o && guard < 60_000_000) begin
      @(posedge vid_clk);
      guard = guard + 1;
      if ((guard & 32'h000FFFFF) == 0) begin
        $display("VIDEO_ICARUS waiting scene_done vid_clk=%0d", guard);
        $fflush();
      end
    end
    if (!scene_done_o) begin
      $display("VIDEO_ICARUS FAIL: scene_done timeout");
      $finish;
    end

    repeat (2) @(posedge vsync_o);

    de_count = 0;
    nz_count = 0;
    blank_nz = 0;
    x_count  = 0;
    $display("VIDEO_ICARUS frame_begin");
    $fflush();
    for (int i = 0; i < FRAME_CLKS; i = i + 1) begin
      @(posedge vid_clk);
      if (^{rgb_o, de_o, hsync_o, vsync_o} === 1'bx)
        x_count = x_count + 1;
      if (de_o) begin
        if (de_count < PIXELS)
          frame_buf[de_count] = rgb_o;
        if (rgb_o != 24'd0)
          nz_count = nz_count + 1;
        de_count = de_count + 1;
      end else if (rgb_o != 24'd0) begin
        blank_nz = blank_nz + 1;
      end
    end
    $display("VIDEO_ICARUS frame_end");
    $fflush();

    // Measure sync timing after the frame is already in the binary buffer, so
    // the measurement cannot change the captured frame's absolute cycle.
    measure_timing(hperiod, hlow, vperiod, vlow);

    if ((de_count == PIXELS) && (x_count == 0) && (blank_nz == 0)) begin
      integer fd;
      fd = $fopen(out_path, "wb");
      if (fd == 0) begin
        $display("VIDEO_ICARUS FAIL: cannot open %s", out_path);
      end else begin
        $fwrite(fd, "P6\n%0d %0d\n255\n", H_VISIBLE, V_VISIBLE);
        for (int i = 0; i < PIXELS; i = i + 1)
          $fwrite(fd, "%c%c%c",
                  frame_buf[i][23:16], frame_buf[i][15:8], frame_buf[i][7:0]);
        $fclose(fd);
      end
    end

    $display("VIDEO_ICARUS scene=%0d geometry=%0dx%0d frame_clks=%0d de=%0d nz=%0d blank_nz=%0d x=%0d",
             scene, H_VISIBLE, V_VISIBLE, FRAME_CLKS,
             de_count, nz_count, blank_nz, x_count);
    $display("VIDEO_ICARUS sync h_period=%0d h_low=%0d v_period=%0d v_low=%0d",
             hperiod, hlow, vperiod, vlow);

    if ((de_count == PIXELS) && (x_count == 0) && (blank_nz == 0) &&
        (hperiod == H_TOTAL) && (hlow == H_SYNC) &&
        (vperiod == FRAME_CLKS) && (vlow == H_TOTAL * V_SYNC))
      $display("VIDEO_ICARUS PASS");
    else
      $display("VIDEO_ICARUS FAIL");
    $fflush();
    $finish;
  end

  // Bounded safety net in simulated time.
  initial begin
    #2_000_000_000;
    $display("VIDEO_ICARUS FAIL: sim-time timeout");
    $fflush();
    $finish;
  end

endmodule

`endif  // TB_VIDEO_CAPTURE_ICARUS_SV
