// tb_besm6_boot_copy -- bootstrap ROM -> service-bus RAM copy test.
//
// Instantiates besm6_boot_rom + besm6_boot_copy and a one-cycle service memory
// model.  Checks all 21 words, untouched neighbours, done/error/busy state, and
// runs both immediate-ready and one-cycle-backpressure modes (+DELAY=0/1).
`ifndef TB_BESM6_BOOT_COPY_SV
`define TB_BESM6_BOOT_COPY_SV

module tb_besm6_boot_copy;
  logic clk = 1'b0;
  logic rst = 1'b1;

  logic        start_i;
  logic        busy_o;
  logic        done_o;
  logic        error_o;

  logic        copy_start_o;
  logic        copy_busy_i;
  logic        copy_done_i;
  logic        copy_valid_i;
  logic [14:0] copy_addr_i;
  logic [47:0] copy_wdata_i;
  logic        copy_ready_o;

  logic        service_req_o;
  logic        service_write_o;
  logic [23:0] service_addr_o;
  logic [47:0] service_wdata_o;
  logic [5:0]  service_be_o;
  logic [1:0]  service_size_o;
  logic        service_ready_i;
  logic [47:0] service_rdata_i;
  logic        service_error_i;

  logic [47:0] mem [0:32767];
  logic [47:0] ref_data;
  logic        ref_hit;
  logic [14:0] ref_addr;

  logic        service_ready_q;
  integer      delay_arg;
  integer      delay_count;
  integer      writes;
  integer      cycles;
  integer      errors;
  integer      i;

  always #5 clk = ~clk;

  // Reference view of the same constant ROM image.
  besm6_boot_rom u_ref (
    .clk(clk),
    .rst(rst),
    .rd_req_i(1'b0),
    .rd_addr_i(15'd0),
    .rd_ready_o(),
    .rd_rdata_o(),
    .rd_hit_o(),
    .reset_k_o(),
    .reset_h_o(),
    .ov_addr_i(ref_addr),
    .ov_rdata_o(ref_data),
    .ov_hit_o(ref_hit),
    .copy_start_i(1'b0),
    .copy_busy_o(),
    .copy_done_o(),
    .copy_valid_o(),
    .copy_addr_o(),
    .copy_wdata_o(),
    .copy_ready_i(1'b0)
  );

  besm6_boot_rom u_rom (
    .clk(clk),
    .rst(rst),
    .rd_req_i(1'b0),
    .rd_addr_i(15'd0),
    .rd_ready_o(),
    .rd_rdata_o(),
    .rd_hit_o(),
    .reset_k_o(),
    .reset_h_o(),
    .ov_addr_i(ref_addr),
    .ov_rdata_o(),
    .ov_hit_o(),
    .copy_start_i(copy_start_o),
    .copy_busy_o(copy_busy_i),
    .copy_done_o(copy_done_i),
    .copy_valid_o(copy_valid_i),
    .copy_addr_o(copy_addr_i),
    .copy_wdata_o(copy_wdata_i),
    .copy_ready_i(copy_ready_o)
  );

  besm6_boot_copy dut (
    .clk(clk),
    .rst(rst),
    .clear_i(1'b0),
    .start_i(start_i),
    .busy_o(busy_o),
    .done_o(done_o),
    .error_o(error_o),
    .copy_start_o(copy_start_o),
    .copy_busy_i(copy_busy_i),
    .copy_done_i(copy_done_i),
    .copy_valid_i(copy_valid_i),
    .copy_addr_i(copy_addr_i),
    .copy_wdata_i(copy_wdata_i),
    .copy_ready_o(copy_ready_o),
    .service_req_o(service_req_o),
    .service_write_o(service_write_o),
    .service_addr_o(service_addr_o),
    .service_wdata_o(service_wdata_o),
    .service_be_o(service_be_o),
    .service_size_o(service_size_o),
    .service_ready_i(service_ready_i),
    .service_rdata_i(service_rdata_i),
    .service_error_i(service_error_i)
  );

  assign service_rdata_i = 48'd0;
  assign service_error_i = 1'b0;

  // Optional one-or-more-cycle service backpressure.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      service_ready_q <= 1'b0;
      delay_count     <= 0;
    end else if (service_req_o && !service_ready_i) begin
      if (delay_count >= delay_arg) begin
        service_ready_q <= 1'b1;
        delay_count     <= 0;
      end else begin
        service_ready_q <= 1'b0;
        delay_count     <= delay_count + 1;
      end
    end else begin
      service_ready_q <= 1'b0;
      delay_count     <= 0;
    end
  end

  assign service_ready_i = service_ready_q;

  always_ff @(posedge clk) begin
    if (!rst && service_req_o && service_write_o && service_ready_i) begin
      mem[service_addr_o[14:0]] <= service_wdata_o;
      writes <= writes + 1;
    end
  end

  task automatic check_word(input logic [14:0] addr);
    begin
      ref_addr = addr;
      #1;
      if (!ref_hit) begin
        errors = errors + 1;
        $display("BOOT_COPY_ERROR no_ref_hit addr=%0o", addr);
      end else if (mem[addr] !== ref_data) begin
        errors = errors + 1;
        $display("BOOT_COPY_ERROR addr=%0o got=%h want=%h",
                 addr, mem[addr], ref_data);
      end
    end
  endtask

  initial begin
    for (i = 0; i < 32768; i = i + 1)
      mem[i] = 48'd0;

    if (!$value$plusargs("DELAY=%d", delay_arg))
      delay_arg = 0;

    start_i    = 1'b0;
    ref_addr   = 15'd0;
    writes     = 0;
    cycles     = 0;
    errors     = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    start_i = 1'b1;
    @(negedge clk);
    start_i = 1'b0;

    wait (done_o || error_o || (cycles > 2000));

    check_word(15'd1032);
    for (i = 0; i < 12; i = i + 1)
      check_word(15'd1032 + i[14:0]);
    for (i = 0; i < 9; i = i + 1)
      check_word(15'd1536 + i[14:0]);

    if (mem[15'd1031] !== 48'd0 || mem[15'd1044] !== 48'd0 ||
        mem[15'd1535] !== 48'd0 || mem[15'd1545] !== 48'd0) begin
      errors = errors + 1;
      $display("BOOT_COPY_ERROR neighbour clobber");
    end

    if (writes !== 21) begin
      errors = errors + 1;
      $display("BOOT_COPY_ERROR writes=%0d want=21", writes);
    end
    if (error_o || busy_o || !done_o) begin
      errors = errors + 1;
      $display("BOOT_COPY_ERROR terminal busy=%b done=%b error=%b",
               busy_o, done_o, error_o);
    end

    if (errors == 0)
      $display("TB_BESM6_BOOT_COPY PASS delay=%0d words=21 cycles=%0d",
               delay_arg, cycles);
    else
      $display("TB_BESM6_BOOT_COPY FAIL delay=%0d errors=%0d writes=%0d cycles=%0d",
               delay_arg, errors, writes, cycles);
    $finish;
  end

  always @(posedge clk) begin
    if (!rst)
      cycles = cycles + 1;
  end
endmodule

`endif  // TB_BESM6_BOOT_COPY_SV
