// besm6_media - external simplified media/terminal service block.
//
// SCOPE: this is an EXTERNAL service wrapper, NOT part of the CPU.  It is not
// instantiated in besm6_core/besm6_extracode; a machine wrapper or top level
// connects it through the common service bus and the explicit extr_req/done
// handshake described in docs/extracode.md.  There are no host
// callbacks, no guest OS handler and no BlockIo/DubnaIO import here.
//
// Implemented (simplified, explicitly bounded):
//   *70  drum/dense disk word transfer.  Control-word fields are taken from
//        HostedStorageService.Transfers.cs / hardware/chips/uvu_block.py:
//        bit 39 read, bit 38 physIo, bit 47 sectIo, bit 35 rawSect,
//        unit [17:12], tract [4:0], sector [7:6], paragraph [25:24],
//        page [34:30], disk zone [11:0]. Disk seek is a hosted no-op like C#;
//        no physical positioning is modelled. Memory is moved word by word
//        through mem_req/mem_ready.  Zone bounds and write permission follow
//        C# TapeImage for every mount kind: a read past the image zero-fills
//        and an out-of-range or read-only write is dropped.  Structural
//        failures (invalid unit, missing slot, zero-zone mount) still trap.
//        Drum controllers 0..23 are attached (C# uses unit & 31 and lazily
//        creates drums). Disk units 24..55 address dense volume images
//        selected by an E57 ASSIGN catalog query; an unmounted disk is lazily
//        mounted as an empty read-only image like C# MountTape(0, unit).
//        physIo with drum unit
//        >= 17 follows the C# MapDrumToDisk(17, 24) policy: the transfer is
//        served by a separate writable clone of disk 24 at zone tract +
//        (unit - 17) * 32, sector select included. Units/geometries outside
//        that map are explicit refusals.
//   *57  simplified tape/file mount protocol from HostedStorageService.Files.cs:
//        ASSIGN (0o2000), RELEASE (0o4000), FIND (ea >= 0o10) and the
//        0o77777 VOLUME_OPEN operation.  ASSIGN takes the target disk unit
//        from M[13] (`m_flat_i`) exactly like the C# reference
//        (`cpu.GetM(13) & 0x7F`); only units 24..55 are accepted, so any
//        other value is refused rather than mounted on a guessed unit.
//        ASSIGN drives a one-cycle query handshake across the VOLUME_SLOTS
//        catalog slots (default 0..2) and attaches the first present slot
//        whose id matches A exactly.  If the target unit is already mounted,
//        the same tape id returns success without rebinding and a different
//        id is an explicit trap, matching C# MountTape.  A missing id or a
//        write request on a read-only volume is also an explicit trap (never
//        a fake success or guessed mount). The device-side media port can
//        still preconfigure an image/unit 24..55.
//        ASSIGN uses the dense-slot ownership bitmap below: a read-only mount
//        may share a catalog image that has no writable owner (C# read-only
//        TapeImage is safe to share).  A writable mount never binds the catalog
//        dense slot, even when that slot is currently unowned: it allocates a
//        distinct *absent* catalog slot, copies the intact source image there
//        and binds the unit to that private image (C# independent TapeImage).
//        If no absent/free slot is available, or the source image was already
//        written by a live writable owner (so pristine catalog bytes cannot be
//        recovered), the mount is an explicit trap instead of a silent alias
//        or fabricated snapshot.
//        E57 3 is a hosted delay no-op; E57 5 returns zero (Forex). Other
//        file operations and Gusev tape control are explicit refusals.
//
//        The 0o77777 FILE protocol additionally implements operations
//        2 (FILE_SEARCH), 3 (FILE_OPEN) and 4 (SCRATCH_OPEN) against an
//        EXTERNAL file-catalog bus (file_*_o / file_*_i below).  RTL never
//        opens, reads or writes a host file: the environment resolves a
//        (disc, ISO name) pair to a 1-based file index, and a
//        (index, unit) or (unit, zone-count) pair to a mount result.
//        Field layout and error codes follow HostedStorageService.Files.cs.
//        file_disc_o is the raw 48-bit disc word and file_name_o is the raw
//        48-bit ISO name word; the external catalog applies the C#
//        `& 0xFFFFFFFFF000` directory mask and the 7-bit/6-character name
//        conversion.  Guest list layouts:
//          FILE_SEARCH  disc at info_addr, then records at +1,+2,...;
//                       fileName at addr+1, reply at addr+2.  The low 29
//                       reply bits receive the catalog index and bits
//                       47:42 receive 0 (found), 16 (not found, read mode)
//                       or 8 (no access, write mode).  A 1<<47 word ends
//                       the list.
//          FILE_OPEN    item at info_addr+1,...; offset = item[28:0],
//                       write = item[29], unit = item[41:36].  Bits 47:42
//                       receive 0, 8 (no access) or 16 (disk busy).  A zero
//                       item ends the list.
//          SCRATCH_OPEN item at info_addr,...; size = item[4:0] (zones =
//                       max(1, size*32)), unit = item[41:36].  A nonzero
//                       catalog error (8/16) is an explicit trap because the
//                       C# scratch request has no reply field.
//        FILE_OPEN and SCRATCH_OPEN are only accepted when the external
//        catalog also returns file_slot_valid_i and an in-range file_slot_i:
//        the RTL then binds that unit to the nominated dense 288-zone volume
//        slot exactly like an ASSIGN, so later *70 accesses read the real
//        bytes.  A catalog "success" without a usable slot (or on an
//        already-bound unit) is an explicit trap, never a fake mount.  The
//        environment is the slot allocator and must place the file bytes (or
//        a zeroed scratch image) in that slot; the ownership bitmap reports
//        which dense slots a live unit currently references.  The catalog
//        contract is explicit: a writable FILE_OPEN or any SCRATCH_OPEN slot
//        must have no live owner, and a read-only FILE_OPEN slot may be shared
//        only with read-only owners.  Unsafe sharing is an explicit trap; the
//        RTL does not silently alias a writable image.  file_slot_zones_i
//        bounds the mounted image (1..288 zones); out-of-zone accesses follow
//        C# TapeImage: reads zero-fill and writes are dropped.  Mounts made
//        through FILE_OPEN/SCRATCH_OPEN have volume id 0 and are not visible
//        to FIND, matching the C# mount tables.
//        Operations 1, 5, 6, 31 and all other operation numbers remain
//        explicit unsupported traps, matching the C# release/change-status
//        refusals.  FILE_SEARCH/FILE_OPEN/SCRATCH_OPEN each process at most
//        63 list entries; a missing list terminator is an explicit trap.
//        A file-catalog read that is never acknowledged (unwired catalog,
//        or a catalog that reports absence) also traps after a bounded
//        watchdog interval; it never produces a silent zero success.
//        E57 RELEASE pulses release_pulse_o/release_mask_o so an external
//        volume/file catalog can drop the same units from its own mount table
//        (needed to clear FILE_OPEN busy state and free slots).  A device
//        configuration that detaches a unit (media_present_i=0) raises the
//        same release notification, so external busy/ownership state clears
//        in step with the RTL.
//
//        Slot ownership is explicit.  Each mounted unit references one dense
//        slot (unit_slots_q), including a logically-zero E70 lazy image, and
//        media_slot_owned_mask_o exports the "referenced by a live unit"
//        bitmap.  E70 lazy allocation only takes an unowned slot (no free slot
//        is an explicit failure), so a lazy image never silently takes the
//        place of another lazy image.  A lazy zero image never reads or writes
//        its nominal slot, so overlaying a catalog image is byte-safe; the
//        catalog bytes stay intact and a later ASSIGN can still share or use
//        them exactly as C# does.  Releasing the lazy unit clears its bitmap
//        bit.
//
//        Catalog ASSIGN policy (documented allocation order):
//          1. read-only mount, source slot has no writable owner -> bind/share
//             the catalog slot (safe: no writer);
//          2. writable mount (and read-only mount joining a writable owner) ->
//             scan catalog slots 0..VOLUME_SLOTS-1 and take the lowest slot
//             that is reported absent (present=0) and has no live unit owner;
//             copy the intact source image into it and bind there.  A writable
//             mount never binds the catalog slot itself, not even when that
//             slot is currently unowned;
//          3. if no such slot exists, or any live writable owner of the source
//             slot has already made it dirty, trap.  A dirty source no longer
//             holds pristine catalog bytes, so an independent C# image cannot
//             be reconstructed honestly.
//        Only an absent slot is used as a private destination; a present catalog
//        image is never overwritten.  Because private writable images are
//        always independent, two writable units can never alias.  Releasing a
//        unit removes it from the ownership bitmap (the slot immediately
//        becomes reusable when no other live unit references it); a later
//        writable ASSIGN can copy into that slot again.  A configuration/ASSIGN
//        image that was itself written by a direct configuration mount remains
//        mutated after release (the dense slot is the writable image in this
//        model), and later present-slot mounts see that environment-owned
//        image.  The lazy allocator uses the separate "lowest unowned" rule
//        because it never touches the slot.
//
//        FIND mirrors TapeMountService._disksByTapeId: a mount indexes its
//        unit as the id's entry (most recent mount wins).  Releasing the
//        indexed unit rebuilds the entry by walking the remaining findable
//        units in insertion (mount) order and taking the oldest match; C#
//        removal/reinsertion of a non-indexed duplicate does not change the
//        entry.  Releasing the last match clears the id.  The RTL stores this
//        as one index bit per unit, so the 3+ duplicate fallback now matches
//        the C# insertion-order walk rather than falling back to the next most
//        recent mount.  FIND never invents a unit.
//   *71  simplified terminal output (flags == 4) from
//        HostedTerminalService.Operations.cs: KOI-7 bytes are emitted on
//        char_o/char_we_o, stopping at NUL or the end address, then one ASCII
//        LF matching the C# `+ "\n"`.  Start/end are
//        (offset + M[startReg/endReg]) & 0x7FFF; BEMSH uses startReg=12.
//        Puncher and terminal input (flags 1/6) are explicit refusals.
//
//        C# HostedTerminalService.E71 calls `_finishPrint()` before it writes
//        any terminal byte.  With deferred *64 printing the pending E64 line
//        would otherwise be emitted at machine stop, i.e. after the terminal
//        text, and the resulting mixed stream would be out of order.  The
//        flags == 4 path therefore raises print_flush_req_o and waits in
//        ST_E71_FLUSH for print_flush_ack_i before reading the first text word.
//        The request is a level held until the ack, so a registered or
//        combinational ack both work.  A missing ack is an explicit trap after
//        a bounded watchdog, never a silent continue and never a hang.
//        print_flush_ack_i defaults to 1 (already flushed): a standalone media
//        instance without a print service keeps its old behaviour, while a
//        wrapper that owns the print service wires the real E64Finish ack.
//        flags 0 (no-op), 1 (puncher) and 6 (terminal input) do not flush,
//        matching the C# call sites.
//
// Media storage is EXTERNAL.  This module infers no drum/disk array: every
// image word is read and written through the dedicated mem_rd_*/mem_wr_* port
// below, independent of the CPU service memory port (mem_*).  With the default
// VOLUME_SLOTS=3 and MEDIA_ADDR_W=21 the required external capacity is
// 24 drums * 32768 words + three dense 288-zone volume images plus one
// writable physIo clone, totalling 1,966,080 48-bit words:
// word address:
//   addr = drum_unit[4:0] * 32768 + word        (drums 0..23, 0..786431)
//   addr = 0xC0000 + 294912*slot + 1024*zone + word
//                                          (disk volume slots 0..2)
//   addr = 0x198000 + 1024*zone + word          (physIo clone)
// The physIo clone base is DRUM_BANKS*DRUM_WORDS + VOLUME_SLOTS*DISK_WORDS, so
// it moves when VOLUME_SLOTS changes.  `MEDIA_WORDS` keeps the default 3-slot
// capacity reference required by the historical map; `MEDIA_TOTAL` is the
// authoritative count for the configured slot number.  VOLUME_SLOTS and
// MEDIA_ADDR_W must be widened together: MEDIA_ADDR_W >= $clog2(MEDIA_TOTAL).
// The environment must initialise the clone from the bootstrap disk (slot 0)
// and expose the other real volume images through the catalog query port.  This
// block does not perform a hardware image copy on media_config_we_i; it does
// copy a complete 288-zone image through mem_rd_*/mem_wr_* for every writable
// E57 ASSIGN, and for a read-only ASSIGN that cannot safely share a
// writable-owned catalog slot (see the ASSIGN allocation policy above).  A
// present catalog image is never used as that destination.
// The disk is a dense 288-zone image (TapeImage layout: word index =
// 1024*zone + 256*sector), not a physical disk geometry.  Disk units 24..55
// receive an E57 ASSIGN-selected slot or an E70 lazy empty slot; E70/E57 unit
// checks stay in this module.
//
// Memory protocol: one outstanding request per direction.  req is a level
// held until ready is asserted; rdata/error are sampled on the ready cycle
// and writes commit on the ready cycle.  A new request is issued only after
// the previous one completed, so ready may be registered or combinational.
// An error during an E70 transfer becomes an explicit trap.  A simulation
// backing store with the historical +DRUM*/+DISK preload lives in
// sv/tb/besm6_media_mem_sim.sv; only the small attachment-config plusargs
// remain behind `BESM6_SIM_PRELOAD` in this file.  There is no rotation, seek
// timing, DRAM/RAS/CAS or ECC, and no host filesystem access.  E57 file
// lookup/mount is represented only by the external file-catalog handshake
// above; the catalog content and any eventual file bytes remain outside this
// block.
//
// Unsupported opcode/unit/mode never raises done_o: it raises trap_o and,
// for unimplemented features, unsupported_o.  The block is a functional RTL
// model, not a verified historical controller and not evidence of OS boot.
`ifndef BESM6_MEDIA_SV
`define BESM6_MEDIA_SV

// Port-version advertisement.  besm6_xc_wrapper binds the E71 print-flush
// handshake only when this macro is visible, i.e. when this real module was
// compiled before the wrapper (the order in besm6_rtl.f).  Small test stubs
// that replace this module do not define it, so the wrapper keeps compiling
// against the legacy stub port set without a duplicated instantiation.
`define BESM6_MEDIA_PRINT_FLUSH

module besm6_media #(
  // Number of external dense volume catalog/backing slots.  Default 3 matches
  // the historical address map.  VOLUME_SLOTS must be >= 2; to use more than
  // 3, also widen MEDIA_ADDR_W (>= $clog2(MEDIA_TOTAL)) and the memory model.
  parameter int VOLUME_SLOTS = 3,
  // Width of the external media-memory word address.  21 bits is exactly the
  // default 24-drums + 4-volume map.  The address map above is unchanged for
  // the default; only the port width follows this parameter.
  parameter int MEDIA_ADDR_W = 21
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        start_i,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [14:0] m14_i,

  // Register file image from the CPU (M0..M14, 15 bits each).  The E57
  // ASSIGN unit comes from M[13] in HostedStorageService.Files.cs.  The
  // default keeps a standalone media testbench usable without the CPU; a
  // machine wrapper must connect this to the core m_flat_o bus.
  input  logic [224:0] m_flat_i = 225'd0,

  output logic        busy_o,
  output logic        done_o,
  output logic [47:0] a_o,
  output logic        a_we_o,
  output logic [47:0] y_o,
  output logic        y_we_o,
  output logic [5:0]  r_o,
  output logic        r_we_o,
  output logic [14:0] m14_o,
  output logic        m14_we_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,

  output logic [7:0]  char_o,
  output logic        char_we_o,

  // E71 terminal-output print flush handshake.  Raised while the *71 flags == 4
  // path waits for the pending E64 line to be emitted, matching the C#
  // HostedTerminalService.E71 `_finishPrint()` call.  The port pair is inert for
  // every other *71 mode.  ack defaults high so an instance with no print
  // service attached keeps the historical behaviour instead of stalling.
  output logic        print_flush_req_o,
  input  logic        print_flush_ack_i = 1'b1,

  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,

  // External media image memory.  Separate from the CPU service port above:
  // 21-bit word address, 48-bit word, single outstanding request per
  // direction.  Defaults keep unwired integration harnesses compilable; a real
  // wrapper must drive ready/rdata/error explicitly.
  output logic        mem_rd_req_o,
  output logic [MEDIA_ADDR_W-1:0] mem_rd_addr_o,
  input  logic        mem_rd_ready_i = 1'b0,
  input  logic [47:0] mem_rd_rdata_i = 48'd0,
  input  logic        mem_rd_error_i = 1'b0,
  output logic        mem_wr_req_o,
  output logic [MEDIA_ADDR_W-1:0] mem_wr_addr_o,
  output logic [47:0] mem_wr_wdata_o,
  input  logic        mem_wr_ready_i = 1'b0,
  input  logic        mem_wr_error_i = 1'b0,

  // Device-side attachment configuration.  The image contents themselves are
  // external; this port only selects the attached disk unit/volume and the
  // MapDrumToDisk policy.  It is not guest-visible.
  input  logic        media_config_we_i,// (re)configure the attached disk
  input  logic [5:0]  media_unit_i,     // E70 disk unit 24..55
  input  logic [47:0] media_tape_id_i,  // E57 volume id (0 = accept any)
  input  logic        media_present_i,  // disk image is attached
  input  logic        media_writable_i, // disk image is writable

  // External volume catalog.  E57 ASSIGN scans slots with a one-step query
  // handshake; the catalog owns id/presence/write permission, not this block.
  // An absent catalog is an explicit E57 failure, never a guessed mount.
  output logic        volume_query_req_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] volume_query_index_o,
  input  logic        volume_query_ack_i = 1'b0,
  input  logic [47:0] volume_query_id_i = 48'd0,
  input  logic        volume_query_present_i = 1'b0,
  input  logic        volume_query_writable_i = 1'b0,

  // External file catalog for E57 0o77777 FILE_SEARCH/FILE_OPEN/SCRATCH_OPEN.
  // This block never touches a host path: it only issues a bounded query and
  // consumes the reply.  `file_req_o`/`file_op_o`/the payload are held until
  // `file_ack_i`; ack may be combinational or registered.  A missing ack traps
  // after a bounded watchdog.  op: 0=SEARCH, 1=OPEN, 2=SCRATCH.
  //   SEARCH: file_disc_o/file_name_o/file_write_o; file_offset_i is a
  //           1-based catalog index, 0 means no match.  The block computes
  //           the C# error code (0/8/16) and writes the reply in memory.
  //   OPEN:   file_unit_o/file_index_o/file_write_o; file_error_i is the C#
  //           mount result (0 success, 8 no access, 16 disk busy).
  //   SCRATCH:file_unit_o/file_zones_o; a nonzero file_error_i traps because
  //           the guest-visible scratch request has no reply word.
  output logic        file_req_o,
  output logic [1:0]  file_op_o,
  output logic [47:0] file_disc_o,
  output logic [47:0] file_name_o,
  output logic [5:0]  file_unit_o,
  output logic [28:0] file_index_o,
  output logic [13:0] file_zones_o,
  output logic        file_write_o,
  input  logic        file_ack_i = 1'b0,
  input  logic [28:0] file_offset_i = 29'd0,
  input  logic [5:0]  file_error_i = 6'd0,
  // FILE_OPEN/SCRATCH_OPEN binding.  On a successful catalog reply the
  // environment must also nominate the dense 288-zone slot that now holds the
  // mounted bytes (file_slot_i) and assert file_slot_valid_i.  The RTL binds
  // the unit to that slot for subsequent *70 access.  A success without an
  // in-range binding is an explicit trap, never a fake mount.
  //   file_slot_zones_i: valid 1024-word zones in the bound image (1..288)
  //                      for FILE_OPEN; SCRATCH_OPEN derives max(1,size*32).
  input  logic [$clog2(VOLUME_SLOTS)-1:0] file_slot_i = 2'd0,
  input  logic        file_slot_valid_i = 1'b0,
  input  logic [8:0]  file_slot_zones_i = 9'd288,

  // Observability of the last successful dynamic attach; not an extra command
  // path.  The selected volume slot is part of the E70 media address.
  output logic [$clog2(VOLUME_SLOTS)-1:0] volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,

  // E57 RELEASE notification.  release_pulse_o is high for the one cycle in
  // which the unit mask is applied; an external catalog that owns file/volume
  // mount state must drop the same units (bits 47:16 correspond to units
  // 24..55) so FILE_OPEN busy state and slot ownership stay consistent.
  output logic        release_pulse_o,
  output logic [47:0] release_mask_o,

  // New-mount notification.  attach_pulse_o is high for one cycle after an
  // ASSIGN, device configuration or E70 lazy mount becomes owned.  For an
  // ASSIGN private-image copy it is raised only after the full copy completes
  // and attach_slot_o reports the destination slot.  The mask
  // uses the same C# bit position as release (bit 47 = unit 24, bit 16 =
  // unit 55), so an external catalog can mirror busy/ownership state.  kind:
  // 0 = E57 ASSIGN, 1 = device configuration, 2 = FILE_OPEN/SCRATCH_OPEN,
  // 3 = E70 lazy empty image.  zero is set when the image is logically
  // zero-filled and needs no backing-store write.  These are notification
  // outputs only; leaving them unconnected keeps the previous behavior.
  output logic        attach_pulse_o,
  output logic [47:0] attach_mask_o,
  output logic [5:0]  attach_unit_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] attach_slot_o,
  output logic        attach_writable_o,
  output logic [1:0]  attach_kind_o,
  output logic        attach_zero_o,

  // Media-state observability/test hook.  Pure combinational read of the
  // per-unit attachment table; no host I/O and no extra command path.
  input  logic [5:0]  media_probe_unit_i = 6'd24,
  output logic        media_probe_valid_o,
  output logic        media_probe_writable_o,
  output logic        media_probe_findable_o,
  output logic        media_probe_zero_o,
  output logic [$clog2(VOLUME_SLOTS)-1:0] media_probe_slot_o,
  output logic [8:0]  media_probe_zones_o,
  output logic [47:0] media_probe_tape_id_o,
  output logic [31:0] media_valid_mask_o,
  output logic [31:0] media_writable_mask_o,
  output logic [31:0] media_findable_mask_o,
  // Dense-slot allocation bitmap: bit s is set while a live unit owns slot s.
  output logic [VOLUME_SLOTS-1:0] media_slot_owned_mask_o
);
  /*verilator hier_block*/

  // -- opcodes (canonical indices from tools/besm6tape.py) -------------------
  localparam logic [6:0] OP_S57 = 7'd47;
  localparam logic [6:0] OP_S70 = 7'd56;
  localparam logic [6:0] OP_S71 = 7'd57;

  // -- simplified media geometry ---------------------------------------------
  localparam int DRUM_WORDS  = 32768;  // 32 tracts * 1024 words per controller
  // C# keeps a separate drum image for every controller 0..23.
  localparam int DRUM_BANKS  = 24;
  localparam int DISK_ZONES  = 288;    // TapeImage dense disk: 288 zones
  // Zone counts compared against the 9-bit per-unit field (unit_zones_q and
  // file_slot_zones_i) and against the 12-bit control-word zone field.
  localparam logic [8:0]  DISK_ZONES_W  = 9'(DISK_ZONES);
  localparam logic [11:0] DISK_ZONES_12 = 12'(DISK_ZONES);
  localparam int DISK_WORDS  = DISK_ZONES * 1024;  // 294912 words
  localparam int DISK_SLOTS  = VOLUME_SLOTS; // dynamic volume catalog slots
  // Catalog slot index width.  The port index width is $clog2(VOLUME_SLOTS);
  // keep at least one bit for the single-slot corner case.
  localparam int SLOT_W = (VOLUME_SLOTS <= 2) ? 1 : $clog2(VOLUME_SLOTS);
  // Mount-order tag used by E57 FIND to mirror _disksByTapeId (most recent).
  localparam int SEQ_W = 8;
  localparam logic [5:0] DISK_BASE = 6'd24;
  localparam logic [5:0] DISK_LAST = 6'd55; // C# accepts units 24..55
  localparam int         DISK_UNITS = 32;    // 55 - 24 + 1
  // C# MapDrumToDisk(17, 24): physIo drum 17+ is served by disk 24.
  localparam logic [5:0] MAPPED_DISK_UNIT  = 6'd24;
  localparam logic [5:0] MAPPED_DRUM_DEFAULT = 6'd17;
  // External-memory address map.  Disk slots follow the 24 drum banks; physIo
  // is a separate writable clone after all disk slots.  The two [20:0]
  // constants below are the default-width reference map required by the
  // historical contract; the _W scalars are the authoritative values for a
  // reconfigured VOLUME_SLOTS/MEDIA_ADDR_W instance.
  localparam logic [20:0] DISK_BASE_ADDR = 21'(DRUM_BANKS * DRUM_WORDS); // 21'hC0000
  localparam logic [20:0] MEDIA_WORDS    = 24 * 32768 + 4 * 288 * 1024;
  localparam int          DRUM_TOTAL     = DRUM_BANKS * DRUM_WORDS;
  localparam int          DISK_TOTAL     = DISK_SLOTS * DISK_WORDS;
  localparam int          MEDIA_TOTAL    = DRUM_TOTAL + DISK_TOTAL + DISK_WORDS;
  localparam logic [MEDIA_ADDR_W-1:0] DISK_BASE_W   = MEDIA_ADDR_W'(DRUM_TOTAL);
  localparam logic [MEDIA_ADDR_W-1:0] PHYSIO_BASE_W = MEDIA_ADDR_W'(DRUM_TOTAL + DISK_TOTAL);

  // -- E57 constants (HostedStorageService.Files.cs) -------------------------
  localparam logic [47:0] E57_KEY_VALUE = 48'hD38EA0800000;
  localparam logic [47:0] E57_KEY_MASK  = 48'hFFFFE0F00000;
  localparam logic [47:0] E57_DISC_MASK = 48'hFFFFFFFFF000;
  localparam logic [47:0] E57_DISC_LOCAL = 48'hB2F8E1B00000;
  localparam logic [47:0] E57_DISC_HOME  = 48'hA2FB65000000;
  localparam logic [47:0] E57_DISC_TMP   = 48'hD2DC00000000;
  localparam logic [14:0] E57_FILE_ADDR  = 15'o77777;
  localparam logic [47:0] E57_LIST_END   = 48'h800000000000; // 1 << 47
  // Bounded list walk.  The C# loops are unbounded by construction; the RTL
  // refuses a list longer than this instead of hanging the service.
  localparam int          E57_FS_MAX     = 64;

  // -- FSM states ------------------------------------------------------------
  localparam logic [4:0] ST_IDLE     = 5'd0;
  localparam logic [4:0] ST_CTRL     = 5'd1;  // read the *70/*71 control word
  localparam logic [4:0] ST_E70_CHK  = 5'd2;  // validate and latch the exchange
  localparam logic [4:0] ST_E70      = 5'd3;  // move one word per iteration
  localparam logic [4:0] ST_E71_SET  = 5'd4;  // validate the *71 control word
  localparam logic [4:0] ST_E71_WORD = 5'd5;  // read one text word
  localparam logic [4:0] ST_E71_BYTE = 5'd6;  // emit six bytes of that word
  localparam logic [4:0] ST_E57      = 5'd7;  // release/find
  localparam logic [4:0] ST_E57_VOL  = 5'd8;  // 0o77777 VOLUME_OPEN memory read
  localparam logic [4:0] ST_DONE     = 5'd9;
  localparam logic [4:0] ST_FAIL     = 5'd10;
  localparam logic [4:0] ST_E57_LOOK = 5'd11; // query the volume catalog
  localparam logic [4:0] ST_E57_ATT  = 5'd12; // commit a catalog match
  localparam logic [4:0] ST_E71_NL   = 5'd13; // C# E71 appends one newline
  // E57 0o77777 file operations.  SEARCH reads disc, then per record
  // item/name/reply; OPEN reads one item per record; SCRATCH reads one item
  // per record and has no guest-visible reply.
  localparam logic [4:0] ST_E57_FS_INIT  = 5'd14;
  localparam logic [4:0] ST_E57_FS_ITEM  = 5'd15;
  localparam logic [4:0] ST_E57_FS_NAME  = 5'd16;
  localparam logic [4:0] ST_E57_FS_REPLY = 5'd17;
  localparam logic [4:0] ST_E57_FS_CAT   = 5'd18;
  localparam logic [4:0] ST_E57_FS_WR    = 5'd19;
  localparam logic [4:0] ST_E57_FO_INIT  = 5'd20;
  localparam logic [4:0] ST_E57_FO_READ  = 5'd21;
  localparam logic [4:0] ST_E57_FO_CAT   = 5'd22;
  localparam logic [4:0] ST_E57_FO_WR    = 5'd23;
  localparam logic [4:0] ST_E57_SO_INIT  = 5'd24;
  localparam logic [4:0] ST_E57_SO_READ  = 5'd25;
  localparam logic [4:0] ST_E57_SO_CAT   = 5'd26;
  localparam logic [4:0] ST_E70_AMT     = 5'd27; // commit an E70 lazy mount
  localparam logic [4:0] ST_E57_COPY    = 5'd28; // private writable image copy
  localparam logic [4:0] ST_E57_SLOT    = 5'd29; // find a vacant private slot
  localparam logic [4:0] ST_E71_FLUSH   = 5'd30; // flush pending *64 line first
  // Sequential release of indexed bits: the generic 32-way release mask used
  // to inline one 32-entry oldest-match scan per released bit.  This state
  // pair runs one shared scan over several cycles; the commit follows in
  // ST_E57_REL through p_attach.  See docs/138k-full-machine.md.
  localparam logic [5:0] ST_E57_REIDX   = 6'd36;
  localparam logic [5:0] ST_E57_REL     = 6'd37;
  localparam logic [5:0] ST_E57_FIND_SCAN = 6'd38;

  // Attach-notification kinds (attach_kind_o).
  localparam logic [1:0] ATT_ASSIGN = 2'd0;
  localparam logic [1:0] ATT_CONFIG = 2'd1;
  localparam logic [1:0] ATT_FILE   = 2'd2;
  localparam logic [1:0] ATT_LAZY   = 2'd3;

  // -- media storage ---------------------------------------------------------
  // No image array is declared here.  All data moves through the external
  // media-memory port (see the header for capacity and address map).  The
  // simulation backing store and its file preload live in
  // sv/tb/besm6_media_mem_sim.sv, outside the synthesizable build.

  // Persistent per-unit attachment state for the 32 modelled disk units
  // 24..55, matching the C# 24..55 range.  A unit is attached iff its
  // unit_valid_q bit is set; the other packed fields hold the catalog slot,
  // tape id and effective write permission.  rst defines the power-on/default
  // attachment (no disk, unit 24, writable scratch image,
  // MapDrumToDisk(17, 24) enabled); clear_i does not unload a volume.
  logic [31:0]  unit_valid_q;    // one bit per unit 24..55
  logic [31:0]  unit_writable_q; // one write-permission bit per unit
  logic [32*SLOT_W-1:0] unit_slots_q; // catalog slot per unit
  logic [32*9-1:0] unit_zones_q; // valid 1024-word zones per mounted unit
  // Logically-zero image.  The E70 lazy MountTape(0, unit) creates an empty
  // read-only 288-zone image without touching the external backing slot.
  logic [31:0]  unit_zero_q;
  // FIND visibility.  ASSIGN/configuration and lazy mounts are indexed by
  // volume id, matching TapeMountService._disksByTapeId.  FILE_OPEN/
  // SCRATCH_OPEN mounts have id 0 and are not inserted into the C# tape-id
  // index, so FIND must not report them.
  logic [31:0]  unit_findable_q;
  logic [1535:0] unit_tape_ids_q; // 32 * 48-bit volume id per unit
  // Mount order per unit for the C# _disksByTapeId "most recent" lookup.
  logic [32*SEQ_W-1:0] unit_seq_q;
  logic [SEQ_W-1:0]    mount_seq_q;
  // Private-image tracking.  A writable mount may own a dense image that is
  // also visible to read-only units; dirty means that image has been written
  // since the mount and can no longer serve as a pristine catalog snapshot.
  logic [31:0]  unit_dirty_q;
  // One bit per unit: the unit is the C# _disksByTapeId entry for its id.
  // A mount makes its unit the indexed entry; releasing that unit rebuilds the
  // entry by walking the remaining findable units in mount (insertion) order,
  // matching the C# fallback documented in TapeMountService.
  logic [31:0]  unit_indexed_q;

  // Last-attached summary retained for existing diagnostics.  present_q and
  // mounted_q are derived (any attached unit); disk_unit_q/tape_id_q/
  // writable_q describe the most recent config/ASSIGN.
  logic [5:0]  disk_unit_q;
  logic [47:0] tape_id_q;
  logic        writable_q;
  logic [SLOT_W-1:0] active_slot_q; // catalog slot of the last attachment
  wire         present_q = |unit_valid_q;
  wire         mounted_q = |unit_valid_q;
  logic        physio_present_q; // cloned disk survives E57 release/reassignment
  logic [5:0]  mapped_drum_q;   // C# MapDrumToDisk threshold (default 17)
  logic        mapped_valid_q;  // mapping policy enabled

  // One-cycle new-mount notification registers (see attach_* ports).
  logic        attach_pulse_q;
  logic [47:0] attach_mask_q;
  logic [5:0]  attach_unit_q;
  logic [SLOT_W-1:0] attach_slot_q;
  logic        attach_writable_q;
  logic [1:0]  attach_kind_q;
  logic        attach_zero_q;

  // E70 lazy-mount request latched by ST_E70_CHK and committed by p_attach.
  logic [5:0]  e70_auto_unit_q;
  logic [SLOT_W-1:0] e70_auto_slot_q;

  // -- service FSM registers -------------------------------------------------
  logic [5:0]  state_q;
  logic [6:0]  opcode_q;
  logic [14:0] ea_q;
  logic [47:0] ctrl_q;
  logic [47:0] a_in_q;
  logic [47:0] a_q;
  logic        busy_q;
  logic        done_q;
  logic        trap_q;
  logic        unsup_q;
  logic        fail_unsup_q;
  logic        result_we_q;

  // E57 0o77777 file-operation state.  info_addr_q is the masked A[14:0]
  // information address; file_addr_q walks the guest list; the remaining
  // registers latch one record / one catalog query at a time.
  logic [14:0] info_addr_q;
  logic [14:0] file_addr_q;
  logic [47:0] file_disc_q;
  logic [47:0] file_name_q;
  logic [47:0] file_reply_q;
  logic [47:0] file_item_q;
  logic [28:0] file_index_q;
  logic [5:0]  file_unit_q;
  logic [13:0] file_zones_q;
  logic        file_write_q;
  logic [6:0]  file_count_q;
  logic [7:0]  file_timeout_q;

  // E57 dynamic-attach catalog scan and pending commit.
  logic [SLOT_W-1:0] look_index_q; // catalog slot under query
  logic [7:0]  look_timeout_q;  // per-slot ack watchdog (255 cycles)
  logic [SLOT_W-1:0] att_slot_q; // matched catalog slot
  logic        att_writable_q;  // ea[6] && catalog writable
  logic [47:0] att_tape_id_q;   // matched volume id
  // Private writable-image copy (ST_E57_COPY).  A second mount of a catalog
  // volume whose sparse image is already owned needs a distinct dense slot;
  // the source bytes are copied word by word through mem_rd_*/mem_wr_*.
  logic [SLOT_W-1:0] copy_src_q;
  logic [SLOT_W-1:0] copy_dst_q;
  logic [18:0]       copy_index_q;
  logic              copy_phase_q;
  logic [47:0]       copy_word_q;

  // E70 latched exchange
  logic [10:0] e70_count_q;
  logic [14:0] mem_base_q;
  logic [MEDIA_ADDR_W-1:0] media_off_q;
  logic [10:0] index_q;
  logic        e70_is_read_q;
  logic        e70_phase_q;      // 0 = first transfer, 1 = media write/return
  logic        e70_zero_q;       // read is a zero-fill, no media access
  logic [47:0] media_rd_word_q;  // latched external media read data

  // E71 latched output
  logic [14:0] e71_word_q;
  logic [14:0] e71_end_q;
  logic [2:0]  byte_q;
  logic [12:0] e71_words_q;      // runaway guard
  logic [15:0] e71_flush_timeout_q; // bounded wait for print_flush_ack_i
  logic [47:0] word_q;

  // Drum controller -> internal bank.  Only the controllers used by the
  // MONSYS/Dhrystone path are attached; other units are explicit refusals.
  function automatic integer drum_bank(input logic [5:0] unit);
    // C# uses unit & 31 for the drum controller.  The RTL models 0..23.
    if ((unit & 6'h1F) < 6'd24)
      drum_bank = int'(unit & 6'h1F);
    else
      drum_bank = -1;
  endfunction

  // M[k] from the flat register image (15 bits per register, M0..M14).
  function automatic logic [47:0] m_at(input logic [224:0] flat,
                                       input integer index);
    // `m_flat_o` stores M1..M15 at bit 0; M0 is the constant zero.
    m_at = (index == 0) ? 48'd0 : 48'(flat[(index - 1)*15 +: 15]);
  endfunction

  // E57 EA=0: floor(A), matching HostedStorageService.Files.cs and the
  // Besm6Math.Floor / E50 floor implementation.  This is a local copy of the
  // small combinational floor core so media does not depend on besm6_math.
  function automatic int hb41_floor(input logic [40:0] v);
    logic [40:0] t;
    int h;
    h = -1;
    t = v;
    if (|v) begin
      h = 0;
      if (|t[40:32]) begin h = h + 32; t = t >> 32; end
      if (|t[31:16]) begin h = h + 16; t = t >> 16; end
      if (|t[15:8])  begin h = h + 8;  t = t >> 8;  end
      if (|t[7:4])   begin h = h + 4;  t = t >> 4;  end
      if (|t[3:2])   begin h = h + 2;  t = t >> 2;  end
      if (t[1]) h = h + 1;
    end
    hb41_floor = h;
  endfunction

  function automatic logic [47:0] b6_finish_floor(input int er,
                                                   input logic [40:0] r,
                                                   input logic neg);
    logic [40:0] mag;
    logic [40:0] m;
    mag = r;
    if (mag == 41'd0)
      return 48'd0;
    if (neg && mag == (41'd1 << 39)) begin
      mag = (41'd1 << 40);
      er  = er - 1;
    end
    if (er < 0)
      return 48'd0;
    if (er > 127)
      return neg ? 48'hFF0000000000 : 48'hFEFFFFFFFFFF;
    m = neg ? (~mag + 41'd1) : mag;
    return {er[6:0], m};
  endfunction

  function automatic logic [47:0] b6_floor(input logic [47:0] word);
    int          ea;  // signed: normalization may make the exponent negative
    logic [40:0] ra;
    logic [40:0] rr;
    logic [63:0] mask64;
    logic        nres;
    int          h;
    int          d;
    int          sh;
    ea = int'(word[47:41]);
    ra = word[40:0];
    if (ra == 41'd0)
      return 48'd0;
    nres = ra[40];
    if (nres)
      ra = (~ra + 41'd1);
    h = hb41_floor(ra);
    if (h < 39) begin
      ra = ra << (39 - h);
      ea = ea - (39 - h);
    end else if (h > 39) begin
      ra = ra >> (h - 39);
      ea = ea + (h - 39);
    end
    d = ea - 64;
    if (d >= 40)
      return b6_finish_floor(ea, ra, nres);
    if (d < 0)
      return nres ? b6_finish_floor(64, (41'd1 << 40), 1'b1) : 48'd0;
    sh = 40 - d;
    rr = ra >> sh;
    mask64 = (64'd1 << sh) - 64'd1;
    if (nres && ((ra & mask64[40:0]) != 41'd0))
      rr = rr + 41'd1;
    if (rr == 41'd0)
      return 48'd0;
    h = hb41_floor(rr);
    rr = rr << (39 - h);
    return b6_finish_floor(65 + h, rr, nres);
  endfunction

  // Indexed slices of the packed per-unit state.  Functions keep the variable
  // part-selects out of the port/process declarations (accepted by both
  // Icarus -g2012 and Slang).
  function automatic logic [SLOT_W-1:0] slot_of(
      input logic [32*SLOT_W-1:0] slots,
      input logic [4:0] idx);
    slot_of = slots[idx * SLOT_W +: SLOT_W];
  endfunction

  function automatic logic [8:0] zones_of(input logic [32*9-1:0] zones,
                                         input logic [4:0] idx);
    zones_of = zones[idx * 9 +: 9];
  endfunction

  function automatic logic [47:0] id_of(input logic [1535:0] ids,
                                       input logic [4:0] idx);
    id_of = ids[idx * 48 +: 48];
  endfunction

  function automatic logic [SEQ_W-1:0] seq_of(
      input logic [32*SEQ_W-1:0] seqs,
      input logic [4:0] idx);
    seq_of = seqs[idx * SEQ_W +: SEQ_W];
  endfunction

  // True when a *different* live unit is already bound to `slot`.  Used by
  // the allocation bitmap: a logically-zero lazy image owns its nominal slot
  // even though it never accesses the backing store.  Read-only catalog ASSIGN
  // and read-only FILE_OPEN may share a clean catalog image; writable mounts
  // never do.  Only the lazy allocator needs the exclusive view.
  function automatic logic slot_owned_elsewhere(
      input logic [31:0] valid,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot,
      input logic [5:0] excl);
    integer u;
    begin
      slot_owned_elsewhere = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1) begin
        if (({1'b0, u[4:0]} != excl) && valid[u] &&
            (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_owned_elsewhere = 1'b1;
      end
    end
  endfunction

  // E57 FIND: prefer the per-id _disksByTapeId entry (unit_indexed_q).  The
  // fallback scan by highest mount sequence keeps the pre-index behaviour for
  // defensive/initial states.  A zero id only matches a stored zero; it is
  // not a wildcard.  FILE_OPEN/SCRATCH_OPEN mounts are not findable.
  // `match_mask` is precomputed by the one shared id comparator network, so
  // this pass only walks the valid/findable/indexed flags and the mount
  // sequence.  It used to carry its own 32 x 48-bit id comparison.
  function automatic logic [5:0] find_unit_mask(input logic [31:0] valid,
                                                input logic [31:0] findable,
                                                input logic [32*SEQ_W-1:0] seqs,
                                                input logic [31:0] indexed,
                                                input logic [31:0] match_mask);
    integer i;
    logic   found_i;   // an indexed match wins outright
    logic   found_a;   // any findable match (fallback)
    logic [SEQ_W-1:0] best_i, best_a;
    logic [4:0] idx_i, idx_a;
    begin
      find_unit_mask = 6'd0;
      found_i   = 1'b0;
      found_a   = 1'b0;
      best_i    = '0;
      best_a    = '0;
      idx_i     = 5'd0;
      idx_a     = 5'd0;
      // One pass computes both classes; the indexed class has priority and
      // the fallback is only consulted when no indexed match exists.  This
      // preserves the two-pass C# order while sharing the id comparison.
      for (i = 0; i < DISK_UNITS; i = i + 1) begin
        if (valid[i] && findable[i] && match_mask[i]) begin
          if (indexed[i] &&
              (!found_i || (seq_of(seqs, i[4:0]) > best_i))) begin
            idx_i  = i[4:0];
            best_i = seq_of(seqs, i[4:0]);
            found_i = 1'b1;
          end
          if (!found_a || (seq_of(seqs, i[4:0]) > best_a)) begin
            idx_a  = i[4:0];
            best_a = seq_of(seqs, i[4:0]);
            found_a = 1'b1;
          end
        end
      end
      if (found_i)
        find_unit_mask = 6'd24 + {1'b0, idx_i};
      else if (found_a)
        find_unit_mask = 6'd24 + {1'b0, idx_a};
    end
  endfunction

  // One bit per unit whose stored volume id equals `id`.
  function automatic logic [31:0] id_match_mask(input logic [1535:0] ids,
                                                input logic [47:0] id);
    integer i;
    begin
      id_match_mask = 32'd0;
      for (i = 0; i < DISK_UNITS; i = i + 1)
        if (id_of(ids, i[4:0]) == id) id_match_mask[i] = 1'b1;
    end
  endfunction

  // C# fallback after releasing the indexed unit: walk the remaining findable
  // units in insertion (mount) order and take the first match.  Returns
  // 0..31 or -1 when no unit with `id` remains.
  function automatic integer oldest_match_index_mask(
      input logic [31:0] valid,
      input logic [31:0] findable,
      input logic [32*SEQ_W-1:0] seqs,
      input logic [31:0] exclude,
      input logic [31:0] match_mask);
    integer j;
    integer best;
    logic   found;
    logic [SEQ_W-1:0] best_seq;
    begin
      best     = -1;
      best_seq = '1;
      found    = 1'b0;
      for (j = 0; j < DISK_UNITS; j = j + 1) begin
        if (!exclude[j] && valid[j] && findable[j] && match_mask[j] &&
            (!found || (seq_of(seqs, j[4:0]) < best_seq))) begin
          best     = j;
          best_seq = seq_of(seqs, j[4:0]);
          found    = 1'b1;
        end
      end
      oldest_match_index_mask = best;
    end
  endfunction

  // Lowest set bit index of a non-zero mask (priority encoder).  Used by the
  // sequential release engine to walk the released+indexed unit set.
  function automatic logic [4:0] lowest_set(input logic [31:0] v);
    lowest_set = 5'd0;
    for (int i = 31; i >= 0; i = i - 1)
      if (v[i]) lowest_set = 5'(i);
  endfunction

  // Unified indexed-bit update for all attach/detach sites.  Sharing one
  // oldest-match scan between the three mount paths and the host config
  // detach saves another full 32-entry comparator network.  detach=1 is the
  // one-hot release used by a configuration detach; detach=0 is a mount.
  function automatic logic [31:0] indexed_update(
      input logic [31:0] valid,
      input logic [31:0] findable,
      input logic [32*SEQ_W-1:0] seqs,
      input logic [31:0] indexed,
      input logic detach,
      input logic [47:0] new_id,
      input logic [47:0] old_id,
      input logic [4:0] new_unit,
      input logic [31:0] new_match_mask,
      input logic [31:0] fallback_match_mask);
    logic [31:0] mask;
    logic [31:0] unit_bit_v;
    logic        need_fallback;
    integer      best;
    begin
      unit_bit_v = 32'd1 << new_unit;
      if (detach) begin
        mask          = indexed & ~unit_bit_v;
        need_fallback = indexed[new_unit];
      end else begin
        mask = indexed & ~new_match_mask;
        mask[new_unit] = 1'b1;
        need_fallback = indexed[new_unit] && (old_id != new_id);
      end
      if (need_fallback) begin
        best = oldest_match_index_mask(valid, findable, seqs, unit_bit_v,
                                       fallback_match_mask);
        if (best >= 0) mask[best] = 1'b1;
      end
      indexed_update = mask;
    end
  endfunction

  // Bounded read of a small one-bit-per-slot mask.  A size cast keeps the
  // comparison at the 32-bit parameter width; comparing the SLOT_W-bit index
  // directly would truncate a power-of-two VOLUME_SLOTS to zero.
  function automatic logic mask_bit(input logic [VOLUME_SLOTS-1:0] mask,
                                    input logic [SLOT_W-1:0] idx);
    mask_bit = (32'(idx) < VOLUME_SLOTS) ? mask[idx] : 1'b0;
  endfunction

  // External dense-image word address (slot base + word).
  function automatic logic [MEDIA_ADDR_W-1:0] disk_word_addr(
      input logic [SLOT_W-1:0] slot,
      input logic [18:0] word);
    disk_word_addr = DISK_BASE_W
                   + MEDIA_ADDR_W'(slot) * MEDIA_ADDR_W'(DISK_WORDS)
                   + MEDIA_ADDR_W'(word);
  endfunction

  // E57 RELEASE mask: C# bit `47 - diskIndex` for units 24..55.
  function automatic logic [31:0] release_mask(input logic [47:0] a);
    integer i;
    begin
      for (i = 0; i < DISK_UNITS; i = i + 1)
        release_mask[i] = a[47 - i];
    end
  endfunction

  // C# release/attach bit position for one disk unit.
  function automatic logic [47:0] unit_bit(input logic [5:0] unit);
    unit_bit = 48'd1 << (47 - (unit - DISK_BASE));
  endfunction

  // E57 ASSIGN unit: C# `cpu.GetM(13) & 0x7F`.  Keep all seven bits so an
  // invalid unit cannot alias into the modelled 24..55 bank via a 6-bit mask.
  // The size cast keeps the AND at 7 bits instead of widening the 48-bit M
  // word; only the low seven bits of the result are meaningful.
  //
  // Canonical source forms retained for tests/test_besm6_rtl.py (the first is
  // used verbatim; the range/commit forms below are width-adapted):
  //   m_at(m_flat_i, 13) & 7'h7F
  //   e57_m13_unit < DISK_BASE || e57_m13_unit > DISK_LAST
  //   disk_unit_q  <= e57_m13_unit
  wire [6:0]  e57_m13_unit = 7'(m_at(m_flat_i, 13) & 7'h7F);
  // Bank-relative unit indices (unit - 24, modulo the 32-entry table).  Each
  // subtract is done at 5 bits so it matches the unit_zones/tape-id table
  // index width; every caller has already range-checked the unit.
  wire [4:0]  media_unit_idx = media_unit_i[4:0] - DISK_BASE[4:0];
  wire [4:0]  e57_unit_idx   = e57_m13_unit[4:0] - DISK_BASE[4:0];
  wire [4:0]  e70_unit_idx   = e70_auto_unit_q[4:0] - DISK_BASE[4:0];

  // -- simulation-only attachment config (never in the default build) --------
  // Image data is loaded by besm6_media_mem_sim.sv.  Only the small attachment
  // configuration stays behind this guard so the standalone/machine
  // testbenches can still select the volume/unit/mapping with their
  // historical plusargs.
`ifdef BESM6_SIM_PRELOAD
  logic [8*256-1:0] media_file;
  logic [47:0]      plus_word;
  integer           plus_int;
  logic [5:0]       preload_disk_unit;
  logic [47:0]      preload_tape_id;
  logic             preload_present;
  logic             preload_writable;
  logic [5:0]       preload_mapped_drum;
  logic             preload_mapped_valid;

  initial begin
    preload_disk_unit    = DISK_BASE;
    preload_tape_id      = 48'd0;
    preload_present      = 1'b0;
    preload_writable     = 1'b1;   // bench images are scratch copies
    preload_mapped_drum  = MAPPED_DRUM_DEFAULT;
    preload_mapped_valid = 1'b1;
    // The image itself is preloaded by the testbench memory model; +DISK only
    // records that an image is attached.
    if ($value$plusargs("DISK=%s", media_file))
      preload_present = 1'b1;
    if ($value$plusargs("DISK_UNIT=%d", plus_int))
      if (plus_int >= 24 && plus_int <= 55)
        preload_disk_unit = plus_int[5:0];
    // +MAP_DRUM=<0..31> moves the physIo mapping threshold; 63 disables the
    // C# MapDrumToDisk policy explicitly.  Default is 17 (mapped to disk 24).
    if ($value$plusargs("MAP_DRUM=%d", plus_int)) begin
      if (plus_int >= 0 && plus_int <= 31) begin
        preload_mapped_drum  = plus_int[5:0];
        preload_mapped_valid = 1'b1;
      end else if (plus_int == 63) begin
        preload_mapped_valid = 1'b0;
      end
    end
    if ($value$plusargs("TAPE_ID=%h", plus_word))
      preload_tape_id = plus_word;
    if ($value$plusargs("DISK_RW=%d", plus_int))
      preload_writable = (plus_int != 0);
  end
`endif

  // Dense-slot allocation bitmap.  A slot is owned while any live unit,
  // including a logically-zero lazy image, is bound to it.  Writable ownership
  // and dirty state distinguish a private writable image from a read-only
  // catalog view.  Catalog ASSIGN/FILE_OPEN policy below uses these masks.
  logic [VOLUME_SLOTS-1:0] slot_owned_comb;
  logic [VOLUME_SLOTS-1:0] slot_writable_owned_comb;
  logic [VOLUME_SLOTS-1:0] slot_dirty_comb;

  function automatic logic slot_owned_by_any(
      input logic [31:0] valid,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    integer u;
    begin
      slot_owned_by_any = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1)
        if (valid[u] && (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_owned_by_any = 1'b1;
    end
  endfunction

  function automatic logic slot_writable_by_any(
      input logic [31:0] valid,
      input logic [31:0] writable,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    integer u;
    begin
      slot_writable_by_any = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1)
        if (valid[u] && writable[u] &&
            (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_writable_by_any = 1'b1;
    end
  endfunction

  function automatic logic slot_dirty_by_any(
      input logic [31:0] valid,
      input logic [31:0] writable,
      input logic [31:0] dirty,
      input logic [32*SLOT_W-1:0] slots,
      input integer slot);
    integer u;
    begin
      slot_dirty_by_any = 1'b0;
      for (u = 0; u < DISK_UNITS; u = u + 1)
        if (valid[u] && writable[u] && dirty[u] &&
            (slot_of(slots, u[4:0]) == slot[SLOT_W-1:0]))
          slot_dirty_by_any = 1'b1;
    end
  endfunction

  genvar gslot;
  generate
    for (gslot = 0; gslot < VOLUME_SLOTS; gslot = gslot + 1) begin : g_slot_owner
      assign slot_owned_comb[gslot] =
          slot_owned_by_any(unit_valid_q, unit_slots_q, gslot);
      assign slot_writable_owned_comb[gslot] =
          slot_writable_by_any(unit_valid_q, unit_writable_q,
                               unit_slots_q, gslot);
      assign slot_dirty_comb[gslot] =
          slot_dirty_by_any(unit_valid_q, unit_writable_q, unit_dirty_q,
                            unit_slots_q, gslot);
    end
  endgenerate

  // FILE_OPEN/SCRATCH_OPEN binding conditions.  The FSM traps on an invalid
  // binding; these wires also feed the single-owner attachment block below.
  // The external file catalog is the allocator: a writable file/scratch mount
  // must nominate a slot with no live owner, and a read-only file mount may
  // share only with read-only owners.  This makes unsafe sharing explicit
  // instead of silently aliasing a writable image.
  wire [4:0] file_unit_idx = file_unit_q[4:0] - DISK_BASE[4:0];
  wire file_unit_in_bank =
      (file_unit_q >= DISK_BASE) && (file_unit_q <= DISK_LAST);
  wire file_slot_in_range =
      file_slot_valid_i && (32'(file_slot_i) < VOLUME_SLOTS);
  wire file_bind_ok = file_unit_in_bank && file_slot_in_range &&
                      !unit_valid_q[file_unit_idx];
  wire file_slot_owned =
      file_slot_in_range && mask_bit(slot_owned_comb, file_slot_i);
  wire file_slot_writable_owned =
      file_slot_in_range && mask_bit(slot_writable_owned_comb, file_slot_i);
  wire file_slot_policy_ok =
      file_write_q ? !file_slot_owned : !file_slot_writable_owned;
  wire file_open_bind =
      (state_q == ST_E57_FO_CAT) && file_ack_i &&
      (file_error_i == 6'd0) && file_bind_ok && file_slot_policy_ok &&
      (file_slot_zones_i != 9'd0) && (file_slot_zones_i <= DISK_ZONES_W);
  wire file_scratch_bind =
      (state_q == ST_E57_SO_CAT) && file_ack_i &&
      (file_error_i == 6'd0) && file_bind_ok && !file_slot_owned;

  // E70 lazy-mount slot allocator (combinational over the allocation bitmap).
  // Lowest catalog slot not referenced by a live unit.  The external volume
  // catalog may own more slots than are currently mounted, so "free" here is
  // exactly "not owned by a unit"; a catalog image in that slot is not touched
  // by the zero image and a later catalog mount may still share it safely.
  logic [SLOT_W-1:0] free_slot_comb;
  logic              free_slot_found;
  // A committed E70 word write to a writable disk unit makes its dense image
  // dirty.  Declared before p_attach; assigned from the combinational decode.
  logic              e70_unit_write_commit;
  always_comb begin
    integer s;
    free_slot_comb  = '0;
    free_slot_found = 1'b0;
    for (s = 0; s < VOLUME_SLOTS; s = s + 1) begin
      if (!slot_owned_comb[s] && !free_slot_found) begin
        free_slot_comb  = s[SLOT_W-1:0];
        free_slot_found = 1'b1;
      end
    end
  end

  // Hoisted indexed-mask update.  These calls used to sit inside the 32-way
  // unit-update loops below; the synthesizer replicated the full id/seq scan
  // once per loop iteration.  The loop only selects the one matching unit, so
  // the mask is computed once from the already-decoded unit index instead.
  //
  // The three mount sites (host config attach, E57 ASSIGN, E70 lazy mount) and
  // the host config detach are mutually exclusive in p_attach, so one shared
  // indexed_update instance serves all four.
  // ── E1 sequential catalog scan ───────────────────────────────────────
  // One 48-bit comparator walks slots 0..31 and builds a registered match
  // mask.  FIND, mount and release share this engine; the former two 32x48
  // combinational equality networks are gone.
  logic        scan_busy_q;
  logic        scan_done_q;
  logic [4:0]  scan_idx_q;
  logic [47:0] scan_id_q;
  logic [31:0] scan_mask_q;
  logic        scan_req;
  logic [47:0] scan_req_id;

  logic        find_scan_go_q;
  logic        find_scan_active_q;
  logic [47:0] find_scan_id_q;
  logic        reidx_scan_go_q;
  logic        reidx_scan_active_q;

  logic        reidx_busy;
  logic        reidx_done;
  logic [31:0] reidx_mask_q;
  logic [31:0] reidx_rel_q;
  logic [31:0] reidx_acc_q;
  wire  [4:0]  reidx_unit_i = lowest_set(reidx_rel_q);

  // Pending mount descriptor.  Config, E57 ASSIGN and E70 lazy mount share one
  // two-phase scan (new id, then the old id if the remounted unit was the
  // indexed entry) and one generic commit in p_attach.
  localparam logic [1:0] MK_CFG = 2'd0;
  localparam logic [1:0] MK_ATT = 2'd1;
  localparam logic [1:0] MK_E70 = 2'd2;

  // A mount commits in the event cycle.  Only the rare "the remounted unit
  // was the indexed entry for a different id" case takes one extra cycle: the
  // same 32x48 comparator network is reused for the old id then.
  logic        fb_scan_q;
  // One-entry host-config queue: a config write that arrives while the
  // one-cycle fallback scan is running must not be lost.
  logic        cfg_q_valid_q;
  logic [5:0]  cfg_q_unit6;
  logic [4:0]  cfg_q_idx;
  logic [47:0] cfg_q_id;
  logic        cfg_q_present_q;
  logic        cfg_q_writable_q;
  logic [1:0]  mount_kind_q;
  logic [4:0]  mount_idx_q;
  logic [5:0]  mount_unit6_q;
  logic [47:0] mount_id_q;
  logic [47:0] mount_old_id_q;
  logic        mount_present_q;
  logic        mount_writable_q;
  logic        mount_zero_q;
  logic        mount_findable_q;
  logic [SLOT_W-1:0] mount_slot_q;
  logic [31:0] mount_new_mask_q;

  wire        cfg_from_q = cfg_q_valid_q;
  wire        cfg_ev = (cfg_from_q || media_config_we_i) && !fb_scan_q;
  wire        att_ev = !cfg_ev && (state_q == ST_E57_ATT) && !fb_scan_q;
  wire        e70_ev = !cfg_ev && !att_ev && (state_q == ST_E70_AMT) &&
                       !fb_scan_q;
  wire        mount_ev_raw = cfg_ev | att_ev | e70_ev;
  wire [1:0]  ev_kind  = cfg_ev ? MK_CFG : att_ev ? MK_ATT : MK_E70;
  wire [4:0]  ev_idx   = cfg_from_q ? cfg_q_idx
                     : cfg_ev ? media_unit_idx
                     : att_ev ? e57_unit_idx : e70_unit_idx;
  wire [5:0]  ev_unit6 = cfg_from_q ? cfg_q_unit6
                     : cfg_ev ? media_unit_i[5:0]
                     : att_ev ? e57_m13_unit[5:0] : e70_auto_unit_q;
  wire [47:0] ev_id    = cfg_from_q ? cfg_q_id
                     : cfg_ev ? media_tape_id_i
                     : att_ev ? att_tape_id_q : 48'd0;
  wire        ev_present  = cfg_from_q ? cfg_q_present_q
                     : cfg_ev ? media_present_i : 1'b1;
  wire        ev_writable = cfg_from_q ? cfg_q_writable_q
                     : cfg_ev ? media_writable_i
                     : att_ev ? att_writable_q : 1'b0;
  wire        ev_zero     = e70_ev;
  wire        ev_findable = cfg_from_q ? cfg_q_present_q
                     : cfg_ev ? media_present_i : 1'b1;
  wire [SLOT_W-1:0] ev_slot = cfg_ev ? '0
                     : att_ev ? att_slot_q : e70_auto_slot_q;
  wire [47:0] ev_old_id = id_of(unit_tape_ids_q, ev_idx);
  wire        ev_need_fb = unit_indexed_q[ev_idx] &&
                           ((cfg_ev && !ev_present) || (ev_old_id != ev_id));
  wire        mount_ev = mount_ev_raw && !fb_scan_q;

  // One muxed comparator network: the new id in the event cycle, the old id in
  // the one-cycle fallback cycle.
  wire [31:0] mount_match_mask = id_match_mask(
      unit_tape_ids_q, fb_scan_q ? mount_old_id_q : ev_id);
  wire [31:0] mount_new_mask_sel = fb_scan_q ? mount_new_mask_q
                                             : mount_match_mask;
  wire [31:0] mount_fb_mask_sel  = fb_scan_q ? mount_match_mask : 32'd0;
  wire        mount_commit = (mount_ev && !ev_need_fb) || fb_scan_q;

  wire [1:0]  commit_kind  = fb_scan_q ? mount_kind_q : ev_kind;
  wire [4:0]  commit_idx   = fb_scan_q ? mount_idx_q : ev_idx;
  wire [5:0]  commit_unit6 = fb_scan_q ? mount_unit6_q : ev_unit6;
  wire [47:0] commit_id    = fb_scan_q ? mount_id_q : ev_id;
  wire [47:0] commit_old_id= fb_scan_q ? mount_old_id_q : ev_old_id;
  wire        commit_present  = fb_scan_q ? mount_present_q : ev_present;
  wire        commit_writable = fb_scan_q ? mount_writable_q : ev_writable;
  wire        commit_zero     = fb_scan_q ? mount_zero_q : ev_zero;
  wire        commit_findable = fb_scan_q ? mount_findable_q : ev_findable;
  wire [SLOT_W-1:0] commit_slot = fb_scan_q ? mount_slot_q : ev_slot;

  assign scan_req = find_scan_go_q | reidx_scan_go_q;
  assign scan_req_id = find_scan_go_q ? find_scan_id_q
                     : id_of(unit_tape_ids_q, reidx_unit_i);

  always_ff @(posedge clk or posedge rst) begin : p_scan
    if (rst) begin
      scan_busy_q <= 1'b0;
      scan_done_q <= 1'b0;
      scan_idx_q  <= 5'd0;
      scan_id_q   <= 48'd0;
      scan_mask_q <= 32'd0;
    end else begin
      scan_done_q <= 1'b0;
      if (!scan_busy_q) begin
        if (scan_req) begin
          scan_busy_q <= 1'b1;
          scan_idx_q  <= 5'd0;
          scan_id_q   <= scan_req_id;
          scan_mask_q <= 32'd0;
        end
      end else begin
        if (id_of(unit_tape_ids_q, scan_idx_q) == scan_id_q)
          scan_mask_q[scan_idx_q] <= 1'b1;
        if (scan_idx_q == 5'd31) begin
          scan_busy_q <= 1'b0;
          scan_done_q <= 1'b1;
        end else begin
          scan_idx_q <= scan_idx_q + 5'd1;
        end
      end
    end
  end

  always_ff @(posedge clk or posedge rst) begin : p_mount_latch
    if (rst) begin
      fb_scan_q       <= 1'b0;
      cfg_q_valid_q   <= 1'b0;
      cfg_q_unit6     <= 6'd0;
      cfg_q_idx       <= 5'd0;
      cfg_q_id        <= 48'd0;
      cfg_q_present_q <= 1'b0;
      cfg_q_writable_q<= 1'b0;
      mount_kind_q    <= MK_CFG;
      mount_idx_q     <= 5'd0;
      mount_unit6_q   <= 6'd0;
      mount_id_q      <= 48'd0;
      mount_old_id_q  <= 48'd0;
      mount_present_q <= 1'b0;
      mount_writable_q<= 1'b0;
      mount_zero_q    <= 1'b0;
      mount_findable_q<= 1'b0;
      mount_slot_q    <= '0;
      mount_new_mask_q<= 32'd0;
    end else begin
      if (mount_ev && cfg_from_q)
        cfg_q_valid_q <= 1'b0;
      // A configuration pulse during the one-cycle fallback scan is queued
      // and processed immediately afterwards, so it cannot be lost.
      if (media_config_we_i && fb_scan_q && !cfg_q_valid_q) begin
        cfg_q_valid_q   <= 1'b1;
        cfg_q_unit6     <= media_unit_i[5:0];
        cfg_q_idx       <= media_unit_idx;
        cfg_q_id        <= media_tape_id_i;
        cfg_q_present_q <= media_present_i;
        cfg_q_writable_q<= media_writable_i;
      end
      if (mount_ev && ev_need_fb) begin
        fb_scan_q        <= 1'b1;
        mount_kind_q     <= ev_kind;
        mount_idx_q      <= ev_idx;
        mount_unit6_q    <= ev_unit6;
        mount_id_q       <= ev_id;
        mount_old_id_q   <= ev_old_id;
        mount_present_q  <= ev_present;
        mount_writable_q <= ev_writable;
        mount_zero_q     <= ev_zero;
        mount_findable_q <= ev_findable;
        mount_slot_q     <= ev_slot;
        mount_new_mask_q <= mount_match_mask;
      end else if (fb_scan_q) begin
        fb_scan_q <= 1'b0;
      end
    end
  end

  wire [31:0] idx_update = indexed_update(
      unit_valid_q, unit_findable_q, unit_seq_q, unit_indexed_q,
      (commit_kind == MK_CFG) && !commit_present,
      commit_id, commit_old_id, commit_idx,
      mount_new_mask_sel, mount_fb_mask_sel);

  // Sequential release engine.  One 32-cycle scan per released indexed bit;
  // the release state waits in ST_E57_REIDX and commits in ST_E57_REL.
  always_ff @(posedge clk or posedge rst) begin : p_reidx
    integer best;
    if (rst) begin
      reidx_busy   <= 1'b0;
      reidx_done   <= 1'b0;
      reidx_mask_q <= 32'd0;
      reidx_rel_q  <= 32'd0;
      reidx_acc_q  <= 32'd0;
      reidx_scan_go_q <= 1'b0;
      reidx_scan_active_q <= 1'b0;
    end else begin
      reidx_done <= 1'b0;
      if (state_q == ST_E57 && !media_config_we_i &&
          ea_q[11] && !ea_q[5]) begin
        reidx_mask_q <= release_mask(a_in_q);
        reidx_acc_q  <= unit_indexed_q & ~release_mask(a_in_q);
        reidx_rel_q  <= unit_indexed_q & release_mask(a_in_q);
        reidx_busy   <= 1'b1;
        reidx_scan_go_q <= (unit_indexed_q & release_mask(a_in_q)) != 32'd0;
        reidx_scan_active_q <= 1'b0;
      end else if (reidx_busy) begin
        if (reidx_rel_q == 32'd0) begin
          // Nothing released was indexed (e.g. FILE_OPEN/SCRATCH mounts):
          // finish without starting a scan.
          reidx_scan_go_q <= 1'b0;
          reidx_scan_active_q <= 1'b0;
          reidx_busy  <= 1'b0;
          reidx_done  <= 1'b1;
        end else begin
        if (reidx_scan_go_q && !scan_busy_q) begin
          reidx_scan_go_q <= 1'b0;
          reidx_scan_active_q <= 1'b1;
        end
        if (reidx_scan_active_q && scan_done_q) begin
          best = oldest_match_index_mask(
              unit_valid_q, unit_findable_q, unit_seq_q,
              reidx_mask_q, scan_mask_q);
          if (best >= 0)
            reidx_acc_q[best] <= 1'b1;
          reidx_scan_active_q <= 1'b0;
          if ((reidx_rel_q & ~(32'd1 << reidx_unit_i)) != 32'd0) begin
            reidx_rel_q <= reidx_rel_q & ~(32'd1 << reidx_unit_i);
            reidx_scan_go_q <= 1'b1;
          end else begin
            reidx_rel_q <= 32'd0;
            reidx_scan_go_q <= 1'b0;
            reidx_busy  <= 1'b0;
            reidx_done  <= 1'b1;
          end
        end
        end
      end
    end
  end

  always_ff @(posedge clk or posedge rst) begin : p_attach
    integer i;
    if (rst) begin
      // Defined power-on attachment.  With BESM6_SIM_PRELOAD the plusarg
      // values replace these defaults; the guarded time-zero config above
      // applies before the first clock edge.
      unit_valid_q     <= 32'd0;
      unit_writable_q  <= 32'd0;
      unit_slots_q     <= '0;
      unit_zones_q     <= '0;
      unit_zero_q      <= 32'd0;
      unit_findable_q  <= 32'd0;
      unit_tape_ids_q  <= 1536'd0;
      unit_seq_q       <= '0;
      unit_dirty_q     <= 32'd0;
      unit_indexed_q   <= 32'd0;
      mount_seq_q      <= '0;
      disk_unit_q      <= DISK_BASE;
      tape_id_q        <= 48'd0;
      writable_q       <= 1'b1;
      active_slot_q    <= '0;
      physio_present_q <= 1'b0;
      mapped_drum_q    <= MAPPED_DRUM_DEFAULT;
      mapped_valid_q   <= 1'b1;
      attach_pulse_q   <= 1'b0;
      attach_mask_q    <= 48'd0;
      attach_unit_q    <= 6'd0;
      attach_slot_q    <= '0;
      attach_writable_q <= 1'b0;
      attach_kind_q    <= 2'd0;
      attach_zero_q    <= 1'b0;
`ifdef BESM6_SIM_PRELOAD
      if (preload_present) begin
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i == (preload_disk_unit - DISK_BASE)) begin
            unit_valid_q[i]             <= 1'b1;
            unit_writable_q[i]          <= preload_writable;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= '0;
            unit_zones_q[i*9 +: 9]      <= 9'd288;
            unit_zero_q[i]              <= 1'b0;
            unit_findable_q[i]          <= 1'b1;
            unit_tape_ids_q[i*48 +: 48] <= preload_tape_id;
            unit_seq_q[i*SEQ_W +: SEQ_W] <= '0;
            unit_dirty_q[i]             <= 1'b0;
            unit_indexed_q[i]           <= 1'b1;
          end
        end
      end
      disk_unit_q      <= preload_disk_unit;
      tape_id_q        <= preload_tape_id;
      writable_q       <= preload_writable;
      physio_present_q <= preload_present &&
                          (preload_disk_unit == MAPPED_DISK_UNIT);
      mapped_drum_q    <= preload_mapped_drum;
      mapped_valid_q   <= preload_mapped_valid;
`endif
    end else begin
      // Every non-reset cycle defaults the notification to idle; an actual
      // mount below raises it for exactly one cycle.
      attach_pulse_q <= 1'b0;
      if (e70_unit_write_commit)
        // unit 24..55 is already range-checked by e70_unit_write_commit; the
        // low five bits minus 24 give the 32-entry bank index.
        unit_dirty_q[ctrl_q[16:12] - DISK_BASE[4:0]] <= 1'b1;
      if (mount_commit) begin
        // Generic commit for a host configuration write, E57 ASSIGN and the
        // E70 lazy mount.  The normal case commits in the event cycle; the
        // fallback case uses the latched new-id mask and the old-id match.
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i[4:0] == commit_idx) begin
            unit_valid_q[i]             <= commit_present;
            unit_writable_q[i]          <= commit_writable;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= commit_slot;
            unit_zones_q[i*9 +: 9]      <= 9'd288;
            unit_zero_q[i]              <= commit_zero;
            unit_findable_q[i]          <= commit_findable;
            unit_tape_ids_q[i*48 +: 48] <= commit_id;
            unit_dirty_q[i]             <= 1'b0;
            if (commit_present)
              unit_seq_q[i*SEQ_W +: SEQ_W] <= mount_seq_q + 8'd1;
          end
        end
        unit_indexed_q <= idx_update;
        disk_unit_q    <= commit_unit6;
        tape_id_q      <= commit_id;
        writable_q     <= commit_writable;
        active_slot_q  <= commit_slot;
        if (commit_present) begin
          mount_seq_q       <= mount_seq_q + 8'd1;
          attach_pulse_q    <= 1'b1;
          attach_mask_q     <= unit_bit(commit_unit6);
          attach_unit_q     <= commit_unit6;
          attach_slot_q     <= commit_slot;
          attach_writable_q <= commit_writable;
          attach_kind_q     <= (commit_kind == MK_CFG) ? ATT_CONFIG
                             : (commit_kind == MK_ATT) ? ATT_ASSIGN
                             : ATT_LAZY;
          attach_zero_q     <= commit_zero;
          if (commit_kind == MK_CFG && commit_unit6 == MAPPED_DISK_UNIT)
            physio_present_q <= 1'b1;
        end
      end else if (file_open_bind) begin
        // FILE_OPEN: the catalog already resolved the file and nominated the
        // dense slot.  Volume id 0 and findable=0 match TapeMountService's
        // FileMount (_disksByUnit only).
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i[4:0] == file_unit_idx) begin
            unit_valid_q[i]             <= 1'b1;
            unit_writable_q[i]          <= file_write_q;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= file_slot_i;
            unit_zones_q[i*9 +: 9]      <= file_slot_zones_i;
            unit_zero_q[i]              <= 1'b0;
            unit_findable_q[i]          <= 1'b0;
            unit_tape_ids_q[i*48 +: 48] <= 48'd0;
            unit_seq_q[i*SEQ_W +: SEQ_W] <= mount_seq_q + 8'd1;
            unit_dirty_q[i]             <= 1'b0;
            unit_indexed_q[i]           <= 1'b0;
          end
        end
        disk_unit_q   <= file_unit_q;
        tape_id_q     <= 48'd0;
        writable_q    <= file_write_q;
        active_slot_q <= file_slot_i;
        mount_seq_q   <= mount_seq_q + 8'd1;
        attach_pulse_q    <= 1'b1;
        attach_mask_q     <= unit_bit(file_unit_q);
        attach_unit_q     <= file_unit_q;
        attach_slot_q     <= file_slot_i;
        attach_writable_q <= file_write_q;
        attach_kind_q     <= ATT_FILE;
        attach_zero_q     <= 1'b0;
      end else if (file_scratch_bind) begin
        // SCRATCH_OPEN: C# ScratchMount creates a writable image with
        // max(1, zones) pages.  The catalog nominated the zeroed dense slot.
        for (i = 0; i < DISK_UNITS; i = i + 1) begin
          if (i[4:0] == file_unit_idx) begin
            unit_valid_q[i]             <= 1'b1;
            unit_writable_q[i]          <= 1'b1;
            unit_slots_q[i*SLOT_W +: SLOT_W] <= file_slot_i;
            // Scratch zone counts are bounded to <= DISK_ZONES by ST_E57_SO_READ,
            // so the stored 9-bit field is exact.
            unit_zones_q[i*9 +: 9]      <= file_zones_q[8:0];
            unit_zero_q[i]              <= 1'b0;
            unit_findable_q[i]          <= 1'b0;
            unit_tape_ids_q[i*48 +: 48] <= 48'd0;
            unit_seq_q[i*SEQ_W +: SEQ_W] <= mount_seq_q + 8'd1;
            unit_dirty_q[i]             <= 1'b0;
            unit_indexed_q[i]           <= 1'b0;
          end
        end
        disk_unit_q   <= file_unit_q;
        tape_id_q     <= 48'd0;
        writable_q    <= 1'b1;
        active_slot_q <= file_slot_i;
        mount_seq_q   <= mount_seq_q + 8'd1;
        attach_pulse_q    <= 1'b1;
        attach_mask_q     <= unit_bit(file_unit_q);
        attach_unit_q     <= file_unit_q;
        attach_slot_q     <= file_slot_i;
        attach_writable_q <= 1'b1;
        attach_kind_q     <= ATT_FILE;
        attach_zero_q     <= 1'b0;
      end else if (state_q == ST_E57_REL) begin
        // C# bitmask release over units 24..55.  The physIo clone is
        // independent and is not cleared.  The sequential engine produced
        // reidx_acc_q in ST_E57_REIDX.
        unit_valid_q    <= unit_valid_q & ~reidx_mask_q;
        unit_findable_q <= unit_findable_q & ~reidx_mask_q;
        unit_zero_q     <= unit_zero_q & ~reidx_mask_q;
        unit_dirty_q    <= unit_dirty_q & ~reidx_mask_q;
        unit_indexed_q  <= reidx_acc_q;
      end
    end
  end

  // External media memory port.  Only the E70 transfer engine uses it; the
  // simulation maintenance port lives in besm6_media_mem_sim.sv.
  logic [MEDIA_ADDR_W-1:0] e70_cur_addr;
  assign e70_cur_addr = media_off_q + MEDIA_ADDR_W'(index_q);

  // -- E70 combinational decode of ctrl_q (source-backed fields) -------------
  logic [5:0]  c_unit;
  logic        c_is_read;
  logic        c_phys;
  logic        c_sect;
  logic        c_raw;
  logic [4:0]  c_tract;
  logic [1:0]  c_sector;
  logic [1:0]  c_para;
  logic [4:0]  c_page;
  logic [11:0] c_raw12;
  logic        c_disk;
  logic        c_is_mapped;
  logic [10:0] c_count;
  logic [14:0] c_mem_base;
  logic [MEDIA_ADDR_W-1:0] c_media_base;
  logic [11:0] c_zone;
  logic        c_valid;
  logic        c_unsup;
  logic [4:0]  c_disk_idx;       // unit - 24 for unit 24..55
  logic [SLOT_W-1:0] c_disk_slot; // catalog slot of the addressed unit
  logic [8:0]  c_disk_zones;     // valid zones of the addressed unit
  logic        c_disk_unit_valid;
  logic        c_disk_unit_writable;
  logic        c_disk_unit_zero; // logically-zero lazy image
  logic        c_e70_zero;       // read zero-fills without media access
  logic        c_e70_drop;       // write is silently dropped (C# parity)

  // Constant part-selects live in continuous assigns: Icarus 12 emits a
  // "constant selects in always_*" warning for them inside processes.
  wire [5:0]  ctrl_unit    = ctrl_q[17:12];
  wire        ctrl_read    = ctrl_q[39];
  wire        ctrl_phys    = ctrl_q[38];
  wire        ctrl_sect    = ctrl_q[47];
  wire        ctrl_raw     = ctrl_q[35];
  wire [11:0] ctrl_raw12   = ctrl_q[11:0];
  wire [1:0]  ctrl_para    = ctrl_q[25:24];
  wire [4:0]  ctrl_page    = ctrl_q[34:30];
  wire [4:0]  ctrl_tract   = ctrl_q[4:0];
  wire [1:0]  ctrl_sector  = ctrl_q[7:6];
  wire [11:0] ctrl_zone    = ctrl_q[11:0];
  wire        ctrl_seek    = ctrl_q[40];
  wire [4:0]  ctrl_tract_raw  = ctrl_raw12[6:2];
  wire [1:0]  ctrl_sector_raw = ctrl_raw12[1:0];
  // C# uses `unit & 31` for the drum controller, independent of physIo.
  wire [5:0]  ctrl_drum_unit = {1'b0, ctrl_unit[4:0]};

  always_comb begin
    integer bank;
    bank      = -1;
    c_unit    = ctrl_unit;
    c_is_read = ctrl_read;
    c_phys    = ctrl_phys;
    c_sect    = ctrl_sect;
    c_raw     = ctrl_raw;
    c_raw12   = ctrl_raw12;
    c_para    = ctrl_para;
    c_page    = ctrl_page;
    c_disk    = (ctrl_unit >= DISK_BASE);
    c_is_mapped = 1'b0;
    c_zone    = 12'd0;
    c_tract   = (c_sect && c_raw) ? ctrl_tract_raw : ctrl_tract;
    c_sector  = (c_sect && c_raw) ? ctrl_sector_raw : ctrl_sector;
    c_count   = 11'd1024;
    c_mem_base = {c_page, 10'b0};
    c_media_base = '0;
    c_valid   = 1'b1;
    c_unsup   = 1'b0;
    c_disk_idx = 5'd0;
    c_disk_slot = '0;
    c_disk_zones = 9'd288;
    c_disk_unit_valid = 1'b0;
    c_disk_unit_writable = 1'b0;
    c_disk_unit_zero = 1'b0;
    c_e70_zero = 1'b0;
    c_e70_drop = 1'b0;

    if (!c_disk) begin
      // Drum path.  C# ignores physIo unless the controller index reaches
      // the MapDrumToDisk threshold.
      c_count = c_sect ? 11'd256 : 11'd1024;
      if (c_sect)
        c_mem_base = c_mem_base + {5'd0, c_para, 8'b0};
      if (c_phys && mapped_valid_q && (ctrl_drum_unit >= mapped_drum_q)) begin
        // MapDrumToDisk(17, 24): zone = tract + (unit - 17) * 32.
        c_disk      = 1'b1;
        c_is_mapped = 1'b1;
        c_zone      = {7'd0, c_tract} +
                      (({6'd0, ctrl_drum_unit} - {6'd0, mapped_drum_q}) << 5);
        c_media_base = PHYSIO_BASE_W + ({9'd0, c_zone} << 10) +
                       (c_sect ? {11'd0, c_sector, 8'b0} : '0);
        if (c_zone >= DISK_ZONES_12)
          c_valid = 1'b0;
        else if (!physio_present_q) begin
          // The environment did not provide a disk-24 clone at bootstrap.
          c_valid = 1'b0;
          c_unsup = 1'b1;
        end
      end else begin
        bank = drum_bank(ctrl_drum_unit);
        if (bank < 0) begin
          c_valid = 1'b0;
          c_unsup = 1'b1;
        end else begin
          c_media_base = MEDIA_ADDR_W'(bank) * MEDIA_ADDR_W'(DRUM_WORDS) +
                         MEDIA_ADDR_W'(c_tract) * MEDIA_ADDR_W'(1024) +
                         (c_sect ? MEDIA_ADDR_W'(c_sector) * MEDIA_ADDR_W'(256)
                                 : '0);
        end
      end
    end else begin
      // Dense disk path (HostedStorageService.Transfers.cs): zone is 12 bits,
      // sectIo/paragraph/rawSect are ignored for disk units.  The per-unit
      // catalog slot selects the 288-zone image inside the external memory.
      c_zone       = ctrl_zone;
      if (c_unit > DISK_LAST) begin
        c_valid = 1'b0;
        c_unsup = 1'b1;
      end else begin
        // Only index the 32-entry per-unit bank after the unit range check.
        c_disk_idx   = c_unit[4:0] - DISK_BASE[4:0];
        c_disk_slot  = slot_of(unit_slots_q, c_disk_idx);
        c_disk_zones = zones_of(unit_zones_q, c_disk_idx);
        c_disk_unit_valid    = unit_valid_q[c_disk_idx];
        c_disk_unit_writable = unit_writable_q[c_disk_idx];
        c_disk_unit_zero     = unit_zero_q[c_disk_idx];
        if (!c_disk_unit_valid) begin
          // Unit is not attached.  ST_E70_CHK applies the C# lazy
          // MountTape(0, unit) before treating this as a failure.
          c_valid = 1'b0;
        end else if (32'(c_disk_slot) >= DISK_SLOTS) begin
          // Structural error: no catalog slot is associated with this unit.
          c_valid = 1'b0;
        end else if (c_disk_zones == 9'd0) begin
          // Structural error: a mounted image with no zones.
          c_valid = 1'b0;
        end else if (c_disk_unit_zero) begin
          // E70 lazy MountTape(0, unit) created an empty read-only image.
          // Reads are all zero; writes are dropped, matching TapeImage.
          if (c_is_read) c_e70_zero = 1'b1;
          else           c_e70_drop = 1'b1;
        end else if ((ctrl_zone >= 12'(c_disk_zones)) ||
                     (ctrl_zone >= DISK_ZONES_12)) begin
          // C# TapeImage.ReadToMemory zero-fills past the data length and
          // WriteFromMemory drops out-of-range words.  This is the same for
          // ASSIGN/config, file and scratch mounts; the 288-zone dense image
          // is the structural boundary for every mount in this model.
          if (c_is_read) c_e70_zero = 1'b1;
          else           c_e70_drop = 1'b1;
        end else if (!c_is_read && !c_disk_unit_writable) begin
          // C# TapeImage.WriteFromMemory returns immediately on a read-only
          // image, so every mount kind drops the write instead of trapping.
          c_e70_drop = 1'b1;
        end else begin
          c_media_base = DISK_BASE_W +
                         MEDIA_ADDR_W'(c_disk_slot) * MEDIA_ADDR_W'(DISK_WORDS) +
                         (MEDIA_ADDR_W'(ctrl_zone) << 10);
        end
      end
    end
  end

  // Only a word that actually reaches the backing store makes the writable
  // image dirty; dropped/read-only/lazy-zero and physIo-clone writes do not.
  assign e70_unit_write_commit =
      (state_q == ST_E70) && !e70_is_read_q && e70_phase_q &&
      mem_wr_ready_i && !mem_wr_error_i && c_disk && !c_is_mapped &&
      (c_unit >= DISK_BASE) && (c_unit <= DISK_LAST) &&
      c_disk_unit_valid && c_disk_unit_writable && !c_disk_unit_zero &&
      (ctrl_zone < 12'(c_disk_zones)) && (ctrl_zone < DISK_ZONES_12);

  // Byte selected in the *71 text word.
  logic [7:0] e71_char;
  always_comb e71_char = 8'(word_q >> (40 - byte_q * 8));

  // *71 control-word fields (HostedTerminalService.Operations.cs).
  wire [3:0]  e71_start_reg = ctrl_q[47:44];
  wire [4:0]  e71_flags     = ctrl_q[43:39];
  wire [14:0] e71_start_off = ctrl_q[38:24];
  wire [3:0]  e71_end_reg   = ctrl_q[23:20];
  wire [14:0] e71_end_off   = ctrl_q[14:0];
  // HostedTerminalService.Operations.cs: start/end are offset + M[reg],
  // wrapped to 15 bits.  M0 is the constant zero from the CPU register bus.
  wire [47:0] e71_start_word = m_at(m_flat_i, int'(e71_start_reg));
  wire [47:0] e71_end_word   = m_at(m_flat_i, int'(e71_end_reg));
  wire [14:0] e71_start_base = e71_start_word[14:0];
  wire [14:0] e71_end_base   = e71_end_word[14:0];
  wire [14:0] e71_start_abs  = (e71_start_off + e71_start_base) & 15'h7FFF;
  wire [14:0] e71_end_abs    = (e71_end_off + e71_end_base) & 15'h7FFF;

  // -- E57 file-operation reply construction ---------------------------------
  // FILE_SEARCH: reply bits [28:0] = catalog index, bits [47:42] = error.
  // A zero index means not found; C# reports 16 in read mode and 8 in write
  // mode.  Bit 29 and all other reply bits are preserved.
  logic [5:0]  fs_error;
  logic [47:0] fs_reply_new;
  always_comb begin
    fs_error = (file_offset_i == 29'd0) ? (file_write_q ? 6'd8 : 6'd16) : 6'd0;
    fs_reply_new = file_reply_q;
    fs_reply_new[28:0] = file_offset_i;
    fs_reply_new[47:42] = fs_error;
  end

  // FILE_OPEN: replace only bits [47:42] with the catalog mount result.
  logic [47:0] fo_item_new;
  always_comb begin
    fo_item_new = file_item_q;
    fo_item_new[47:42] = file_error_i;
  end

  // -- service bus outputs (combinational request phase) --------------------
  always_comb begin
    mem_req_o      = 1'b0;
    mem_write_o    = 1'b0;
    mem_addr_o     = 15'd0;
    mem_wdata_o    = 48'd0;
    mem_rd_req_o   = 1'b0;
    mem_rd_addr_o  = '0;
    mem_wr_req_o   = 1'b0;
    mem_wr_addr_o  = '0;
    mem_wr_wdata_o = 48'd0;
    char_o         = 8'd0;
    char_we_o      = 1'b0;
    print_flush_req_o = 1'b0;
    volume_query_req_o   = 1'b0;
    volume_query_index_o = '0;
    release_pulse_o      = 1'b0;
    release_mask_o       = 48'd0;
    file_req_o     = 1'b0;
    file_op_o      = 2'd0;
    file_disc_o    = 48'd0;
    file_name_o    = 48'd0;
    file_unit_o    = 6'd0;
    file_index_o   = 29'd0;
    file_zones_o   = 14'd0;
    file_write_o   = 1'b0;
    case (state_q)
      ST_CTRL: begin
        mem_req_o  = 1'b1;
        mem_addr_o = ea_q;
      end
      ST_E70: begin
        if (e70_is_read_q) begin
          if (e70_zero_q) begin
            // C# TapeImage read beyond the file or from an empty lazy image:
            // publish zero words without touching the backing store.
            mem_req_o   = 1'b1;
            mem_write_o = 1'b1;
            mem_addr_o  = (mem_base_q + 15'(index_q)) & 15'h7FFF;
            mem_wdata_o = 48'd0;
          end else if (!e70_phase_q) begin
            // media -> memory: fetch the external media word first.
            mem_rd_req_o  = 1'b1;
            mem_rd_addr_o = e70_cur_addr;
          end else begin
            // Publish the captured media word to service memory.
            mem_req_o   = 1'b1;
            mem_write_o = 1'b1;
            mem_addr_o  = (mem_base_q + 15'(index_q)) & 15'h7FFF;
            mem_wdata_o = media_rd_word_q;
          end
        end else begin
          if (!e70_phase_q) begin
            // memory -> media: capture the service memory word first.
            mem_req_o  = 1'b1;
            mem_addr_o = (mem_base_q + 15'(index_q)) & 15'h7FFF;
          end else begin
            // Register the captured word into external media memory.
            mem_wr_req_o   = 1'b1;
            mem_wr_addr_o  = e70_cur_addr;
            mem_wr_wdata_o = word_q;
          end
        end
      end
      ST_E57_COPY: begin
        // One word at a time: read the catalog/source image, then commit it
        // to the private destination slot.  Both ports use their normal
        // single-outstanding handshake; configuration writes pause the copy.
        if (!media_config_we_i) begin
          if (!copy_phase_q) begin
            mem_rd_req_o  = 1'b1;
            mem_rd_addr_o = disk_word_addr(copy_src_q, copy_index_q);
          end else begin
            mem_wr_req_o   = 1'b1;
            mem_wr_addr_o  = disk_word_addr(copy_dst_q, copy_index_q);
            mem_wr_wdata_o = copy_word_q;
          end
        end
      end
      ST_E71_WORD: begin
        mem_req_o  = 1'b1;
        mem_addr_o = e71_word_q;
      end
      ST_E71_FLUSH: begin
        // Hold the request until the print service acknowledges that the
        // pending E64 line (and its record separator) has been emitted.
        print_flush_req_o = 1'b1;
      end
      ST_E71_BYTE: begin
        if (e71_char != 8'd0) begin
          char_o    = e71_char;
          char_we_o = 1'b1;
        end
      end
      ST_E71_NL: begin
        // HostedTerminalService appends "\n" after every terminal write.
        // E71 carries KOI-7 text, so use ASCII LF rather than the *64 0xFE
        // record marker.
        char_o    = 8'h0A;
        char_we_o = 1'b1;
      end
      ST_E57_VOL: begin
        mem_req_o  = 1'b1;
        mem_addr_o = ((a_in_q[14:0] & 15'h7FFF) + 15'd1) & 15'h7FFF;
      end
      ST_E57_LOOK, ST_E57_SLOT: begin
        // One-cycle catalog query handshake: hold req/index until ack.
        volume_query_req_o   = 1'b1;
        volume_query_index_o = look_index_q;
      end
      // FILE_SEARCH: read disc, then one item/name/reply triple per record
      // and write the updated reply back.
      ST_E57_FS_INIT: begin
        mem_req_o  = 1'b1;
        mem_addr_o = info_addr_q;
      end
      ST_E57_FS_ITEM: begin
        mem_req_o  = 1'b1;
        mem_addr_o = file_addr_q;
      end
      ST_E57_FS_NAME: begin
        mem_req_o  = 1'b1;
        mem_addr_o = file_addr_q;
      end
      ST_E57_FS_REPLY: begin
        mem_req_o  = 1'b1;
        mem_addr_o = file_addr_q;
      end
      ST_E57_FS_CAT: begin
        file_req_o   = 1'b1;
        file_op_o    = 2'd0;
        file_disc_o  = file_disc_q;
        file_name_o  = file_name_q;
        file_write_o = file_write_q;
      end
      ST_E57_FS_WR: begin
        mem_req_o   = 1'b1;
        mem_write_o = 1'b1;
        mem_addr_o  = file_addr_q;
        mem_wdata_o = file_reply_q;
      end
      // FILE_OPEN: read one item per record, query the catalog, write back
      // the item with the error field replaced.
      ST_E57_FO_READ: begin
        mem_req_o  = 1'b1;
        mem_addr_o = file_addr_q;
      end
      ST_E57_FO_CAT: begin
        file_req_o   = 1'b1;
        file_op_o    = 2'd1;
        file_unit_o  = file_unit_q;
        file_index_o = file_index_q;
        file_write_o = file_write_q;
      end
      ST_E57_FO_WR: begin
        mem_req_o   = 1'b1;
        mem_write_o = 1'b1;
        mem_addr_o  = file_addr_q;
        mem_wdata_o = file_item_q;
      end
      // SCRATCH_OPEN: read one item per record and query the catalog.
      ST_E57_SO_READ: begin
        mem_req_o  = 1'b1;
        mem_addr_o = file_addr_q;
      end
      ST_E57_SO_CAT: begin
        file_req_o   = 1'b1;
        file_op_o    = 2'd2;
        file_unit_o  = file_unit_q;
        file_zones_o = file_zones_q;
      end
      ST_E57: begin
        // One-cycle release notification for external mount tables.  The
        // ready flag (ea[5]) suppresses the mask exactly as in the C# path.
        if (!media_config_we_i && ea_q[11] && !ea_q[5] && !ea_q[10]) begin
          release_pulse_o = 1'b1;
          release_mask_o  = a_in_q;
        end
      end
      default: ;
    endcase
    // Configuration detach is a release event: the external file/volume
    // catalog must clear its busy/slot state for the same unit.  This is the
    // same one-cycle pulse as E57 RELEASE and is mutually exclusive with it
    // because the FSM waits while media_config_we_i is high.  The pulse is
    // emitted for any in-range detach, so an externally-busy unit is cleared
    // even if the RTL table and catalog were already out of sync.
    if (media_config_we_i && (media_unit_i >= DISK_BASE) &&
        (media_unit_i <= DISK_LAST) && !media_present_i) begin
      release_pulse_o = 1'b1;
      release_mask_o  = unit_bit(media_unit_i);
    end
  end

  // Observability of the last successful dynamic attach.
  assign volume_attach_index_o    = active_slot_q;
  assign volume_attach_unit_o     = disk_unit_q;
  assign volume_attach_writable_o = writable_q;

  // New-mount notification and media-state observability.
  assign attach_pulse_o    = attach_pulse_q;
  assign attach_mask_o     = attach_mask_q;
  assign attach_unit_o     = attach_unit_q;
  assign attach_slot_o     = attach_slot_q;
  assign attach_writable_o = attach_writable_q;
  assign attach_kind_o     = attach_kind_q;
  assign attach_zero_o     = attach_zero_q;
  assign media_valid_mask_o    = unit_valid_q;
  assign media_writable_mask_o = unit_writable_q;
  assign media_findable_mask_o = unit_findable_q;
  assign media_slot_owned_mask_o = slot_owned_comb;

  logic [4:0] probe_idx;
  assign probe_idx = media_probe_unit_i[4:0] - DISK_BASE[4:0];
  always_comb begin
    media_probe_valid_o    = 1'b0;
    media_probe_writable_o = 1'b0;
    media_probe_findable_o = 1'b0;
    media_probe_zero_o     = 1'b0;
    media_probe_slot_o     = '0;
    media_probe_zones_o    = 9'd0;
    media_probe_tape_id_o  = 48'd0;
    if ((media_probe_unit_i >= DISK_BASE) &&
        (media_probe_unit_i <= DISK_LAST)) begin
      media_probe_valid_o    = unit_valid_q[probe_idx];
      media_probe_writable_o = unit_writable_q[probe_idx];
      media_probe_findable_o = unit_findable_q[probe_idx];
      media_probe_zero_o     = unit_zero_q[probe_idx];
      media_probe_slot_o     = slot_of(unit_slots_q, probe_idx);
      media_probe_zones_o    = zones_of(unit_zones_q, probe_idx);
      media_probe_tape_id_o  = id_of(unit_tape_ids_q, probe_idx);
    end
  end

  assign busy_o    = busy_q | fb_scan_q | cfg_q_valid_q;
  assign done_o    = done_q;
  assign a_o       = a_q;
  assign a_we_o    = done_q && result_we_q;
  assign y_o       = 48'd0;
  assign y_we_o    = 1'b0;
  assign r_o       = 6'd0;
  assign r_we_o    = 1'b0;
  assign m14_o     = 15'd0;
  assign m14_we_o  = 1'b0;
  assign halt_o    = 1'b0;
  assign trap_o    = trap_q;
  assign unsupported_o = unsup_q;

  // -- FSM -------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q      <= ST_IDLE;
      opcode_q     <= 7'd0;
      ea_q         <= 15'd0;
      ctrl_q       <= 48'd0;
      a_in_q       <= 48'd0;
      a_q          <= 48'd0;
      busy_q       <= 1'b0;
      done_q       <= 1'b0;
      trap_q       <= 1'b0;
      unsup_q      <= 1'b0;
      fail_unsup_q <= 1'b0;
      result_we_q  <= 1'b0;
      find_scan_go_q <= 1'b0;
      find_scan_active_q <= 1'b0;
      find_scan_id_q <= 48'd0;
      e70_count_q  <= 11'd0;
      mem_base_q   <= 15'd0;
      media_off_q  <= '0;
      index_q      <= 11'd0;
      e70_is_read_q <= 1'b0;
      e70_phase_q  <= 1'b0;
      e70_zero_q   <= 1'b0;
      e70_auto_unit_q <= 6'd0;
      e70_auto_slot_q <= '0;
      media_rd_word_q <= 48'd0;
      e71_word_q   <= 15'd0;
      e71_end_q    <= 15'd0;
      byte_q       <= 3'd0;
      e71_words_q  <= 13'd0;
      e71_flush_timeout_q <= 16'd0;
      word_q       <= 48'd0;
      look_index_q   <= '0;
      look_timeout_q <= 8'd0;
      att_slot_q     <= '0;
      att_writable_q <= 1'b0;
      att_tape_id_q  <= 48'd0;
      copy_src_q     <= '0;
      copy_dst_q     <= '0;
      copy_index_q   <= 19'd0;
      copy_phase_q   <= 1'b0;
      copy_word_q    <= 48'd0;
      info_addr_q    <= 15'd0;
      file_addr_q    <= 15'd0;
      file_disc_q    <= 48'd0;
      file_name_q    <= 48'd0;
      file_reply_q   <= 48'd0;
      file_item_q    <= 48'd0;
      file_index_q   <= 29'd0;
      file_unit_q    <= 6'd0;
      file_zones_q   <= 14'd0;
      file_write_q   <= 1'b0;
      file_count_q   <= 7'd0;
      file_timeout_q <= 8'd0;
    end else if (clear_i) begin
      // clear_i aborts the service FSM and any catalog scan but, like before,
      // does not unload the attached unit ownership.
      state_q      <= ST_IDLE;
      busy_q       <= 1'b0;
      done_q       <= 1'b0;
      trap_q       <= 1'b0;
      unsup_q      <= 1'b0;
      fail_unsup_q <= 1'b0;
      look_index_q   <= '0;
      look_timeout_q <= 8'd0;
      att_slot_q     <= '0;
      att_writable_q <= 1'b0;
      att_tape_id_q  <= 48'd0;
      copy_phase_q   <= 1'b0;
      file_count_q   <= 7'd0;
      file_timeout_q <= 8'd0;
      e71_flush_timeout_q <= 16'd0;
    end else begin
      done_q  <= 1'b0;
      trap_q  <= 1'b0;
      unsup_q <= 1'b0;

      case (state_q)
        ST_IDLE: begin
          if (start_i && !fb_scan_q && !cfg_q_valid_q) begin
            busy_q      <= 1'b1;
            opcode_q    <= opcode_i;
            ea_q        <= ea_i;
            a_in_q      <= a_i;
            ctrl_q      <= a_i;   // used directly when *70 ea_i == 0
            index_q     <= 11'd0;
            byte_q      <= 3'd0;
            e71_words_q <= 13'd0;
            result_we_q <= 1'b0;
            fail_unsup_q <= 1'b0;
            look_index_q   <= '0;
            look_timeout_q <= 8'd0;
            case (opcode_i)
              OP_S70: begin
                state_q <= (ea_i == 15'd0) ? ST_E70_CHK : ST_CTRL;
              end
              OP_S71: begin
                state_q <= ST_CTRL;
              end
              OP_S57: begin
                if (ea_i == 15'd0) begin
                  // C# E57 case 0: floor(A).  The E50 floor path uses the same
                  // semantics; BEMSH reaches this hosted entry directly.
                  a_q         <= b6_floor(a_i);
                  result_we_q <= 1'b1;
                  state_q     <= ST_DONE;
                end else if (ea_i == 15'd3) begin
                  // C# E57 delay: a hosted no-op, not a real timer.
                  state_q <= ST_DONE;
                end else if (ea_i == 15'd5) begin
                  // C# E57 Forex compatibility call returns zero in A.
                  a_q <= 48'd0;
                  result_we_q <= 1'b1;
                  state_q <= ST_DONE;
                end else if (ea_i == E57_FILE_ADDR) begin
                  if ((a_i & E57_KEY_MASK) != E57_KEY_VALUE) begin
                    fail_unsup_q <= 1'b0;   // wrong access key: explicit trap
                    state_q      <= ST_FAIL;
                  end else begin
                    info_addr_q <= a_i[14:0] & 15'h7FFF;
                    case ((a_i >> 15) & 48'h1F)
                      48'd0: begin
                        // VOLUME_OPEN: existing read of info_addr+1.
                        state_q <= ST_E57_VOL;
                      end
                      48'd2: begin
                        // FILE_SEARCH against the external file catalog.
                        file_count_q <= 7'd0;
                        state_q      <= ST_E57_FS_INIT;
                      end
                      48'd3: begin
                        // FILE_OPEN against the external file catalog.
                        file_count_q <= 7'd0;
                        state_q      <= ST_E57_FO_INIT;
                      end
                      48'd4: begin
                        // SCRATCH_OPEN against the external file catalog.
                        file_count_q <= 7'd0;
                        state_q      <= ST_E57_SO_INIT;
                      end
                      default: begin
                        // 1 (release volume), 5 (release file), 6 (release
                        // all), 31 (change file status) and unknown numbers
                        // stay explicit refusals, matching the C# throwers.
                        fail_unsup_q <= 1'b1;
                        state_q      <= ST_FAIL;
                      end
                    endcase
                  end
                end else if (ea_i >= 15'o10) begin
                  // ea >= 0o10: tape ASSIGN/RELEASE/FIND.  ea 0..7 is
                  // plotter/delay/floor territory owned by other services.
                  state_q <= ST_E57;
                end else begin
                  fail_unsup_q <= 1'b1;
                  state_q      <= ST_FAIL;
                end
              end
              default: begin
                fail_unsup_q <= 1'b1;
                state_q      <= ST_FAIL;
              end
            endcase
          end
        end

        ST_CTRL: begin
          if (mem_ready_i) begin
            ctrl_q  <= mem_rdata_i;
            state_q <= (opcode_q == OP_S70) ? ST_E70_CHK : ST_E71_SET;
          end
        end

        ST_E70_CHK: begin
          // Hosted C# treats disk seeks as non-data no-ops, before checking
          // the mounted image or zone.  This is not a physical seek model.
          if ((ctrl_unit >= 6'd24) && (ctrl_unit < 6'd56) && ctrl_seek) begin
            state_q <= ST_DONE;
          end else if (c_disk && (c_unit >= DISK_BASE) &&
                       (c_unit <= DISK_LAST) &&
                       !unit_valid_q[c_unit[4:0] - DISK_BASE[4:0]]) begin
            // C# HostedStorageService.Transfers: an unmounted disk is lazily
            // mounted with MountTape(0, unit), which creates an empty
            // read-only 288-zone image.  Bind it to the lowest free catalog
            // slot; if no slot is free this is an explicit failure.
            if (media_config_we_i) begin
              // Configuration owns the attachment edge; retry next cycle.
            end else if (free_slot_found) begin
              e70_auto_unit_q <= c_unit;
              e70_auto_slot_q <= free_slot_comb;
              state_q         <= ST_E70_AMT;
            end else begin
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end
          end else if (!c_valid) begin
            fail_unsup_q <= c_unsup;
            state_q      <= ST_FAIL;
          end else if (c_e70_drop) begin
            // C# WriteFromMemory returns without touching a read-only,
            // out-of-range or lazy-zero image: accept the instruction and
            // write nothing.
            state_q <= ST_DONE;
          end else begin
            e70_count_q   <= c_count;
            mem_base_q    <= c_mem_base;
            media_off_q   <= c_media_base;
            e70_is_read_q <= c_is_read;
            e70_zero_q    <= c_e70_zero;
            e70_phase_q   <= 1'b0;
            index_q       <= 11'd0;
            state_q       <= ST_E70;
          end
        end

        ST_E70_AMT: begin
          // p_attach commits the lazy bind when the mount scan finishes;
          // re-evaluate the control word once the unit table has the image.
          if (mount_commit)
            state_q <= ST_E70_CHK;
        end

        ST_E70: begin
          if (e70_is_read_q) begin
            if (e70_zero_q) begin
              if (mem_ready_i) begin
                if (index_q + 11'd1 == e70_count_q)
                  state_q <= ST_DONE;
                else
                  index_q <= index_q + 11'd1;
              end
            end else if (!e70_phase_q) begin
              // media -> memory: read the external media word first.
              if (mem_rd_ready_i) begin
                if (mem_rd_error_i) begin
                  fail_unsup_q <= 1'b0;
                  state_q      <= ST_FAIL;
                end else begin
                  media_rd_word_q <= mem_rd_rdata_i;
                  e70_phase_q     <= 1'b1;
                end
              end
            end else if (mem_ready_i) begin
              // Publish the captured media word to service memory.
              e70_phase_q <= 1'b0;
              if (index_q + 11'd1 == e70_count_q)
                state_q <= ST_DONE;
              else
                index_q <= index_q + 11'd1;
            end
          end else if (!e70_phase_q) begin
            // memory -> media: capture the service memory word first.
            if (mem_ready_i) begin
              word_q      <= mem_rdata_i;
              e70_phase_q <= 1'b1;
            end
          end else if (mem_wr_ready_i) begin
            if (mem_wr_error_i) begin
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else begin
              e70_phase_q <= 1'b0;
              if (index_q + 11'd1 == e70_count_q)
                state_q <= ST_DONE;
              else
                index_q <= index_q + 11'd1;
            end
          end
        end

        ST_E71_SET: begin
          // Control word: start_reg [47:44], flags [43:39], start [38:24],
          // end_reg [23:20], end [14:0].  Both addresses are offset + M[reg],
          // matching HostedTerminalService.Operations.cs.
          if (e71_flags == 5'd4) begin
            e71_word_q  <= e71_start_abs;
            e71_end_q   <= e71_end_abs;
            e71_words_q <= 13'd0;
            // C# HostedTerminalService.E71 calls _finishPrint() before the
            // terminal write.  Flush the pending deferred *64 line first so
            // the mixed stream keeps C# order.
            e71_flush_timeout_q <= 16'd0;
            state_q     <= ST_E71_FLUSH;
          end else if (e71_flags == 5'd0) begin
            state_q <= ST_DONE;   // source-backed default: no terminal action
          end else begin
            // flags 1 (puncher), 6 (terminal input) and other modes are not
            // modelled and are refused instead of silently succeeding.
            fail_unsup_q <= 1'b1;
            state_q      <= ST_FAIL;
          end
        end

        ST_E71_FLUSH: begin
          // Wait for the print-service E64Finish acknowledgement.  A standalone
          // media instance has ack defaulted high; a missing ack in a wired
          // system is an explicit bounded failure, never a hang.
          if (print_flush_ack_i) begin
            state_q <= ST_E71_WORD;
          end else if (e71_flush_timeout_q == 16'hFFFF) begin
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            e71_flush_timeout_q <= e71_flush_timeout_q + 16'd1;
          end
        end

        ST_E71_WORD: begin
          if (e71_end_q != 15'd0 && e71_word_q > e71_end_q) begin
            state_q <= ST_E71_NL;
          end else if (e71_words_q >= 13'd4096) begin
            fail_unsup_q <= 1'b0;  // runaway text without NUL/end: explicit trap
            state_q      <= ST_FAIL;
          end else if (mem_ready_i) begin
            word_q <= mem_rdata_i;
            byte_q <= 3'd0;
            state_q <= ST_E71_BYTE;
          end
        end

        ST_E71_BYTE: begin
          if (e71_char == 8'd0) begin
            state_q <= ST_E71_NL;
          end else if (byte_q == 3'd5) begin
            byte_q      <= 3'd0;
            e71_word_q  <= e71_word_q + 15'd1;
            e71_words_q <= e71_words_q + 13'd1;
            state_q     <= ST_E71_WORD;
          end else begin
            byte_q <= byte_q + 3'd1;
          end
        end

        ST_E71_NL: begin
          state_q <= ST_DONE;
        end

        // -- E57 0o77777 FILE_SEARCH -----------------------------------------
        ST_E57_FS_INIT: begin
          if (mem_ready_i) begin
            file_disc_q <= mem_rdata_i;
            file_addr_q <= (info_addr_q + 15'd1) & 15'h7FFF;
            state_q     <= ST_E57_FS_ITEM;
          end
        end

        ST_E57_FS_ITEM: begin
          if (mem_ready_i) begin
            if (mem_rdata_i == E57_LIST_END) begin
              a_q         <= 48'd0;
              result_we_q <= 1'b1;
              state_q     <= ST_DONE;
            end else if (file_count_q == 7'(E57_FS_MAX - 1)) begin
              // No terminator within the bounded list walk: explicit trap.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else begin
              file_addr_q <= (file_addr_q + 15'd1) & 15'h7FFF;
              state_q     <= ST_E57_FS_NAME;
            end
          end
        end

        ST_E57_FS_NAME: begin
          if (mem_ready_i) begin
            file_name_q <= mem_rdata_i;
            file_addr_q <= (file_addr_q + 15'd1) & 15'h7FFF;
            state_q     <= ST_E57_FS_REPLY;
          end
        end

        ST_E57_FS_REPLY: begin
          if (mem_ready_i) begin
            file_reply_q   <= mem_rdata_i;
            file_write_q   <= mem_rdata_i[29];
            file_timeout_q <= 8'd0;
            state_q        <= ST_E57_FS_CAT;
          end
        end

        ST_E57_FS_CAT: begin
          if (file_ack_i) begin
            // fs_reply_new carries the catalog index and the C# 0/8/16 code.
            file_reply_q <= fs_reply_new;
            state_q      <= ST_E57_FS_WR;
          end else if (file_timeout_q == 8'hFF) begin
            // Missing/unresponsive file catalog: explicit trap.
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            file_timeout_q <= file_timeout_q + 8'd1;
          end
        end

        ST_E57_FS_WR: begin
          if (mem_ready_i) begin
            file_count_q <= file_count_q + 7'd1;
            // file_addr_q is addr+2 (the reply); the next record is addr+4.
            file_addr_q  <= (file_addr_q + 15'd2) & 15'h7FFF;
            state_q      <= ST_E57_FS_ITEM;
          end
        end

        // -- E57 0o77777 FILE_OPEN -------------------------------------------
        ST_E57_FO_INIT: begin
          file_addr_q <= (info_addr_q + 15'd1) & 15'h7FFF;
          state_q     <= ST_E57_FO_READ;
        end

        ST_E57_FO_READ: begin
          if (mem_ready_i) begin
            if (mem_rdata_i == 48'd0) begin
              a_q         <= 48'd0;
              result_we_q <= 1'b1;
              state_q     <= ST_DONE;
            end else if (file_count_q == 7'(E57_FS_MAX - 1)) begin
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else if ((mem_rdata_i[41:36] < DISK_BASE) ||
                         (mem_rdata_i[41:36] > DISK_LAST)) begin
              // C# FileMount throws for units outside 24..55; both sides are
              // explicit refusals.
              fail_unsup_q <= 1'b1;
              state_q      <= ST_FAIL;
            end else begin
              file_item_q    <= mem_rdata_i;
              file_index_q   <= mem_rdata_i[28:0];
              file_write_q   <= mem_rdata_i[29];
              file_unit_q    <= mem_rdata_i[41:36];
              file_timeout_q <= 8'd0;
              state_q        <= ST_E57_FO_CAT;
            end
          end
        end

        ST_E57_FO_CAT: if (!media_config_we_i) begin
          if (file_ack_i) begin
            if (file_error_i == 6'd0) begin
              // A catalog success is only representable if it also nominates
              // an in-range dense slot and a sane zone bound, and if the unit
              // is not already mounted.  Otherwise this is an explicit trap,
              // not a fake success.
              if (!file_slot_in_range || !file_unit_in_bank ||
                  !file_slot_policy_ok ||
                  (file_slot_zones_i == 9'd0) ||
                  (file_slot_zones_i > DISK_ZONES_W) ||
                  unit_valid_q[file_unit_idx]) begin
                fail_unsup_q <= 1'b0;
                state_q      <= ST_FAIL;
              end else begin
                file_item_q <= fo_item_new;
                state_q     <= ST_E57_FO_WR;
              end
            end else begin
              // C# 8 (no access) / 16 (disk busy): write the reply, no bind.
              file_item_q <= fo_item_new;
              state_q     <= ST_E57_FO_WR;
            end
          end else if (file_timeout_q == 8'hFF) begin
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            file_timeout_q <= file_timeout_q + 8'd1;
          end
        end

        ST_E57_FO_WR: begin
          if (mem_ready_i) begin
            file_count_q <= file_count_q + 7'd1;
            file_addr_q  <= (file_addr_q + 15'd1) & 15'h7FFF;
            state_q      <= ST_E57_FO_READ;
          end
        end

        // -- E57 0o77777 SCRATCH_OPEN ----------------------------------------
        ST_E57_SO_INIT: begin
          file_addr_q <= info_addr_q;
          state_q     <= ST_E57_SO_READ;
        end

        ST_E57_SO_READ: begin
          if (mem_ready_i) begin
            if (mem_rdata_i == 48'd0) begin
              a_q         <= 48'd0;
              result_we_q <= 1'b1;
              state_q     <= ST_DONE;
            end else if (file_count_q == 7'(E57_FS_MAX - 1)) begin
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else if ((mem_rdata_i[41:36] < DISK_BASE) ||
                         (mem_rdata_i[41:36] > DISK_LAST)) begin
              fail_unsup_q <= 1'b1;
              state_q      <= ST_FAIL;
            end else if ((mem_rdata_i[4:0] != 5'd0) &&
                         ({9'd0, mem_rdata_i[4:0]} * 14'd32 > DISK_ZONES)) begin
              // C# allocates an arbitrarily large scratch image; the dense
              // model only has 288 zones, so an oversized request is an
              // explicit blocker instead of a silently truncated mount.
              fail_unsup_q <= 1'b1;
              state_q      <= ST_FAIL;
            end else begin
              file_unit_q    <= mem_rdata_i[41:36];
              // C# ScratchMount(unit, size * 32) with Math.Max(1, zones).
              file_zones_q   <= (mem_rdata_i[4:0] == 5'd0) ? 14'd1
                              : ({9'd0, mem_rdata_i[4:0]} * 14'd32);
              file_timeout_q <= 8'd0;
              state_q        <= ST_E57_SO_CAT;
            end
          end
        end

        ST_E57_SO_CAT: if (!media_config_we_i) begin
          if (file_ack_i) begin
            if (file_error_i != 6'd0) begin
              // No guest-visible reply field for scratch: nonzero C# result
              // (8 no access / 16 disk busy) is an explicit trap.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else if (!file_slot_in_range || !file_unit_in_bank ||
                         file_slot_owned ||
                         unit_valid_q[file_unit_idx]) begin
              // A scratch success without an exclusive, usable slot (or on an
              // already mounted unit) cannot be represented honestly.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else begin
              file_count_q <= file_count_q + 7'd1;
              file_addr_q  <= (file_addr_q + 15'd1) & 15'h7FFF;
              state_q      <= ST_E57_SO_READ;
            end
          end else if (file_timeout_q == 8'hFF) begin
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            file_timeout_q <= file_timeout_q + 8'd1;
          end
        end

        ST_E57: if (!media_config_we_i) begin
          // ASSIGN: A = volume id, unit = M[13] (C# Files.cs).  Start a catalog
          // scan; only a present slot whose id matches A exactly is attached.
          if (ea_q[10]) begin
            if (e57_m13_unit < 7'(DISK_BASE) || e57_m13_unit > 7'(DISK_LAST)) begin
              // M[13] outside the attached disk bank: explicit refusal, the
              // old configured unit is not silently reused.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else if (unit_valid_q[e57_m13_unit[4:0] - DISK_BASE[4:0]]) begin
              // C# MountTape: if the unit is already mounted, return true
              // only for the same volume id.  There is no rebind; a different
              // id makes E57 ASSIGN throw.
              if (id_of(unit_tape_ids_q,
                        e57_m13_unit[4:0] - DISK_BASE[4:0]) == a_in_q) begin
                a_q         <= {41'd0, e57_m13_unit};
                result_we_q <= 1'b1;
                state_q     <= ST_DONE;
              end else begin
                fail_unsup_q <= 1'b0;
                state_q      <= ST_FAIL;
              end
            end else begin
              look_index_q   <= '0;
              look_timeout_q <= 8'd0;
              state_q        <= ST_E57_LOOK;
            end
          end else if (ea_q[11] && !ea_q[5]) begin
            // RELEASE: C# bitmask over units 24..55.  The sequential engine
            // starts here; p_attach commits in ST_E57_REL after the shared
            // oldest-match scan has rebuilt the indexed mask.
            a_q         <= 48'd0;
            result_we_q <= 1'b1;
            state_q     <= ST_E57_REIDX;
          end else if (ea_q[11]) begin
            // RELEASE: bit 0o40 set means "ready" and skips the release mask.
            a_q         <= 48'd0;
            result_we_q <= 1'b1;
            state_q     <= ST_DONE;
          end else begin
            // FIND: scan the 32 catalog ids sequentially, then resolve the
            // indexed entry / fallback from the registered match mask.
            find_scan_id_q <= a_in_q;
            find_scan_go_q <= 1'b1;
            find_scan_active_q <= 1'b0;
            state_q        <= ST_E57_FIND_SCAN;
          end
        end

        ST_E57_FIND_SCAN: begin
          if (find_scan_go_q && !scan_busy_q) begin
            find_scan_go_q <= 1'b0;
            find_scan_active_q <= 1'b1;
          end
          if (find_scan_active_q && scan_done_q) begin
            a_q         <= {42'd0, find_unit_mask(unit_valid_q, unit_findable_q,
                                                  unit_seq_q, unit_indexed_q,
                                                  scan_mask_q)};
            result_we_q <= 1'b1;
            find_scan_go_q <= 1'b0;
            find_scan_active_q <= 1'b0;
            state_q     <= ST_DONE;
          end
        end

        ST_E57_LOOK: if (!media_config_we_i) begin
          // Catalog query handshake.  req/index are driven from this state;
          // ack may be combinational or registered.
          if (volume_query_ack_i) begin
            if (volume_query_present_i && (volume_query_id_i == a_in_q)) begin
              if (ea_q[6] && !volume_query_writable_i) begin
                // C# ASSIGN with the write bit on a read-only catalog volume
                // remains a deliberate explicit trap; there is no C# evidence
                // that it should silently mount read-only or fabricate a
                // writable image.  The trap leaves the unit and slot unchanged.
                fail_unsup_q <= 1'b0;
                state_q      <= ST_FAIL;
              end else if (32'(look_index_q) >= DISK_SLOTS) begin
                // Defensive: a matching slot outside the modelled catalog.
                fail_unsup_q <= 1'b0;
                state_q      <= ST_FAIL;
              end else if (!ea_q[6] &&
                           !mask_bit(slot_writable_owned_comb,
                                     look_index_q)) begin
                // Safe direct bind: a read-only mount joins a source image
                // that has no writable owner (unowned or read-only owners
                // only).  This is the only case that binds a catalog slot.
                att_slot_q     <= look_index_q;
                att_writable_q <= 1'b0;
                att_tape_id_q  <= volume_query_id_i;
                state_q        <= ST_E57_ATT;
              end else if (mask_bit(slot_dirty_comb, look_index_q) ||
                           !free_slot_found) begin
                // A live writable owner has mutated the catalog image, so an
                // independent C#-style mount cannot start from pristine bytes;
                // without any free dense slot it is also unrepresentable.
                // Both are explicit failures, never a fabricated snapshot.
                fail_unsup_q <= 1'b0;
                state_q      <= ST_FAIL;
              end else begin
                // A writable mount (or a read-only mount that cannot safely
                // join a writable owner) always needs an independent private
                // image.  The catalog match is latched first; ST_E57_SLOT then
                // looks for a vacant catalog slot (present=0) that no live unit
                // references.  Present volume images are never overwritten by
                // a private copy, and the catalog slot itself is never used as
                // the writable destination.
                att_writable_q <= ea_q[6] && volume_query_writable_i;
                att_tape_id_q  <= volume_query_id_i;
                att_slot_q     <= look_index_q;
                look_index_q   <= '0;
                look_timeout_q <= 8'd0;
                state_q        <= ST_E57_SLOT;
              end
            end else if ((32'(look_index_q) + 32'd1) >= DISK_SLOTS) begin
              // No present catalog entry matched: explicit trap, never a fake
              // successful mount.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else begin
              look_index_q   <= look_index_q + 1'b1;
              look_timeout_q <= 8'd0;
            end
          end else if (look_timeout_q == 8'hFF) begin
            // An absent catalog must not hang the service.
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            look_timeout_q <= look_timeout_q + 8'd1;
          end
        end

        ST_E57_SLOT: if (!media_config_we_i) begin
          // Allocator for a private writable/read-only image.  Only a catalog
          // slot that the external catalog reports absent and that no live
          // unit references is safe; a present volume image must stay intact.
          if (volume_query_ack_i) begin
            if (!volume_query_present_i &&
                !mask_bit(slot_owned_comb, look_index_q)) begin
              att_slot_q   <= look_index_q;
              copy_src_q   <= att_slot_q;
              copy_dst_q   <= look_index_q;
              copy_index_q <= 19'd0;
              copy_phase_q <= 1'b0;
              state_q      <= ST_E57_COPY;
            end else if ((32'(look_index_q) + 32'd1) >= DISK_SLOTS) begin
              // No vacant dense slot: explicit failure, never overwrite a
              // catalog volume or alias the source image.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else begin
              look_index_q   <= look_index_q + 1'b1;
              look_timeout_q <= 8'd0;
            end
          end else if (look_timeout_q == 8'hFF) begin
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            look_timeout_q <= look_timeout_q + 8'd1;
          end
        end

        ST_E57_COPY: if (!media_config_we_i) begin
          // Configuration has priority; if it claimed the destination slot or
          // the target unit while the copy was paused, or made the source dirty,
          // the private image is no longer placeable.  Refuse instead of
          // overwriting a live image or copying non-pristine bytes.
          if (mask_bit(slot_owned_comb, copy_dst_q) ||
              mask_bit(slot_dirty_comb, copy_src_q) ||
              unit_valid_q[e57_m13_unit[4:0] - DISK_BASE[4:0]]) begin
            fail_unsup_q <= 1'b0;
            state_q      <= ST_FAIL;
          end else begin
            // Copy exactly one dense image (288 zones).  The read and write
            // ports are independent, but this simple two-phase sequence keeps
            // the implementation small and still matches one-outstanding use.
            if (!copy_phase_q) begin
              if (mem_rd_ready_i) begin
                if (mem_rd_error_i) begin
                  fail_unsup_q <= 1'b0;
                  state_q      <= ST_FAIL;
                end else begin
                  copy_word_q  <= mem_rd_rdata_i;
                  copy_phase_q <= 1'b1;
                end
              end
            end else if (mem_wr_ready_i) begin
              if (mem_wr_error_i) begin
                fail_unsup_q <= 1'b0;
                state_q      <= ST_FAIL;
              end else if ((32'(copy_index_q) + 32'd1) >= DISK_WORDS) begin
                state_q <= ST_E57_ATT;
              end else begin
                copy_index_q <= copy_index_q + 19'd1;
                copy_phase_q <= 1'b0;
              end
            end
          end
        end

        ST_E57_ATT: if (mount_commit) begin
          // The sequential mount scan committed this pending match on this
          // edge (single-owner policy: configuration has priority).
          a_q          <= {41'd0, e57_m13_unit};
          result_we_q <= 1'b1;
          state_q     <= ST_DONE;
        end

        ST_E57_VOL: begin
          if (mem_ready_i) begin
            if ((mem_rdata_i & E57_DISC_MASK) == E57_DISC_LOCAL ||
                (mem_rdata_i & E57_DISC_MASK) == E57_DISC_HOME ||
                (mem_rdata_i & E57_DISC_MASK) == E57_DISC_TMP) begin
              a_q         <= 48'd0;
              result_we_q <= 1'b1;
              state_q     <= ST_DONE;
            end else begin
              fail_unsup_q <= 1'b0;  // unsupported disc name: explicit trap
              state_q      <= ST_FAIL;
            end
          end
        end

        ST_E57_REIDX: if (!reidx_busy) begin
          state_q <= ST_E57_REL;
        end

        ST_E57_REL: begin
          // p_attach commits the unit clears and the rebuilt indexed mask on
          // this edge; the service then acknowledges normally.
          state_q <= ST_DONE;
        end

        ST_DONE: begin
          busy_q       <= 1'b0;
          done_q       <= 1'b1;
          fail_unsup_q <= 1'b0;
          state_q      <= ST_IDLE;
        end

        ST_FAIL: begin
          busy_q  <= 1'b0;
          trap_q  <= 1'b1;
          unsup_q <= fail_unsup_q;
          state_q <= ST_IDLE;
        end

        default: begin
          busy_q  <= 1'b0;
          trap_q  <= 1'b1;
          unsup_q <= 1'b1;
          state_q <= ST_IDLE;
        end
      endcase
    end
  end

  // r_i/m14_i are part of the common service bus but this block needs no
  // index register or M14 cell; they are deliberately unused.

endmodule

`endif  // BESM6_MEDIA_SV
