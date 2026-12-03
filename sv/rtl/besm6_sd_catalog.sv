// besm6_sd_catalog - static volume/file catalog for the A200T SD media store.
//
// The synthesizable media path has no host file system.  This block provides
// the E57 ASSIGN volume catalog from compile-time parameters and honestly
// reports that no FILE_SEARCH/FILE_OPEN entries are available.  A board image
// builder may change the parameters when the tape/disk layout is fixed.
//
// Volume slots 0..2 correspond to the three dense 288-zone images in
// besm6_media's address map.  Slot 0 is the bootstrap disk (present and
// writable by default); slots 1 and 2 are absent unless configured.
`ifndef BESM6_SD_CATALOG_SV
`define BESM6_SD_CATALOG_SV

module besm6_sd_catalog #(
  parameter int VOLUME_SLOTS = 3,
  parameter logic [47:0] VOL0_ID = 48'd0,
  parameter logic [47:0] VOL1_ID = 48'd0,
  parameter logic [47:0] VOL2_ID = 48'd0,
  parameter bit VOL0_PRESENT  = 1'b1,
  parameter bit VOL1_PRESENT  = 1'b0,
  parameter bit VOL2_PRESENT  = 1'b0,
  parameter bit VOL0_WRITABLE = 1'b1,
  parameter bit VOL1_WRITABLE = 1'b0,
  parameter bit VOL2_WRITABLE = 1'b0
) (
  // E57 ASSIGN catalog query.  One-cycle combinational acknowledge.
  input  logic        volume_query_req_i,
  input  logic [$clog2(VOLUME_SLOTS)-1:0] volume_query_index_i,
  output logic        volume_query_ack_o,
  output logic [47:0] volume_query_id_o,
  output logic        volume_query_present_o,
  output logic        volume_query_writable_o,

  // E57 0o77777 file catalog.  The synthesizable image has no directory
  // service: SEARCH returns "not found" (offset 0) and OPEN/SCRATCH returns
  // error 8 (no access).  This is an explicit refusal, never a fake mount.
  input  logic        file_req_i,
  input  logic [1:0]  file_op_i,
  input  logic [47:0] file_disc_i,
  input  logic [47:0] file_name_i,
  input  logic [5:0]  file_unit_i,
  input  logic [28:0] file_index_i,
  input  logic [13:0] file_zones_i,
  input  logic        file_write_i,
  output logic        file_ack_o,
  output logic [28:0] file_offset_o,
  output logic [5:0]  file_error_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] file_slot_o,
  output logic        file_slot_valid_o,
  output logic [8:0]  file_slot_zones_o,
  input  logic        release_pulse_i,
  input  logic [47:0] release_mask_i,
  input  logic        attach_pulse_i,
  input  logic [47:0] attach_mask_i
);
  always_comb begin
    volume_query_ack_o      = volume_query_req_i;
    volume_query_id_o       = 48'd0;
    volume_query_present_o  = 1'b0;
    volume_query_writable_o = 1'b0;
    if (volume_query_index_i == 0) begin
      volume_query_id_o       = VOL0_ID;
      volume_query_present_o  = VOL0_PRESENT;
      volume_query_writable_o = VOL0_WRITABLE;
    end else if (VOLUME_SLOTS > 1 && volume_query_index_i == 1) begin
      volume_query_id_o       = VOL1_ID;
      volume_query_present_o  = VOL1_PRESENT;
      volume_query_writable_o = VOL1_WRITABLE;
    end else if (VOLUME_SLOTS > 2 && volume_query_index_i == 2) begin
      volume_query_id_o       = VOL2_ID;
      volume_query_present_o  = VOL2_PRESENT;
      volume_query_writable_o = VOL2_WRITABLE;
    end
  end

  always_comb begin
    file_ack_o        = file_req_i;
    file_offset_o     = 29'd0;
    file_error_o      = (file_op_i == 2'd0) ? 6'd0 : 6'd8;
    file_slot_o       = '0;
    file_slot_valid_o = 1'b0;
    file_slot_zones_o = 9'd288;
  end

  // release_pulse_i / attach_pulse_i are accepted but have no state in this
  // static catalog.  Keeping the ports explicit preserves the media contract.
  logic unused_ok;
  assign unused_ok = release_pulse_i | attach_pulse_i | (|release_mask_i) |
                     (|attach_mask_i) | (|file_disc_i) | (|file_name_i) |
                     (|file_unit_i) | (|file_index_i) | (|file_zones_i) |
                     file_write_i;

endmodule

`endif  // BESM6_SD_CATALOG_SV
