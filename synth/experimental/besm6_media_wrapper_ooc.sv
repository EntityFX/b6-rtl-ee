// besm6_media_wrapper_ooc -- small SoC-facing media-only synthesis block.
//
// Built with -DBESM6_MEDIA_ONLY.  It instantiates the real
// besm6_xc_wrapper (dispatcher + wrapper FSM) and the real besm6_media
// service.  Print is tied off.  The measurement includes the service
// boundary, the media FSM and its external catalog/memory ports, but not the
// CPU, the rest of the SoC, or print.
//
// This is a block-level measurement/elaboration harness for
// synth/experimental/flow_opt.ps1 -Block wrapper_media.  It is not a board
// top and makes no fit, timing, or bitstream claim.
`ifndef BESM6_MEDIA_WRAPPER_OOC_SV
`define BESM6_MEDIA_WRAPPER_OOC_SV

module besm6_media_wrapper_ooc (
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

  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,

  input  logic        media_config_we_i,
  input  logic [5:0]  media_unit_i,
  input  logic [47:0] media_tape_id_i,
  input  logic        media_present_i,
  input  logic        media_writable_i,

  input  logic        volume_query_ack_i,
  input  logic [47:0] volume_query_id_i,
  input  logic        volume_query_present_i,
  input  logic        volume_query_writable_i,

  input  logic        file_ack_i,
  input  logic [28:0] file_offset_i,
  input  logic [5:0]  file_error_i,
  input  logic [1:0]  file_slot_i,
  input  logic        file_slot_valid_i,
  input  logic [8:0]  file_slot_zones_i,

  input  logic        media_mem_rd_ready_i,
  input  logic [47:0] media_mem_rd_rdata_i,
  input  logic        media_mem_rd_error_i,
  input  logic        media_mem_wr_ready_i,
  input  logic        media_mem_wr_error_i,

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

  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,

  output logic        volume_query_req_o,
  output logic [1:0]  volume_query_index_o,
  output logic        file_req_o,
  output logic [1:0]  file_op_o,
  output logic [47:0] file_disc_o,
  output logic [47:0] file_name_o,
  output logic [5:0]  file_unit_o,
  output logic [28:0] file_index_o,
  output logic [13:0] file_zones_o,
  output logic        file_write_o,

  output logic        media_mem_rd_req_o,
  output logic [20:0] media_mem_rd_addr_o,
  output logic        media_mem_wr_req_o,
  output logic [20:0] media_mem_wr_addr_o,
  output logic [47:0] media_mem_wr_wdata_o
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
    .mem_req_o(mem_req_o),
    .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o),
    .mem_wdata_o(mem_wdata_o),
    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i),
    .volume_query_req_o(volume_query_req_o),
    .volume_query_index_o(volume_query_index_o),
    .volume_query_ack_i(volume_query_ack_i),
    .volume_query_id_i(volume_query_id_i),
    .volume_query_present_i(volume_query_present_i),
    .volume_query_writable_i(volume_query_writable_i),
    .file_req_o(file_req_o),
    .file_op_o(file_op_o),
    .file_disc_o(file_disc_o),
    .file_name_o(file_name_o),
    .file_unit_o(file_unit_o),
    .file_index_o(file_index_o),
    .file_zones_o(file_zones_o),
    .file_write_o(file_write_o),
    .file_ack_i(file_ack_i),
    .file_offset_i(file_offset_i),
    .file_error_i(file_error_i),
    .file_slot_i(file_slot_i),
    .file_slot_valid_i(file_slot_valid_i),
    .file_slot_zones_i(file_slot_zones_i),
    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i),
    .mmio_ready_i(1'b1),
    .mmio_rdata_i(48'd0),
    .mmio_error_i(1'b1)
  );

endmodule

`endif  // BESM6_MEDIA_WRAPPER_OOC_SV
