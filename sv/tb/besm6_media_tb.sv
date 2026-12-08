// Standalone testbench for the external besm6_media service block.
//
// It connects only the common service bus, a simple 32Kx48 RAM, the external
// media-memory port and the simulation backing store
// (besm6_media_mem_sim.sv).  No CPU/core/extracode dispatcher is instantiated:
// this checks the external wrapper in isolation.
//
// The media attachment config is loaded through plusargs by the
// simulation-only `BESM6_SIM_PRELOAD` block, and the image words are loaded
// by the simulation memory model, so the compile command must define the
// macro:
//   iverilog -g2012 -DBESM6_SIM_PRELOAD -s besm6_media_tb \
//     sv/rtl/services/besm6_media.sv sv/tb/besm6_ram.sv \
//     sv/tb/besm6_media_mem_sim.sv sv/tb/besm6_media_tb.sv
// Media plusargs:
//   +DRUM0=<hex> +DRUM1=<hex> +DRUM16=<hex> +DRUM17=<hex> +DISK=<hex>
//   +VOLUME0=<hex> +VOLUME1=<hex> +VOLUME2=<hex> (dynamic catalog slots)
//   +VOLUME<n>_ID=<hex> +VOLUME<n>_RW=0|1 +VOLUME<n>_PRESENT=0|1
//   +DISK_UNIT=24 +MAP_DRUM=17 +TAPE_ID=<hex> +DISK_RW=0|1
//   file catalog: +FILE_DISC=<hex> +FILE_NAME=<hex> +FILE_INDEX=<dec>
//                 +FILE_BUSY_MASK=<hex> (32 bits, unit 24 is bit 0)
//
// The disk fixture is the full dense 288-zone image (294912 words); drum
// fixtures are the full 32768-word controller images.  This is what the
// Dhrystone/MONSYS boot path needs: *70 unit 17 with physIo and sectIo is
// routed through the C# MapDrumToDisk(17, 24) policy to disk zone
// tract + (17 - 17) * 32, sector selected.
//
// Covered:
//   *71  terminal output "HI" on char_o/char_we_o and explicit refusals
//   *70  drum 0/1/16/17 read/write, control word from A and from memory,
//        physIo drum 17+ -> disk 24 (full and sector), disk zone 287 (288-zone
//        dense geometry), disk read/write (unit 24), refusals for units,
//        zones and hosted disk seek no-op
//   *57  ASSIGN (unit from M[13]=M15 octal)/FIND/VOLUME_OPEN/RELEASE and
//        explicit refusals, including M[13]=23/56 unit refusals.  Disk units
//        24..55 are modelled; units 40..55 have directed ASSIGN/E70 checks.
//   *57  0o77777 FILE_SEARCH/FILE_OPEN/SCRATCH_OPEN against a simulation-only
//        external file catalog: search success and 16/8 error replies, open
//        success and 8/16 error replies, scratch success and busy trap, plus
//        a missing-catalog watchdog trap; release/change-status refusals
//   dynamic volume catalog: ASSIGN by real volume id selects the backing disk
//        slot (BEMSH/MONSYS/read-only), missing ids trap, per-unit release,
//        and physIo keeps its own clone after a dynamic disk switch
//   writable ASSIGN policy: every writable mount copies the clean catalog
//        image into an independent absent dense slot; two writable mounts stay
//        isolated, read-only mounts share clean catalog slots, release returns
//        the private slot, and no-absent-slot/dirty-source are explicit traps
//   media port word poke/peek including the top of a 288-zone disk and a
//        32768-word aux drum
//
// This is a functional RTL check.  It is not synthesis, timing, OS boot or a
// historical controller qualification.
`timescale 1ns/1ps

module besm6_media_tb #(
  // Defaults preserve the historical 3-slot / 21-bit map.  The extra-slot
  // wrapper (sv/tb/besm6_media_slots_tb.sv) overrides these to prove that the
  // catalog and address width are parameterized.
  parameter int VOLUME_SLOTS = 3,
  parameter int MEDIA_ADDR_W = 21
);
  localparam int SLOT_W = (VOLUME_SLOTS <= 2) ? 1 : $clog2(VOLUME_SLOTS);

  logic clk;
  logic rst;
  logic clear_i;
  logic start_i;
  logic [6:0]  opcode_i;
  logic [14:0] ea_i;
  logic [47:0] a_i;
  logic [5:0]  r_i;
  logic [14:0] m14_i;
  logic [224:0] m_flat;

  logic busy_o;
  logic done_o;
  logic [47:0] a_o;
  logic a_we_o;
  logic [47:0] y_o;
  logic y_we_o;
  logic [5:0]  r_o;
  logic r_we_o;
  logic [14:0] m14_o;
  logic m14_we_o;
  logic halt_o;
  logic trap_o;
  logic unsupported_o;
  logic [7:0]  char_o;
  logic char_we_o;

  logic mem_req_o;
  logic mem_write_o;
  logic [14:0] mem_addr_o;
  logic [47:0] mem_wdata_o;
  logic [47:0] mem_rdata_i;
  logic mem_ready_i;

  logic        mem_rd_req;
  logic [MEDIA_ADDR_W-1:0] mem_rd_addr;
  logic        mem_rd_ready;
  logic [47:0] mem_rd_rdata;
  logic        mem_rd_error;
  logic        mem_wr_req;
  logic [MEDIA_ADDR_W-1:0] mem_wr_addr;
  logic [47:0] mem_wr_wdata;
  logic        mem_wr_ready;
  logic        mem_wr_error;

  logic media_we_i;
  logic [1:0] media_sel_i;
  logic [5:0] media_drum_unit_i;
  logic [18:0] media_addr_i;
  logic [47:0] media_wdata_i;
  logic [47:0] media_rdata_o;
  logic media_config_we_i;
  logic [5:0] media_unit_i;
  logic [47:0] media_tape_id_i;
  logic media_present_i;
  logic media_writable_i;

  // External volume catalog (one-step combinational query handshake).
  logic        volume_query_req;
  logic [SLOT_W-1:0] volume_query_index;
  logic        volume_query_ack;
  logic [47:0] volume_query_id;
  logic        volume_query_present;
  logic        volume_query_writable;
  logic [SLOT_W-1:0] volume_attach_index;
  logic [5:0]  volume_attach_unit;
  logic        volume_attach_writable;

  // External file catalog for E57 0o77777 FILE_SEARCH/OPEN/SCRATCH.
  logic        file_req;
  logic [1:0]  file_op;
  logic [47:0] file_disc;
  logic [47:0] file_name;
  logic [5:0]  file_unit;
  logic [28:0] file_index;
  logic [13:0] file_zones;
  logic        file_write;
  logic        file_ack;
  logic [28:0] file_offset;
  logic [5:0]  file_error;
  // FILE_OPEN/SCRATCH_OPEN binding result supplied by the environment.
  logic [SLOT_W-1:0] file_slot;
  logic        file_slot_valid;
  logic [8:0]  file_slot_zones;
  // Device-side E57 RELEASE notification back to the catalogs.
  logic        release_pulse;
  logic [47:0] release_mask;
  // New-mount notification from the RTL.
  logic        attach_pulse;
  logic [47:0] attach_mask;
  logic [5:0]  attach_unit;
  logic [SLOT_W-1:0] attach_slot;
  logic        attach_writable;
  logic [1:0]  attach_kind;
  logic        attach_zero;
  // Media-state observability.
  logic [5:0]  probe_unit;
  logic        probe_valid;
  logic        probe_writable;
  logic        probe_findable;
  logic        probe_zero;
  logic [SLOT_W-1:0] probe_slot;
  logic [8:0]  probe_zones;
  logic [47:0] probe_tape_id;
  logic [31:0] media_valid_mask;
  logic [31:0] media_writable_mask;
  logic [31:0] media_findable_mask;
  logic [VOLUME_SLOTS-1:0] media_slot_owned_mask;

  // Fixture/control state for the simulation-only file catalog.
  logic        file_catalog_enable;
  logic [31:0] file_busy_q;
  logic [47:0] file_match_disc;
  logic [47:0] file_match_name;
  logic [28:0] file_match_index;
  logic [15:0] file_busy_mask;
  logic [47:0] file_plus_word;
  integer      file_plus_int;
  // Invalid-binding injection: force the catalog to return success with an
  // absent or out-of-range slot so the RTL trap path is exercised.
  logic        file_force_bad_slot;
  logic        file_bad_slot_valid;
  logic [SLOT_W-1:0] file_bad_slot;
  logic        file_force_bad_zones;
  logic [8:0]  file_bad_zones;

  localparam logic [6:0] OP_S57 = 7'd47;
  localparam logic [6:0] OP_S70 = 7'd56;
  localparam logic [6:0] OP_S71 = 7'd57;

  localparam logic [47:0] TAPE_ID = 48'hB6FBB3E73009;  // MONSYS volume id
  localparam logic [47:0] BEMSH_ID = 48'h929CF08636D9; // DISPAC/BEMSH volume id
  localparam logic [47:0] RO_ID = 48'h111122223333;    // read-only catalog id
  localparam logic [47:0] FLOOR_INPUT = 48'h84F000000000;  // 3.75
  localparam logic [47:0] FLOOR_RESULT = 48'h84C000000000; // 3.0
  localparam logic [47:0] FLOOR_TINY = 48'h00004000000000; // ~2^-66
  localparam logic [47:0] BEMSH_WORD0 = 48'hB39EC0DE0001;
  localparam logic [47:0] E57_KEY = 48'hD38EA0800000;
  // The +VOLUME2 fixture words are wider than 48 bits, so the memory model
  // stores their low 48 bits: 0x111122223333444 -> 0x122223333444.
  localparam logic [47:0] RO_WORD0 = 48'h122223333444;
  localparam logic [47:0] MAPPED_CTRL = 48'h80C000011081; // mem[0o3002]
  // File-binding fixtures.  Slots 0/1 hold readable file images; slot 2 is
  // zeroed for the scratch mount.
  localparam logic [47:0] FILE_SLOT0_WORD = 48'hA0A000000000;
  localparam logic [47:0] FILE_SLOT1_WORD = 48'hB0B000000000;
  localparam logic [47:0] SCRATCH_WRITE_WORD = 48'hC0C000000000;

  integer errors;
  integer cases;
  integer i;
  integer transfer_count;
  logic last_result_we;

  // Attach-notification monitor.
  integer attach_count;
  logic [47:0] attach_seen_mask;
  logic [5:0]  attach_last_unit;
  logic [SLOT_W-1:0] attach_last_slot;
  logic [1:0]  attach_last_kind;
  logic        attach_last_zero;
  // Release-notification monitor (E57 RELEASE and configuration detach).
  integer release_count;
  logic [47:0] release_seen_mask;
  logic [47:0] release_last_mask;

  always @(posedge clk) begin
    if (!rst && (mem_req_o || mem_rd_req || mem_wr_req))
      transfer_count = transfer_count + 1;
  end

  // Collected terminal bytes.
  logic [7:0] chars [0:15];
  integer chars_n;

  always #5 clk = ~clk;

  // Host-resource watchdog: never hang the suite.  The directed run finishes at
  // ~36.6e9 ps; 90e9 ps is a generous bound.  A watchdog trip is a clear FAIL
  // with the last completed checks already in the log.
  always @(posedge clk) begin
    if ($time > 90_000_000_000) begin
      $display("MEDIA_TB FAIL watchdog sim_time=%0t cases=%0d errors=%0d",
               $time, cases, errors);
      $finish;
    end
  end

  besm6_ram u_ram (
    .clk(clk),
    .rst(rst),
    .req_i(mem_req_o),
    .write_i(mem_write_o),
    .addr_i(mem_addr_o),
    .wdata_i(mem_wdata_o),
    .fetch_addr_i(15'd0),
    .ready_o(mem_ready_i),
    .rdata_o(mem_rdata_i),
    .fetch_data_o()
  );

  // Simulation-only backing store: external media memory plus the historical
  // +DRUM*/+DISK preload and the device-side poke/peek path.
  // The child parameter settings live in defparam statements below so the
  // historical `besm6_media_mem_sim u_media_mem` instantiation form is kept
  // (the RTL source check expects it) while the wrapper can still override it.
  besm6_media_mem_sim u_media_mem (
    .clk(clk),
    .rst(rst),
    .rd_req_i(mem_rd_req),
    .rd_addr_i(mem_rd_addr),
    .rd_ready_o(mem_rd_ready),
    .rd_rdata_o(mem_rd_rdata),
    .rd_error_o(mem_rd_error),
    .wr_req_i(mem_wr_req),
    .wr_addr_i(mem_wr_addr),
    .wr_wdata_i(mem_wr_wdata),
    .wr_ready_o(mem_wr_ready),
    .wr_error_o(mem_wr_error),
    .media_we_i(media_we_i),
    .media_sel_i(media_sel_i),
    .media_drum_unit_i(media_drum_unit_i),
    .media_addr_i(media_addr_i),
    .media_wdata_i(media_wdata_i),
    .media_rdata_o(media_rdata_o),
    .volume_query_req_i(volume_query_req),
    .volume_query_index_i(volume_query_index),
    .volume_query_ack_o(volume_query_ack),
    .volume_query_id_o(volume_query_id),
    .volume_query_present_o(volume_query_present),
    .volume_query_writable_o(volume_query_writable),
    .release_pulse_i(release_pulse),
    .release_mask_i(release_mask),
    .attach_pulse_i(attach_pulse),
    .attach_mask_i(attach_mask)
  );
  defparam u_media_mem.VOLUME_SLOTS = VOLUME_SLOTS;
  defparam u_media_mem.MEDIA_ADDR_W = MEDIA_ADDR_W;

  besm6_media dut (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .start_i(start_i),
    .opcode_i(opcode_i),
    .ea_i(ea_i),
    .a_i(a_i),
    .r_i(r_i),
    .m14_i(m14_i),
    .m_flat_i(m_flat),
    .busy_o(busy_o),
    .done_o(done_o),
    .a_o(a_o),
    .a_we_o(a_we_o),
    .y_o(y_o),
    .y_we_o(y_we_o),
    .r_o(r_o),
    .r_we_o(r_we_o),
    .m14_o(m14_o),
    .m14_we_o(m14_we_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .char_o(char_o),
    .char_we_o(char_we_o),
    .mem_req_o(mem_req_o),
    .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o),
    .mem_wdata_o(mem_wdata_o),
    .mem_rdata_i(mem_rdata_i),
    .mem_ready_i(mem_ready_i),
    .mem_rd_req_o(mem_rd_req),
    .mem_rd_addr_o(mem_rd_addr),
    .mem_rd_ready_i(mem_rd_ready),
    .mem_rd_rdata_i(mem_rd_rdata),
    .mem_rd_error_i(mem_rd_error),
    .mem_wr_req_o(mem_wr_req),
    .mem_wr_addr_o(mem_wr_addr),
    .mem_wr_wdata_o(mem_wr_wdata),
    .mem_wr_ready_i(mem_wr_ready),
    .mem_wr_error_i(mem_wr_error),
    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i),
    .volume_query_req_o(volume_query_req),
    .volume_query_index_o(volume_query_index),
    .volume_query_ack_i(volume_query_ack),
    .volume_query_id_i(volume_query_id),
    .volume_query_present_i(volume_query_present),
    .volume_query_writable_i(volume_query_writable),
    .file_req_o(file_req),
    .file_op_o(file_op),
    .file_disc_o(file_disc),
    .file_name_o(file_name),
    .file_unit_o(file_unit),
    .file_index_o(file_index),
    .file_zones_o(file_zones),
    .file_write_o(file_write),
    .file_ack_i(file_ack),
    .file_offset_i(file_offset),
    .file_error_i(file_error),
    .file_slot_i(file_slot),
    .file_slot_valid_i(file_slot_valid),
    .file_slot_zones_i(file_slot_zones),
    .volume_attach_index_o(volume_attach_index),
    .volume_attach_unit_o(volume_attach_unit),
    .volume_attach_writable_o(volume_attach_writable),
    .release_pulse_o(release_pulse),
    .release_mask_o(release_mask),
    .attach_pulse_o(attach_pulse),
    .attach_mask_o(attach_mask),
    .attach_unit_o(attach_unit),
    .attach_slot_o(attach_slot),
    .attach_writable_o(attach_writable),
    .attach_kind_o(attach_kind),
    .attach_zero_o(attach_zero),
    .media_probe_unit_i(probe_unit),
    .media_probe_valid_o(probe_valid),
    .media_probe_writable_o(probe_writable),
    .media_probe_findable_o(probe_findable),
    .media_probe_zero_o(probe_zero),
    .media_probe_slot_o(probe_slot),
    .media_probe_zones_o(probe_zones),
    .media_probe_tape_id_o(probe_tape_id),
    .media_valid_mask_o(media_valid_mask),
    .media_writable_mask_o(media_writable_mask),
    .media_findable_mask_o(media_findable_mask),
    .media_slot_owned_mask_o(media_slot_owned_mask)
  );
  defparam dut.VOLUME_SLOTS = VOLUME_SLOTS;
  defparam dut.MEDIA_ADDR_W = MEDIA_ADDR_W;

  always_ff @(posedge clk) begin
    if (char_we_o && chars_n < 16) begin
      chars[chars_n] <= char_o;
      chars_n <= chars_n + 1;
    end
  end

  // Catalog query monitor: one line per slot probed by E57 ASSIGN.
  always @(posedge clk) begin
    if (!rst && volume_query_req && volume_query_ack)
      $display("MEDIA_CATALOG index=%0d id=%012h present=%0d writable=%0d",
               volume_query_index, volume_query_id,
               volume_query_present, volume_query_writable);
  end

  // -- simulation-only E57 file catalog --------------------------------------
  // This block stands in for the host-backed TapeMountService.FileSearch /
  // FileMount / ScratchMount path.  It performs no file I/O: a fixture
  // (disc, ISO name) maps to a synthetic 1-based index, and OPEN/SCRATCH
  // report 0 (success), 8 (no access) or 16 (disk busy).  A successful
  // OPEN/SCRATCH also nominates the dense volume slot that the environment
  // has populated with the file/scratch bytes (file_slot_valid/file_slot).
  // The directed tests preload those slots through u_media_mem.disk_mem; a
  // real integration would copy the host file/scratch image at this handshake.
  // A missing ack is selected by file_catalog_enable=0 to exercise the RTL
  // watchdog.
  localparam logic [47:0] FILE_LOCAL = 48'hB2F8E1B00000;

  wire file_unit_in_bank = (file_unit >= 6'd24) && (file_unit <= 6'd55);
  wire [4:0] file_unit_idx = file_unit[4:0] - 6'd24;

  // Fixed directed-test slot allocation.  Distinct units used concurrently in
  // the binding tests intentionally map to distinct dense slots.
  function automatic [SLOT_W-1:0] file_slot_for_unit(input [5:0] unit);
    case (unit)
      6'd27: file_slot_for_unit = 1;
      6'd28: file_slot_for_unit = 0;
      6'd29: file_slot_for_unit = 2;
      6'd31: file_slot_for_unit = 1;
      6'd32: file_slot_for_unit = 0;
      6'd33: file_slot_for_unit = 1;
      6'd40: file_slot_for_unit = 2;
      6'd41: file_slot_for_unit = 0;
      6'd55: file_slot_for_unit = 1;
      default: file_slot_for_unit = 0;
    endcase
  endfunction

  function automatic [8:0] file_zones_for_unit(input [5:0] unit);
    case (unit)
      6'd27: file_zones_for_unit = 9'd2;
      6'd32: file_zones_for_unit = 9'd2;
      6'd33: file_zones_for_unit = 9'd1;
      6'd40: file_zones_for_unit = 9'd2;
      6'd55: file_zones_for_unit = 9'd1;
      default: file_zones_for_unit = 9'd288;
    endcase
  endfunction

  always_comb begin
    file_ack         = 1'b0;
    file_offset      = 29'd0;
    file_error       = 6'd0;
    file_slot        = '0;
    file_slot_valid  = 1'b0;
    file_slot_zones  = 9'd288;
    if (file_req && file_catalog_enable) begin
      file_ack = 1'b1;
      case (file_op)
        2'd0: begin // FILE_SEARCH
          if ((file_disc == file_match_disc) &&
              (file_write || (file_name == file_match_name)))
            file_offset = file_match_index;
        end
        2'd1: begin // FILE_OPEN
          if (!file_unit_in_bank)
            file_error = 6'd8;
          else if (file_index != file_match_index)
            file_error = 6'd8;
          else if (file_busy_q[file_unit_idx])
            file_error = 6'd16;
          else begin
            file_slot       = file_force_bad_slot ? file_bad_slot
                                                  : file_slot_for_unit(file_unit);
            file_slot_valid = file_force_bad_slot ? file_bad_slot_valid : 1'b1;
            file_slot_zones = file_force_bad_zones ? file_bad_zones
                                                   : file_zones_for_unit(file_unit);
          end
        end
        2'd2: begin // SCRATCH_OPEN
          if (!file_unit_in_bank)
            file_error = 6'd8;
          else if (file_busy_q[file_unit_idx])
            file_error = 6'd16;
          else begin
            file_slot       = file_force_bad_slot ? file_bad_slot
                                                  : file_slot_for_unit(file_unit);
            file_slot_valid = file_force_bad_slot ? file_bad_slot_valid : 1'b1;
          end
        end
        default: file_error = 6'd8;
      endcase
    end
  end

  integer rel_i;
  always_ff @(posedge clk) begin
    if (rst)
      file_busy_q <= file_busy_mask;
    else begin
      // E57 RELEASE clears the catalog mount table for the same units.
      if (release_pulse) begin
        for (rel_i = 0; rel_i < 32; rel_i = rel_i + 1)
          if (release_mask[47 - rel_i])
            file_busy_q[rel_i] <= 1'b0;
      end
      // ASSIGN/config/lazy mount notification marks the unit owned/busy.
      if (attach_pulse) begin
        for (rel_i = 0; rel_i < 32; rel_i = rel_i + 1)
          if (attach_mask[47 - rel_i])
            file_busy_q[rel_i] <= 1'b1;
      end
      if (file_req && file_ack && (file_op != 2'd0) &&
          (file_error == 6'd0) && file_slot_valid && file_unit_in_bank &&
          !file_force_bad_slot && !file_force_bad_zones &&
          (file_slot < VOLUME_SLOTS))
        file_busy_q[file_unit_idx] <= 1'b1;
    end
  end

  // Attach-notification monitor used by the directed tests.
  always_ff @(posedge clk) begin
    if (rst) begin
      attach_count      <= 0;
      attach_seen_mask  <= 48'd0;
      attach_last_unit  <= 6'd0;
      attach_last_slot  <= '0;
      attach_last_kind  <= 2'd0;
      attach_last_zero  <= 1'b0;
    end else if (attach_pulse) begin
      attach_count     <= attach_count + 1;
      attach_seen_mask <= attach_seen_mask | attach_mask;
      attach_last_unit <= attach_unit;
      attach_last_slot <= attach_slot;
      attach_last_kind <= attach_kind;
      attach_last_zero <= attach_zero;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      release_count     <= 0;
      release_seen_mask <= 48'd0;
      release_last_mask <= 48'd0;
    end else if (release_pulse) begin
      release_count     <= release_count + 1;
      release_seen_mask <= release_seen_mask | release_mask;
      release_last_mask <= release_mask;
    end
  end

  // File catalog results are also visible in the trace.
  always @(posedge clk) begin
    if (!rst && file_req && file_ack)
      $display("MEDIA_FILECAT op=%0d disc=%012h name=%012h unit=%0d index=%0d zones=%0d -> off=%0d err=%0d wr=%0d slot=%0d slotv=%0d",
               file_op, file_disc, file_name, file_unit, file_index,
               file_zones, file_offset, file_error, file_write,
               file_slot, file_slot_valid);
  end

  task automatic check48(input [8*80-1:0] name,
                         input logic [47:0] expected,
                         input logic [47:0] actual);
    if (expected !== actual) begin
      $display("MEDIA_TB FAIL %0s expected=%012h actual=%012h",
               name, expected, actual);
      errors = errors + 1;
    end else begin
      $display("MEDIA_CHECK %0s = %012h", name, actual);
    end
  endtask

  task automatic fail_text(input [8*80-1:0] name);
    $display("MEDIA_TB FAIL %0s", name);
    errors = errors + 1;
  endtask

  // M[13] (decimal 13 = octal 15) drives the E57 ASSIGN disk unit, as in
  // HostedStorageService.Files.cs (`cpu.GetM(13)`).
  task automatic set_m13(input logic [14:0] value);
    // m_flat_o stores M1 at bit 0, so M13 is (13-1)*15 = 180.
    m_flat[180 +: 15] = value;
  endtask

  task automatic run_op(input logic [6:0] op, input logic [14:0] ea,
                        input logic [47:0] a,
                        output logic ok, output logic [47:0] result,
                        output logic trap_seen, output logic unsup_seen);
    integer guard;
    @(negedge clk);
    start_i = 1'b1;
    opcode_i = op;
    ea_i = ea;
    a_i = a;
    m14_i = ea;
    r_i = 6'd0;
    @(negedge clk);
    start_i = 1'b0;
    guard = 0;
    while (!done_o && !trap_o && !unsupported_o && guard < 2000000) begin
      @(negedge clk);
      guard = guard + 1;
    end
    ok = done_o && !trap_o && !unsupported_o;
    result = a_o;
    last_result_we = a_we_o;
    trap_seen = trap_o;
    unsup_seen = unsupported_o;
    cases = cases + 1;
    @(negedge clk);
  endtask

  task automatic expect_ok(input logic [6:0] op, input logic [14:0] ea,
                           input logic [47:0] a, input [8*80-1:0] name,
                           output logic [47:0] result);
    logic ok;
    logic trap_seen;
    logic unsup_seen;
    run_op(op, ea, a, ok, result, trap_seen, unsup_seen);
    if (!ok) begin
      $display("MEDIA_TB FAIL %0s done=%b trap=%b unsupported=%b",
               name, done_o, trap_seen, unsup_seen);
      errors = errors + 1;
    end else begin
      $display("MEDIA_OK %0s", name);
    end
  endtask

  task automatic expect_fail(input logic [6:0] op, input logic [14:0] ea,
                             input logic [47:0] a, input [8*80-1:0] name);
    logic ok;
    logic [47:0] result;
    logic trap_seen;
    logic unsup_seen;
    run_op(op, ea, a, ok, result, trap_seen, unsup_seen);
    if (ok) begin
      $display("MEDIA_TB FAIL %0s unexpected done with A=%012h", name, result);
      errors = errors + 1;
    end else if (!trap_seen && !unsup_seen) begin
      $display("MEDIA_TB FAIL %0s no trap/unsupported diagnostic", name);
      errors = errors + 1;
    end else begin
      $display("MEDIA_FAIL_OK %0s trap=%b unsupported=%b",
               name, trap_seen, unsup_seen);
    end
  endtask

  task automatic media_poke(input logic [1:0] sel, input logic [18:0] addr,
                            input logic [47:0] value);
    @(negedge clk);
    media_sel_i = sel;
    media_addr_i = addr;
    media_wdata_i = value;
    media_we_i = 1'b1;
    @(negedge clk);
    media_we_i = 1'b0;
  endtask

  task automatic media_peek(input logic [1:0] sel, input logic [18:0] addr,
                            output logic [47:0] value);
    media_sel_i = sel;
    media_addr_i = addr;
    #1;
    value = media_rdata_o;
  endtask

  initial begin
    // Inputs first: the first clock edge must not see X on the service bus.
    clk = 1'b0;
    rst = 1'b1;
    clear_i = 1'b0;
    start_i = 1'b0;
    opcode_i = 7'd0;
    ea_i = 15'd0;
    a_i = 48'd0;
    r_i = 6'd0;
    m14_i = 15'd0;
    m_flat = 225'd0;
    set_m13(15'd24);
    media_we_i = 1'b0;
    media_sel_i = 2'd0;
    media_drum_unit_i = 6'd16;
    media_addr_i = 19'd0;
    media_wdata_i = 48'd0;
    media_config_we_i = 1'b0;
    media_unit_i = 6'd24;
    media_tape_id_i = 48'd0;
    media_present_i = 1'b1;
    media_writable_i = 1'b1;
    chars_n = 0;
    errors = 0;
    cases = 0;
    transfer_count = 0;
    last_result_we = 1'b0;
    attach_count      = 0;
    attach_seen_mask  = 48'd0;
    attach_last_unit  = 6'd0;
    attach_last_slot  = '0;
    attach_last_kind  = 2'd0;
    attach_last_zero  = 1'b0;
    release_count     = 0;
    release_seen_mask = 48'd0;
    release_last_mask = 48'd0;
    probe_unit        = 6'd24;

    // File-catalog fixtures.  Defaults keep a bare run self-contained; the
    // Python directed test supplies the same values through plusargs.
    file_catalog_enable = 1'b1;
    file_busy_q         = 32'd0;
    file_match_disc     = FILE_LOCAL;
    file_match_name     = 48'h48454C4C4F20; // "HELLO "
    file_match_index    = 29'd1;
    file_busy_mask      = 16'h0010;         // unit 28 starts disk-busy
    file_force_bad_slot = 1'b0;
    file_bad_slot_valid = 1'b0;
    file_bad_slot       = '0;
    file_force_bad_zones = 1'b0;
    file_bad_zones       = 9'd288;
    if ($value$plusargs("FILE_DISC=%h", file_plus_word))
      file_match_disc = file_plus_word;
    if ($value$plusargs("FILE_NAME=%h", file_plus_word))
      file_match_name = file_plus_word;
    if ($value$plusargs("FILE_INDEX=%d", file_plus_int))
      file_match_index = file_plus_int[28:0];
    if ($value$plusargs("FILE_BUSY_MASK=%h", file_plus_word))
      file_busy_mask = file_plus_word[15:0];

    // Control words and test data.  The RAM zeroes itself at time 0; poking
    // after #2 keeps these values explicit and visible in the trace.
    #2;
    // The default directed fixture keeps catalog slot 2 absent so the first
    // writable ASSIGN has an independent private destination to copy into.
    // The read-only volume tests temporarily present the RO image again.
    u_media_mem.catalog_present[2] = 1'b0;
    // *71 flags=4 (terminal output), start=end=0o0440 (0x120), regs 0.
    u_ram.mem[15'h0100] = (48'd4 << 39) | (48'h120 << 24) | 48'h120;
    // *71 with start_reg=12 and start offset 0: start = M12 (0x120), end=0.
    u_ram.mem[15'h0110] = (48'd12 << 44) | (48'd4 << 39);
    // "HI" followed by NUL.
    u_ram.mem[15'h0120] = 48'h484900000000;
    // *71 flags=1 (puncher) is not modelled.
    u_ram.mem[15'h0130] = (48'd1 << 39) | (48'h120 << 24) | 48'h120;
    // *70 disk read, unit 24, zone 0, page 3 (memory 0x0C00).
    u_ram.mem[15'h01C0] = (48'd1 << 39) | (48'd24 << 12) | (48'd3 << 30);
    // *57 0o77777 VOLUME_OPEN disc word at info_addr+1.
    u_ram.mem[15'h01D1] = 48'hB2F8E1B00000;   // E57 disc-local

    // Pattern for the drum write (page 2) and disk write (page 4).
    for (i = 0; i < 1024; i = i + 1) begin
      u_ram.mem[15'h0800 + i] = 48'hA5A500000000 + i;
      u_ram.mem[15'h1000 + i] = 48'h5A5A00000000 + i;
    end
    // Drum 16/17 write sources and mapped physIo write source.
    for (i = 0; i < 1024; i = i + 1) begin
      u_ram.mem[15'h2C00 + i] = 48'h1616A5000000 + i;
      u_ram.mem[15'h4400 + i] = 48'h1717B5000000 + i;
      u_ram.mem[15'h3C00 + i] = 48'h1717C5000000 + i;
    end

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);

    // -- media maintenance port --------------------------------------------
    media_poke(2'd0, 19'd300, 48'h123456789ABC);
    begin : media_port_check
      logic [47:0] value;
      media_peek(2'd0, 19'd300, value);
      check48("media_port_drum", 48'h123456789ABC, value);
    end

    // -- *71 terminal output ----------------------------------------------
    begin : e71_output
      logic [47:0] result;
      @(negedge clk);
      chars_n = 0;
      expect_ok(OP_S71, 15'h0100, 48'd0, "e71_terminal_output", result);
      if (chars_n !== 3) begin
        $display("MEDIA_TB FAIL e71_chars length=%0d", chars_n);
        errors = errors + 1;
      end else begin
        check48("e71_char0", 48'h48, {40'd0, chars[0]});
        check48("e71_char1", 48'h49, {40'd0, chars[1]});
        check48("e71_char2_newline", 48'h0A, {40'd0, chars[2]});
      end
    end

    // -- *70 drum read (unit 0, tract 0, page 1) -------------------------
    begin : e70_drum_read
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd1 << 30), "e70_drum_read", result);
      for (i = 0; i < 8; i = i + 1)
        check48("e70_drum_fixture", 48'hD00000000000 + i,
                u_ram.mem[15'h0400 + i]);
      check48("e70_drum_port_word", 48'h123456789ABC,
              u_ram.mem[15'h0400 + 300]);
      check48("e70_drum_zero_after_fixture", 48'h0,
              u_ram.mem[15'h0400 + 8]);
      check48("e70_drum_last_word", 48'h0, u_ram.mem[15'h07FF]);
    end

    // -- *70 drum write (unit 0, tract 1, page 2) and readback -----------
    begin : e70_drum_write
      logic [47:0] result;
      logic [47:0] value;
      expect_ok(OP_S70, 15'd0,
                (48'd2 << 30) | 48'd1, "e70_drum_write", result);
      media_peek(2'd0, 19'd1024, value);
      check48("e70_drum_media0", 48'hA5A500000000, value);
      media_peek(2'd0, 19'd1025, value);
      check48("e70_drum_media1", 48'hA5A500000001, value);
      media_peek(2'd0, 19'd2047, value);
      check48("e70_drum_media_last", 48'hA5A5000003FF, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd5 << 30) | 48'd1,
                "e70_drum_readback", result);
      check48("e70_drum_readback0", 48'hA5A500000000,
              u_ram.mem[15'h1400]);
      check48("e70_drum_readback_last", 48'hA5A5000003FF,
              u_ram.mem[15'h1400 + 1023]);
    end

    // ── *70 drum 1 read (real 32768-word fixture) ──────────────────────
    begin : e70_drum1
      logic [47:0] result;
      logic [47:0] value;
      // tract 1 covers dense words 1024..2047; word 1179 is word 155 there.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd1 << 12) | (48'd21 << 30) | 48'd1,
                "e70_drum1_read", result);
      check48("e70_drum1_word1024", 48'h272927293B9F,
              u_ram.mem[15'h5400]);
      check48("e70_drum1_word1179", 48'h494C45CA0A0A,
              u_ram.mem[15'h5400 + 155]);
      media_peek(2'd1, 19'd0, value);
      check48("e70_drum1_word0", 48'h2A4E414D4581, value);
      media_peek(2'd1, 19'd1, value);
      check48("e70_drum1_word1", 48'h444852595354, value);
    end

    // ── *70 drum sector and raw-sector transactions ─────────────────────
    begin : e70_drum_sector
      logic [47:0] result;
      logic [47:0] value;
      for (i = 0; i < 256; i = i + 1)
        u_ram.mem[15'h1C00 + i] = 48'hC0DE00000000 + i;
      // tract 2, sector 1, page 7, sectIo
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd7 << 30) | (48'd1 << 6) | 48'd2,
                "e70_drum_sector_write", result);
      media_peek(2'd0, 19'd2304, value);
      check48("e70_drum_sector_media0", 48'hC0DE00000000, value);
      media_peek(2'd0, 19'd2559, value);
      check48("e70_drum_sector_media_last", 48'hC0DE000000FF, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 39) | (48'd8 << 30) |
                (48'd1 << 6) | 48'd2,
                "e70_drum_sector_read", result);
      check48("e70_drum_sector_read0", 48'hC0DE00000000,
              u_ram.mem[15'h2000]);
      check48("e70_drum_sector_read_last", 48'hC0DE000000FF,
              u_ram.mem[15'h2000 + 255]);

      // rawSect + sectIo: raw12=(tract 3 << 2)|sector 2, page 9
      for (i = 0; i < 256; i = i + 1)
        u_ram.mem[15'h2400 + i] = 48'hBEEF00000000 + i;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 35) | (48'd9 << 30) | 48'd14,
                "e70_drum_raw_sector_write", result);
      media_peek(2'd0, 19'd3584, value);
      check48("e70_drum_raw_sector_media0", 48'hBEEF00000000, value);
      media_peek(2'd0, 19'd3584 + 255, value);
      check48("e70_drum_raw_sector_media_last", 48'hBEEF000000FF, value);
    end

    // -- *70 other C# drum units -------------------------------------------
    // Units 2 and 18 are real controllers in this RTL (all C# drum units
    // 0..23 are attached).  Use writes from a high page so the accepted
    // transfer cannot clobber the low memory control words used below.
    begin : e70_other_drum_units
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0, (48'd2 << 12) | (48'd20 << 30),
                "e70_unit2_write", result);
      expect_ok(OP_S70, 15'd0, (48'd18 << 12) | (48'd21 << 30),
                "e70_unit18_write", result);
    end

    // -- *57 mount protocol -----------------------------------------------
    begin : e57_mount
      logic [47:0] result;
      // E57 ASSIGN takes the disk unit from M[13], not from the device port.
      set_m13(15'd24);
      // Unit 24 is preloaded with TAPE_ID: a different id must fail, not
      // rebind over the mounted image.
      expect_fail(OP_S57, 15'o2100, 48'h123456789ABC,
                  "e57_assign_diff_id_refused");
      expect_ok(OP_S57, 15'o2100, TAPE_ID, "e57_assign_same_id_no_rebind",
                result);
      check48("e57_assign_same_id_unit", 48'd24, result);
      expect_ok(OP_S57, 15'o10, TAPE_ID, "e57_find", result);
      check48("e57_find_unit", 48'd24, result);

      // A second attached unit is selected by changing M[13] only.  FIND
      // reports the lowest attached unit with a matching id, so release
      // unit24 first to make unit25 the visible duplicate.
      expect_ok(OP_S57, 15'o4000, 48'h800000000000,
                "e57_release_unit24_before_25", result);
      set_m13(15'd25);
      expect_ok(OP_S57, 15'o2000, TAPE_ID, "e57_assign_m13_25", result);
      check48("e57_assign_m13_25_unit", 48'd25, result);
      expect_ok(OP_S57, 15'o10, TAPE_ID, "e57_find_after_unit25", result);
      check48("e57_find_after_unit25_a", 48'd25, result);

      // External configuration and ASSIGN cannot drive attachment state in
      // different processes: configuration wins the edge, ASSIGN waits.
      @(negedge clk);
      start_i = 1'b1; opcode_i = OP_S57; ea_i = 15'o2100; a_i = TAPE_ID;
      @(negedge clk);
      start_i = 1'b0; media_config_we_i = 1'b1;
      media_unit_i = 6'd24; media_tape_id_i = TAPE_ID;
      media_present_i = 1'b1; media_writable_i = 1'b1;
      @(posedge clk); #1;
      check48("e57_config_precedes_assign", 48'd24, {42'd0, dut.disk_unit_q});
      check48("e57_assign_waits_for_config", 48'd0, {47'd0, done_o});
      @(negedge clk); media_config_we_i = 1'b0;
      begin : wait_assign_after_config
        integer guard;
        guard = 0;
        while (!done_o && !trap_o && guard < 200) begin
          @(posedge clk); #1;
          guard = guard + 1;
        end
      end
      check48("e57_assign_after_config_done", 48'd1, {47'd0, done_o});
      // Unit25 already carries TAPE_ID, so this ASSIGN is a no-rebind success:
      // the last *attach* remains the configuration of unit24.
      check48("e57_assign_after_config_unit", 48'd24, {42'd0, dut.disk_unit_q});
      @(negedge clk);

      // Units outside the attached 24..55 disk bank are explicit refusals,
      // never a mount on the previously configured unit.
      set_m13(15'd23);
      expect_fail(OP_S57, 15'o2100, TAPE_ID, "e57_assign_m13_23_refused");
      set_m13(15'd56);
      expect_fail(OP_S57, 15'o2100, TAPE_ID, "e57_assign_m13_56_refused");
      // 7-bit C# field: 88 must not alias into modelled unit 24 via a 6-bit
      // mask.
      set_m13(15'd88);
      expect_fail(OP_S57, 15'o2100, TAPE_ID,
                  "e57_assign_m13_88_alias_refused");

      // Restore unit 24 for the later E70 disk checks.
      set_m13(15'd24);
      expect_ok(OP_S57, 15'o2100, TAPE_ID, "e57_assign_restore_24", result);
      check48("e57_assign_restore_24_unit", 48'd24, result);
    end

    // -- *70 disk read via a memory control word (unit 24, zone 0) -------
    begin : e70_disk_read
      logic [47:0] result;
      expect_ok(OP_S70, 15'h01C0, 48'd0, "e70_disk_read_control_mem", result);
      check48("e70_disk_fixture0", 48'hEA0000090000, u_ram.mem[15'h0C00]);
      check48("e70_disk_fixture1", 48'hEE7C060C7FC1, u_ram.mem[15'h0C01]);
      check48("e70_disk_fixture15", 48'h00034040F71, u_ram.mem[15'h0C0F]);
      check48("e70_disk_last_word", 48'h0, u_ram.mem[15'h0FFF]);
    end

    // -- *70 disk write (unit 24, zone 3, page 4) and readback -----------
    begin : e70_disk_write
      logic [47:0] result;
      logic [47:0] value;
      expect_ok(OP_S70, 15'd0,
                (48'd24 << 12) | (48'd4 << 30) | 48'd3,
                "e70_disk_write", result);
      media_peek(2'd2, 19'd3072, value);
      check48("e70_disk_media0", 48'h5A5A00000000, value);
      media_peek(2'd2, 19'd3073, value);
      check48("e70_disk_media1", 48'h5A5A00000001, value);
      media_peek(2'd2, 19'd4095, value);
      check48("e70_disk_media_last", 48'h5A5A000003FF, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd6 << 30) | 48'd3,
                "e70_disk_readback", result);
      check48("e70_disk_readback0", 48'h5A5A00000000,
              u_ram.mem[15'h1800]);
      check48("e70_disk_readback_last", 48'h5A5A000003FF,
              u_ram.mem[15'h1800 + 1023]);
    end

    // -- *70 MapDrumToDisk: unit 17 physIo+sectIo reads disk zone 1/2 -----
    begin : e70_physio_read
      logic [47:0] result;
      logic [47:0] value;
      // The real boot control word: unit 17, read, physIo, sectIo,
      // tract 1, sector 2, page 0 -> 256 words into memory 0.
      u_ram.mem[15'o3002] = MAPPED_CTRL;
      expect_ok(OP_S70, 15'o3002, 48'd0, "e70_physio_unit17_read", result);
      check48("e70_physio_mem0", 48'hB6FBA9D2FC8A, u_ram.mem[15'h0000]);
      check48("e70_physio_mem1", 48'h948BC0090113, u_ram.mem[15'h0001]);
      check48("e70_physio_mem_last", 48'hC00001101D,
              u_ram.mem[15'h00FF]);
      media_peek(2'd2, 19'd1536, value);
      check48("e70_physio_disk_word0", 48'hB6FBA9D2FC8A, value);
    end

    // -- *70 MapDrumToDisk write and readback (zone 2, sector 3) ---------
    begin : e70_physio_write
      logic [47:0] result;
      logic [47:0] value;
      logic [47:0] original_disk_word;
      media_peek(2'd2, 19'd2816, original_disk_word);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 38) | (48'd17 << 12) |
                (48'd15 << 30) | (48'd3 << 6) | 48'd2,
                "e70_physio_unit17_write", result);
      check48("e70_physio_write_media0", 48'h1717C5000000,
              u_media_mem.physio_mem[2816]);
      check48("e70_physio_write_media_last", 48'h1717C50000FF,
              u_media_mem.physio_mem[2816 + 255]);
      media_peek(2'd2, 19'd2816, value);
      check48("e70_physio_write_does_not_modify_mounted_disk", original_disk_word, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 39) | (48'd1 << 38) |
                (48'd17 << 12) | (48'd16 << 30) | (48'd3 << 6) | 48'd2,
                "e70_physio_unit17_readback", result);
      check48("e70_physio_readback0", 48'h1717C5000000,
              u_ram.mem[15'h4000]);
      check48("e70_physio_readback_last", 48'h1717C50000FF,
              u_ram.mem[15'h4000 + 255]);
    end

    // -- *70 drum 16: read full tract, write/readback, physIo below map ---
    begin : e70_drum16
      logic [47:0] result;
      logic [47:0] value;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd16 << 12) | (48'd10 << 30) | 48'd1,
                "e70_drum16_read", result);
      check48("e70_drum16_read0", 48'h161600000400, u_ram.mem[15'h2800]);
      check48("e70_drum16_read_last", 48'h1616000007FF,
              u_ram.mem[15'h2800 + 1023]);

      expect_ok(OP_S70, 15'd0,
                (48'd16 << 12) | (48'd11 << 30) | 48'd5,
                "e70_drum16_write", result);
      media_peek(2'd3, 19'd5120, value);
      check48("e70_drum16_write_media0", 48'h1616A5000000, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd16 << 12) | (48'd12 << 30) | 48'd5,
                "e70_drum16_readback", result);
      check48("e70_drum16_readback0", 48'h1616A5000000,
              u_ram.mem[15'h3000]);
      check48("e70_drum16_readback_last", 48'h1616A50003FF,
              u_ram.mem[15'h3000 + 1023]);

      // physIo below the MapDrumToDisk threshold (16 < 17) stays on drum 16.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd1 << 38) | (48'd16 << 12) |
                (48'd20 << 30) | 48'd1,
                "e70_drum16_physio_not_mapped", result);
      check48("e70_drum16_physio_word0", 48'h161600000400,
              u_ram.mem[15'h5000]);
    end

    // -- *70 drum 17 (no physIo): read/write/readback --------------------
    begin : e70_drum17
      logic [47:0] result;
      logic [47:0] value;
      media_drum_unit_i = 6'd17;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd17 << 12) | (48'd13 << 30) | 48'd2,
                "e70_drum17_read", result);
      check48("e70_drum17_read0", 48'h171700000800, u_ram.mem[15'h3400]);
      check48("e70_drum17_read_last", 48'h171700000BFF,
              u_ram.mem[15'h3400 + 1023]);

      expect_ok(OP_S70, 15'd0,
                (48'd17 << 12) | (48'd17 << 30) | 48'd3,
                "e70_drum17_write", result);
      media_peek(2'd3, 19'd3072, value);
      check48("e70_drum17_write_media0", 48'h1717B5000000, value);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd17 << 12) | (48'd18 << 30) | 48'd3,
                "e70_drum17_readback", result);
      check48("e70_drum17_readback0", 48'h1717B5000000,
              u_ram.mem[15'h4800]);
      check48("e70_drum17_readback_last", 48'h1717B50003FF,
              u_ram.mem[15'h4800 + 1023]);
    end

    // -- *70 full 288-zone disk: zone 287 and out-of-range zones ---------
    begin : e70_disk_zone287
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd14 << 30) | 48'd287,
                "e70_disk_zone287_read", result);
      check48("e70_disk_zone287_word0", 48'h83312E864220,
              u_ram.mem[15'h3800]);
      check48("e70_disk_zone287_word256", 48'h45206C694354,
              u_ram.mem[15'h3800 + 256]);
      check48("e70_disk_zone287_last", 48'hFFFFFF000000,
              u_ram.mem[15'h3800 + 1023]);
    end
    // C# TapeImage zero-fills reads past the image: zone 288 and 4095 are
    // dense out-of-range zones, not an explicit trap.  A write there is
    // silently dropped exactly like WriteFromMemory.
    begin : e70_zone_bounds_csharp
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd26 << 30) | 48'd288,
                "e70_zone288_zero_read", result);
      check48("e70_zone288_zero_word0", 48'h0, u_ram.mem[15'h6800]);
      check48("e70_zone288_zero_last", 48'h0, u_ram.mem[15'h6800 + 1023]);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd27 << 30) | 48'd4095,
                "e70_zone4095_zero_read", result);
      check48("e70_zone4095_zero_word0", 48'h0, u_ram.mem[15'h6C00]);
      for (i = 0; i < 1024; i = i + 1)
        u_ram.mem[15'h6800 + i] = 48'hBAD000000000 + i;
      expect_ok(OP_S70, 15'd0,
                (48'd24 << 12) | (48'd26 << 30) | 48'd288,
                "e70_zone288_write_dropped", result);
      check48("e70_zone288_write_untouched", 48'hEA0000090000,
              u_media_mem.disk_mem[0]);
    end
    expect_fail(OP_S70, 15'd0, (48'd1 << 39) | (48'd56 << 12),
                "e70_unit56_refused");

    // -- *70 lazy auto-mount of an unmounted disk --------------------------
    // C# E70 calls MountTape(0, unit), creating an empty 288-zone image.
    // Unit38 is unmounted here; the RTL binds the lowest free catalog slot
    // (slot1) and returns zeros without touching the BEMSH backing bytes.
    begin : e70_lazy_38
    logic [47:0] result;
    probe_unit = 6'd38;
    expect_ok(OP_S70, 15'd0,
              (48'd1 << 39) | (48'd38 << 12) | (48'd20 << 30),
              "e70_unit38_lazy_mount_zero", result);
    check48("e70_unit38_lazy_zero0", 48'h0, u_ram.mem[15'h5000]);
    check48("e70_unit38_lazy_zero_last", 48'h0, u_ram.mem[15'h5000 + 1023]);
    check48("e70_unit38_lazy_probe_valid", 48'd1, {47'd0, probe_valid});
    check48("e70_unit38_lazy_probe_zero", 48'd1, {47'd0, probe_zero});
    check48("e70_unit38_lazy_probe_zones", 48'd288, {39'd0, probe_zones});
    check48("e70_unit38_lazy_probe_slot", 48'd1,
            {{(48-SLOT_W){1'b0}}, probe_slot});
    // A write to the read-only empty image is dropped, exactly like C#
    // TapeImage.WriteFromMemory.
    u_ram.mem[15'h5000] = 48'hDEADBEEF0001;
    expect_ok(OP_S70, 15'd0,
              (48'd38 << 12) | (48'd20 << 30),
              "e70_unit38_lazy_write_dropped", result);
    check48("e70_unit38_lazy_slot_untouched", BEMSH_WORD0,
            u_media_mem.disk_mem[294912]);
    // Release the lazy unit so the later dynamic BEMSH test can use slot1.
    expect_ok(OP_S57, 15'o4000, 48'd1 << 33,
              "e57_release_unit38_lazy", result);
    end
    begin : e70_disk_seek
      integer before_transfers;
      logic [47:0] result;
      before_transfers = transfer_count;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd1 << 40),
                "e70_disk_seek_noop", result);
      check48("e70_disk_seek_no_memory_io", before_transfers, transfer_count);
      check48("e70_disk_seek_preserves_a", 48'd0, {47'd0, last_result_we});
      // C# returns before mounting/range checks, even for unit 55 and zone 4095.
      before_transfers = transfer_count;
      expect_ok(OP_S70, 15'd0,
                (48'd55 << 12) | (48'd1 << 40) | 48'd4095,
                "e70_unmounted_disk_seek_noop", result);
      check48("e70_unmounted_seek_no_memory_io", before_transfers, transfer_count);
      check48("e70_unmounted_seek_preserves_a", 48'd0, {47'd0, last_result_we});
      // The failing example jobs obtain the seek control word from memory.
      u_ram.mem[15'h01C2] = 48'h0180000180A0;
      before_transfers = transfer_count;
      expect_ok(OP_S70, 15'h01C2, 48'h123456789ABC,
                "e70_seek_control_in_memory", result);
      check48("e70_seek_control_read_only", before_transfers + 1, transfer_count);
      check48("e70_seek_control_preserves_a", 48'd0, {47'd0, last_result_we});
    end
    begin : e70_read_only
      logic [47:0] result;
      // A same-id ASSIGN on a mounted unit keeps its previous write mode, so
      // release units 24 and 25 first: both still reference slot 0 after the
      // configuration/ASSIGN checks above, and a read-only mount must not
      // join a writable owner's image.  The mount below is then a genuine
      // read-only catalog bind.
      expect_ok(OP_S57, 15'o4000, 48'hC00000000000,
                "e57_release_before_read_only", result);
      expect_ok(OP_S57, 15'o2000, TAPE_ID, "e57_assign_read_only", result);
      check48("e57_assign_read_only_unit", 48'd24, result);
      // C# TapeImage.WriteFromMemory returns immediately on a read-only
      // image: the E70 write succeeds without touching the backing store.
      for (i = 0; i < 1024; i = i + 1)
        u_ram.mem[15'h7400 + i] = 48'h5A5A00000000 + i;
      expect_ok(OP_S70, 15'd0,
                (48'd24 << 12) | (48'd29 << 30) | 48'd1,
                "e70_disk_read_only_write_dropped", result);
      check48("e70_disk_read_only_write_untouched", 48'h0,
              u_media_mem.disk_mem[1024]);
    end

    // -- media port: top of the 288-zone disk and a 32K-word drum --------
    begin : media_port_full_range
      logic [47:0] value;
      media_drum_unit_i = 6'd16;
      media_poke(2'd2, 19'd294911, 48'hDEADBEEF0001);
      media_peek(2'd2, 19'd294911, value);
      check48("media_port_disk_top", 48'hDEADBEEF0001, value);
      media_poke(2'd3, 19'd32767, 48'h1616F0000001);
      media_peek(2'd3, 19'd32767, value);
      check48("media_port_drum16_top", 48'h1616F0000001, value);
      media_drum_unit_i = 6'd17;
      media_poke(2'd3, 19'd32767, 48'h1717F0000001);
      media_peek(2'd3, 19'd32767, value);
      check48("media_port_drum17_top", 48'h1717F0000001, value);
    end

    // -- *70 drum 16 reads the poked top word through the service bus ----
    begin : e70_drum16_top
      logic [47:0] result;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd16 << 12) | (48'd20 << 30) | 48'd31,
                "e70_drum16_top_read", result);
      check48("e70_drum16_top_word", 48'h1616F0000001,
              u_ram.mem[15'h5000 + 1023]);
    end

    // -- *57 0o77777 VOLUME_OPEN ------------------------------------------
    begin : e57_volume
      logic [47:0] result;
      expect_ok(OP_S57, 15'o77777, 48'hD38EA0800000 | 48'h1D0,
                "e57_volume_open", result);
      check48("e57_volume_a", 48'd0, result);
      expect_fail(OP_S57, 15'o77777,
                  48'hD38EA0800000 ^ 48'h00100000 | 48'h1D0,
                  "e57_bad_key_refused");
      expect_fail(OP_S57, 15'o77777,
                  48'hD38EA0800000 | (48'd1 << 15) | 48'h1D0,
                  "e57_release_volume_refused");
      expect_fail(OP_S57, 15'o77777,
                  48'hD38EA0800000 | (48'd31 << 15) | 48'h1D0,
                  "e57_change_status_refused");
    end

    // -- *57 0o77777 FILE_SEARCH / FILE_OPEN / SCRATCH_OPEN ----------------
    // The file catalog is simulated in this testbench only; the RTL sees a
    // pure req/ack bus and never touches a host path.
    begin : e57_file_ops
      logic [47:0] result;
      logic [47:0] reply;
      integer base;

      // 1) FILE_SEARCH, read mode, matching disc+name -> index 1, error 0.
      base = 15'h6000;
      u_ram.mem[base]     = 48'hB2F8E1B00000; // disc local
      u_ram.mem[base + 1] = 48'd0;            // record marker (not terminator)
      u_ram.mem[base + 2] = 48'h48454C4C4F20; // "HELLO "
      u_ram.mem[base + 3] = 48'd0;            // read mode
      u_ram.mem[base + 5] = 48'h800000000000; // list terminator (1 << 47)
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd2 << 15) | base,
                "e57_file_search_ok", result);
      check48("e57_file_search_ok_a", 48'd0, result);
      reply = u_ram.mem[base + 3];
      check48("e57_file_search_ok_index", 48'd1, {19'd0, reply[28:0]});
      check48("e57_file_search_ok_error", 48'd0, {42'd0, reply[47:42]});

      // 2) FILE_SEARCH, read mode, unknown name -> index 0, error 16.
      base = 15'h6010;
      u_ram.mem[base]     = 48'hB2F8E1B00000;
      u_ram.mem[base + 1] = 48'd0;
      u_ram.mem[base + 2] = 48'h4E4F50452020; // "NOPE  "
      u_ram.mem[base + 3] = 48'd0;
      u_ram.mem[base + 5] = 48'h800000000000;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd2 << 15) | base,
                "e57_file_search_not_found", result);
      reply = u_ram.mem[base + 3];
      check48("e57_file_search_not_found_index", 48'd0, {19'd0, reply[28:0]});
      check48("e57_file_search_not_found_error", 48'd16, {42'd0, reply[47:42]});

      // 3) FILE_SEARCH, write mode on an unknown disc -> index 0, error 8.
      base = 15'h6020;
      u_ram.mem[base]     = 48'hDEADBEEF0000;
      u_ram.mem[base + 1] = 48'd0;
      u_ram.mem[base + 2] = 48'h48454C4C4F20;
      u_ram.mem[base + 3] = 48'h20000000;      // bit 29 = write mode
      u_ram.mem[base + 5] = 48'h800000000000;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd2 << 15) | base,
                "e57_file_search_no_access", result);
      reply = u_ram.mem[base + 3];
      check48("e57_file_search_no_access_index", 48'd0, {19'd0, reply[28:0]});
      check48("e57_file_search_no_access_error", 48'd8, {42'd0, reply[47:42]});
      check48("e57_file_search_no_access_write_preserved", 48'd1,
              {47'd0, reply[29]});

      // 4) FILE_OPEN, unit 27, index 1 -> error 0, other item bits kept.
      base = 15'h6040;
      u_ram.mem[base + 1] = (48'd27 << 36) | (48'd1 << 29) |
                            (48'd1) | (48'h3F << 42);
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_file_open_ok", result);
      check48("e57_file_open_ok_a", 48'd0, result);
      reply = u_ram.mem[base + 1];
      check48("e57_file_open_ok_error", 48'd0, {42'd0, reply[47:42]});
      check48("e57_file_open_ok_unit", 48'd27, {42'd0, reply[41:36]});
      check48("e57_file_open_ok_index", 48'd1, {19'd0, reply[28:0]});
      check48("e57_file_open_ok_write", 48'd1, {47'd0, reply[29]});

      // 5) FILE_OPEN on pre-marked busy unit 28 -> error 16.
      base = 15'h6050;
      u_ram.mem[base + 1] = (48'd28 << 36) | (48'd1);
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_file_open_busy", result);
      reply = u_ram.mem[base + 1];
      check48("e57_file_open_busy_error", 48'd16, {42'd0, reply[47:42]});

      // 6) FILE_OPEN with an unknown catalog index -> error 8.
      base = 15'h6060;
      u_ram.mem[base + 1] = (48'd30 << 36) | (48'd99);
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_file_open_no_access", result);
      reply = u_ram.mem[base + 1];
      check48("e57_file_open_no_access_error", 48'd8, {42'd0, reply[47:42]});

      // 7) SCRATCH_OPEN, unit 29, size 2 (64 zones) -> success.
      base = 15'h6070;
      u_ram.mem[base]     = (48'd29 << 36) | (48'd2);
      u_ram.mem[base + 1] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd4 << 15) | base,
                "e57_scratch_ok", result);
      check48("e57_scratch_ok_a", 48'd0, result);

      // 8) A second SCRATCH_OPEN on unit 29 is disk-busy 16 -> explicit trap
      // (the C# scratch request has no guest reply field).
      base = 15'h6080;
      u_ram.mem[base]     = (48'd29 << 36) | (48'd1);
      u_ram.mem[base + 1] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd4 << 15) | base,
                  "e57_scratch_busy");

      // 9) Missing file catalog (no ack) must trap, never fake success.
      base = 15'h6090;
      u_ram.mem[base]     = 48'hB2F8E1B00000;
      u_ram.mem[base + 1] = 48'd0;
      u_ram.mem[base + 2] = 48'h48454C4C4F20;
      u_ram.mem[base + 3] = 48'd0;
      u_ram.mem[base + 5] = 48'h800000000000;
      file_catalog_enable = 1'b0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd2 << 15) | base,
                  "e57_file_catalog_missing");

      // 10) FILE_OPEN and SCRATCH_OPEN use the same watchdog independently.
      base = 15'h60A0;
      u_ram.mem[base + 1] = (48'd31 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_open_catalog_missing");
      base = 15'h60B0;
      u_ram.mem[base]     = (48'd31 << 36) | 48'd1;
      u_ram.mem[base + 1] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd4 << 15) | base,
                  "e57_scratch_catalog_missing");
      file_catalog_enable = 1'b1;

      // The file catalog nominated slots 1 and 2, which also hold catalog
      // volume images.  Under the explicit ownership policy a file mount must
      // not stay live on a slot another volume wants; release the test's
      // file/scratch units before the later dynamic volume tests reuse them.
      expect_ok(OP_S57, 15'o4000, (48'd1 << 44) | (48'd1 << 42),
                "e57_file_ops_release_mounts", result);
    end

    // -- *71 register-relative terminal output ----------------------------
    begin : e71_register_relative
      logic [47:0] result;
      m_flat[165 +: 15] = 15'h120;  // M12 = print buffer base
      @(negedge clk);
      chars_n = 0;
      expect_ok(OP_S71, 15'h0110, 48'd0,
                "e71_register_relative_output", result);
      if (chars_n !== 3) begin
        $display("MEDIA_TB FAIL e71_register_relative_chars length=%0d", chars_n);
        errors = errors + 1;
      end else begin
        check48("e71_register_relative_char0", 48'h48, {40'd0, chars[0]});
        check48("e71_register_relative_char1", 48'h49, {40'd0, chars[1]});
        check48("e71_register_relative_char2_newline", 48'h0A,
                {40'd0, chars[2]});
      end
    end

    // -- explicit refusals: E71 modes and *57 control ---------------------
    expect_fail(OP_S71, 15'h0130, 48'd0, "e71_puncher_refused");
    expect_fail(OP_S57, 15'o1, 48'd0, "e57_gusev_refused");
    begin : e57_hosted_controls
      logic [47:0] result;
      expect_ok(OP_S57, 15'o0, FLOOR_INPUT, "e57_floor", result);
      check48("e57_floor_a", FLOOR_RESULT, result);
      check48("e57_floor_writes_a", 48'd1, {47'd0, last_result_we});
      expect_ok(OP_S57, 15'o0, FLOOR_TINY, "e57_floor_tiny", result);
      check48("e57_floor_tiny_a", 48'd0, result);

      // Floor boundary coverage.  These literals are the exact results of the
      // pre-pipeline single-cycle b6_floor (verified before the split), so the
      // 2-stage FSM must reproduce them bit for bit.
      // ra == 0 (any exponent) -> 0.
      expect_ok(OP_S57, 15'o0, 48'h000000000000, "e57_floor_zero", result);
      check48("e57_floor_zero_a", 48'h000000000000, result);
      check48("e57_floor_zero_we", 48'd1, {47'd0, last_result_we});
      // d >= 40 boundary (ea == 104) and deep overflow (ea == 127): finished
      // straight from the normalized mantissa, no round-up.
      expect_ok(OP_S57, 15'o0, 48'hD08000000000, "e57_floor_d40", result);
      check48("e57_floor_d40_a", 48'hD08000000000, result);
      expect_ok(OP_S57, 15'o0, 48'hFE8000000000, "e57_floor_d56", result);
      check48("e57_floor_d56_a", 48'hFE8000000000, result);
      // d < 0: positive floors to zero, negative rounds toward -inf.
      expect_ok(OP_S57, 15'o0, 48'h7E8000000000, "e57_floor_dneg_pos", result);
      check48("e57_floor_dneg_pos_a", 48'h000000000000, result);
      expect_ok(OP_S57, 15'o0, 48'h7F8000000000, "e57_floor_dneg_neg", result);
      check48("e57_floor_dneg_neg_a", 48'h810000000000, result);
      // sh == 40 (ea == 64): positive is below 1 -> 0; negative fractional
      // rounds down to -1 with the exponent bumped.
      expect_ok(OP_S57, 15'o0, 48'h808000000000, "e57_floor_sh40_pos", result);
      check48("e57_floor_sh40_pos_a", 48'h000000000000, result);
      expect_ok(OP_S57, 15'o0, 48'h818000000000, "e57_floor_sh40_neg", result);
      check48("e57_floor_sh40_neg_a", 48'h810000000000, result);
      // sh == 1 (ea == 103): positive drops bit 0; negative rounds away.
      expect_ok(OP_S57, 15'o0, 48'hCE8000000001, "e57_floor_sh1_pos", result);
      check48("e57_floor_sh1_pos_a", 48'hCE8000000000, result);
      expect_ok(OP_S57, 15'o0, 48'hCF7FFFFFFFFF, "e57_floor_sh1_neg", result);
      check48("e57_floor_sh1_neg_a", 48'hCF7FFFFFFFFE, result);
      // Negative exact integer: no fractional bits, so only finish's
      // -2^39 representation step applies.
      expect_ok(OP_S57, 15'o0, 48'h8D8000000000, "e57_floor_neg_int", result);
      check48("e57_floor_neg_int_a", 48'h8B0000000000, result);
      // +/- 2^39 mantissa normalization (positive passthrough; negative uses
      // b6_finish_floor's magnitude bump).
      expect_ok(OP_S57, 15'o0, 48'h848000000000, "e57_floor_p39_pos", result);
      check48("e57_floor_p39_pos_a", 48'h848000000000, result);
      expect_ok(OP_S57, 15'o0, 48'h858000000000, "e57_floor_p39_neg", result);
      check48("e57_floor_p39_neg_a", 48'h830000000000, result);
      // h > 39 (negative 2^40 mantissa, the ea line-60 branch) and h < 39
      // (small positive mantissa normalized left).
      expect_ok(OP_S57, 15'o0, 48'hC90000000000, "e57_floor_hgt39", result);
      check48("e57_floor_hgt39_a", 48'hC90000000000, result);
      expect_ok(OP_S57, 15'o0, 48'hC80000100000, "e57_floor_hlt39", result);
      check48("e57_floor_hlt39_a", 48'hA28000000000, result);

      expect_ok(OP_S57, 15'o3, 48'h123456789ABC, "e57_delay_noop", result);
      check48("e57_delay_preserves_a", 48'd0, {47'd0, last_result_we});
      expect_ok(OP_S57, 15'o5, 48'h123456789ABC, "e57_forex_zero", result);
      check48("e57_forex_a", 48'd0, result);
      check48("e57_forex_writes_a", 48'd1, {47'd0, last_result_we});
    end

    // -- release and post-release refusal ---------------------------------
    begin : e57_release
      logic [47:0] result;
      // Per-unit release mask: unit24 is bit47, unit25 is bit46.
      expect_ok(OP_S57, 15'o4000, 48'hC00000000000, "e57_release", result);
      check48("e57_release_a", 48'd0, result);
      expect_ok(OP_S57, 15'o10, TAPE_ID, "e57_find_after_release", result);
      check48("e57_find_after_release_a", 48'd0, result);
      expect_ok(OP_S70, 15'd0, MAPPED_CTRL,
                "e70_physio_after_release", result);
      check48("e70_physio_after_release_word", 48'hB6FBA9D2FC8A, u_ram.mem[0]);
      u_ram.mem[15'h5000] = 48'hABCDEF123456;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 47) | (48'd1 << 38) | (48'd17 << 12) |
                (48'd20 << 30) | (48'd2 << 6) | 48'd1,
                "e70_physio_write_after_release", result);
      check48("e70_physio_clone_writable_after_release", 48'hABCDEF123456,
              u_media_mem.physio_mem[1536]);
      check48("e70_physio_clone_does_not_modify_disk", 48'hB6FBA9D2FC8A,
              u_media_mem.disk_mem[1536]);
      // C# lazily creates an empty image for the released unit, so a read
      // succeeds with zeros instead of trapping.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd21 << 30),
                "e70_disk_after_release_lazy_zero", result);
      check48("e70_disk_after_release_zero0", 48'h0, u_ram.mem[15'h5400]);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 47,
                "e57_release_lazy_after_disk", result);
    end

    // -- dynamic volume catalog: ASSIGN selects the backing disk slot -----
    begin : e57_dynamic_assign
      logic [47:0] result;

      // Real BEMSH volume id on unit24: ASSIGN must find catalog slot1 and
      // switch unit24's E70 backing store from slot0 (MONSYS) to slot1.  A
      // read-only mount may safely share the clean catalog image; the separate
      // writable-copy path is covered by the private-image tests below.
      set_m13(15'd24);
      expect_ok(OP_S57, 15'o2000, BEMSH_ID,
                "e57_dynamic_assign_bemsh", result);
      check48("e57_dynamic_assign_bemsh_unit", 48'd24, result);
      check48("e57_dynamic_attach_slot", 48'd1, {{(48-SLOT_W){1'b0}}, volume_attach_index});
      check48("e57_dynamic_attach_unit", 48'd24, {42'd0, volume_attach_unit});

      // The flat store keeps slot1 at 1 * 294912 words.
      check48("e57_dynamic_bemsh_store_word0", BEMSH_WORD0,
              u_media_mem.disk_mem[294912]);

      // E70 disk read from A: unit24, zone0, page3.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd3 << 30),
                "e70_dynamic_bemsh_read", result);
      check48("e70_dynamic_bemsh_word0", BEMSH_WORD0, u_ram.mem[15'h0C00]);
      check48("e70_dynamic_bemsh_word1", 48'hB39EC0DE0002,
              u_ram.mem[15'h0C01]);
      check48("e70_dynamic_bemsh_word15", 48'hB39EC0DE000F,
              u_ram.mem[15'h0C0F]);

      expect_ok(OP_S57, 15'o10, BEMSH_ID,
                "e57_find_bemsh_after_dynamic", result);
      check48("e57_find_bemsh_after_dynamic_a", 48'd24, result);
      expect_ok(OP_S57, 15'o10, TAPE_ID,
                "e57_find_monsys_after_bemsh", result);
      check48("e57_find_monsys_after_bemsh_a", 48'd0, result);

      // A missing id is an explicit trap, never a silent stale mount.
      set_m13(15'd24);
      expect_fail(OP_S57, 15'o2100, 48'hDEADBEEF0001,
                  "e57_missing_volume_trap");
      expect_ok(OP_S57, 15'o10, BEMSH_ID,
                "e57_find_bemsh_after_missing", result);
      check48("e57_find_bemsh_after_missing_a", 48'd24, result);
    end

    // -- multiple mounted units with different backing slots ---------------
    begin : e57_multi_unit
      logic [47:0] result;

      // MONSYS -> unit25 (slot0), BEMSH -> unit24 (slot1).  Both are safe
      // read-only shares of clean catalog images.
      set_m13(15'd25);
      expect_ok(OP_S57, 15'o2000, TAPE_ID,
                "e57_multi_assign_monsys_25", result);
      check48("e57_multi_assign_monsys_25_unit", 48'd25, result);
      set_m13(15'd24);
      expect_ok(OP_S57, 15'o2000, BEMSH_ID,
                "e57_multi_unit_bemsh", result);
      check48("e57_multi_unit_bemsh_unit", 48'd24, result);
      // The repeated ASSIGN is a same-id no-rebind success, so inspect the
      // still-bound unit rather than the "last attach" summary.
      probe_unit = 6'd24;
      #1;
      check48("e57_multi_attach_slot_bemsh", 48'd1,
              {{(48-SLOT_W){1'b0}}, probe_slot});

      // unit25 reads MONSYS slot0 zone0 (page4), unit24 reads BEMSH slot1
      // zone0 (page3).
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd25 << 12) | (48'd4 << 30),
                "e70_multi_read_monsys_25", result);
      check48("e70_multi_monsys_word0", 48'hEA0000090000,
              u_ram.mem[15'h1000]);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd3 << 30),
                "e70_multi_read_bemsh_24", result);
      check48("e70_multi_bemsh_word0", BEMSH_WORD0, u_ram.mem[15'h0C00]);

      expect_ok(OP_S57, 15'o10, TAPE_ID,
                "e57_multi_find_monsys", result);
      check48("e57_multi_find_monsys_a", 48'd25, result);
      expect_ok(OP_S57, 15'o10, BEMSH_ID,
                "e57_multi_find_bemsh", result);
      check48("e57_multi_find_bemsh_a", 48'd24, result);

      // Release only unit25 (bit46); unit24/BEMSH must stay mounted.
      expect_ok(OP_S57, 15'o4000, 48'h400000000000,
                "e57_multi_release_unit25", result);
      expect_ok(OP_S57, 15'o10, TAPE_ID,
                "e57_multi_find_monsys_after_release", result);
      check48("e57_multi_find_monsys_after_release_a", 48'd0, result);
      expect_ok(OP_S57, 15'o10, BEMSH_ID,
                "e57_multi_find_bemsh_after_release", result);
      check48("e57_multi_find_bemsh_after_release_a", 48'd24, result);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd24 << 12) | (48'd3 << 30),
                "e70_multi_bemsh_after_unit25_release", result);
      check48("e70_multi_bemsh_after_unit25_release_word0", BEMSH_WORD0,
              u_ram.mem[15'h0C00]);
    end

    // -- read-only catalog slot: write request refused, read mount works ---
    begin : e57_readonly_catalog
      logic [47:0] result;

      // The RO volume is normally absent so writable ASSIGNs have a private
      // slot; present it for this read-only test and clear it again afterwards.
      u_media_mem.catalog_present[2] = 1'b1;
      set_m13(15'd26);
      // 0o2100 has the C# E57_WRITE bit (0o100) set; slot2 is read-only.
      expect_fail(OP_S57, 15'o2100, RO_ID,
                  "e57_readonly_write_refused");
      // 0o2000 mounts without turning the read-only image writable.
      expect_ok(OP_S57, 15'o2000, RO_ID,
                "e57_readonly_assign_read", result);
      check48("e57_readonly_assign_read_unit", 48'd26, result);
      check48("e57_readonly_attach_slot", 48'd2,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});

      // A write to the read-only unit26 is dropped (C# WriteFromMemory), so
      // the catalog slot bytes must stay unchanged.
      for (i = 0; i < 1024; i = i + 1)
        u_ram.mem[15'h7800 + i] = 48'hDEAD00000000 + i;
      expect_ok(OP_S70, 15'd0,
                (48'd26 << 12) | (48'd30 << 30),
                "e70_readonly_write_dropped", result);
      check48("e70_readonly_write_untouched", RO_WORD0,
              u_media_mem.disk_mem[2*294912]);
      // A read from slot2 zone0 must still work (page5).
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd26 << 12) | (48'd5 << 30),
                "e70_readonly_read", result);
      check48("e70_readonly_read_word0", RO_WORD0, u_ram.mem[15'h1400]);
      check48("e70_readonly_store_word0", RO_WORD0,
              u_media_mem.disk_mem[2*294912]);
      // Release unit26 and return slot2 to the free private-slot pool.
      expect_ok(OP_S57, 15'o4000, 48'd1 << 45,
                "e57_readonly_release_ro", result);
      u_media_mem.catalog_present[2] = 1'b0;
    end

    // -- physIo clone independence after the dynamic disk switch -----------
    begin : e70_physio_dynamic
      logic [47:0] result;

      // The post-release write above intentionally overwrote the MONSYS
      // physIo fixture sector; restore that fixture first, then prove unit17
      // physIo still reads its own clone (not BEMSH slot1).
      u_media_mem.physio_mem[1536] = 48'hB6FBA9D2FC8A;
      u_media_mem.physio_mem[1537] = 48'h948BC0090113;
      u_media_mem.physio_mem[1791] = 48'h00C00001101D;
      u_ram.mem[15'o3002] = MAPPED_CTRL;
      expect_ok(OP_S70, 15'o3002, 48'd0,
                "e70_physio_independent_after_dynamic_switch", result);
      check48("e70_physio_independent_word0", 48'hB6FBA9D2FC8A,
              u_ram.mem[0]);
      check48("e70_physio_independent_word1", 48'h948BC0090113,
              u_ram.mem[1]);
      check48("e70_physio_clone_fixture_word0", 48'hB6FBA9D2FC8A,
              u_media_mem.physio_mem[1536]);
      // BEMSH still lives in disk slot1, not in the physIo clone.
      check48("e70_physio_does_not_read_bemsh_slot", BEMSH_WORD0,
              u_media_mem.disk_mem[294912]);
    end

    // =====================================================================
    // File-to-volume binding: release every legacy mount, populate three
    // distinct dense slots, then FILE_OPEN/SCRATCH_OPEN and access the bytes
    // through E70.  This is the post-legacy block; it intentionally overwrites
    // the old slot fixtures.
    // =====================================================================
    begin : e57_file_binding
      logic [47:0] result;
      logic [47:0] reply;
      logic [47:0] release_all_mask;
      logic [47:0] fill_mask;
      logic [5:0]  fill_unit;
      integer k;
      integer base;
      integer fill_n;

      // Release units 24, 26, 27 and 29 (24/BEMSH slot1, 26/RO slot2,
      // 27/file slot1, 29/scratch slot2 from the earlier directed tests).
      release_all_mask = (48'd1 << 47) | (48'd1 << 45) |
                         (48'd1 << 44) | (48'd1 << 42);
      expect_ok(OP_S57, 15'o4000, release_all_mask,
                "e57_binding_release_legacy", result);
      check48("e57_binding_release_a", 48'd0, result);

      // FILE_OPEN/SCRATCH_OPEN units are not findable by volume id 0.
      expect_ok(OP_S57, 15'o10, 48'd0,
                "e57_find_zero_ignores_file_mounts", result);
      check48("e57_find_zero_ignores_file_mounts_a", 48'd0, result);
      // The released unit is lazily recreated as an empty zero image.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd27 << 12) | (48'd18 << 30),
                "e70_file_released_legacy_lazy_zero", result);
      check48("e70_file_released_legacy_zero0", 48'h0, u_ram.mem[15'h4800]);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 44,
                "e57_release_lazy_unit27", result);

      // Clean dense backing store; then two file images and one zero scratch.
      for (k = 0; k < 288 * 1024; k = k + 1) begin
        u_media_mem.disk_mem[k]             = 48'd0;
        u_media_mem.disk_mem[k + 294912]    = 48'd0;
        u_media_mem.disk_mem[k + 2*294912]  = 48'd0;
      end
      for (k = 0; k < 1024; k = k + 1) begin
        u_media_mem.disk_mem[k]          = FILE_SLOT0_WORD + k;
        u_media_mem.disk_mem[294912 + k] = FILE_SLOT1_WORD + k;
      end

      // 1) FILE_OPEN unit 32, index 1, write mode -> slot 0, 2 zones.
      base = 15'h6100;
      u_ram.mem[base + 1] = (48'd32 << 36) | (48'd1 << 29) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_file_bind_open_writable", result);
      check48("e57_file_bind_open_writable_a", 48'd0, result);
      reply = u_ram.mem[base + 1];
      check48("e57_file_bind_open_writable_error", 48'd0,
              {42'd0, reply[47:42]});
      check48("e57_file_bind_open_writable_unit", 48'd32,
              {42'd0, reply[41:36]});
      check48("e57_file_bind_open_writable_index", 48'd1,
              {19'd0, reply[28:0]});
      check48("e57_file_bind_open_writable_write", 48'd1,
              {47'd0, reply[29]});
      check48("e57_file_bind_open_writable_slot", 48'd0,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      check48("e57_file_bind_open_writable_attach_unit", 48'd32,
              {42'd0, volume_attach_unit});
      check48("e57_file_bind_open_writable_attach_rw", 48'd1,
              {47'd0, volume_attach_writable});

      // E70 read of the file bytes through unit 32 / slot 0.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd32 << 12) | (48'd9 << 30),
                "e70_file_bind_read", result);
      check48("e70_file_bind_read_word0", FILE_SLOT0_WORD,
              u_ram.mem[15'h2400]);
      check48("e70_file_bind_read_word1", FILE_SLOT0_WORD + 1,
              u_ram.mem[15'h2400 + 1]);
      check48("e70_file_bind_read_last", FILE_SLOT0_WORD + 1023,
              u_ram.mem[15'h2400 + 1023]);

      // E70 write into the writable file mount (zone 1) and read back.
      for (k = 0; k < 1024; k = k + 1)
        u_ram.mem[15'h2800 + k] = SCRATCH_WRITE_WORD + k;
      expect_ok(OP_S70, 15'd0,
                (48'd32 << 12) | (48'd10 << 30) | 48'd1,
                "e70_file_bind_write", result);
      check48("e70_file_bind_write_media0", SCRATCH_WRITE_WORD,
              u_media_mem.disk_mem[1024]);
      check48("e70_file_bind_write_media_last", SCRATCH_WRITE_WORD + 1023,
              u_media_mem.disk_mem[1024 + 1023]);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd32 << 12) | (48'd15 << 30) | 48'd1,
                "e70_file_bind_write_readback", result);
      check48("e70_file_bind_write_readback0", SCRATCH_WRITE_WORD,
              u_ram.mem[15'h3C00]);
      check48("e70_file_bind_write_readback_last", SCRATCH_WRITE_WORD + 1023,
              u_ram.mem[15'h3C00 + 1023]);
      // C# TapeImage reads beyond the file image zero-fill rather than trap.
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd32 << 12) | (48'd9 << 30) | 48'd2,
                "e70_file_bind_zone_read_zero", result);
      check48("e70_file_bind_zone_read_zero0", 48'h0, u_ram.mem[15'h2400]);
      check48("e70_file_bind_zone_read_zero_last", 48'h0,
              u_ram.mem[15'h2400 + 1023]);
      // An out-of-file-zone write is silently dropped (no backing change).
      for (k = 0; k < 1024; k = k + 1)
        u_ram.mem[15'h2800 + k] = 48'hBAD000000000 + k;
      expect_ok(OP_S70, 15'd0,
                (48'd32 << 12) | (48'd10 << 30) | 48'd5,
                "e70_file_bind_zone_write_dropped", result);
      check48("e70_file_bind_zone_write_untouched", 48'h0,
              u_media_mem.disk_mem[5*1024]);

      // 2) FILE_OPEN unit 33 read-only -> slot 1, 1 zone.
      base = 15'h6110;
      u_ram.mem[base + 1] = (48'd33 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_file_bind_open_readonly", result);
      reply = u_ram.mem[base + 1];
      check48("e57_file_bind_open_readonly_error", 48'd0,
              {42'd0, reply[47:42]});
      check48("e57_file_bind_open_readonly_slot", 48'd1,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      check48("e57_file_bind_open_readonly_rw", 48'd0,
              {47'd0, volume_attach_writable});
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd33 << 12) | (48'd11 << 30),
                "e70_file_bind_readonly_read", result);
      check48("e70_file_bind_readonly_word0", FILE_SLOT1_WORD,
              u_ram.mem[15'h2C00]);
      check48("e70_file_bind_readonly_last", FILE_SLOT1_WORD + 1023,
              u_ram.mem[15'h2C00 + 1023]);
      // A read-only file mount drops the write instead of trapping, and a
      // read beyond its single zone zero-fills.
      expect_ok(OP_S70, 15'd0,
                (48'd33 << 12) | (48'd12 << 30),
                "e70_file_bind_readonly_write_dropped", result);
      check48("e70_file_bind_readonly_write_untouched", FILE_SLOT1_WORD,
              u_media_mem.disk_mem[294912]);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd33 << 12) | (48'd11 << 30) | 48'd1,
                "e70_file_bind_readonly_zone_zero", result);
      check48("e70_file_bind_readonly_zone_zero0", 48'h0,
              u_ram.mem[15'h2C00]);
      // Duplicate open on a read-only mounted unit is disk-busy 16.
      base = 15'h6120;
      u_ram.mem[base + 1] = (48'd33 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_file_bind_busy", result);
      reply = u_ram.mem[base + 1];
      check48("e57_file_bind_busy_error", 48'd16, {42'd0, reply[47:42]});
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd33 << 12) | (48'd11 << 30),
                "e70_file_bind_busy_keeps_mount", result);
      check48("e70_file_bind_busy_keeps_mount_word0", FILE_SLOT1_WORD,
              u_ram.mem[15'h2C00]);

      // 3) SCRATCH_OPEN unit 29, size 2 (64 zones) -> slot 2.
      base = 15'h6130;
      u_ram.mem[base]     = (48'd29 << 36) | 48'd2;
      u_ram.mem[base + 1] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd4 << 15) | base,
                "e57_scratch_bind_ok", result);
      check48("e57_scratch_bind_slot", 48'd2,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      check48("e57_scratch_bind_unit", 48'd29,
              {42'd0, volume_attach_unit});
      check48("e57_scratch_bind_rw", 48'd1,
              {47'd0, volume_attach_writable});
      for (k = 0; k < 1024; k = k + 1)
        u_ram.mem[15'h3000 + k] = SCRATCH_WRITE_WORD + k;
      expect_ok(OP_S70, 15'd0,
                (48'd29 << 12) | (48'd12 << 30) | 48'd3,
                "e70_scratch_bind_write", result);
      check48("e70_scratch_bind_write_media0", SCRATCH_WRITE_WORD,
              u_media_mem.disk_mem[2*294912 + 3*1024]);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd29 << 12) | (48'd13 << 30) | 48'd3,
                "e70_scratch_bind_readback", result);
      check48("e70_scratch_bind_readback0", SCRATCH_WRITE_WORD,
              u_ram.mem[15'h3400]);
      check48("e70_scratch_bind_readback_last", SCRATCH_WRITE_WORD + 1023,
              u_ram.mem[15'h3400 + 1023]);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd29 << 12) | (48'd13 << 30) | 48'd64,
                "e70_scratch_zone_zero", result);
      check48("e70_scratch_zone_zero0", 48'h0, u_ram.mem[15'h3400]);

      // 4) Invalid binding: catalog success without a usable slot must trap
      // and must not mount the unit.
      file_force_bad_slot = 1'b1;
      file_bad_slot_valid = 1'b0;
      base = 15'h6140;
      u_ram.mem[base + 1] = (48'd34 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_bind_bad_slot_absent");
      file_bad_slot_valid = 1'b1;
      file_bad_slot       = VOLUME_SLOTS;
      base = 15'h6148;
      u_ram.mem[base + 1] = (48'd34 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_bind_bad_slot_range");
      file_force_bad_slot = 1'b0;
      probe_unit = 6'd34;
      #1;
      check48("e57_file_bind_bad_slot_not_mounted", 48'd0, {47'd0, probe_valid});
      // Units 32/33/29 already hold slots 0/1/2.  Fill any extra slots with
      // lazy images so the no-free-slot failure is exercised for every
      // VOLUME_SLOTS setting (including the 5-slot wrapper).
      fill_mask = 48'd0;
      fill_n    = VOLUME_SLOTS - 3;
      for (k = 0; k < fill_n; k = k + 1) begin
        fill_unit = 6'd50 + k;
        probe_unit = fill_unit;
        expect_ok(OP_S70, 15'd0,
                  (48'd1 << 39) | ({42'd0, fill_unit} << 12) |
                  (48'd20 << 30),
                  "e70_fill_lazy_slot", result);
        fill_mask = fill_mask | (48'd1 << (47 - (fill_unit - 6'd24)));
      end
      // Every dense catalog slot is now bound, so the C#-style E70 lazy
      // mount for unit34 must fail explicitly, not invent a slot.
      expect_fail(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd34 << 12),
                  "e70_file_bind_bad_slot_no_free");

      // A catalog success with an impossible zone bound also traps: the
      // mounted image would otherwise be unbounded or empty.
      file_force_bad_zones = 1'b1;
      file_bad_zones       = 9'd0;
      base = 15'h6190;
      u_ram.mem[base + 1] = (48'd34 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_bind_bad_zones_zero");
      file_bad_zones = 9'd300;
      base = 15'h6198;
      u_ram.mem[base + 1] = (48'd34 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_bind_bad_zones_high");
      file_force_bad_zones = 1'b0;
      probe_unit = 6'd34;
      #1;
      check48("e57_file_bind_bad_zones_not_mounted", 48'd0,
              {47'd0, probe_valid});
      expect_fail(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd34 << 12),
                  "e70_file_bind_bad_zones_no_free");
      if (fill_n > 0)
        expect_ok(OP_S57, 15'o4000, fill_mask,
                  "e57_release_fill_lazy_slots", result);

      // 5) Bad units and oversized scratch are explicit refusals.
      base = 15'h6150;
      u_ram.mem[base + 1] = (48'd23 << 36) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_open_bad_unit_23");
      u_ram.mem[base + 1] = (48'd56 << 36) | 48'd1;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_open_bad_unit_56");
      base = 15'h6160;
      u_ram.mem[base]     = (48'd23 << 36) | 48'd1;
      u_ram.mem[base + 1] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd4 << 15) | base,
                  "e57_scratch_bad_unit_23");
      u_ram.mem[base] = (48'd56 << 36) | 48'd1;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd4 << 15) | base,
                  "e57_scratch_bad_unit_56");
      base = 15'h6170;
      u_ram.mem[base]     = (48'd34 << 36) | 48'd10; // 320 zones > 288
      u_ram.mem[base + 1] = 48'd0;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd4 << 15) | base,
                  "e57_scratch_oversize_refused");

      // 6) Bounded 63-entry list walks: a missing terminator traps.
      base = 15'h7000;
      u_ram.mem[base] = FILE_LOCAL;
      for (k = 0; k < 65; k = k + 1) begin
        u_ram.mem[base + 1 + 4*k] = 48'h1; // not the 1<<47 terminator
        u_ram.mem[base + 2 + 4*k] = file_match_name;
        u_ram.mem[base + 3 + 4*k] = 48'd0;
      end
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd2 << 15) | base,
                  "e57_file_search_missing_terminator");
      base = 15'h7200;
      for (k = 0; k < 65; k = k + 1)
        u_ram.mem[base + 1 + k] = (48'd30 << 36) | 48'd99; // no-access each
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_open_missing_terminator");

      // 7) File/volume release and change-status remain C# throwers.
      base = 15'h6000;
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd1 << 15) | base,
                  "e57_release_volume_op_refused");
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd5 << 15) | base,
                  "e57_release_file_refused");
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd6 << 15) | base,
                  "e57_release_all_refused");
      expect_fail(OP_S57, 15'o77777,
                  E57_KEY | (48'd31 << 15) | base,
                  "e57_change_status_op_refused");

      // 8) RELEASE clears the RTL binding and the catalog busy bit.  A later
      // E70 access lazily creates an empty zero image (C# MountTape(0,unit)).
      expect_ok(OP_S57, 15'o4000, 48'd1 << 39,
                "e57_file_release_unit32", result);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd32 << 12) | (48'd16 << 30),
                "e70_file_after_release_lazy_zero", result);
      check48("e70_file_after_release_zero0", 48'h0, u_ram.mem[15'h4000]);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 39,
                "e57_release_lazy_unit32", result);
      // Unit 33 is still mounted; release it too so the extra-slot test sees
      // a clean unit bank.
      expect_ok(OP_S57, 15'o4000, (48'd1 << 38) | (48'd1 << 42),
                "e57_file_release_unit33_and_scratch", result);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd29 << 12) | (48'd17 << 30),
                "e70_scratch_after_release_lazy_zero", result);
      check48("e70_scratch_after_release_zero0", 48'h0, u_ram.mem[15'h4400]);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 42,
                "e57_release_lazy_scratch", result);
    end

    // =====================================================================
    // Units 40..55, C# ASSIGN-on-mounted semantics, lazy auto-mount,
    // logical-zero empty images and attach notification.
    // =====================================================================
    begin : e57_wide_units
      logic [47:0] result;
      logic [47:0] reply;
      logic [47:0] release_mask_wide;
      localparam logic [47:0] SLOT0_WIDE = 48'h404000000000;
      localparam logic [47:0] SLOT1_WIDE = 48'h505000000000;
      localparam logic [47:0] CONFIG_ID  = 48'hCAFE00000041;
      integer base;
      integer k;
      integer attaches_before;

      // Refresh two dense slots with distinct known bytes.
      for (k = 0; k < 1024; k = k + 1) begin
        u_media_mem.disk_mem[k]          = SLOT0_WIDE + k;
        u_media_mem.disk_mem[294912 + k] = SLOT1_WIDE + k;
      end

      // Device configuration mount also raises the attach notification.
      @(negedge clk);
      media_config_we_i = 1'b1;
      media_unit_i      = 6'd41;
      media_tape_id_i   = CONFIG_ID;
      media_present_i   = 1'b1;
      media_writable_i  = 1'b1;
      @(posedge clk); #1;
      media_config_we_i = 1'b0;
      // The monitor samples the one-cycle pulse on the following edge.
      @(posedge clk); #1;
      check48("e57_config_attach_unit", 48'd41, {42'd0, attach_last_unit});
      check48("e57_config_attach_slot", 48'd0,
              {{(48-SLOT_W){1'b0}}, attach_last_slot});
      check48("e57_config_attach_kind", 48'd1, {46'd0, attach_last_kind});
      check48("e57_config_attach_mask", 48'd1, {47'd0, attach_seen_mask[30]});
      probe_unit = 6'd41;
      #1;
      check48("e57_config_attach_probe_valid", 48'd1, {47'd0, probe_valid});
      expect_ok(OP_S57, 15'o4000, 48'd1 << 30,
                "e57_release_config_unit41", result);

      // ASSIGN unit40 with the MONSYS id -> independent private copy in the
      // lowest absent slot (slot2), never the catalog slot0 itself.
      set_m13(15'd40);
      expect_ok(OP_S57, 15'o2100, TAPE_ID, "e57_assign_unit40", result);
      check48("e57_assign_unit40_a", 48'd40, result);
      check48("e57_assign_unit40_attach_unit", 48'd40, {42'd0, attach_last_unit});
      check48("e57_assign_unit40_attach_slot", 48'd2,
              {{(48-SLOT_W){1'b0}}, attach_last_slot});
      check48("e57_assign_unit40_attach_kind", 48'd0,
              {46'd0, attach_last_kind});
      check48("e57_assign_unit40_attach_mask", 48'd1,
              {47'd0, attach_seen_mask[31]});
      probe_unit = 6'd40;
      #1;
      check48("e57_assign_unit40_probe_valid", 48'd1, {47'd0, probe_valid});
      check48("e57_assign_unit40_probe_slot", 48'd2,
              {{(48-SLOT_W){1'b0}}, probe_slot});
      check48("e57_assign_unit40_probe_zones", 48'd288,
              {39'd0, probe_zones});
      check48("e57_assign_unit40_probe_id", TAPE_ID, probe_tape_id);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd40 << 12) | (48'd22 << 30),
                "e70_unit40_read", result);
      check48("e70_unit40_word0", SLOT0_WIDE, u_ram.mem[15'h5800]);

      // Same id on an already-mounted unit: success, no rebind, no new
      // attach notification.
      attaches_before = attach_count;
      expect_ok(OP_S57, 15'o2100, TAPE_ID,
                "e57_assign_unit40_same_id", result);
      check48("e57_assign_unit40_same_id_a", 48'd40, result);
      check48("e57_assign_unit40_same_id_no_attach", attaches_before,
              attach_count);
      // Different id on a mounted unit: explicit failure, not a silent
      // rebind.  The old backing slot must still be readable.
      expect_fail(OP_S57, 15'o2100, BEMSH_ID,
                  "e57_assign_unit40_diff_id_refused");
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd40 << 12) | (48'd22 << 30),
                "e70_unit40_survives_diff_id", result);
      check48("e70_unit40_survives_diff_id_word0", SLOT0_WIDE,
              u_ram.mem[15'h5800]);

      // Unit55 ASSIGN with BEMSH id -> safe read-only share of catalog slot1.
      set_m13(15'd55);
      expect_ok(OP_S57, 15'o2000, BEMSH_ID, "e57_assign_unit55", result);
      check48("e57_assign_unit55_a", 48'd55, result);
      check48("e57_assign_unit55_slot", 48'd1,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      check48("e57_assign_unit55_attach_mask", 48'd1,
              {47'd0, attach_seen_mask[16]});
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd55 << 12) | (48'd23 << 30),
                "e70_unit55_read", result);
      check48("e70_unit55_word0", SLOT1_WIDE, u_ram.mem[15'h5C00]);

      // RELEASE both wide units: unit40 is bit31, unit55 is bit16.
      release_mask_wide = (48'd1 << 31) | (48'd1 << 16);
      expect_ok(OP_S57, 15'o4000, release_mask_wide,
                "e57_release_unit40_unit55", result);

      // E70 lazy MountTape(0, unit) on unmounted unit55 -> empty 288-zone
      // read-only image in the lowest free slot (slot0).  Reads are zero and
      // do not touch the unrelated slot0 bytes.
      probe_unit = 6'd55;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd55 << 12) | (48'd24 << 30),
                "e70_unit55_lazy_mount_zero", result);
      check48("e70_unit55_lazy_zero0", 48'h0, u_ram.mem[15'h6000]);
      check48("e70_unit55_lazy_zero_last", 48'h0, u_ram.mem[15'h6000 + 1023]);
      check48("e70_unit55_lazy_attach_unit", 48'd55,
              {42'd0, attach_last_unit});
      check48("e70_unit55_lazy_attach_kind", 48'd3,
              {46'd0, attach_last_kind});
      check48("e70_unit55_lazy_attach_zero", 48'd1,
              {47'd0, attach_last_zero});
      check48("e70_unit55_lazy_probe_valid", 48'd1, {47'd0, probe_valid});
      check48("e70_unit55_lazy_probe_zero", 48'd1, {47'd0, probe_zero});
      check48("e70_unit55_lazy_probe_slot", 48'd0,
              {{(48-SLOT_W){1'b0}}, probe_slot});
      check48("e70_unit55_lazy_probe_id", 48'd0, probe_tape_id);
      // A write is dropped, and the reused slot0 bytes remain intact.
      u_ram.mem[15'h6000] = 48'hDEADBEEF0055;
      expect_ok(OP_S70, 15'd0,
                (48'd55 << 12) | (48'd24 << 30),
                "e70_unit55_lazy_write_dropped", result);
      check48("e70_unit55_lazy_slot_untouched", SLOT0_WIDE,
              u_media_mem.disk_mem[0]);
      // C# MountTape(0, unit) inserts the empty image into _disksByTapeId, so
      // FIND 0 reports the lazily mounted unit.
      expect_ok(OP_S57, 15'o10, 48'd0, "e57_find_lazy_zero", result);
      check48("e57_find_lazy_zero_a", 48'd55, result);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 16,
                "e57_release_lazy_unit55", result);

      // FILE_OPEN now accepts unit40 too (bank widened to 24..55).
      base = 15'h6300;
      u_ram.mem[base + 1] = (48'd40 << 36) | (48'd1 << 29) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_file_open_unit40_ok", result);
      reply = u_ram.mem[base + 1];
      check48("e57_file_open_unit40_error", 48'd0, {42'd0, reply[47:42]});
      check48("e57_file_open_unit40_slot", 48'd2,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      probe_unit = 6'd40;
      #1;
      check48("e57_file_open_unit40_probe_valid", 48'd1, {47'd0, probe_valid});
      expect_ok(OP_S57, 15'o4000, 48'd1 << 31,
                "e57_release_file_unit40", result);

      // A real read-only ASSIGN on the now-free unit55 shares catalog slot0.
      set_m13(15'd55);
      expect_ok(OP_S57, 15'o2000, TAPE_ID,
                "e57_assign_unit55_monsys", result);
      check48("e57_assign_unit55_monsys_slot", 48'd0,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd55 << 12) | (48'd25 << 30),
                "e70_unit55_monsys_read", result);
      check48("e70_unit55_monsys_word0", SLOT0_WIDE, u_ram.mem[15'h6400]);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 16,
                "e57_release_unit55_monsys", result);
    end

    // Optional parameterization proof: only the 5-slot wrapper reaches here.
    if (VOLUME_SLOTS > 4) begin : e57_extra_slot
      logic [47:0] result;
      localparam logic [47:0] EXTRA_ID = 48'h5A5A12345678;
      integer k;
      integer extra_slot;
      // Configure and populate the last catalog slot after the legacy
      // fixtures are no longer needed.  In a real integration the environment
      // would load this image through the media memory port.  A variable index
      // keeps this block compilable for the default 3-slot instance, which
      // never executes it.
      extra_slot = VOLUME_SLOTS - 1;
      u_media_mem.catalog_ids[extra_slot]      = EXTRA_ID;
      u_media_mem.catalog_present[extra_slot]  = 1'b1;
      u_media_mem.catalog_writable[extra_slot] = 1'b1;
      for (k = 0; k < 1024; k = k + 1)
        u_media_mem.disk_mem[extra_slot*294912 + k] = 48'h4A4A00000000 + k;
      set_m13(15'd37);
      // The extra catalog slot is a clean read-only image; mounting it
      // read-only proves the parameterized slot/address path directly.
      expect_ok(OP_S57, 15'o2000, EXTRA_ID,
                "e57_extra_slot4_assign", result);
      check48("e57_extra_slot4_assign_a", 48'd37, result);
      check48("e57_extra_slot4_attach_index", 48'd4,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd37 << 12) | (48'd14 << 30),
                "e70_extra_slot4_read", result);
      check48("e70_extra_slot4_word0", 48'h4A4A00000000,
              u_ram.mem[15'h3800]);
      check48("e70_extra_slot4_word1", 48'h4A4A00000001,
              u_ram.mem[15'h3800 + 1]);
      expect_ok(OP_S57, 15'o10, EXTRA_ID,
                "e57_extra_slot4_find", result);
      check48("e57_extra_slot4_find_a", 48'd37, result);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 34,
                "e57_extra_slot4_release", result);
    end else begin : e57_no_extra_slot
      $display("MEDIA_INFO extra_slot_test_skipped VOLUME_SLOTS=%0d",
               VOLUME_SLOTS);
    end

    // =====================================================================
    // E57 residual edge cases: configuration detach notification, explicit
    // dense-slot ownership, C#-matching FIND for duplicate id 0, and
    // lazy-vs-catalog slot isolation.
    // =====================================================================
    begin : e57_residual_edges
      logic [47:0] result;
      logic [47:0] release_all;
      localparam logic [47:0] DETACH_ID = 48'hDE7A00000042;
      localparam logic [47:0] SLOT0_WIDE = 48'h404000000000;
      integer base;
      integer attaches_before;
      integer releases_before;
      integer k;

      // Clean unit bank so the ownership checks are deterministic.  Bits
      // 47:16 cover units 24..55.
      release_all = 48'hFFFFFFFFFFFF;
      expect_ok(OP_S57, 15'o4000, release_all,
                "e57_residual_release_all", result);
      check48("e57_residual_all_released", 48'd0,
              {16'd0, media_valid_mask});
      check48("e57_residual_slots_free", 48'h0,
              {{(48-VOLUME_SLOTS){1'b0}}, media_slot_owned_mask});

      // Device configuration attach on unit42, then detach via
      // media_present_i=0.  The detach must emit the release notification and
      // clear the catalog busy bit for unit42 (index 18).
      @(negedge clk);
      media_config_we_i = 1'b1;
      media_unit_i      = 6'd42;
      media_tape_id_i   = DETACH_ID;
      media_present_i   = 1'b1;
      media_writable_i  = 1'b1;
      @(posedge clk); #1;
      media_config_we_i = 1'b0;
      @(posedge clk); #1;
      check48("e57_residual_config_attach", 48'd42,
              {42'd0, attach_last_unit});
      check48("e57_residual_config_attach_kind", 48'd1,
              {46'd0, attach_last_kind});
      check48("e57_residual_config_attach_slot_owned", 48'd1,
              {47'd0, media_slot_owned_mask[0]});
      check48("e57_residual_config_busy_set", 48'd1,
              {47'd0, file_busy_q[18]});
      probe_unit = 6'd42;
      #1;
      check48("e57_residual_config_probe_valid", 48'd1, {47'd0, probe_valid});

      attaches_before = attach_count;
      releases_before = release_count;
      @(negedge clk);
      media_config_we_i = 1'b1;
      media_unit_i      = 6'd42;
      media_present_i   = 1'b0;
      media_writable_i  = 1'b0;
      @(posedge clk); #1;
      media_config_we_i = 1'b0;
      // The detach arrives while the previous attach's background index
      // rebuild is running, so it is queued behind it.  Wait for busy_o to
      // clear before sampling the committed catalog state.
      @(posedge clk); #1;
      while (busy_o) @(posedge clk);
      #1;
      check48("e57_residual_config_detach_release", releases_before + 1,
              release_count);
      check48("e57_residual_config_detach_mask", 48'd1,
              {47'd0, release_seen_mask[29]});
      check48("e57_residual_config_detach_no_attach", attaches_before,
              attach_count);
      check48("e57_residual_config_busy_cleared", 48'd0,
              {47'd0, file_busy_q[18]});
      check48("e57_residual_config_findable_cleared", 48'd0,
              {47'd0, media_findable_mask[18]});
      check48("e57_residual_config_detach_probe", 48'd0, {47'd0, probe_valid});
      check48("e57_residual_config_detach_slots", 48'h0,
              {{(48-VOLUME_SLOTS){1'b0}}, media_slot_owned_mask});
      expect_ok(OP_S57, 15'o10, DETACH_ID,
                "e57_residual_config_detach_find", result);
      check48("e57_residual_config_detach_find_a", 48'd0, result);

      // Two lazy id-0 mounts own distinct slots.  C# _disksByTapeId[0]
      // points at the most recent mount, so FIND 0 reports unit39, not the
      // lowest unit38.
      probe_unit = 6'd38;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd38 << 12) | (48'd24 << 30),
                "e70_residual_lazy38", result);
      probe_unit = 6'd39;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd39 << 12) | (48'd24 << 30),
                "e70_residual_lazy39", result);
      probe_unit = 6'd38;
      #1;
      check48("e57_residual_lazy38_probe_slot", 48'd0,
              {{(48-SLOT_W){1'b0}}, probe_slot});
      probe_unit = 6'd39;
      #1;
      check48("e57_residual_lazy39_probe_slot", 48'd1,
              {{(48-SLOT_W){1'b0}}, probe_slot});
      check48("e57_residual_lazy_slot0_owned", 48'd1,
              {47'd0, media_slot_owned_mask[0]});
      check48("e57_residual_lazy_slot1_owned", 48'd1,
              {47'd0, media_slot_owned_mask[1]});
      // Overlaying the unmounted catalog image in slot0 is byte-safe: the
      // logically-zero lazy image never writes its nominal slot.
      check48("e57_residual_lazy_overlay_catalog_untouched", SLOT0_WIDE,
              u_media_mem.disk_mem[0]);
      expect_ok(OP_S57, 15'o10, 48'd0,
                "e57_residual_find_zero_recent", result);
      check48("e57_residual_find_zero_recent_a", 48'd39, result);

      // Two lazy images may overlay catalog slots without corrupting them:
      // the catalog bytes are untouched and a later mount can still use them.
      // Release the most recent lazy mount: FIND falls back to unit38.
      expect_ok(OP_S57, 15'o4000, 48'd1 << 32,
                "e57_residual_release_lazy39", result);
      expect_ok(OP_S57, 15'o10, 48'd0,
                "e57_residual_find_zero_after_release", result);
      check48("e57_residual_find_zero_after_release_a", 48'd38, result);
      check48("e57_residual_slot1_free", 48'd0,
              {47'd0, media_slot_owned_mask[1]});

      // Release the remaining lazy image: slot0 becomes available again.
      expect_ok(OP_S57, 15'o4000, 48'd1 << 33,
                "e57_residual_release_lazy38", result);
      expect_ok(OP_S57, 15'o10, 48'd0,
                "e57_residual_find_zero_empty", result);
      check48("e57_residual_find_zero_empty_a", 48'd0, result);
      check48("e57_residual_slots_free_after_lazy", 48'h0,
              {{(48-VOLUME_SLOTS){1'b0}}, media_slot_owned_mask});

      // FILE_OPEN on unit32 now succeeds into the freed slot0.
      base = 15'h6610;
      u_ram.mem[base + 1] = (48'd32 << 36) | (48'd1 << 29) | 48'd1;
      u_ram.mem[base + 2] = 48'd0;
      expect_ok(OP_S57, 15'o77777,
                E57_KEY | (48'd3 << 15) | base,
                "e57_residual_file_after_release_ok", result);
      check48("e57_residual_file_after_release_slot", 48'd0,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      expect_ok(OP_S57, 15'o4000, 48'd1 << 39,
                "e57_residual_release_file32", result);

      // A real read-only ASSIGN into the freed slot0 now works and reads the
      // catalog image bytes, proving lazy release returns ownership.
      set_m13(15'd40);
      expect_ok(OP_S57, 15'o2000, TAPE_ID,
                "e57_residual_assign_after_lazy_release", result);
      check48("e57_residual_assign_after_lazy_a", 48'd40, result);
      check48("e57_residual_assign_after_lazy_slot", 48'd0,
              {{(48-SLOT_W){1'b0}}, volume_attach_index});
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd40 << 12) | (48'd24 << 30),
                "e70_residual_assign_after_lazy_read", result);
      check48("e70_residual_assign_after_lazy_word0", SLOT0_WIDE,
              u_ram.mem[15'h6000]);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 31,
                "e57_residual_release_unit40", result);

      // Configuration read-only behaviour matches TapeImage: reads inside
      // the 288-zone image work, out-of-zone reads zero-fill, and writes are
      // dropped because the configured image is read-only.
      @(negedge clk);
      media_config_we_i = 1'b1;
      media_unit_i      = 6'd43;
      media_tape_id_i   = 48'hDE7A00000043;
      media_present_i   = 1'b1;
      media_writable_i  = 1'b0;
      @(posedge clk); #1;
      media_config_we_i = 1'b0;
      @(posedge clk); #1;
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd43 << 12) | (48'd25 << 30),
                "e70_residual_config_readonly_read", result);
      check48("e70_residual_config_readonly_word0", SLOT0_WIDE,
              u_ram.mem[15'h6400]);
      for (k = 0; k < 1024; k = k + 1)
        u_ram.mem[15'h6400 + k] = 48'h0BAD00000000 + k;
      expect_ok(OP_S70, 15'd0,
                (48'd43 << 12) | (48'd25 << 30),
                "e70_residual_config_readonly_write_dropped", result);
      check48("e70_residual_config_readonly_untouched", SLOT0_WIDE,
              u_media_mem.disk_mem[0]);
      expect_ok(OP_S70, 15'd0,
                (48'd1 << 39) | (48'd43 << 12) | (48'd26 << 30) | 48'd288,
                "e70_residual_config_zone288_zero", result);
      check48("e70_residual_config_zone288_word0", 48'h0,
              u_ram.mem[15'h6800]);
      expect_ok(OP_S57, 15'o4000, 48'd1 << 28,
                "e57_residual_release_config43", result);
    end

    // =====================================================================
    // Final E57 slot-ownership / FIND-index / private-writable policy tests.
    // =====================================================================
    begin : e57_final_policy
      logic [47:0] result;
      localparam logic [47:0] RELEASE_ALL = 48'hFFFFFFFFFFFF;

      // -- ASSIGN write on a read-only catalog volume stays an explicit trap
      // and leaves both the unit bank and the dense-slot bitmap unchanged.
      begin : e57_ro_volume_write_trap
        integer attaches_before;
        integer k;
        localparam logic [47:0] RO_FINAL = 48'h0F0F00000000;
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_final_release_all", result);
        u_media_mem.catalog_present[2] = 1'b1;
        for (k = 0; k < 1024; k = k + 1)
          u_media_mem.disk_mem[2*294912 + k] = RO_FINAL + k;
        attaches_before = attach_count;
        set_m13(15'd26);
        expect_fail(OP_S57, 15'o2100, RO_ID,
                    "e57_ro_volume_write_trap_state");
        check48("e57_ro_volume_write_no_attach", attaches_before,
                attach_count);
        probe_unit = 6'd26;
        #1;
        check48("e57_ro_volume_write_unchanged", 48'd0, {47'd0, probe_valid});
        check48("e57_ro_volume_write_slot_free", 48'd0,
                {47'd0, media_slot_owned_mask[2]});
        expect_ok(OP_S57, 15'o2000, RO_ID,
                  "e57_ro_volume_read_after_trap", result);
        check48("e57_ro_volume_read_unit", 48'd26, result);
        probe_unit = 6'd26;
        #1;
        check48("e57_ro_volume_read_slot", 48'd2,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        expect_ok(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd26 << 12) | (48'd6 << 30),
                  "e57_ro_volume_read_data", result);
        check48("e57_ro_volume_read_word0", RO_FINAL, u_ram.mem[15'h1800]);
        expect_ok(OP_S57, 15'o4000, 48'd1 << 45,
                  "e57_ro_volume_release", result);
        u_media_mem.catalog_present[2] = 1'b0;
      end

      // -- A first writable ASSIGN with no absent slot anywhere traps: it must
      // not fall back to mutating the catalog image itself.
      begin : e57_writable_no_absent
        integer s;
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_no_absent_release_all", result);
        for (s = 2; s < VOLUME_SLOTS; s = s + 1)
          u_media_mem.catalog_present[s] = 1'b1;
        set_m13(15'd40);
        expect_fail(OP_S57, 15'o2100, TAPE_ID,
                    "e57_writable_no_absent_refused");
        probe_unit = 6'd40;
        #1;
        check48("e57_writable_no_absent_not_mounted", 48'd0,
                {47'd0, probe_valid});
        for (s = 2; s < VOLUME_SLOTS; s = s + 1)
          u_media_mem.catalog_present[s] = 1'b0;
      end

      // -- _disksByTapeId: most recent on mount, oldest insertion-order
      // fallback when the indexed unit is released, and no change when a
      // non-indexed duplicate is released.  Mount order intentionally differs
      // from unit-number order (30 then 24 then 27).
      begin : e57_find_index_order
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_find_release_all", result);
        set_m13(15'd30);
        expect_ok(OP_S57, 15'o2000, TAPE_ID, "e57_find_insert_a", result);
        set_m13(15'd24);
        expect_ok(OP_S57, 15'o2000, TAPE_ID, "e57_find_insert_b", result);
        set_m13(15'd27);
        expect_ok(OP_S57, 15'o2000, TAPE_ID, "e57_find_insert_c", result);
        // Three read-only mounts of one id safely share the catalog slot.
        probe_unit = 6'd30;
        #1;
        check48("e57_find_share_slot0", 48'd0,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        probe_unit = 6'd24;
        #1;
        check48("e57_find_share_slot1", 48'd0,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        probe_unit = 6'd27;
        #1;
        check48("e57_find_share_slot2", 48'd0,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        check48("e57_find_share_owned", 48'd1,
                {47'd0, media_slot_owned_mask[0]});
        expect_ok(OP_S57, 15'o10, TAPE_ID,
                  "e57_find_three_recent", result);
        check48("e57_find_three_recent_a", 48'd27, result);
        // Release the indexed (most recent) unit.  C# rebuilds the id index by
        // walking insertion order, so the oldest mount (unit30), not unit24,
        // becomes the entry.
        expect_ok(OP_S57, 15'o4000, 48'd1 << 44,
                  "e57_find_release_indexed", result);
        expect_ok(OP_S57, 15'o10, TAPE_ID,
                  "e57_find_fallback_oldest", result);
        check48("e57_find_fallback_oldest_a", 48'd30, result);
        // Releasing a non-indexed duplicate leaves the index unchanged.
        expect_ok(OP_S57, 15'o4000, 48'd1 << 47,
                  "e57_find_release_nonindexed_unit", result);
        expect_ok(OP_S57, 15'o10, TAPE_ID,
                  "e57_find_release_nonindexed", result);
        check48("e57_find_release_nonindexed_a", 48'd30, result);
        // Releasing the final indexed match clears the id.
        expect_ok(OP_S57, 15'o4000, 48'd1 << 41,
                  "e57_find_release_last", result);
        expect_ok(OP_S57, 15'o10, TAPE_ID,
                  "e57_find_three_cleared", result);
        check48("e57_find_three_cleared_a", 48'd0, result);
      end

      // -- No free dense slot: a second writable mount is refused explicitly
      // instead of aliasing the first unit's image.  This runs for the default
      // 3-slot and the 5-slot wrapper (extra slots are filled with lazy
      // images so the allocator sees a full bank).
      begin : e57_writable_no_free
        logic [5:0] fill_unit;
        integer fill_n;
        integer k;
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_no_free_release_all", result);
        set_m13(15'd40);
        expect_ok(OP_S57, 15'o2100, TAPE_ID,
                  "e57_no_free_first_writable", result);
        fill_n = VOLUME_SLOTS - 1;
        for (k = 0; k < fill_n; k = k + 1) begin
          fill_unit = 6'd50 + k;
          probe_unit = fill_unit;
          expect_ok(OP_S70, 15'd0,
                    (48'd1 << 39) | ({42'd0, fill_unit} << 12) |
                    (48'd20 << 30),
                    "e57_no_free_fill_lazy", result);
        end
        set_m13(15'd41);
        expect_fail(OP_S57, 15'o2100, TAPE_ID,
                    "e57_writable_no_free_refused");
        probe_unit = 6'd41;
        #1;
        check48("e57_writable_no_free_not_mounted", 48'd0,
                {47'd0, probe_valid});
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_no_free_release_lazy", result);
      end

      // -- A writable image that has been written cannot serve as a pristine
      // source for a new independent mount.  A device configuration binds
      // unit40 directly to catalog slot0; writing it dirties the source.  Both
      // writable and read-only ASSIGNs that would need a private copy then trap
      // rather than fabricate a snapshot.
      begin : e57_dirty_source
        integer k;
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_dirty_release_all", result);
        set_m13(15'd40);
        @(negedge clk);
        media_config_we_i = 1'b1;
        media_unit_i      = 6'd40;
        media_tape_id_i   = TAPE_ID;
        media_present_i   = 1'b1;
        media_writable_i  = 1'b1;
        @(posedge clk); #1;
        media_config_we_i = 1'b0;
        @(negedge clk);
        probe_unit = 6'd40;
        #1;
        check48("e57_dirty_source_mount", 48'd1, {47'd0, probe_valid});
        for (k = 0; k < 1024; k = k + 1)
          u_ram.mem[15'h7000 + k] = 48'hD1D100000000 + k;
        expect_ok(OP_S70, 15'd0,
                  (48'd40 << 12) | (48'd28 << 30) | 48'd1,
                  "e57_dirty_make_dirty", result);
        set_m13(15'd41);
        expect_fail(OP_S57, 15'o2100, TAPE_ID,
                    "e57_dirty_source_refused");
        set_m13(15'd42);
        expect_fail(OP_S57, 15'o2000, TAPE_ID,
                    "e57_ro_dirty_source_refused");
        probe_unit = 6'd41;
        #1;
        check48("e57_dirty_not_mounted", 48'd0, {47'd0, probe_valid});
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_dirty_release", result);
      end

      // -- FILE_OPEN / SCRATCH_OPEN must not join a writable owner's slot;
      // a read-only file mount may share a read-only volume image.
      begin : e57_file_slot_policy
        integer base;
        logic [47:0] reply;
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_file_policy_release_all", result);
        set_m13(15'd40);
        expect_ok(OP_S57, 15'o2100, TAPE_ID,
                  "e57_file_policy_writable_owner", result);
        check48("e57_file_policy_writable_slot", 48'd2,
                {{(48-SLOT_W){1'b0}}, volume_attach_index});
        file_force_bad_slot = 1'b1;
        file_bad_slot_valid = 1'b1;
        file_bad_slot       = 2;
        // Read-only FILE_OPEN on a writable-owned slot.
        base = 15'h3000;
        u_ram.mem[base + 1] = (48'd41 << 36) | 48'd1;
        u_ram.mem[base + 2] = 48'd0;
        expect_fail(OP_S57, 15'o77777,
                    E57_KEY | (48'd3 << 15) | base,
                    "e57_file_read_writable_slot_refused");
        // Writable FILE_OPEN on an owned slot.
        base = 15'h3010;
        u_ram.mem[base + 1] = (48'd41 << 36) | (48'd1 << 29) | 48'd1;
        u_ram.mem[base + 2] = 48'd0;
        expect_fail(OP_S57, 15'o77777,
                    E57_KEY | (48'd3 << 15) | base,
                    "e57_file_write_shared_slot_refused");
        // SCRATCH_OPEN needs an exclusive slot.
        base = 15'h3020;
        u_ram.mem[base]     = (48'd41 << 36) | 48'd1;
        u_ram.mem[base + 1] = 48'd0;
        expect_fail(OP_S57, 15'o77777,
                    E57_KEY | (48'd4 << 15) | base,
                    "e57_scratch_shared_slot_refused");
        probe_unit = 6'd41;
        #1;
        check48("e57_file_policy_not_mounted", 48'd0,
                {47'd0, probe_valid});
        expect_ok(OP_S57, 15'o4000, 48'd1 << 31,
                  "e57_file_policy_release_owner", result);
        // Occupying the slot read-only makes read-only sharing safe.
        file_bad_slot = 0;
        set_m13(15'd24);
        expect_ok(OP_S57, 15'o2000, TAPE_ID,
                  "e57_file_policy_ro_owner", result);
        base = 15'h3030;
        u_ram.mem[base + 1] = (48'd41 << 36) | 48'd1;
        u_ram.mem[base + 2] = 48'd0;
        expect_ok(OP_S57, 15'o77777,
                  E57_KEY | (48'd3 << 15) | base,
                  "e57_file_read_ro_shared_ok", result);
        reply = u_ram.mem[base + 1];
        check48("e57_file_read_ro_shared_error", 48'd0,
                {42'd0, reply[47:42]});
        probe_unit = 6'd41;
        #1;
        check48("e57_file_read_ro_shared_slot", 48'd0,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        file_force_bad_slot = 1'b0;
        expect_ok(OP_S57, 15'o4000,
                  (48'd1 << 47) | (48'd1 << 30),
                  "e57_file_policy_release_all", result);
      end

      // -- 5-slot proof: every writable mount gets an independent private
      // absent slot copied from the clean catalog image; writes to either unit
      // stay isolated.  A read-only mount of the still-clean source shares that
      // source safely.  Releasing a private image returns its slot for reuse.
      if (VOLUME_SLOTS > 4) begin : e57_writable_private_copy
        localparam logic [47:0] PRIV0 = 48'hA11A00000000;
        localparam logic [47:0] PRIVW = 48'hB22B00000000;
        localparam logic [47:0] PRIVX = 48'hC33C00000000;
        integer k;
        logic [47:0] value;
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_priv_release_all", result);
        // Slots 3 and 4 (like slot 2) are vacant so the allocator has safe
        // private images; present catalog volume images stay intact.
        u_media_mem.catalog_present[3] = 1'b0;
        u_media_mem.catalog_present[4] = 1'b0;
        for (k = 0; k < 1024; k = k + 1)
          u_media_mem.disk_mem[k] = PRIV0 + k;
        set_m13(15'd40);
        expect_ok(OP_S57, 15'o2100, TAPE_ID,
                  "e57_priv_first_writable", result);
        probe_unit = 6'd40;
        #1;
        check48("e57_priv_first_slot", 48'd2,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        check48("e57_priv_first_copy0", PRIV0,
                u_media_mem.disk_mem[2*294912]);
        set_m13(15'd41);
        expect_ok(OP_S57, 15'o2100, TAPE_ID,
                  "e57_writable_private_copy", result);
        check48("e57_writable_private_slot", 48'd3,
                {{(48-SLOT_W){1'b0}}, volume_attach_index});
        probe_unit = 6'd41;
        #1;
        check48("e57_writable_private_probe_slot", 48'd3,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        check48("e57_writable_private_probe_rw", 48'd1,
                {47'd0, probe_writable});
        check48("e57_writable_private_store0", PRIV0,
                u_media_mem.disk_mem[3*294912]);
        check48("e57_writable_private_store1", PRIV0 + 1,
                u_media_mem.disk_mem[3*294912 + 1]);
        expect_ok(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd41 << 12) | (48'd11 << 30),
                  "e57_writable_private_read", result);
        check48("e57_writable_private_read0", PRIV0, u_ram.mem[15'h2C00]);
        // Read-only mount while the source is still clean: safe direct share
        // of catalog slot 0 (no writable owner exists there).
        set_m13(15'd42);
        expect_ok(OP_S57, 15'o2000, TAPE_ID,
                  "e57_ro_on_writable_copy", result);
        check48("e57_ro_on_writable_slot", 48'd0,
                {{(48-SLOT_W){1'b0}}, volume_attach_index});
        probe_unit = 6'd42;
        #1;
        check48("e57_ro_on_writable_probe_slot", 48'd0,
                {{(48-SLOT_W){1'b0}}, probe_slot});
        check48("e57_ro_on_writable_probe_rw", 48'd0,
                {47'd0, probe_writable});
        check48("e57_ro_on_writable_store0", PRIV0,
                u_media_mem.disk_mem[0]);
        // Write different data through the two writable units (zone 0).
        for (k = 0; k < 1024; k = k + 1)
          u_ram.mem[15'h7000 + k] = PRIVW + k;
        expect_ok(OP_S70, 15'd0,
                  (48'd40 << 12) | (48'd28 << 30),
                  "e57_writable_private_write_a", result);
        for (k = 0; k < 1024; k = k + 1)
          u_ram.mem[15'h7400 + k] = PRIVX + k;
        expect_ok(OP_S70, 15'd0,
                  (48'd41 << 12) | (48'd29 << 30),
                  "e57_writable_private_write_b", result);
        check48("e57_writable_private_store_a", PRIVW,
                u_media_mem.disk_mem[2*294912]);
        check48("e57_writable_private_store_b", PRIVX,
                u_media_mem.disk_mem[3*294912]);
        check48("e57_writable_private_store_b_untouched", PRIV0,
                u_media_mem.disk_mem[0]);
        expect_ok(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd40 << 12) | (48'd30 << 30),
                  "e57_writable_private_readback_a", result);
        check48("e57_writable_private_readback_a0", PRIVW,
                u_ram.mem[15'h7800]);
        expect_ok(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd41 << 12) | (48'd30 << 30),
                  "e57_writable_private_readback_b", result);
        check48("e57_writable_private_readback_b0", PRIVX,
                u_ram.mem[15'h7800]);
        // The read-only share still sees the original catalog bytes.
        expect_ok(OP_S70, 15'd0,
                  (48'd1 << 39) | (48'd42 << 12) | (48'd30 << 30),
                  "e57_ro_copy_unaffected", result);
        check48("e57_ro_copy_unaffected0", PRIV0, u_ram.mem[15'h7800]);
        // Release the read-only unit and the first writable image; a new
        // writable ASSIGN reuses the freed private slot 2.
        expect_ok(OP_S57, 15'o4000, (48'd1 << 29) | (48'd1 << 31),
                  "e57_priv_release_ro", result);
        check48("e57_priv_slot2_free", 48'd0,
                {47'd0, media_slot_owned_mask[2]});
        set_m13(15'd43);
        expect_ok(OP_S57, 15'o2100, TAPE_ID,
                  "e57_writable_private_reuse", result);
        check48("e57_writable_private_reuse_slot", 48'd2,
                {{(48-SLOT_W){1'b0}}, volume_attach_index});
        check48("e57_writable_private_reuse_copy0", PRIV0,
                u_media_mem.disk_mem[2*294912]);
        // Dirty the catalog source through a direct writable configuration,
        // then a new independent writable mount must trap even though slot 4
        // is still free.
        set_m13(15'd44);
        @(negedge clk);
        media_config_we_i = 1'b1;
        media_unit_i      = 6'd44;
        media_tape_id_i   = TAPE_ID;
        media_present_i   = 1'b1;
        media_writable_i  = 1'b1;
        @(posedge clk); #1;
        media_config_we_i = 1'b0;
        for (k = 0; k < 1024; k = k + 1)
          u_ram.mem[15'h7C00 + k] = 48'hE44E00000000 + k;
        expect_ok(OP_S70, 15'd0,
                  (48'd44 << 12) | (48'd31 << 30),
                  "e57_writable_dirty_source_make", result);
        set_m13(15'd45);
        expect_fail(OP_S57, 15'o2100, TAPE_ID,
                    "e57_writable_dirty_source_refused");
        probe_unit = 6'd45;
        #1;
        check48("e57_writable_dirty_not_mounted", 48'd0,
                {47'd0, probe_valid});
        expect_ok(OP_S57, 15'o4000, RELEASE_ALL,
                  "e57_priv_release_all", result);
      end else begin : e57_writable_private_skipped
        $display("MEDIA_INFO e57_writable_copy_skipped VOLUME_SLOTS=%0d",
                 VOLUME_SLOTS);
      end
    end

    if (errors == 0)
      $display("MEDIA_TB PASS cases=%0d", cases);
    else
      $display("MEDIA_TB FAIL errors=%0d cases=%0d", errors, cases);
    $finish;

  end

endmodule
