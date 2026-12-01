// besm6_media_mem_sim - simulation-only backing store for besm6_media.
//
// This module is NOT part of the synthesizable media path.  It provides the
// external 48-bit word memory that besm6_media addresses through its clean
// single-outstanding read/write port, the external VOLUME_SLOTS-slot volume
// catalog used by E57 ASSIGN, the historical simulation preload
// (+DRUM0/+DRUM1/+DRUM14/+DRUM16/+DRUM17/+DISK) and the device-side poke/peek
// port used by the standalone media testbench.
//
// Address map (matches besm6_media, all addresses are word addresses):
//   addr = 32768 * drum_unit + word                   drums 0..23
//                                                     0..786431
//   addr = 0xC0000 + 294912 * slot + 1024*zone + word disk volume slots
//                                                     0..VOLUME_SLOTS-1
//   addr = 0xC0000 + 294912*VOLUME_SLOTS + 1024*zone + word
//                                                     independent physIo clone
// Default VOLUME_SLOTS=3 gives 24*32768 + 4*288*1024 = 1,966,080 words and the
// historical 21-bit map.  Increasing VOLUME_SLOTS also requires MEDIA_ADDR_W >=
// $clog2(24*32768 + (VOLUME_SLOTS+1)*288*1024).  The physIo clone base moves
// with VOLUME_SLOTS.  The physIo clone is an independent writable copy of the
// bootstrap disk (slot 0); the environment initialises it from that image at
// time zero.
//
// Volume catalog (combinational, same-cycle as the service read port):
//   volume_query_index_i selects a catalog slot; out-of-range indexes report
//   absent.  volume_query_ack_o follows volume_query_req_i.  Catalog id /
//   present / writable are set by the simulation preload below.  Slots beyond
//   2 must be configured hierarchically (as the extra-slot testbench does) or
//   by extending the preload plusargs.
//   An absent slot (present=0) is also the pool from which besm6_media copies
//   a private writable/read-only ASSIGN image.  It never overwrites a present
//   catalog image.  A writable FILE_OPEN or SCRATCH_OPEN nomination must name
//   an otherwise unowned slot; the RTL enforces that ownership contract.
//
// Simulation plusargs:
//   +DRUM0/+DRUM1/+DRUM14/+DRUM16/+DRUM17=<hex>  drum image preloads
//   +DISK=<hex>          load disk slot 0 and copy the same image to physio_mem
//   +DISK_RW=%d          slot-0 write permission (default 1)
//   +TAPE_ID=%h          slot-0 catalog id when +DISK is used (default 0)
//   +VOLUME0/+VOLUME1/+VOLUME2=<hex>
//                        load catalog slot N (present=1, writable=1, id=0)
//   +VOLUMEN_ID=%h       override slot-N catalog id
//   +VOLUMEN_RW=%d       override slot-N write permission
//   +VOLUMEN_PRESENT=%d  force slot-N present 0/1
// A slot is present by default only when an image was supplied for it; ID may
// be set without an image, and PRESENT may then force it present.  +VOLUME0
// does not touch physio_mem; only legacy +DISK initialises the physIo clone.
//
// The read path is combinational (ready = req, rdata valid in the same cycle);
// writes commit on the rising edge when req and ready are both high.  This is
// a functional model only: no DRAM cells, RAS/CAS, refresh or ECC.
`ifndef BESM6_MEDIA_MEM_SIM_SV
`define BESM6_MEDIA_MEM_SIM_SV

module besm6_media_mem_sim #(
  parameter int DRUM_BANKS = 24,
  parameter int DRUM_WORDS = 32768,
  parameter int DISK_ZONES = 288,
  parameter int DISK_WORDS = DISK_ZONES * 1024,
  parameter int VOLUME_SLOTS = 3,
  parameter int MEDIA_ADDR_W = 21
) (
  input  logic         clk,
  input  logic         rst,

  // Service-side media memory port (single outstanding request per direction).
  input  logic         rd_req_i,
  input  logic [MEDIA_ADDR_W-1:0] rd_addr_i,
  output logic         rd_ready_o,
  output logic [47:0]  rd_rdata_o,
  output logic         rd_error_o,

  input  logic         wr_req_i,
  input  logic [MEDIA_ADDR_W-1:0] wr_addr_i,
  input  logic [47:0]  wr_wdata_i,
  output logic         wr_ready_o,
  output logic         wr_error_o,

  // External volume catalog queried by besm6_media's E57 ASSIGN.  The query
  // is purely combinational (ack mirrors req), matching the service read port.
  input  logic         volume_query_req_i,
  input  logic [$clog2(VOLUME_SLOTS)-1:0] volume_query_index_i,
  output logic         volume_query_ack_o,
  output logic [47:0]  volume_query_id_o,
  output logic         volume_query_present_o,
  output logic         volume_query_writable_o,

  // External E57 file catalog.  This is a simulation model of the host-backed
  // TapeMountService file table; it never performs host file I/O.  File bytes
  // must already be present in the nominated dense volume slot.
  input  logic         file_req_i,
  input  logic [1:0]   file_op_i,
  input  logic [47:0]  file_disc_i,
  input  logic [47:0]  file_name_i,
  input  logic [5:0]   file_unit_i,
  input  logic [28:0]  file_index_i,
  input  logic [13:0]  file_zones_i,
  input  logic         file_write_i,
  output logic         file_ack_o,
  output logic [28:0]  file_offset_o,
  output logic [5:0]   file_error_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] file_slot_o,
  output logic         file_slot_valid_o,
  output logic [8:0]   file_slot_zones_o,
  input  logic         release_pulse_i,
  input  logic [47:0]  release_mask_i,
  input  logic         attach_pulse_i = 1'b0,
  input  logic [47:0]  attach_mask_i = 48'd0,

  // Simulation/device-side maintenance port.  Local per-image addressing:
  // sel 0=drum0, 1=drum1, 2=disk slot 0, 3=aux drum selected by
  // media_drum_unit_i.  sel 2 keeps the legacy slot-0 addressing used by older
  // testbenches (disk_mem[1536] is slot 0, word 1536).
  input  logic         media_we_i,
  input  logic [1:0]   media_sel_i,
  input  logic [5:0]   media_drum_unit_i,
  input  logic [18:0]  media_addr_i,
  input  logic [47:0]  media_wdata_i,
  output logic [47:0]  media_rdata_o
);

  localparam int DISK_SLOTS  = VOLUME_SLOTS;
  localparam int DRUM_TOTAL  = DRUM_BANKS * DRUM_WORDS;
  localparam int DISK_TOTAL  = DISK_SLOTS * DISK_WORDS;
  localparam int MEDIA_TOTAL = DRUM_TOTAL + DISK_TOTAL + DISK_WORDS;
  localparam logic [MEDIA_ADDR_W-1:0] DISK_BASE_ADDR = DRUM_TOTAL;
  localparam logic [MEDIA_ADDR_W-1:0] PHYSIO_BASE_ADDR = DRUM_TOTAL + DISK_TOTAL;

  logic [47:0] drum_mem [0:DRUM_TOTAL-1];
  // Flat VOLUME_SLOTS disk array: slot 0 word 1536 is still disk_mem[1536].
  logic [47:0] disk_mem [0:DISK_TOTAL-1];
  logic [47:0] physio_mem [0:DISK_WORDS-1];

  // Volume catalog state.  Initialised to zero by the preload block below.
  logic [47:0] catalog_ids      [0:DISK_SLOTS-1];
  logic        catalog_present  [0:DISK_SLOTS-1];
  logic        catalog_writable [0:DISK_SLOTS-1];

  logic [MEDIA_ADDR_W-1:0] rd_disk_addr;
  logic [MEDIA_ADDR_W-1:0] wr_disk_addr;
  logic [MEDIA_ADDR_W-1:0] rd_physio_addr, wr_physio_addr;

  assign rd_disk_addr = rd_addr_i - DISK_BASE_ADDR;
  assign wr_disk_addr = wr_addr_i - DISK_BASE_ADDR;
  assign rd_physio_addr = rd_addr_i - PHYSIO_BASE_ADDR;
  assign wr_physio_addr = wr_addr_i - PHYSIO_BASE_ADDR;

  // -- external volume catalog ------------------------------------------------
  // A small combinational loop over the configured slot count keeps the
  // catalog parameterized without a wide hand-written mux.
  integer cat_i;
  always_comb begin
    volume_query_id_o      = 48'd0;
    volume_query_present_o = 1'b0;
    volume_query_writable_o = 1'b0;
    for (cat_i = 0; cat_i < VOLUME_SLOTS; cat_i = cat_i + 1) begin
      if (volume_query_index_i == cat_i) begin
        volume_query_id_o       = catalog_ids[cat_i];
        volume_query_present_o  = catalog_present[cat_i];
        volume_query_writable_o = catalog_writable[cat_i];
      end
    end
  end
  assign volume_query_ack_o = volume_query_req_i;

  // -- external E57 file catalog ---------------------------------------------
  // Directed simulation fixture.  A real board adapter must provide the same
  // handshake and materialize file/scratch bytes in the nominated dense slot.
  logic        file_catalog_enable;
  logic [47:0] file_match_disc;
  logic [47:0] file_match_name;
  logic [28:0] file_match_index;
  logic [1:0]  file_slot;
  logic [8:0]  file_zones;
  logic [31:0] file_busy_mask;
  logic [31:0] file_busy_q;
  logic        file_unit_in_bank;
  logic [4:0]  file_unit_idx;

  assign file_unit_in_bank = (file_unit_i >= 6'd24) && (file_unit_i <= 6'd55);
  assign file_unit_idx = file_unit_i[4:0] - 6'd24;

  always_comb begin
    file_ack_o        = 1'b0;
    file_offset_o     = 29'd0;
    file_error_o      = 6'd0;
    file_slot_o       = '0;
    file_slot_valid_o = 1'b0;
    file_slot_zones_o = 9'd288;
    if (file_req_i && file_catalog_enable) begin
      file_ack_o = 1'b1;
      case (file_op_i)
        2'd0: begin // SEARCH
          if ((file_disc_i == file_match_disc) &&
              (file_write_i || (file_name_i == file_match_name)))
            file_offset_o = file_match_index;
        end
        2'd1: begin // OPEN
          if (!file_unit_in_bank || file_index_i != file_match_index)
            file_error_o = 6'd8;
          else if (file_busy_q[file_unit_idx])
            file_error_o = 6'd16;
          else begin
            file_slot_o       = file_slot;
            file_slot_valid_o = (file_slot < VOLUME_SLOTS);
            file_slot_zones_o = file_zones;
          end
        end
        2'd2: begin // SCRATCH
          if (!file_unit_in_bank)
            file_error_o = 6'd8;
          else if (file_busy_q[file_unit_idx])
            file_error_o = 6'd16;
          else begin
            file_slot_o       = file_slot;
            file_slot_valid_o = (file_slot < VOLUME_SLOTS);
            file_slot_zones_o = (file_zones_i == 0) ? 9'd1 : file_zones_i;
          end
        end
        default: file_error_o = 6'd8;
      endcase
    end
  end

  integer file_rel_i;
  always_ff @(posedge clk) begin
    if (rst)
      file_busy_q <= file_busy_mask;
    else begin
      if (release_pulse_i)
        for (file_rel_i = 0; file_rel_i < 32; file_rel_i = file_rel_i + 1)
          if (release_mask_i[47 - file_rel_i])
            file_busy_q[file_rel_i] <= 1'b0;
      if (attach_pulse_i)
        for (file_rel_i = 0; file_rel_i < 32; file_rel_i = file_rel_i + 1)
          if (attach_mask_i[47 - file_rel_i])
            file_busy_q[file_rel_i] <= 1'b1;
      if (file_req_i && file_ack_o && (file_op_i != 2'd0) &&
          (file_error_o == 6'd0) && file_slot_valid_o)
        file_busy_q[file_unit_idx] <= 1'b1;
    end
  end

  // -- service-side read port -------------------------------------------------
  localparam int DRUM_IDX_W = $clog2(DRUM_TOTAL);
  localparam int DISK_IDX_W = $clog2(DISK_TOTAL);
  localparam int PHYS_IDX_W = $clog2(DISK_WORDS);

  assign rd_ready_o = rd_req_i;
  assign rd_error_o = rd_req_i && (rd_addr_i >= MEDIA_TOTAL);
  // Continuous assigns keep Icarus from expanding the large unpacked arrays in
  // an always_comb process.
  assign rd_rdata_o = (rd_addr_i >= MEDIA_TOTAL) ? 48'd0 :
                      (rd_addr_i < DISK_BASE_ADDR)
                          ? drum_mem[rd_addr_i[DRUM_IDX_W-1:0]]
                           : (rd_addr_i < PHYSIO_BASE_ADDR)
                               ? disk_mem[rd_disk_addr[DISK_IDX_W-1:0]]
                               : physio_mem[rd_physio_addr[PHYS_IDX_W-1:0]];

  // -- service-side write port ------------------------------------------------
  assign wr_ready_o = wr_req_i;
  assign wr_error_o = wr_req_i && (wr_addr_i >= MEDIA_TOTAL);

  always_ff @(posedge clk) begin
    if (wr_req_i && wr_ready_o && !wr_error_o) begin
      if (wr_addr_i < DISK_BASE_ADDR)
        drum_mem[wr_addr_i[DRUM_IDX_W-1:0]] <= wr_wdata_i;
      else if (wr_addr_i < PHYSIO_BASE_ADDR)
        disk_mem[wr_disk_addr[DISK_IDX_W-1:0]] <= wr_wdata_i;
      else
        physio_mem[wr_physio_addr[PHYS_IDX_W-1:0]] <= wr_wdata_i;
    end
  end

  // -- device-side maintenance port ------------------------------------------
  logic [4:0] media_drum_bank;
  logic       media_drum_ok;

  always_comb begin
    media_drum_bank = 5'd0;
    media_drum_ok   = 1'b0;
    if (media_drum_unit_i == 6'd16) begin
      media_drum_bank = 5'd16;
      media_drum_ok   = 1'b1;
    end else if (media_drum_unit_i == 6'd17) begin
      media_drum_bank = 5'd17;
      media_drum_ok   = 1'b1;
    end
  end

  wire drum_port_in_range = (media_addr_i < DRUM_WORDS);
  wire disk_port_in_range = (media_addr_i < DISK_WORDS);

  assign media_rdata_o =
      (media_sel_i == 2'd0) ? (drum_port_in_range
                               ? drum_mem[media_addr_i[14:0]] : 48'd0) :
      (media_sel_i == 2'd1) ? (drum_port_in_range
                               ? drum_mem[DRUM_WORDS + media_addr_i[14:0]]
                               : 48'd0) :
      (media_sel_i == 2'd2) ? (disk_port_in_range
                               ? disk_mem[media_addr_i] : 48'd0) :
      (media_drum_ok && drum_port_in_range)
                              ? drum_mem[media_drum_bank*DRUM_WORDS +
                                         media_addr_i[14:0]] : 48'd0;

  always_ff @(posedge clk) begin
    if (media_we_i) begin
      case (media_sel_i)
        2'd0: if (drum_port_in_range)
                drum_mem[media_addr_i[14:0]] <= media_wdata_i;
        2'd1: if (drum_port_in_range)
                drum_mem[DRUM_WORDS + media_addr_i[14:0]] <= media_wdata_i;
        2'd2: if (disk_port_in_range)
                disk_mem[media_addr_i] <= media_wdata_i;
        2'd3: if (media_drum_ok && drum_port_in_range)
                drum_mem[media_drum_bank*DRUM_WORDS +
                         media_addr_i[14:0]] <= media_wdata_i;
        default: ; // no image selected: ignored by the maintenance port
      endcase
    end
  end

  // -- simulation-only image preload -----------------------------------------
  integer init_i;
  logic [7:0] init_slot;
  logic [8*256-1:0] media_file;
  logic [47:0] plus_word;
  integer plus_int;
  integer file_slot_arg;
  integer file_zones_arg;

  // $readmemh treats @address values as absolute array indices even when a
  // start/finish range is supplied.  Volume images are normally written with
  // addresses starting at zero for their own slot, so detect the first @value:
  // relative images are staged and copied to the slot base; images already
  // encoded at the absolute slot base are read straight into disk_mem.
  logic [47:0] load_mem [0:DISK_WORDS-1];

  function automatic bit image_is_slot_absolute(
      input logic [8*256-1:0] path);
    integer fd;
    integer c;
    integer addr;
    integer any_addr;
    bit     done;
    image_is_slot_absolute = 1'b0;
    fd = $fopen(path, "r");
    if (fd == 0) return 1'b0;
    done = 1'b0;
    c = $fgetc(fd);
    while (c >= 0 && !done) begin
      if (c == 8'h40) begin // '@'
        addr = 0;
        any_addr = 0;
        c = $fgetc(fd);
        while (c >= 0) begin
          if (c >= 8'h30 && c <= 8'h39) begin
            addr = addr*16 + (c - 8'h30);
            any_addr = 1;
            c = $fgetc(fd);
          end else if (c >= 8'h41 && c <= 8'h46) begin
            addr = addr*16 + (c - 8'h41 + 10);
            any_addr = 1;
            c = $fgetc(fd);
          end else if (c >= 8'h61 && c <= 8'h66) begin
            addr = addr*16 + (c - 8'h61 + 10);
            any_addr = 1;
            c = $fgetc(fd);
          end else begin
            c = -2; // leave the digit loop
          end
        end
        if (any_addr) begin
          image_is_slot_absolute = (addr >= DISK_WORDS);
          done = 1'b1;
        end else begin
          c = $fgetc(fd);
        end
      end else begin
        c = $fgetc(fd);
      end
    end
    $fclose(fd);
    return image_is_slot_absolute;
  endfunction

  task automatic load_volume_image(input logic [8*256-1:0] path,
                                   input integer slot);
    integer k;
    if (image_is_slot_absolute(path)) begin
      $readmemh(path, disk_mem, slot*DISK_WORDS,
                (slot+1)*DISK_WORDS - 1);
    end else begin
      for (k = 0; k < DISK_WORDS; k = k + 1)
        load_mem[k] = 48'd0;
      $readmemh(path, load_mem);
      for (k = 0; k < DISK_WORDS; k = k + 1)
        disk_mem[slot*DISK_WORDS + k] = load_mem[k];
    end
  endtask

  initial begin
    // Flat power-on initialisation.  The large service memories are cleared in
    // one simple loop each; the catalog is tiny.
    for (init_i = 0; init_i < DRUM_TOTAL; init_i = init_i + 1)
      drum_mem[init_i] = 48'd0;
    for (init_i = 0; init_i < DISK_TOTAL; init_i = init_i + 1)
      disk_mem[init_i] = 48'd0;
    for (init_i = 0; init_i < DISK_WORDS; init_i = init_i + 1)
      physio_mem[init_i] = 48'd0;
    for (init_slot = 0; init_slot < DISK_SLOTS; init_slot = init_slot + 1) begin
      catalog_ids[init_slot]      = 48'd0;
      catalog_present[init_slot]  = 1'b0;
      catalog_writable[init_slot] = 1'b0;
    end
    file_catalog_enable = $test$plusargs("FILE_CATALOG");
    file_match_disc     = 48'hB2F8E1B00000;
    file_match_name     = 48'd0;
    file_match_index    = 29'd1;
    file_slot           = 2'd1;
    file_zones          = 9'd2;
    file_busy_mask      = 32'd0;
    if ($value$plusargs("FILE_DISC=%h", plus_word))
      file_match_disc = plus_word;
    if ($value$plusargs("FILE_NAME=%h", plus_word))
      file_match_name = plus_word;
    if ($value$plusargs("FILE_INDEX=%d", plus_int))
      file_match_index = plus_int[28:0];
    if ($value$plusargs("FILE_BUSY_MASK=%h", plus_word))
      file_busy_mask = plus_word[31:0];
    if ($value$plusargs("FILE_SLOT=%d", file_slot_arg))
      file_slot = file_slot_arg[1:0];
    if ($value$plusargs("FILE_ZONES=%d", file_zones_arg))
      file_zones = file_zones_arg[8:0];

    // Historical drum images.
    if ($value$plusargs("DRUM0=%s", media_file))
      $readmemh(media_file, drum_mem, 0, DRUM_WORDS-1);
    if ($value$plusargs("DRUM1=%s", media_file))
      $readmemh(media_file, drum_mem, DRUM_WORDS, 2*DRUM_WORDS-1);
    if ($value$plusargs("DRUM14=%s", media_file))
      $readmemh(media_file, drum_mem, 14*DRUM_WORDS, 15*DRUM_WORDS-1);
    if ($value$plusargs("DRUM16=%s", media_file))
      $readmemh(media_file, drum_mem, 16*DRUM_WORDS, 17*DRUM_WORDS-1);
    if ($value$plusargs("DRUM17=%s", media_file))
      $readmemh(media_file, drum_mem, 17*DRUM_WORDS, 18*DRUM_WORDS-1);

    // Legacy bootstrap disk: slot 0 plus the independent physIo clone.
    if ($value$plusargs("DISK=%s", media_file)) begin
      load_volume_image(media_file, 0);
      $readmemh(media_file, physio_mem);
      catalog_present[0]  = 1'b1;
      catalog_writable[0] = 1'b1;
      catalog_ids[0]      = 48'd0;
      if ($value$plusargs("TAPE_ID=%h", plus_word))
        catalog_ids[0] = plus_word;
      if ($value$plusargs("DISK_RW=%d", plus_int))
        catalog_writable[0] = (plus_int != 0);
    end

    // Independent catalog slots.  +VOLUME0 may also load slot 0, but unlike
    // +DISK it never touches physio_mem.
    if ($value$plusargs("VOLUME0=%s", media_file)) begin
      load_volume_image(media_file, 0);
      catalog_present[0]  = 1'b1;
      catalog_writable[0] = 1'b1;
      catalog_ids[0]      = 48'd0;
    end
    if ($value$plusargs("VOLUME0_ID=%h", plus_word))
      catalog_ids[0] = plus_word;
    if ($value$plusargs("VOLUME0_RW=%d", plus_int))
      catalog_writable[0] = (plus_int != 0);
    if ($value$plusargs("VOLUME0_PRESENT=%d", plus_int))
      catalog_present[0] = (plus_int != 0);

    if ($value$plusargs("VOLUME1=%s", media_file)) begin
      load_volume_image(media_file, 1);
      catalog_present[1]  = 1'b1;
      catalog_writable[1] = 1'b1;
      catalog_ids[1]      = 48'd0;
    end
    if ($value$plusargs("VOLUME1_ID=%h", plus_word))
      catalog_ids[1] = plus_word;
    if ($value$plusargs("VOLUME1_RW=%d", plus_int))
      catalog_writable[1] = (plus_int != 0);
    if ($value$plusargs("VOLUME1_PRESENT=%d", plus_int))
      catalog_present[1] = (plus_int != 0);

    if ($value$plusargs("VOLUME2=%s", media_file)) begin
      load_volume_image(media_file, 2);
      catalog_present[2]  = 1'b1;
      catalog_writable[2] = 1'b1;
      catalog_ids[2]      = 48'd0;
    end
    if ($value$plusargs("VOLUME2_ID=%h", plus_word))
      catalog_ids[2] = plus_word;
    if ($value$plusargs("VOLUME2_RW=%d", plus_int))
      catalog_writable[2] = (plus_int != 0);
    if ($value$plusargs("VOLUME2_PRESENT=%d", plus_int))
      catalog_present[2] = (plus_int != 0);
  end

endmodule

`endif  // BESM6_MEDIA_MEM_SIM_SV
