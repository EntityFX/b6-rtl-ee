// tb_besm6_native_dispatch -- directed native/hosted extracode routing.
//
// Exercises the supervisor seam inside besm6_xc_wrapper:
//
//   * default hosted profile (all services present) keeps the legacy route;
//   * hosted service-present bitmap selects a service by opcode bit;
//   * hosted missing service bit traps instead of succeeding silently;
//   * native profile sends *20/*21 to 0x170/0x171 and ordinary opcodes to
//     0x140 + opcode, starting no hosted service;
//   * supervisor-boundary classification vectors in the hosted profile too;
//   * an unknown opcode traps in both profiles.
//
// No host calls, DPI or plusargs; portable Icarus with -g2012.
`ifndef TB_BESM6_NATIVE_DISPATCH_SV
`define TB_BESM6_NATIVE_DISPATCH_SV

module tb_besm6_native_dispatch;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        clear;
  logic        profile_hosted, profile_we, profile_hosted_o;
  logic [79:0] service_present;
  logic        service_present_we;
  logic [79:0] service_present_o;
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
  integer sweep_op;

  // Simple immediate service memory.
  assign mem_ready = mem_req;
  assign mem_rdata = 48'd0;

  // Dispatch tests do not use media storage; keep the external handshake benign.
  assign media_mem_rd_ready = 1'b1;
  assign media_mem_rd_rdata = 48'd0;
  assign media_mem_rd_error = 1'b0;
  assign media_mem_wr_ready = 1'b1;
  assign media_mem_wr_error = 1'b0;

  besm6_xc_wrapper #(
    // Pure all-off math policy for the native vector sweep: E50..E77 must all
    // take the guest-vector route.  The sqrt+RTC policy has its own TB.
    .MATH_HW_MASK(6'b000000)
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
      $display("NATIVE_FAIL %s", msg);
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

  task automatic write_bitmap(input logic [79:0] bits);
    @(negedge clk);
    service_present = bits;
    service_present_we = 1'b1;
    @(posedge clk);
    #1;
    service_present_we = 1'b0;
    @(negedge clk);
  endtask

  logic        cap_done, cap_trap, cap_unsup, cap_halt;
  logic        cap_vec_valid, cap_service;
  logic [8:0]  cap_vec;
  logic [47:0] cap_a;
  logic        cap_a_we;

  task automatic do_xc(input logic [6:0] op, input logic [14:0] ea,
                       input logic [47:0] av, input logic sv = 1'b0);
    integer guard;
    cap_done = 1'b0; cap_trap = 1'b0; cap_unsup = 1'b0; cap_halt = 1'b0;
    cap_vec_valid = 1'b0; cap_service = 1'b0; cap_vec = 9'd0;
    cap_a = 48'd0; cap_a_we = 1'b0;
    @(negedge clk);
    req = 1'b1; opcode = op; ea_i = ea; m14_i = ea; a_i = av; r_i = 6'd0;
    xc_supervisor = sv;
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
      $display("NATIVE_FAIL timeout op=%0o", op);
    end
    @(negedge clk);
    req = 1'b0;
    xc_supervisor = 1'b0;
    @(posedge clk);
    #1;
  endtask

  initial begin
    rst = 1'b1;
    clear = 1'b0; req = 1'b0; opcode = 7'd0; ea_i = 15'd0; m14_i = 15'd0;
    a_i = 48'd0; r_i = 6'd0; m_flat = '0;
    profile_hosted = 1'b1; profile_we = 1'b0;
    service_present = {80{1'b1}}; service_present_we = 1'b0;
    xc_supervisor = 1'b0; xc_privileged = 1'b0; supervisor_ret = 1'b0;
    media_config_we = 1'b0; media_unit = 6'd24;
    media_tape_id = 48'd0; media_present = 1'b0; media_writable = 1'b1;
    errors = 0; cases = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);

    // Reset defaults must be the legacy hosted/all-present configuration.
    cases = cases + 1;
    chk(profile_hosted_o == 1'b1, "reset profile is hosted");
    chk(service_present_o == {80{1'b1}}, "reset bitmap all present");

    // 1. Default hosted regression: *61 service still works.
    cases = cases + 1;
    do_xc(7'd49, 15'o1234, 48'hABCD);
    chk(cap_done && !cap_trap && !cap_unsup, "default *61 done");
    chk(cap_service && !cap_vec_valid, "default *61 hosted service");
    chk(cap_a_we && cap_a == 48'd0, "default *61 A=0");

    // 2. Hosted service-present bitmap selects *63.
    cases = cases + 1;
    write_bitmap(80'd0);
    begin : set_one_bit
      logic [79:0] bits;
      bits = 80'd0;
      bits[51] = 1'b1;
      write_bitmap(bits);
    end
    do_xc(7'd51, 15'd1, 48'd0);
    chk(cap_done && !cap_trap, "bitmap *63 done");
    chk(cap_service && !cap_vec_valid, "bitmap *63 service select");
    chk(cap_a_we && cap_a == 48'd206, "bitmap *63 table value");

    // 3. Hosted with the service bit clear traps, never a silent success.
    cases = cases + 1;
    write_bitmap(80'd0);
    do_xc(7'd51, 15'd1, 48'd0);
    chk(cap_done && cap_trap && !cap_unsup, "absent service traps");
    chk(!cap_service && !cap_vec_valid && !cap_a_we,
        "absent service runs nothing");

    // 4. Native profile, *20/*21 fixed vectors.
    cases = cases + 1;
    write_bitmap({80{1'b1}});
    write_profile(1'b0);
    do_xc(7'd64, 15'd0, 48'd0);
    chk(cap_done && !cap_trap && cap_vec_valid, "native *20 vector");
    chk(cap_vec == 9'h170, "native *20 address 0x170");
    chk(!cap_service && !cap_a_we, "native *20 no service");
    cases = cases + 1;
    do_xc(7'd65, 15'd0, 48'd0);
    chk(cap_done && !cap_trap && cap_vec_valid, "native *21 vector");
    chk(cap_vec == 9'h171, "native *21 address 0x171");

    // 5. Native ordinary opcode -> 0x140 + opcode, no hosted service.
    cases = cases + 1;
    do_xc(7'd51, 15'd1, 48'd0);
    chk(cap_done && !cap_trap && cap_vec_valid, "native *63 vector");
    chk(cap_vec == 9'h173, "native *63 address 0x173");
    chk(!cap_service && !cap_a_we, "native *63 no service/A");

    // 5b. Native sweep: E50..E77 (canonical 40..63) plus E20/E21 (64/65)
    //     each transfer to 0500+opcode / 0560 / 0561, complete with a vector,
    //     and start no hosted service.  This is the original architecture:
    //     every extracode is a control transfer, not a hardware operation.
    for (sweep_op = 40; sweep_op <= 65; sweep_op = sweep_op + 1) begin
      cases = cases + 1;
      do_xc(sweep_op[6:0], 15'o1234, 48'h0);
      $display("NATIVE_SWEEP op=%0o vector=%0o service=%0d trap=%0d",
               sweep_op, cap_vec, cap_service, cap_trap);
      chk(cap_done && !cap_trap && cap_vec_valid,
          "native sweep must vector");
      if (sweep_op == 64)
        chk(cap_vec == 9'h170, "native sweep *20 address 0x170");
      else if (sweep_op == 65)
        chk(cap_vec == 9'h171, "native sweep *21 address 0x171");
      else
        chk(cap_vec == (9'h140 + sweep_op[8:0]),
            "native sweep address 0x140+op");
      chk(!cap_service && !cap_a_we, "native sweep no hosted service");
    end

    // 6. Native unknown opcode traps (no vector, no service).
    cases = cases + 1;
    do_xc(7'd100, 15'd0, 48'd0);
    chk(cap_done && cap_trap && cap_unsup, "native unknown trap");
    chk(!cap_vec_valid && !cap_service, "native unknown route refused");

    // 7. Hosted supervisor-boundary classification still vectors.
    cases = cases + 1;
    write_profile(1'b1);
    do_xc(7'd40, 15'd0, 48'd0, 1'b1);
    chk(cap_done && !cap_trap && cap_vec_valid, "hosted supervisor vector");
    chk(cap_vec == 9'h168, "hosted supervisor 0x168");
    chk(!cap_service, "supervisor boundary not replaced by service");

    // 8. Hosted *20 is still the fixed CPU-owned vector.
    cases = cases + 1;
    do_xc(7'd64, 15'd0, 48'd0);
    chk(cap_done && !cap_trap && cap_vec_valid && cap_vec == 9'h170,
        "hosted *20 fixed vector");

    // 9. Hosted unknown opcode traps explicitly.
    cases = cases + 1;
    do_xc(7'd100, 15'd0, 48'd0);
    chk(cap_done && cap_trap && cap_unsup, "hosted unknown trap");
    chk(!cap_vec_valid && !cap_service, "hosted unknown no route");

    if (errors == 0)
      $display("TB_BESM6_NATIVE_DISPATCH PASS cases=%0d", cases);
    else
      $display("TB_BESM6_NATIVE_DISPATCH FAIL cases=%0d errors=%0d",
               cases, errors);
    $finish;
  end
endmodule

`endif  // TB_BESM6_NATIVE_DISPATCH_SV
