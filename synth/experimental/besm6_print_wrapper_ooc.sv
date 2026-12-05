// besm6_print_wrapper_ooc -- small SoC-facing print-only synthesis block.
//
// Built with -DBESM6_PRINT_ONLY.  It instantiates the real
// besm6_xc_wrapper (dispatcher + wrapper FSM) and the real besm6_print
// service, so the measurement includes the service boundary and the print
// logic but not the CPU, the rest of the SoC, or media.
//
// This is a block-level measurement/elaboration harness for
// synth/experimental/flow_opt.ps1 -Block wrapper_print.  It is not a board
// top and makes no fit, timing, or bitstream claim.
`ifndef BESM6_PRINT_WRAPPER_OOC_SV
`define BESM6_PRINT_WRAPPER_OOC_SV

module besm6_print_wrapper_ooc (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  input  logic        profile_hosted_i = 1'b1,
  input  logic        req_i,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [14:0] m14_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [224:0] m_flat_i,

  input  logic        print_deferred_i = 1'b0,
  input  logic        print_finish_now_i = 1'b0,

  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,

  output logic        busy_o,
  output logic        done_o,
  output logic [47:0] a_o,
  output logic        a_we_o,
  output logic [5:0]  r_o,
  output logic        r_we_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic [7:0]  char_o,
  output logic        char_we_o,
  output logic        print_finished_o,

  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o
);

  besm6_xc_wrapper u_wrap (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .profile_hosted_i(profile_hosted_i),
    .req_i(req_i),
    .opcode_i(opcode_i),
    .ea_i(ea_i),
    .m14_i(m14_i),
    .a_i(a_i),
    .r_i(r_i),
    .m_flat_i(m_flat_i),
    .print_deferred_i(print_deferred_i),
    .print_finish_now_i(print_finish_now_i),
    .mem_rdata_i(mem_rdata_i),
    .mem_ready_i(mem_ready_i),
    .busy_o(busy_o),
    .done_o(done_o),
    .a_o(a_o),
    .a_we_o(a_we_o),
    .r_o(r_o),
    .r_we_o(r_we_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .char_o(char_o),
    .char_we_o(char_we_o),
    .print_finished_o(print_finished_o),
    .mem_req_o(mem_req_o),
    .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o),
    .mem_wdata_o(mem_wdata_o),
    // Media is tied off by BESM6_PRINT_ONLY.  Drive the device-side inputs
    // benignly so the instance has no floating ports.
    .media_config_we_i(1'b0),
    .media_unit_i(6'd24),
    .media_tape_id_i(48'd0),
    .media_present_i(1'b0),
    .media_writable_i(1'b0),
    .volume_query_ack_i(1'b0),
    .volume_query_id_i(48'd0),
    .volume_query_present_i(1'b0),
    .volume_query_writable_i(1'b0),
    .file_ack_i(1'b0),
    .file_offset_i(29'd0),
    .file_error_i(6'd0),
    .file_slot_i(2'd0),
    .file_slot_valid_i(1'b0),
    .file_slot_zones_i(9'd288),
    .media_mem_rd_ready_i(1'b1),
    .media_mem_rd_rdata_i(48'd0),
    .media_mem_rd_error_i(1'b0),
    .media_mem_wr_ready_i(1'b1),
    .media_mem_wr_error_i(1'b0),
    .mmio_ready_i(1'b1),
    .mmio_rdata_i(48'd0),
    .mmio_error_i(1'b1)
  );

endmodule

`endif  // BESM6_PRINT_WRAPPER_OOC_SV
