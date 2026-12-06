// Directed service-selection matrix: all eight parameter combinations and
// selected legacy-define combinations.  The wrapper must complete requests to
// disabled services with explicit trap/unsupported, never silent success.
module tb_besm6_service_parameters #(
  parameter bit ENABLE_MATH = 1'b1,
  parameter bit ENABLE_PRINT = 1'b1,
  parameter bit ENABLE_MEDIA = 1'b1,
  parameter bit EXPECT_MATH = ENABLE_MATH,
  parameter bit EXPECT_PRINT = ENABLE_PRINT,
  parameter bit EXPECT_MEDIA = ENABLE_MEDIA
);
  logic clk = 1'b0;
  always #5 clk = ~clk;
  logic rst = 1'b1;
  logic req = 1'b0;
  logic [6:0] opcode = 7'd0;
  logic [14:0] ea = 15'd0;
  logic done, trap, unsupported, halt, a_we, char_we, mem_req;
  logic print_finished, media_rd_req, media_wr_req, volume_req, file_req;
  logic attach_pulse, release_pulse;
  logic [47:0] a_out, mem_data;
  logic [14:0] mem_addr;
  logic [7:0] char_out;
  integer errors = 0;
  integer char_count = 0;
  logic [7:0] chars [0:31];

  always @* begin
    case (mem_addr)
      15'd10: mem_data = (48'd13 << 24) | 48'd13;
      15'd11: mem_data = 48'd1 << 23;
      15'd13: mem_data = 48'h2D427A000000;
      default: mem_data = 48'd0;
    endcase
  end
  always @(posedge clk) if (!rst && char_we) begin
    if (char_count < 32) chars[char_count] <= char_out;
    char_count <= char_count + 1;
  end

  besm6_xc_wrapper #(
    .ENABLE_MATH(ENABLE_MATH),
    .ENABLE_PRINT(ENABLE_PRINT),
    .ENABLE_MEDIA(ENABLE_MEDIA)
  ) dut (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .req_i(req), .opcode_i(opcode), .ea_i(ea), .m14_i(ea),
    .a_i(48'd0), .r_i(6'd0), .m_flat_i(225'd0),
    .done_o(done), .trap_o(trap), .unsupported_o(unsupported),
    .halt_o(halt), .a_o(a_out), .a_we_o(a_we),
    .char_o(char_out), .char_we_o(char_we), .print_finished_o(print_finished),
    .mem_req_o(mem_req), .mem_addr_o(mem_addr),
    .mem_rdata_i(mem_data), .mem_ready_i(mem_req),
    .media_config_we_i(1'b0), .media_unit_i(6'd24),
    .media_tape_id_i(48'd0), .media_present_i(1'b0), .media_writable_i(1'b0),
    .media_mem_rd_req_o(media_rd_req), .media_mem_wr_req_o(media_wr_req),
    .volume_query_req_o(volume_req), .file_req_o(file_req),
    .attach_pulse_o(attach_pulse), .release_pulse_o(release_pulse)
  );

  task automatic check_request(input logic [6:0] op,
                               input logic [14:0] addr,
                               input logic expected_enabled,
                               input string label_text);
    integer guard, initial_chars;
    logic held_trap, held_unsupported;
    begin
      initial_chars = char_count;
      @(negedge clk);
      opcode = op;
      ea = addr;
      req = 1'b1;
      guard = 0;
      while (!done && guard < 5000) begin
        @(posedge clk); #1;
        guard = guard + 1;
      end
      if (!done) begin
        errors = errors + 1;
        $display("FAIL timeout %s", label_text);
      end else begin
        if (expected_enabled) begin
          if (trap !== 1'b0 || unsupported !== 1'b0 || halt !== 1'b0) begin
            errors = errors + 1;
            $display("FAIL enabled %s trap=%b unsupported=%b", label_text, trap, unsupported);
          end
          if (op == 7'd52 && (char_count - initial_chars != 3 ||
              chars[initial_chars] !== 8'h2D || chars[initial_chars+1] !== 8'h42 ||
              chars[initial_chars+2] !== 8'hFE)) begin
            errors = errors + 1;
            $display("FAIL enabled print output");
          end
        end else begin
          if (trap !== 1'b1 || unsupported !== 1'b1 || a_we !== 1'b0 ||
              char_count != initial_chars) begin
            errors = errors + 1;
            $display("FAIL disabled %s trap=%b unsupported=%b", label_text, trap, unsupported);
          end
        end
        // Completion is a held level: preserve status while req stays high.
        held_trap = trap;
        held_unsupported = unsupported;
        repeat (2) begin
          @(posedge clk); #1;
          if (done !== 1'b1 || trap !== held_trap || unsupported !== held_unsupported) begin
            errors = errors + 1;
            $display("FAIL unstable completion %s", label_text);
          end
        end
      end
      @(negedge clk);
      req = 1'b0;
      // A full idle cycle is required between level requests.
      repeat (2) @(posedge clk);
      #1;
      if (done !== 1'b0) begin
        errors = errors + 1;
        $display("FAIL completion did not clear %s", label_text);
      end
    end
  endtask

  initial begin
    repeat (3) @(posedge clk);
    @(negedge clk); rst = 1'b0;
    check_request(7'd40, 15'd0, EXPECT_MATH, "math *50 sqrt(0)");
    check_request(7'd52, 15'd10, EXPECT_PRINT, "print *64");
    check_request(7'd47, 15'd0, EXPECT_MEDIA, "media *57 floor(0)");
    if (!EXPECT_PRINT && print_finished !== 1'b1) begin
      errors = errors + 1;
      $display("FAIL disabled print flush readiness");
    end
    if (!EXPECT_MEDIA && (media_rd_req !== 1'b0 || media_wr_req !== 1'b0 ||
        volume_req !== 1'b0 || file_req !== 1'b0 || attach_pulse !== 1'b0 ||
        release_pulse !== 1'b0)) begin
      errors = errors + 1;
      $display("FAIL disabled media external outputs");
    end
    if (errors == 0)
      $display("SERVICE_PARAMETERS PASS math=%0d print=%0d media=%0d", EXPECT_MATH, EXPECT_PRINT, EXPECT_MEDIA);
    else
      $display("SERVICE_PARAMETERS FAIL errors=%0d", errors);
    $finish;
  end
endmodule
