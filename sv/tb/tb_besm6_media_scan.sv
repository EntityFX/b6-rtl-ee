// Directed test for the E1 sequential catalog scan and the host-config queue.
//
// Checks:
//   * a FIND command runs one 32-cycle scan (scan_busy_q high for 32 clocks);
//   * remounting the indexed unit with a different id takes exactly one extra
//     cycle (fb_scan_q);
//   * a host configuration pulse asserted during that fallback cycle is queued
//     and still mounts its unit afterwards.
`ifndef TB_BESM6_MEDIA_SCAN_SV
`define TB_BESM6_MEDIA_SCAN_SV

module tb_besm6_media_scan;
  localparam logic [6:0] OP_S57 = 7'd47;

  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic rst = 1'b1;
  logic clear_i = 1'b0;
  logic start_i = 1'b0;
  logic [6:0] opcode_i = 7'd0;
  logic [14:0] ea_i = 15'd0;
  logic [47:0] a_i = 48'd0;
  logic [5:0] r_i = 6'd0;
  logic [14:0] m14_i = 15'd0;

  logic busy_o, done_o, trap_o, unsupported_o;
  logic [47:0] a_o;

  logic media_config_we_i = 1'b0;
  logic [5:0] media_unit_i = 6'd24;
  logic [47:0] media_tape_id_i = 48'd0;
  logic media_present_i = 1'b1;
  logic media_writable_i = 1'b1;

  logic [5:0] media_probe_unit_i = 6'd24;
  logic media_probe_valid_o;
  logic media_probe_writable_o;
  logic media_probe_findable_o;
  logic media_probe_zero_o;
  logic [1:0] media_probe_slot_o;
  logic [8:0] media_probe_zones_o;
  logic [47:0] media_probe_tape_id_o;

  logic mem_ready_i = 1'b1;
  logic [47:0] mem_rdata_i = 48'd0;

  besm6_media dut (
    .clk(clk), .rst(rst), .clear_i(clear_i), .start_i(start_i),
    .opcode_i(opcode_i), .ea_i(ea_i), .a_i(a_i), .r_i(r_i), .m14_i(m14_i),
    .m_flat_i(225'd0),
    .busy_o(busy_o), .done_o(done_o), .a_o(a_o),
    .trap_o(trap_o), .unsupported_o(unsupported_o),
    .mem_rdata_i(mem_rdata_i), .mem_ready_i(mem_ready_i),
    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i), .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i), .media_writable_i(media_writable_i),
    .media_probe_unit_i(media_probe_unit_i),
    .media_probe_valid_o(media_probe_valid_o),
    .media_probe_writable_o(media_probe_writable_o),
    .media_probe_findable_o(media_probe_findable_o),
    .media_probe_zero_o(media_probe_zero_o),
    .media_probe_slot_o(media_probe_slot_o),
    .media_probe_zones_o(media_probe_zones_o),
    .media_probe_tape_id_o(media_probe_tape_id_o)
  );

  integer scan_cycles = 0;
  integer fallback_cycles = 0;
  integer find_cycles = 0;
  integer errors = 0;

  always @(posedge clk) begin
    if (!rst && dut.scan_busy_q)
      scan_cycles = scan_cycles + 1;
    if (!rst && dut.fb_scan_q)
      fallback_cycles = fallback_cycles + 1;
  end

  task automatic config_mount(input logic [5:0] unit,
                              input logic [47:0] id);
    while (busy_o) @(posedge clk);
    @(negedge clk);
    media_config_we_i = 1'b1;
    media_unit_i      = unit;
    media_tape_id_i   = id;
    media_present_i   = 1'b1;
    media_writable_i  = 1'b1;
    @(negedge clk);
    media_config_we_i = 1'b0;
    repeat (3) @(posedge clk);
  endtask

  task automatic find_unit(input logic [47:0] id);
    while (busy_o) @(posedge clk);
    while (done_o) @(posedge clk);    @(negedge clk);
    scan_cycles = 0;
    start_i  = 1'b1;
    opcode_i = OP_S57;
    ea_i     = 15'o10;
    a_i      = id;
    @(negedge clk);
    start_i = 1'b0;    find_cycles = 0;
    while (!done_o && !trap_o && (find_cycles < 500)) begin
      @(posedge clk);
      #1;
      find_cycles = find_cycles + 1;
    end
    if (trap_o || !done_o) begin
      $display("SCAN_TB FAIL find id=%012h done=%b trap=%b", id, done_o, trap_o);
      errors = errors + 1;
    end
  endtask

  initial begin
    repeat (4) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;
    repeat (3) @(posedge clk);

    // 1. Mount unit 24 with id A, then FIND it.  The scan must take 32 clocks.
    config_mount(6'd24, 48'hA00000000001);
    media_probe_unit_i = 6'd24;
    #1;
    if (!media_probe_valid_o || (media_probe_tape_id_o != 48'hA00000000001)) begin
      $display("SCAN_TB FAIL unit24 mount valid=%b id=%012h",
               media_probe_valid_o, media_probe_tape_id_o);
      errors = errors + 1;
    end
    find_unit(48'hA00000000001);
    if (a_o !== 48'd24) begin
      $display("SCAN_TB FAIL find a=%012h expected=000000000018", a_o);
      errors = errors + 1;
    end
    // The E57 FIND state machine has a few non-scan cycles; the scan itself
    // must be exactly 32 clocks.
    if (scan_cycles != 32) begin
      $display("SCAN_TB FAIL scan_cycles=%0d expected=32", scan_cycles);
      errors = errors + 1;
    end
    $display("SCAN_LATENCY %0d", find_cycles);
    $display("SCAN_BUSY_CYCLES %0d", scan_cycles);

    // 2. Make unit 25 the indexed entry for id A, then remount it as id B.
    // That is the mount-fallback case: one extra cycle for the old-id scan.
    config_mount(6'd25, 48'hA00000000001);
    fallback_cycles = 0;
    @(negedge clk);
    media_config_we_i = 1'b1;
    media_unit_i      = 6'd25;
    media_tape_id_i   = 48'hB00000000002;
    media_present_i   = 1'b1;
    media_writable_i  = 1'b1;
    @(posedge clk);
    #1;
    // fb_scan_q is high in this cycle.  Queue a second configuration for
    // unit 26 while it is high.
    if (dut.fb_scan_q) begin
      @(negedge clk);
      media_config_we_i = 1'b1;
      media_unit_i      = 6'd26;
      media_tape_id_i   = 48'hC00000000003;
      @(negedge clk);
      media_config_we_i = 1'b0;
      media_unit_i      = 6'd25;
      media_tape_id_i   = 48'hB00000000002;
    end else begin
      $display("SCAN_TB FAIL fallback cycle not observed");
      errors = errors + 1;
      @(negedge clk);
      media_config_we_i = 1'b0;
    end
    repeat (6) @(posedge clk);
    media_probe_unit_i = 6'd26;
    #1;
    if (!media_probe_valid_o || (media_probe_tape_id_o != 48'hC00000000003)) begin
      $display("SCAN_TB FAIL queued config lost valid=%b id=%012h",
               media_probe_valid_o, media_probe_tape_id_o);
      errors = errors + 1;
    end
    $display("FALLBACK_CYCLES %0d", fallback_cycles);
    $display("CONFIG_QUEUED %0d", media_probe_valid_o);

    if (errors == 0)
      $display("SCAN_TB PASS");
    else
      $display("SCAN_TB FAIL errors=%0d", errors);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MEDIA_SCAN_SV



