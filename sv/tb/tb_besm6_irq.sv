// Directed testbench for besm6_irq_ctrl and besm6_supervisor.
//
// It instantiates only the two new policy blocks; no CPU, RAM or service is
// needed.  Every check is a directed scenario.  The final line is either
// "TB_BESM6_IRQ PASS ..." or "TB_BESM6_IRQ FAIL ...".
`timescale 1ns/1ps

module tb_besm6_irq;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  integer errors = 0;
  integer cases  = 0;
  integer i;

  // -------------------------------------------------------------------------
  // Interrupt controller.
  // -------------------------------------------------------------------------
  logic       irq_clear;
  logic [7:0] irq_src;
  logic [7:0] irq_mask;
  logic       irq_ack;
  logic [8:0] irq_base;

  logic       irq_o;
  logic [8:0] irq_vec;
  logic [7:0] pending;
  logic [2:0] irq_idx;
  logic       irq_valid;

  besm6_irq_ctrl u_irq (
    .clk(clk),
    .rst(rst),
    .clear_i(irq_clear),
    .irq_src_i(irq_src),
    .irq_mask_i(irq_mask),
    .irq_ack_i(irq_ack),
    .irq_vector_base_i(irq_base),
    .irq_o(irq_o),
    .irq_vector_o(irq_vec),
    .pending_o(pending),
    .irq_index_o(irq_idx),
    .irq_valid_o(irq_valid)
  );

  // -------------------------------------------------------------------------
  // Supervisor policy block.
  // -------------------------------------------------------------------------
  logic        sup_clear;
  logic        profile_hosted;
  logic        profile_we;
  logic        profile_hosted_o;
  logic        sup_ret;
  logic        sup_priv;
  logic        sup_saved_priv;

  logic        xc_req;
  logic [6:0]  xc_opcode;
  logic        xc_supervisor;
  logic        xc_privileged;
  logic        xc_vec_valid;
  logic [8:0]  xc_vec;
  logic        xc_service;
  logic        xc_trap;

  logic [79:0] svc_map_in;
  logic [79:0] svc_map_out;
  logic        svc_map_we;

  logic        fault_we;
  logic [3:0]  fault_code;
  logic [6:0]  fault_opcode;
  logic [8:0]  fault_vector;
  logic [14:0] fault_addr;
  logic        fault_priv;
  logic [1:0]  fault_index;
  logic [47:0] fault_log;
  logic        fault_log_valid;
  logic [2:0]  fault_count;
  logic        fault_overflow;
  logic [3:0]  fault_last_code;

  besm6_supervisor u_sup (
    .clk(clk),
    .rst(rst),
    .clear_i(sup_clear),
    .profile_hosted_i(profile_hosted),
    .profile_we_i(profile_we),
    .profile_hosted_o(profile_hosted_o),
    .supervisor_ret_i(sup_ret),
    .privileged_o(sup_priv),
    .saved_privileged_o(sup_saved_priv),
    .xc_req_i(xc_req),
    .xc_opcode_i(xc_opcode),
    .xc_supervisor_i(xc_supervisor),
    .xc_privileged_i(xc_privileged),
    .xc_vector_valid_o(xc_vec_valid),
    .xc_vector_o(xc_vec),
    .service_select_o(xc_service),
    .xc_trap_o(xc_trap),
    .service_present_i(svc_map_in),
    .service_present_we_i(svc_map_we),
    .service_present_o(svc_map_out),
    .fault_we_i(fault_we),
    .fault_code_i(fault_code),
    .fault_opcode_i(fault_opcode),
    .fault_vector_i(fault_vector),
    .fault_addr_i(fault_addr),
    .fault_privileged_i(fault_priv),
    .fault_index_i(fault_index),
    .fault_log_o(fault_log),
    .fault_log_valid_o(fault_log_valid),
    .fault_count_o(fault_count),
    .fault_overflow_o(fault_overflow),
    .fault_last_code_o(fault_last_code)
  );

  // Captured supervisor decision while xc_req_i is high.
  logic        cap_vec_valid;
  logic [8:0]  cap_vec;
  logic        cap_service;
  logic        cap_trap;

  task automatic chk(input logic cond, input string msg);
    if (!cond) begin
      errors = errors + 1;
      $display("IRQ_FAIL %s", msg);
    end
  endtask

  task automatic step(input integer n);
    integer k;
    for (k = 0; k < n; k = k + 1) begin
      @(posedge clk);
      #1;
    end
  endtask

  // -------------------------------------------------------------------------
  // IRQ helpers.
  // -------------------------------------------------------------------------
  task automatic irq_clear_all();
    @(negedge clk);
    irq_clear = 1'b1;
    irq_src   = 8'd0;
    irq_mask  = 8'd0;
    irq_ack   = 1'b0;
    irq_base  = 9'h140;
    @(posedge clk);
    #1;
    @(negedge clk);
    irq_clear = 1'b0;
    step(2);
  endtask

  task automatic irq_ack_pulse();
    @(negedge clk);
    irq_ack = 1'b1;
    @(posedge clk);
    #1;
    @(negedge clk);
    irq_ack = 1'b0;
    #1;
  endtask

  // -------------------------------------------------------------------------
  // Supervisor helpers.
  // -------------------------------------------------------------------------
  task automatic sup_set_profile(input logic hosted);
    @(negedge clk);
    profile_hosted = hosted;
    profile_we     = 1'b1;
    @(posedge clk);
    #1;
    @(negedge clk);
    profile_we = 1'b0;
    #1;
  endtask

  task automatic sup_set_services(input logic [79:0] map);
    @(negedge clk);
    svc_map_in = map;
    svc_map_we = 1'b1;
    @(posedge clk);
    #1;
    @(negedge clk);
    svc_map_we = 1'b0;
    #1;
  endtask

  task automatic sup_return();
    @(negedge clk);
    sup_ret = 1'b1;
    @(posedge clk);
    #1;
    @(negedge clk);
    sup_ret = 1'b0;
    #1;
  endtask

  task automatic sup_xc(input logic [6:0] op,
                        input logic       sup,
                        input logic       priv);
    @(negedge clk);
    xc_opcode     = op;
    xc_supervisor = sup;
    xc_privileged = priv;
    xc_req        = 1'b1;
    #1;
    cap_vec_valid = xc_vec_valid;
    cap_vec       = xc_vec;
    cap_service   = xc_service;
    cap_trap      = xc_trap;
    @(posedge clk);
    #1;
    @(negedge clk);
    xc_req = 1'b0;
    #1;
  endtask

  task automatic fault_write(input logic [3:0]  code,
                             input logic [6:0]  op,
                             input logic [8:0]  vec,
                             input logic [14:0] addr,
                             input logic        priv);
    @(negedge clk);
    fault_we       = 1'b1;
    fault_code     = code;
    fault_opcode   = op;
    fault_vector   = vec;
    fault_addr     = addr;
    fault_priv     = priv;
    @(posedge clk);
    #1;
    @(negedge clk);
    fault_we = 1'b0;
    #1;
  endtask

  initial begin
    irq_clear = 1'b0; irq_src = 8'd0; irq_mask = 8'd0;
    irq_ack = 1'b0; irq_base = 9'h140;

    sup_clear      = 1'b0;
    profile_hosted = 1'b0; profile_we = 1'b0;
    sup_ret        = 1'b0;
    xc_req         = 1'b0; xc_opcode = 7'd0;
    xc_supervisor  = 1'b0; xc_privileged = 1'b0;
    svc_map_in     = 80'd0; svc_map_we = 1'b0;

    fault_we = 1'b0; fault_code = 4'd0; fault_opcode = 7'd0;
    fault_vector = 9'd0; fault_addr = 15'd0; fault_priv = 1'b0;
    fault_index = 2'd0;

    cap_vec_valid = 1'b0; cap_vec = 9'd0;
    cap_service = 1'b0; cap_trap = 1'b0;

    repeat (3) @(posedge clk);
    #1;
    rst = 1'b0;
    @(negedge clk);

    // =====================================================================
    // Interrupt controller.
    // =====================================================================
    cases = cases + 1;
    chk(!irq_o && !irq_valid && pending == 8'd0 &&
        irq_vec == 9'h140 && irq_idx == 3'd0, "irq reset state");

    // A masked source still latches pending; the mask only gates the request.
    cases = cases + 1;
    @(negedge clk);
    irq_src  = 8'h01;
    irq_mask = 8'h00;
    step(4);
    chk(pending[0], "masked source latches pending");
    chk(!irq_o && !irq_valid && irq_vec == 9'h140, "mask gates request");
    @(negedge clk);
    irq_mask = 8'h01;
    #1;
    chk(irq_o && irq_valid && irq_idx == 3'd0 &&
        irq_vec == 9'h140, "unmask reveals pending");

    // Acknowledge clears the selected cause.  A level that stays asserted is
    // blocked until it returns low, then the next rising edge re-latches.
    cases = cases + 1;
    irq_ack_pulse();
    chk(!pending[0] && !irq_o, "ack clears selected pending");
    step(4);
    chk(!pending[0] && !irq_o, "held level does not re-latch");
    @(negedge clk);
    irq_src = 8'h00;
    step(3);
    chk(!pending[0], "low level leaves pending clear");
    @(negedge clk);
    irq_src = 8'h01;
    step(4);
    chk(pending[0] && irq_o, "re-arms after level returns low");
    irq_ack_pulse();
    @(negedge clk);
    irq_src = 8'h00;
    step(3);

    // Priority: bit 7 is highest, then 2, then none.
    cases = cases + 1;
    irq_clear_all();
    @(negedge clk);
    irq_mask = 8'hFF;
    irq_src  = 8'h24;              // bits 5 and 2
    step(5);
    chk(pending == 8'h24, "two causes pending");
    chk(irq_o && irq_valid && irq_idx == 3'd5 && irq_vec == 9'h145,
        "bit 5 outranks bit 2");
    irq_ack_pulse();
    chk(pending == 8'h04 && irq_o && irq_idx == 3'd2 &&
        irq_vec == 9'h142, "ack top gives next priority");
    irq_ack_pulse();
    chk(pending == 8'h00 && !irq_o && !irq_valid,
        "all visible causes acked");

    // Masked pending stays captured and becomes visible only when unmasked.
    cases = cases + 1;
    @(negedge clk);
    irq_mask = 8'h02;
    irq_src  = 8'h82;              // bits 7 and 1
    step(5);
    chk(pending == 8'h82, "both causes pending before mask filter");
    chk(irq_o && irq_idx == 3'd1 && irq_vec == 9'h141,
        "only unmasked bit 1 visible");
    irq_ack_pulse();
    chk(pending == 8'h80 && !irq_o, "masked bit survives ack");
    @(negedge clk);
    irq_mask = 8'h80;
    #1;
    chk(irq_o && irq_idx == 3'd7 && irq_vec == 9'h147,
        "unmasked bit 7 is visible");
    irq_ack_pulse();
    chk(pending == 8'h00 && !irq_o, "unmasked bit acked");

    // Vector base addition is 9-bit and has no implied alignment.
    cases = cases + 1;
    @(negedge clk);
    irq_src  = 8'h00;
    irq_mask = 8'hFF;
    step(3);
    @(negedge clk);
    irq_base = 9'h1F8;
    irq_src  = 8'h80;              // index 7 -> 0x1FF
    step(5);
    chk(irq_o && irq_idx == 3'd7 && irq_vec == 9'h1FF,
        "vector base + index without wrap");
    irq_ack_pulse();
    @(negedge clk);
    irq_src = 8'h00;
    step(3);

    // clear_i drops captured causes but preserves mask/base configuration.
    cases = cases + 1;
    @(negedge clk);
    irq_mask = 8'hFF;
    irq_src  = 8'h10;
    step(5);
    chk(irq_o && pending == 8'h10, "cause before clear");
    @(negedge clk);
    irq_clear = 1'b1;
    @(posedge clk);
    #1;
    chk(!irq_o && !irq_valid && pending == 8'd0, "clear_i drops pending");
    chk(irq_mask == 8'hFF && irq_base == 9'h1F8,
        "clear_i preserves mask/base");
    @(negedge clk);
    irq_clear = 1'b0;
    irq_src   = 8'h00;
    step(2);

    // =====================================================================
    // Supervisor: reset, bitmap CSR, native vectors.
    // =====================================================================
    cases = cases + 1;
    chk(!profile_hosted_o && !sup_priv && !sup_saved_priv,
        "supervisor reset profile/privilege");
    chk(fault_count == 3'd0 && !fault_overflow && !fault_log_valid,
        "supervisor reset log");
    chk(svc_map_out == 80'd0, "supervisor reset service bitmap");

    cases = cases + 1;
    svc_map_in = 80'd0;
    svc_map_in[50] = 1'b1;
    svc_map_in[51] = 1'b1;
    svc_map_in[56] = 1'b1;
    sup_set_services(svc_map_in);
    chk(svc_map_out == svc_map_in, "service bitmap write/read");

    // Native profile: 0x140 + opcode for ordinary extracodes.
    cases = cases + 1;
    sup_xc(7'd50, 1'b0, 1'b0);
    chk(cap_vec_valid && cap_vec == 9'h172 && !cap_service && !cap_trap,
        "native ordinary vector 0x140+50");
    chk(sup_priv && !sup_saved_priv, "native entry privileged, saved 0");

    // *20 / *21 use the fixed 0x170/0x171 vector boundaries.
    sup_xc(7'd64, 1'b0, 1'b0);
    chk(cap_vec_valid && cap_vec == 9'h170 && !cap_service && !cap_trap,
        "native *20 vector 0x170");
    sup_xc(7'd65, 1'b0, 1'b0);
    chk(cap_vec_valid && cap_vec == 9'h171 && !cap_service && !cap_trap,
        "native *21 vector 0x171");

    // A supervisor-boundary opcode always vectors in the native profile.
    sup_xc(7'd74, 1'b1, 1'b0);
    chk(cap_vec_valid && cap_vec == 9'h18A && !cap_service && !cap_trap,
        "native supervisor boundary 0x140+74");

    // Return restores the privilege saved at entry.
    cases = cases + 1;
    sup_return();
    chk(!sup_priv, "return restores saved privilege 0");
    sup_xc(7'd74, 1'b1, 1'b1);
    chk(sup_priv && sup_saved_priv, "entry saves privileged 1");
    sup_return();
    chk(sup_priv, "return restores saved privilege 1");
    sup_xc(7'd74, 1'b1, 1'b0);
    chk(sup_priv && !sup_saved_priv, "entry saves privileged 0 again");
    sup_return();
    chk(!sup_priv, "return restores saved privilege 0 again");

    // =====================================================================
    // Supervisor: hosted profile.
    // =====================================================================
    cases = cases + 1;
    sup_set_profile(1'b1);
    chk(profile_hosted_o, "profile register switches to hosted");

    // Present service bit -> external service request, no guest vector.
    sup_xc(7'd50, 1'b0, 1'b0);
    chk(cap_service && !cap_vec_valid && !cap_trap && cap_vec == 9'd0,
        "hosted present service selected");
    chk(sup_priv, "hosted service entry is privileged");

    // Supervisor boundaries are never replaced by a host service.
    sup_xc(7'd74, 1'b1, 1'b0);
    chk(cap_vec_valid && cap_vec == 9'h18A && !cap_service && !cap_trap,
        "hosted supervisor boundary still vectors");
    sup_xc(7'd64, 1'b0, 1'b0);
    chk(cap_vec_valid && cap_vec == 9'h170 && !cap_service && !cap_trap,
        "hosted *20 still vectors");

    // Absent service bit -> explicit trap and internal log entry 2.
    cases = cases + 1;
    sup_xc(7'd52, 1'b0, 1'b0);
    chk(cap_trap && !cap_service && !cap_vec_valid && xc_vec == 9'd0,
        "hosted absent service traps");
    chk(fault_count == 3'd1 && fault_last_code == 4'h2,
        "absent service logged with code 2");
    fault_index = 2'd0;
    #1;
    chk(fault_log_valid, "first log entry valid");
    chk(fault_log[43:40] == 4'h2 && fault_log[24:18] == 7'd52 &&
        fault_log[17:9] == 9'd0 && fault_log[8] == 1'b0 &&
        fault_log[7:0] == 8'd0, "absent-service log fields");

    // Unknown canonical opcode -> explicit trap and log code 3.
    cases = cases + 1;
    sup_xc(7'd80, 1'b0, 1'b0);
    chk(cap_trap && !cap_service && !cap_vec_valid,
        "opcode 80 traps");
    chk(fault_count == 3'd2 && fault_last_code == 4'h3,
        "unknown opcode logged with code 3");
    fault_index = 2'd1;
    #1;
    chk(fault_log_valid && fault_log[43:40] == 4'h3 &&
        fault_log[24:18] == 7'd80 && fault_log[7:0] == 8'd1,
        "unknown-opcode log fields");

    // Software write port and indexed read port.
    cases = cases + 1;
    fault_write(4'hA, 7'd33, 9'h155, 15'o1234, 1'b1);
    chk(fault_count == 3'd3 && fault_last_code == 4'hA,
        "software fault entry logged");
    fault_index = 2'd2;
    #1;
    chk(fault_log_valid, "software log entry valid");
    chk(fault_log[43:40] == 4'hA &&
        fault_log[39:25] == 15'o1234 &&
        fault_log[24:18] == 7'd33 &&
        fault_log[17:9] == 9'h155 &&
        fault_log[8] == 1'b1 &&
        fault_log[7:0] == 8'd2,
        "software log fields and sequence");

    // The four-entry log saturates count and raises a sticky overflow.
    cases = cases + 1;
    fault_write(4'hB, 7'd34, 9'h156, 15'o1235, 1'b0);
    chk(fault_count == 3'd4 && !fault_overflow,
        "four entries fit without overflow");
    fault_index = 2'd3;
    #1;
    chk(fault_log_valid, "fourth log entry valid");
    fault_write(4'hC, 7'd35, 9'h157, 15'o1236, 1'b0);
    chk(fault_count == 3'd4 && fault_overflow,
        "fifth entry saturates and overflows");
    fault_index = 2'd3;
    #1;
    chk(fault_log_valid, "indexed read stays valid after wrap");

    // clear_i drops privilege and the fault log but keeps CSR configuration.
    cases = cases + 1;
    @(negedge clk);
    sup_clear = 1'b1;
    @(posedge clk);
    #1;
    chk(!sup_priv && !sup_saved_priv, "clear_i drops privilege");
    chk(fault_count == 3'd0 && !fault_overflow,
        "clear_i drops fault log");
    chk(svc_map_out == svc_map_in && profile_hosted_o,
        "clear_i keeps service bitmap and profile");
    fault_index = 2'd0;
    #1;
    chk(!fault_log_valid, "log read invalid after clear");
    @(negedge clk);
    sup_clear = 1'b0;
    @(posedge clk);
    #1;

    // A final hosted request still uses the preserved bitmap.
    cases = cases + 1;
    sup_xc(7'd51, 1'b0, 1'b0);
    chk(cap_service && !cap_trap && !cap_vec_valid,
        "preserved bitmap still selects service");
    sup_return();
    chk(!sup_priv, "final return restores privilege");

    if (errors == 0)
      $display("TB_BESM6_IRQ PASS cases=%0d", cases);
    else
      $display("TB_BESM6_IRQ FAIL cases=%0d errors=%0d", cases, errors);
    $finish;
  end

endmodule
