// Directed test for the E1 sequential catalog scan and the post-mount index
// rebuild.
//
// Checks:
//   * a FIND command runs exactly one 32-clock scan (scan_busy_q);
//   * a mount commits slot/attach state before the rebuild finishes;
//   * a host configuration pulse asserted during the 32-clock rebuild is
//     queued and still mounts its unit afterwards.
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

  logic        attach_pulse_o;
  logic [47:0] attach_mask_o;
  logic [5:0]  attach_unit_o;
  logic [1:0]  attach_slot_o;
  logic        attach_writable_o;
  logic [1:0]  attach_kind_o;
  logic        attach_zero_o;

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
    .media_probe_tape_id_o(media_probe_tape_id_o),
    .attach_pulse_o(attach_pulse_o),
    .attach_mask_o(attach_mask_o),
    .attach_unit_o(attach_unit_o),
    .attach_slot_o(attach_slot_o),
    .attach_writable_o(attach_writable_o),
    .attach_kind_o(attach_kind_o),
    .attach_zero_o(attach_zero_o)
  );

  integer scan_cycles = 0;
  integer rebuild_cycles = 0;
  integer find_cycles = 0;
  integer errors = 0;
  integer attach_during_rebuild = 0;
  integer attach_unit25_during_rb = 0;

  always @(posedge clk) begin
    if (!rst && dut.scan_busy_q)
      scan_cycles = scan_cycles + 1;
    if (!rst && dut.rb_busy_q)
      rebuild_cycles = rebuild_cycles + 1;
    if (!rst && attach_pulse_o && dut.rb_busy_q) begin
      attach_during_rebuild = attach_during_rebuild + 1;
      if (attach_unit_o == 6'd25)
        attach_unit25_during_rb = attach_unit25_during_rb + 1;
    end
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
    while (busy_o) @(posedge clk);
  endtask

  task automatic find_unit(input logic [47:0] id);
    while (busy_o) @(posedge clk);
    while (done_o) @(posedge clk);
    @(negedge clk);
    scan_cycles = 0;
    start_i  = 1'b1;
    opcode_i = OP_S57;
    ea_i     = 15'o10;
    a_i      = id;
    @(negedge clk);
    start_i = 1'b0;
    find_cycles = 0;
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
    if (scan_cycles != 32) begin
      $display("SCAN_TB FAIL scan_cycles=%0d expected=32", scan_cycles);
      errors = errors + 1;
    end
    $display("SCAN_LATENCY %0d", find_cycles);
    $display("SCAN_BUSY_CYCLES %0d", scan_cycles);

    // 2. Make unit 25 the indexed entry for id A, then remount it as id B.
    // The attach commits immediately; the 32-clock index rebuild follows.
    config_mount(6'd25, 48'hA00000000001);
    rebuild_cycles = 0;
    @(negedge clk);
    media_config_we_i = 1'b1;
    media_unit_i      = 6'd25;
    media_tape_id_i   = 48'hB00000000002;
    media_present_i   = 1'b1;
    media_writable_i  = 1'b1;
    @(negedge clk);
    media_config_we_i = 1'b0;
    // The monitor above records the unit25 attach while rb_busy_q is high.
    // Queue a configuration for unit26 while the rebuild is active.
    @(negedge clk);
    media_config_we_i = 1'b1;
    media_unit_i      = 6'd26;
    media_tape_id_i   = 48'hC00000000003;
    if (!dut.rb_busy_q) begin
      $display("SCAN_TB FAIL rebuild not active when queueing config");
      errors = errors + 1;
    end
    @(negedge clk);
    media_config_we_i = 1'b0;
    while (busy_o) @(posedge clk);
    media_probe_unit_i = 6'd26;
    #1;
    if (!media_probe_valid_o || (media_probe_tape_id_o != 48'hC00000000003)) begin
      $display("SCAN_TB FAIL queued config lost valid=%b id=%012h",
               media_probe_valid_o, media_probe_tape_id_o);
      errors = errors + 1;
    end
    if (rebuild_cycles < 32) begin
      $display("SCAN_TB FAIL rebuild_cycles=%0d expected>=32", rebuild_cycles);
      errors = errors + 1;
    end
    if (attach_unit25_during_rb < 1) begin
      $display("SCAN_TB FAIL unit25 attach not seen during rebuild");
      errors = errors + 1;
    end
    $display("REBUILD_CYCLES %0d", rebuild_cycles);
    $display("ATTACH_DURING_REBUILD %0d", attach_during_rebuild);
    $display("ATTACH_UNIT25_DURING_REBUILD %0d", attach_unit25_during_rb);
    $display("CONFIG_QUEUED %0d", media_probe_valid_o);

    if (errors == 0)
      $display("SCAN_TB PASS");
    else
      $display("SCAN_TB FAIL errors=%0d", errors);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MEDIA_SCAN_SV

