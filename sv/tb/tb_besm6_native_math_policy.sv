// tb_besm6_native_math_policy -- directed E50..E56 sub-op hardware policy.
//
// The wrapper is built with the native default mask (sqrt + RTC).  Ordinary
// math sub-ops must take the guest vector 0500+opcode and must not start the
// math service; sqrt (E50 000) and the RTC DATE/CTIME group stay in hardware.
// The runtime mask can then disable sqrt and force it to the same vector.
//
// No host calls, DPI or plusargs; portable Icarus with -g2012.
`ifndef TB_BESM6_NATIVE_MATH_POLICY_SV
`define TB_BESM6_NATIVE_MATH_POLICY_SV

module tb_besm6_native_math_policy;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear;
  logic        profile_hosted, profile_we, profile_hosted_o;
  logic [79:0] service_present;
  logic        service_present_we;
  logic [79:0] service_present_o;
  logic [5:0]  math_mask_i, math_mask_o;
  logic        math_mask_we;
  logic        xc_supervisor, xc_privileged, supervisor_ret;
  logic        xc_vector_valid, xc_service, privileged, saved_privileged;
  logic [8:0]  xc_vector;

  logic        req;
  logic [6:0]  opcode;
  logic [14:0] ea_i, m14_i;
  logic [47:0] a_i;
  logic [5:0]  r_i;

  logic        done, trap, halt, unsup, busy;
  logic [47:0] a_o;
  logic        a_we;
  logic [5:0]  r_o;
  logic        r_we;
  logic [7:0]  char_o;
  logic        char_we;

  logic        mem_req, mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata;
  logic        mem_ready;

  logic        media_config_we, media_present, media_writable;
  logic [47:0] media_tape_id;
  logic [5:0]  media_unit;

  logic        media_mem_rd_req;
  logic [20:0] media_mem_rd_addr;
  logic        media_mem_rd_ready;
  logic [47:0] media_mem_rd_rdata;
  logic        media_mem_rd_error;
  logic        media_mem_wr_req;
  logic [20:0] media_mem_wr_addr;
  logic [47:0] media_mem_wr_wdata;
  logic        media_mem_wr_ready;
  logic        media_mem_wr_error;

  logic        arm_valid, arm_print;
  logic [14:0] arm_xfer, arm_watch, arm_cont;
  logic [1:0]  arm_mode;

  logic [224:0] m_flat;
  integer errors, cases;

  assign mem_ready = mem_req;
  assign mem_rdata = 48'd0;
  assign media_mem_rd_ready = 1'b1;
  assign media_mem_rd_rdata = 48'd0;
  assign media_mem_rd_error = 1'b0;
  assign media_mem_wr_ready = 1'b1;
  assign media_mem_wr_error = 1'b0;

  besm6_xc_wrapper #(
    .MATH_HW_MASK(6'b100001)  // sqrt + RTC
  ) dut (
    .clk(clk), .rst(rst), .clear_i(clear),
    .profile_hosted_i(profile_hosted),
    .profile_we_i(profile_we),
    .profile_hosted_rst_i(1'b1),
    .profile_hosted_o(profile_hosted_o),
    .service_present_i(service_present),
    .service_present_we_i(service_present_we),
    .service_present_rst_i({80{1'b1}}),
    .service_present_o(service_present_o),
    .hardware_service_mask_i(80'd0),
    .math_hw_mask_i(math_mask_i),
    .math_hw_mask_we_i(math_mask_we),
    .math_hw_mask_o(math_mask_o),
    .xc_supervisor_i(xc_supervisor),
    .xc_privileged_i(xc_privileged),
    .supervisor_ret_i(supervisor_ret),
    .xc_vector_valid_o(xc_vector_valid),
    .xc_vector_o(xc_vector),
    .xc_service_o(xc_service),
    .privileged_o(privileged),
    .saved_privileged_o(saved_privileged),
    .req_i(req), .opcode_i(opcode), .ea_i(ea_i), .m14_i(m14_i),
    .a_i(a_i), .r_i(r_i), .m_flat_i(m_flat),
    .dbg_arm_valid_o(arm_valid), .dbg_arm_xfer_o(arm_xfer),
    .dbg_arm_print_o(arm_print), .dbg_arm_mode_o(arm_mode),
    .dbg_arm_watch_o(arm_watch), .dbg_arm_cont_o(arm_cont),
    .dbg_k_i(15'd0), .dbg_h_i(1'b0),
    .done_o(done), .a_o(a_o), .a_we_o(a_we), .r_o(r_o), .r_we_o(r_we),
    .halt_o(halt), .trap_o(trap), .unsupported_o(unsup), .busy_o(busy),
    .char_o(char_o), .char_we_o(char_we),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_rdata_i(mem_rdata),
    .mem_ready_i(mem_ready),
    .media_config_we_i(media_config_we),
    .media_unit_i(media_unit), .media_tape_id_i(media_tape_id),
    .media_present_i(media_present), .media_writable_i(media_writable),
    .media_mem_rd_req_o(media_mem_rd_req),
    .media_mem_rd_addr_o(media_mem_rd_addr),
    .media_mem_rd_ready_i(media_mem_rd_ready),
    .media_mem_rd_rdata_i(media_mem_rd_rdata),
    .media_mem_rd_error_i(media_mem_rd_error),
    .media_mem_wr_req_o(media_mem_wr_req),
    .media_mem_wr_addr_o(media_mem_wr_addr),
    .media_mem_wr_wdata_o(media_mem_wr_wdata),
    .media_mem_wr_ready_i(media_mem_wr_ready),
    .media_mem_wr_error_i(media_mem_wr_error)
  );

  task automatic chk(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("MATH_POLICY_FAIL %s", msg);
    end
  endtask

  task automatic write_profile(input logic hosted);
    @(negedge clk);
    profile_hosted = hosted;
    profile_we = 1'b1;
    @(posedge clk);
    #1;
    profile_we = 1'b0;
    @(negedge clk);
  endtask

  task automatic write_mask(input logic [5:0] mask);
    @(negedge clk);
    math_mask_i = mask;
    math_mask_we = 1'b1;
    @(posedge clk);
    #1;
    math_mask_we = 1'b0;
    @(negedge clk);
  endtask

  logic        cap_done, cap_trap, cap_unsup, cap_halt;
  logic        cap_vec_valid, cap_service;
  logic [8:0]  cap_vec;
  logic [47:0] cap_a;
  logic        cap_a_we;

  task automatic do_xc(input logic [6:0] op, input logic [14:0] ea,
                       input logic [47:0] av);
    integer guard;
    cap_done = 1'b0; cap_trap = 1'b0; cap_unsup = 1'b0; cap_halt = 1'b0;
    cap_vec_valid = 1'b0; cap_service = 1'b0; cap_vec = 9'd0;
    cap_a = 48'd0; cap_a_we = 1'b0;
    @(negedge clk);
    req = 1'b1; opcode = op; ea_i = ea; m14_i = ea; a_i = av; r_i = 6'd0;
    for (guard = 0; guard < 5000 && !cap_done; guard = guard + 1) begin
      @(posedge clk);
      #1;
      if (done) begin
        cap_done = 1'b1;
        cap_trap = trap;
        cap_unsup = unsup;
        cap_halt = halt;
        cap_vec_valid = xc_vector_valid;
        cap_vec = xc_vector;
        cap_service = xc_service;
        cap_a = a_o;
        cap_a_we = a_we;
      end
    end
    if (!cap_done) begin
      errors = errors + 1;
      $display("MATH_POLICY_FAIL timeout op=%0o ea=%0o", op, ea);
    end
    @(negedge clk);
    req = 1'b0;
    @(posedge clk);
    #1;
  endtask

  task automatic expect_vec(input logic [6:0] op, input logic [14:0] ea,
                            input logic [8:0] vec);
    cases = cases + 1;
    do_xc(op, ea, 48'h828000000000);
    $display("MATH_POLICY_VEC op=%0o ea=%0o vec=%0o service=%0d a_we=%0d",
             op, ea, cap_vec, cap_service, cap_a_we);
    chk(cap_done && !cap_trap && cap_vec_valid, "disabled sub-op vectors");
    chk(cap_vec == vec, "disabled sub-op vector address");
    chk(!cap_service && !cap_a_we, "disabled sub-op starts no service/writes A");
  endtask

  task automatic expect_service(input logic [6:0] op, input logic [14:0] ea,
                                input string tag);
    cases = cases + 1;
    do_xc(op, ea, 48'h828000000000);
    $display("MATH_POLICY_SVC op=%0o ea=%0o service=%0d vec=%0d a=%h a_we=%0d",
             op, ea, cap_service, cap_vec_valid, cap_a, cap_a_we);
    chk(cap_done && !cap_trap && cap_service, tag);
    chk(!cap_vec_valid, "hardware sub-op does not vector");
  endtask

  initial begin
    rst = 1'b1;
    clear = 1'b0; req = 1'b0; opcode = 7'd0; ea_i = 15'd0; m14_i = 15'd0;
    a_i = 48'd0; r_i = 6'd0; m_flat = '0;
    profile_hosted = 1'b0; profile_we = 1'b0;
    service_present = {80{1'b1}}; service_present_we = 1'b0;
    math_mask_i = 6'b100001; math_mask_we = 1'b0;
    xc_supervisor = 1'b0; xc_privileged = 1'b0; supervisor_ret = 1'b0;
    media_config_we = 1'b0; media_unit = 6'd24;
    media_tape_id = 48'd0; media_present = 1'b0; media_writable = 1'b1;
    errors = 0; cases = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);

    chk(math_mask_o == 6'b100001, "reset runtime mask is the build mask");
    write_profile(1'b0);  // native

    // Hardware: sqrt stays in besm6_math.  sqrt(1.0) is 1.0.
    expect_service(7'd40, 15'd0, "E50 000 sqrt is hardware");
    chk(cap_a == 48'h828000000000, "E50 000 sqrt result");

    // Disabled trig/logexp/format/value sub-ops vector to 0500+50 = 0x168.
    expect_vec(7'd40, 15'd1, 9'h168);   // sin
    expect_vec(7'd40, 15'd2, 9'h168);   // cos
    expect_vec(7'd40, 15'd3, 9'h168);   // atan
    expect_vec(7'd40, 15'd4, 9'h168);   // asin
    expect_vec(7'd40, 15'd5, 9'h168);   // log
    expect_vec(7'd40, 15'd6, 9'h168);   // exp
    expect_vec(7'd40, 15'd7, 9'h168);   // floor (value-ops off)
    expect_vec(7'd40, 15'd12, 9'h168);  // parse 014
    expect_vec(7'd40, 15'd15, 9'h168);  // format 017
    expect_vec(7'd40, 15'd54, 9'h168);  // plotter 066
    expect_vec(7'd40, 15'd137, 9'h168); // invalid sub-op -> guest handler

    // E51..E56 are trig/logexp and therefore all vector in the native default.
    expect_vec(7'd41, 15'd0, 9'h169);
    expect_vec(7'd42, 15'd0, 9'h16A);
    expect_vec(7'd43, 15'd0, 9'h16B);
    expect_vec(7'd44, 15'd0, 9'h16C);
    expect_vec(7'd45, 15'd0, 9'h16D);
    expect_vec(7'd46, 15'd0, 9'h16E);

    // RTC group stays hardware in the native default: DATE 067 and CTIME.
    expect_service(7'd40, 15'd55, "E50 067 DATE is hardware RTC");
    expect_service(7'd40, 15'd28735, "E50 CTIME is hardware RTC");

    // Runtime mask can disable sqrt without a rebuild.
    write_mask(6'b000000);
    chk(math_mask_o == 6'b000000, "runtime mask write");
    expect_vec(7'd40, 15'd0, 9'h168);   // sqrt now vectors
    expect_vec(7'd40, 15'd55, 9'h168);  // DATE now vectors too
    write_mask(6'b100001);
    expect_service(7'd40, 15'd0, "sqrt re-enabled at runtime");

    // The runtime mask cannot enable a category that was gated out.
    write_mask(6'b000001);  // try sqrt only, but trig stays off
    expect_vec(7'd40, 15'd1, 9'h168);
    write_mask(6'b100001);

    if (errors == 0)
      $display("TB_BESM6_NATIVE_MATH_POLICY PASS cases=%0d", cases);
    else
      $display("TB_BESM6_NATIVE_MATH_POLICY FAIL cases=%0d errors=%0d",
               cases, errors);
    $finish;
  end

  initial begin
    repeat (20000) @(posedge clk);
    $display("TB_BESM6_NATIVE_MATH_POLICY TIMEOUT");
    $finish;
  end
endmodule

`endif  // TB_BESM6_NATIVE_MATH_POLICY_SV
