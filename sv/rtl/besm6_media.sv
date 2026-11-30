// besm6_media - external simplified media/terminal service block.
//
// SCOPE: this is an EXTERNAL service wrapper, NOT part of the CPU.  It is not
// instantiated in besm6_core/besm6_extracode; a machine wrapper or top level
// connects it through the common service bus and the explicit extr_req/done
// handshake described in docs/extracode-rtl-contract.md.  There are no host
// callbacks, no guest OS handler and no BlockIo/DubnaIO import here.
//
// Implemented (simplified, explicitly bounded):
//   *70  drum/dense disk word transfer.  Control-word fields are taken from
//        HostedStorageService.Transfers.cs / chips/uvu_block.py:
//        bit 39 read, bit 38 physIo, bit 47 sectIo, bit 35 rawSect,
//        unit [17:12], tract [4:0], sector [7:6], paragraph [25:24],
//        page [34:30], disk zone [11:0].  Memory is moved word by word
//        through mem_req/mem_ready.
//        Drum controllers 0, 1, 16 and 17 are attached (C# uses
//        unit & 31 and lazily creates any drum).  Disk units 24..39 address
//        one attached dense image.  physIo with drum unit >= 17 follows the
//        C# MapDrumToDisk(17, 24) policy: the transfer is served by the
//        attached disk image at zone tract + (unit - 17) * 32, sector select
//        included.  Units/geometries outside that map are explicit refusals.
//   *57  simplified tape/file mount protocol from HostedStorageService.Files.cs:
//        ASSIGN (0o2000), RELEASE (0o4000), FIND (ea >= 0o10) and the
//        0o77777 VOLUME_OPEN operation.  ASSIGN takes the target disk unit
//        from M[13] (`m_flat_i`) exactly like the C# reference
//        (`cpu.GetM(13) & 0x7F`); only units 24..39 are attached, so any
//        other value is refused rather than mounted on a guessed unit.
//        The device-side media port can still preconfigure an image/unit.
//        Other file operations and Gusev tape control are explicit refusals.
//   *71  simplified terminal output (flags == 4) from
//        HostedTerminalService.Operations.cs: bytes are emitted on
//        char_o/char_we_o, stopping at NUL or the end address.  Register
//        relative base M[startReg]/M[endReg] is not on the service bus, so
//        startReg/endReg must be zero (M0 is the constant zero).  Puncher and
//        terminal input (flags 1/6) are explicit refusals.
//
// Media storage is explicit word-array storage, not DRAM.  The synthesizable
// path contains no initial block and no file I/O: a wrapper fills the arrays
// through the device-side media port (media_we_i/media_config_we_i).  The
// optional `BESM6_SIM_PRELOAD` build keeps the historical
// +DRUM0/+DRUM1/+DRUM16/+DRUM17/+DISK plusarg loader for the standalone and
// machine testbenches; those constructs are compiled only when that macro is
// defined.  The disk is a dense 288-zone x 1024-word image (TapeImage dense
// layout: word index = 1024*zone + 256*sector), not a physical disk geometry.
// There is no rotation, seek timing, DRAM/RAS/CAS, ECC or E57 filesystem.
//
// Unsupported opcode/unit/mode never raises done_o: it raises trap_o and,
// for unimplemented features, unsupported_o.  The block is a functional RTL
// model, not a verified historical controller and not evidence of OS boot.
`ifndef BESM6_MEDIA_SV
`define BESM6_MEDIA_SV

module besm6_media (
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

  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,

  // Device-side media image port.  It is not guest-visible and not part of
  // the CPU service bus: a machine wrapper/testbench uses it to preload and
  // inspect the simplified images, or to attach a different image at runtime.
  // The address is the dense word index, so a full 288-zone disk (294912
  // words) is addressable without truncation.  Wrappers that still drive the
  // old 15-bit address simply reach the low 32K words.
  input  logic        media_we_i,       // write one word into a selected image
  input  logic [1:0]  media_sel_i,      // 0=drum0, 1=drum1, 2=disk, 3=aux drum
  input  logic [5:0]  media_drum_unit_i,// aux drum controller: 16 or 17
  input  logic [18:0] media_addr_i,     // dense word index inside the image
  input  logic [47:0] media_wdata_i,
  output logic [47:0] media_rdata_o,
  input  logic        media_config_we_i,// (re)configure the attached disk
  input  logic [5:0]  media_unit_i,     // E70 disk unit 24..39
  input  logic [47:0] media_tape_id_i,  // E57 volume id (0 = accept any)
  input  logic        media_present_i,  // disk image is attached
  input  logic        media_writable_i  // disk image is writable
);

  // -- opcodes (canonical indices from tools/besm6tape.py) -------------------
  localparam logic [6:0] OP_S57 = 7'd47;
  localparam logic [6:0] OP_S70 = 7'd56;
  localparam logic [6:0] OP_S71 = 7'd57;

  // -- simplified media geometry ---------------------------------------------
  localparam int DRUM_WORDS  = 32768;  // 32 tracts * 1024 words per controller
  // C# keeps a separate drum image for every controller 0..23.
  localparam int DRUM_BANKS  = 24;
  localparam int DISK_ZONES  = 288;    // TapeImage dense disk: 288 zones
  localparam int DISK_WORDS  = DISK_ZONES * 1024;  // 294912 words
  localparam logic [5:0] DISK_BASE = 6'd24;
  localparam logic [5:0] DISK_LAST = 6'd39;
  // C# MapDrumToDisk(17, 24): physIo drum 17+ is served by disk 24.
  localparam logic [5:0] MAPPED_DISK_UNIT  = 6'd24;
  localparam logic [5:0] MAPPED_DRUM_DEFAULT = 6'd17;

  // -- E57 constants (HostedStorageService.Files.cs) -------------------------
  localparam logic [47:0] E57_KEY_VALUE = 48'hD38EA0800000;
  localparam logic [47:0] E57_KEY_MASK  = 48'hFFFFE0F00000;
  localparam logic [47:0] E57_DISC_MASK = 48'hFFFFFFFFF000;
  localparam logic [47:0] E57_DISC_LOCAL = 48'hB2F8E1B00000;
  localparam logic [47:0] E57_DISC_HOME  = 48'hA2FB65000000;
  localparam logic [47:0] E57_DISC_TMP   = 48'hD2DC00000000;
  localparam logic [14:0] E57_FILE_ADDR  = 15'o77777;

  // -- FSM states ------------------------------------------------------------
  localparam logic [3:0] ST_IDLE     = 4'd0;
  localparam logic [3:0] ST_CTRL     = 4'd1;  // read the *70/*71 control word
  localparam logic [3:0] ST_E70_CHK  = 4'd2;  // validate and latch the exchange
  localparam logic [3:0] ST_E70      = 4'd3;  // move one word per iteration
  localparam logic [3:0] ST_E71_SET  = 4'd4;  // validate the *71 control word
  localparam logic [3:0] ST_E71_WORD = 4'd5;  // read one text word
  localparam logic [3:0] ST_E71_BYTE = 4'd6;  // emit six bytes of that word
  localparam logic [3:0] ST_E57      = 4'd7;  // assign/release/find
  localparam logic [3:0] ST_E57_VOL  = 4'd8;  // 0o77777 VOLUME_OPEN memory read
  localparam logic [3:0] ST_DONE     = 4'd9;
  localparam logic [3:0] ST_FAIL     = 4'd10;

  // -- media arrays ----------------------------------------------------------
  // Explicit storage arrays (register-file style).  This module only defines
  // the word interface; it does not model DRAM cells, RAS/CAS, refresh or
  // ECC.  A synthesizable build must map these arrays to block RAM or attach
  // external memory; simulation preload is confined to the guarded block
  // below and never part of the default build.
  logic [47:0] drum_mem [0:DRUM_BANKS*DRUM_WORDS-1];
  logic [47:0] disk_mem [0:DISK_WORDS-1];

  // Persistent attachment state.  rst defines the power-on/default
  // attachment (no disk, unit 24, writable scratch image, MapDrumToDisk(17,
  // 24) enabled); clear_i does not unload a volume.
  logic [5:0]  disk_unit_q;
  logic [47:0] tape_id_q;
  logic        present_q;
  logic        mounted_q;
  logic        writable_q;
  logic [5:0]  mapped_drum_q;   // C# MapDrumToDisk threshold (default 17)
  logic        mapped_valid_q;  // mapping policy enabled

  // -- service FSM registers -------------------------------------------------
  logic [3:0]  state_q;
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

  // E70 latched exchange
  logic [10:0] e70_count_q;
  logic [14:0] mem_base_q;
  logic [19:0] media_off_q;
  logic [10:0] index_q;
  logic        e70_is_read_q;
  logic        e70_is_disk_q;
  logic        e70_phase_q;      // 0 = put request, 1 = media write

  // E71 latched output
  logic [14:0] e71_word_q;
  logic [14:0] e71_end_q;
  logic [2:0]  byte_q;
  logic [12:0] e71_words_q;      // runaway guard
  logic [47:0] word_q;

  integer e57_rel;

  // Drum controller -> internal bank.  Only the controllers used by the
  // MONSYS/Dhrystone path are attached; other units are explicit refusals.
  function automatic integer drum_bank(input logic [5:0] unit);
    // C# uses unit & 31 for the drum controller.  The RTL models 0..23.
    if ((unit & 6'h1F) < 6'd24)
      drum_bank = unit & 6'h1F;
    else
      drum_bank = -1;
  endfunction

  // M[k] from the flat register image (15 bits per register, M0..M14).
  function automatic logic [47:0] m_at(input logic [224:0] flat,
                                       input integer index);
    // `m_flat_o` stores M1..M15 at bit 0; M0 is the constant zero.
    m_at = (index == 0) ? 48'd0 : flat[(index - 1)*15 +: 15];
  endfunction

  // E57 ASSIGN unit: C# `cpu.GetM(13) & 0x7F`; the attached disk bank is
  // 24..39, so bits [5:0] are the only meaningful part here.
  wire [5:0] e57_m13_unit = m_at(m_flat_i, 13) & 6'h3F;

  // -- simulation-only image preload (never in the default build) ------------
  // Guarded `BESM6_SIM_PRELOAD` keeps the standalone/machine testbenches
  // unchanged.  The default synthesizable build has no initial block, no
  // $readmemh and no $value$plusargs; media contents must then come from the
  // device-side port below.
`ifdef BESM6_SIM_PRELOAD
  integer init_i;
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
    for (init_i = 0; init_i < DRUM_BANKS*DRUM_WORDS; init_i = init_i + 1)
      drum_mem[init_i] = 48'd0;
    for (init_i = 0; init_i < DISK_WORDS; init_i = init_i + 1)
      disk_mem[init_i] = 48'd0;
    preload_disk_unit    = DISK_BASE;
    preload_tape_id      = 48'd0;
    preload_present      = 1'b0;
    preload_writable     = 1'b1;   // bench images are scratch copies
    preload_mapped_drum  = MAPPED_DRUM_DEFAULT;
    preload_mapped_valid = 1'b1;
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
    if ($value$plusargs("DISK=%s", media_file)) begin
      $readmemh(media_file, disk_mem);
      preload_present = 1'b1;
    end
    if ($value$plusargs("DISK_UNIT=%d", plus_int))
      if (plus_int >= 24 && plus_int <= 39)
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

  // -- device-side media port ------------------------------------------------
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

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      // Defined power-on attachment.  With BESM6_SIM_PRELOAD the plusarg
      // values replace these defaults; the initial block above runs at time 0
      // before the first clock edge.
      disk_unit_q    <= DISK_BASE;
      tape_id_q      <= 48'd0;
      present_q      <= 1'b0;
      mounted_q      <= 1'b0;
      writable_q     <= 1'b1;
      mapped_drum_q  <= MAPPED_DRUM_DEFAULT;
      mapped_valid_q <= 1'b1;
`ifdef BESM6_SIM_PRELOAD
      disk_unit_q    <= preload_disk_unit;
      tape_id_q      <= preload_tape_id;
      present_q      <= preload_present;
      mounted_q      <= preload_present;
      writable_q     <= preload_writable;
      mapped_drum_q  <= preload_mapped_drum;
      mapped_valid_q <= preload_mapped_valid;
`endif
    end else if (media_config_we_i) begin
      if (media_unit_i >= DISK_BASE && media_unit_i <= DISK_LAST)
        disk_unit_q <= media_unit_i;
      tape_id_q  <= media_tape_id_i;
      present_q  <= media_present_i;
      mounted_q  <= media_present_i;
      writable_q <= media_writable_i;
    end else if (media_we_i) begin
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

  // Icarus 12 elaborates a combinational read of a large unpacked array very
  // slowly, so the image ports use continuous assigns (not always_comb) here.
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
  logic [19:0] c_media_base;
  logic [11:0] c_zone;
  logic        c_valid;
  logic        c_unsup;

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
    c_media_base = 20'd0;
    c_valid   = 1'b1;
    c_unsup   = 1'b0;

    if (!c_disk) begin
      // Drum path.  C# ignores physIo unless the controller index reaches
      // the MapDrumToDisk threshold.
      c_count = c_sect ? 11'd256 : 11'd1024;
      if (c_sect)
        c_mem_base = c_mem_base + {7'd0, c_para, 8'b0};
      if (c_phys && mapped_valid_q && (ctrl_drum_unit >= mapped_drum_q)) begin
        // MapDrumToDisk(17, 24): zone = tract + (unit - 17) * 32.
        c_disk      = 1'b1;
        c_is_mapped = 1'b1;
        c_zone      = {7'd0, c_tract} +
                      (({6'd0, ctrl_drum_unit} - {6'd0, mapped_drum_q}) << 5);
        c_media_base = ({7'd0, c_zone} << 10) +
                       (c_sect ? ({7'd0, c_sector, 8'b0}) : 20'd0);
        if (c_zone >= DISK_ZONES)
          c_valid = 1'b0;
        else if (!present_q || !mounted_q || disk_unit_q != MAPPED_DISK_UNIT) begin
          // MapDrumToDisk needs the attached disk-24 image; without it the
          // policy has no medium and is reported as an unsupported path.
          c_valid = 1'b0;
          c_unsup = 1'b1;
        end
        else if (!c_is_read && !writable_q)
          c_valid = 1'b0;
      end else begin
        bank = drum_bank(ctrl_drum_unit);
        if (bank < 0) begin
          c_valid = 1'b0;
          c_unsup = 1'b1;
        end else begin
          c_media_base = bank * DRUM_WORDS + c_tract * 1024 +
                         (c_sect ? (c_sector * 256) : 0);
        end
      end
    end else begin
      // Dense disk path (HostedStorageService.Transfers.cs): zone is 12 bits,
      // sectIo/paragraph/rawSect are ignored for disk units.
      c_zone       = ctrl_zone;
      c_media_base = {7'd0, ctrl_zone, 10'b0};
      if (c_unit > DISK_LAST) begin
        c_valid = 1'b0;
        c_unsup = 1'b1;
      end else if (ctrl_seek) begin
        // disk seek (bit 40) is a non-data command; not modelled
        c_valid = 1'b0;
        c_unsup = 1'b1;
      end else if (ctrl_zone >= DISK_ZONES) begin
        // zone outside the attached 288-zone image
        c_valid = 1'b0;
      end else if (!present_q || !mounted_q || c_unit != disk_unit_q) begin
        c_valid = 1'b0;
      end else if (!c_is_read && !writable_q) begin
        c_valid = 1'b0;
      end
    end
  end

  // Word currently selected in the media image (read side of the exchange).
  // A continuous assign keeps Icarus from expanding the large array in an
  // always_comb process.
  logic [19:0] e70_cur_addr;
  logic [47:0] e70_media_word;
  assign e70_cur_addr = media_off_q + {9'd0, index_q};
  assign e70_media_word = e70_is_disk_q
      ? disk_mem[e70_cur_addr]
      : drum_mem[e70_cur_addr];

  // Byte selected in the *71 text word.
  logic [7:0] e71_char;
  always_comb e71_char = (word_q >> (40 - byte_q * 8)) & 48'hFF;

  // *71 control-word fields (HostedTerminalService.Operations.cs).
  wire [3:0]  e71_start_reg = ctrl_q[47:44];
  wire [4:0]  e71_flags     = ctrl_q[43:39];
  wire [14:0] e71_start_off = ctrl_q[38:24];
  wire [3:0]  e71_end_reg   = ctrl_q[23:20];
  wire [14:0] e71_end_off   = ctrl_q[14:0];

  // -- service bus outputs (combinational request phase) --------------------
  always_comb begin
    mem_req_o   = 1'b0;
    mem_write_o = 1'b0;
    mem_addr_o  = 15'd0;
    mem_wdata_o = 48'd0;
    char_o      = 8'd0;
    char_we_o   = 1'b0;
    case (state_q)
      ST_CTRL: begin
        mem_req_o  = 1'b1;
        mem_addr_o = ea_q;
      end
      ST_E70: begin
        mem_req_o  = 1'b1;
        mem_addr_o = (mem_base_q + index_q) & 15'h7FFF;
        if (e70_is_read_q) begin
          mem_write_o = 1'b1;            // media -> memory
          mem_wdata_o = e70_media_word;
        end else if (e70_phase_q) begin
          // The memory word has been captured; do not issue a second read
          // while the media write is registered below.
          mem_req_o = 1'b0;
        end
      end
      ST_E71_WORD: begin
        mem_req_o  = 1'b1;
        mem_addr_o = e71_word_q;
      end
      ST_E71_BYTE: begin
        if (e71_char != 8'd0) begin
          char_o    = e71_char;
          char_we_o = 1'b1;
        end
      end
      ST_E57_VOL: begin
        mem_req_o  = 1'b1;
        mem_addr_o = ((a_in_q & 15'h7FFF) + 15'd1) & 15'h7FFF;
      end
      default: ;
    endcase
  end

  assign busy_o    = busy_q;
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
      e70_count_q  <= 11'd0;
      mem_base_q   <= 15'd0;
      media_off_q  <= 20'd0;
      index_q      <= 11'd0;
      e70_is_read_q <= 1'b0;
      e70_is_disk_q <= 1'b0;
      e70_phase_q  <= 1'b0;
      e71_word_q   <= 15'd0;
      e71_end_q    <= 15'd0;
      byte_q       <= 3'd0;
      e71_words_q  <= 13'd0;
      word_q       <= 48'd0;
    end else if (clear_i) begin
      state_q      <= ST_IDLE;
      busy_q       <= 1'b0;
      done_q       <= 1'b0;
      trap_q       <= 1'b0;
      unsup_q      <= 1'b0;
      fail_unsup_q <= 1'b0;
    end else begin
      done_q  <= 1'b0;
      trap_q  <= 1'b0;
      unsup_q <= 1'b0;

      case (state_q)
        ST_IDLE: begin
          if (start_i) begin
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
            case (opcode_i)
              OP_S70: begin
                state_q <= (ea_i == 15'd0) ? ST_E70_CHK : ST_CTRL;
              end
              OP_S71: begin
                state_q <= ST_CTRL;
              end
              OP_S57: begin
                if (ea_i == E57_FILE_ADDR) begin
                  if ((a_i & E57_KEY_MASK) != E57_KEY_VALUE) begin
                    fail_unsup_q <= 1'b0;   // wrong access key: explicit trap
                    state_q      <= ST_FAIL;
                  end else if (((a_i >> 15) & 48'h1F) != 48'd0) begin
                    // Only VOLUME_OPEN (operation 0) is modelled.  FILE_SEARCH,
                    // FILE_OPEN, SCRATCH_OPEN and the release operations have
                    // no filesystem in RTL and are refused explicitly.
                    fail_unsup_q <= 1'b1;
                    state_q      <= ST_FAIL;
                  end else begin
                    state_q <= ST_E57_VOL;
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
          if (!c_valid) begin
            fail_unsup_q <= c_unsup;
            state_q      <= ST_FAIL;
          end else begin
            e70_count_q   <= c_count;
            mem_base_q    <= c_mem_base;
            media_off_q   <= c_media_base;
            e70_is_read_q <= c_is_read;
            e70_is_disk_q <= c_disk;
            e70_phase_q   <= 1'b0;
            index_q       <= 11'd0;
            state_q       <= ST_E70;
          end
        end

        ST_E70: begin
          if (e70_is_read_q) begin
            // media -> memory: publish the word, wait for the memory ready.
            if (mem_ready_i) begin
              if (index_q + 11'd1 == e70_count_q) begin
                state_q <= ST_DONE;
              end else begin
                index_q <= index_q + 11'd1;
              end
            end
          end else if (e70_phase_q == 1'b0) begin
            // memory -> media: capture the memory word first.
            if (mem_ready_i) begin
              word_q      <= mem_rdata_i;
              e70_phase_q <= 1'b1;
            end
          end else begin
            if (e70_is_disk_q)
              disk_mem[e70_cur_addr] <= word_q;
            else
              drum_mem[e70_cur_addr] <= word_q;
            e70_phase_q <= 1'b0;
            if (index_q + 11'd1 == e70_count_q)
              state_q <= ST_DONE;
            else
              index_q <= index_q + 11'd1;
          end
        end

        ST_E71_SET: begin
          // Control word: start_reg [47:44], flags [43:39], start [38:24],
          // end_reg [23:20], end [14:0].  M0 is the constant zero, so a zero
          // register field gives the absolute address directly.
          if (e71_start_reg != 4'd0 || e71_end_reg != 4'd0) begin
            fail_unsup_q <= 1'b1;
            state_q      <= ST_FAIL;
          end else if (e71_flags == 5'd4) begin
            e71_word_q <= e71_start_off;
            e71_end_q  <= e71_end_off;
            e71_words_q <= 13'd0;
            state_q    <= ST_E71_WORD;
          end else if (e71_flags == 5'd0) begin
            state_q <= ST_DONE;   // source-backed default: no terminal action
          end else begin
            // flags 1 (puncher), 6 (terminal input) and other modes are not
            // modelled and are refused instead of silently succeeding.
            fail_unsup_q <= 1'b1;
            state_q      <= ST_FAIL;
          end
        end

        ST_E71_WORD: begin
          if (e71_end_q != 15'd0 && e71_word_q > e71_end_q) begin
            state_q <= ST_DONE;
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
            state_q <= ST_DONE;
          end else if (byte_q == 3'd5) begin
            byte_q      <= 3'd0;
            e71_word_q  <= e71_word_q + 15'd1;
            e71_words_q <= e71_words_q + 13'd1;
            state_q     <= ST_E71_WORD;
          end else begin
            byte_q <= byte_q + 3'd1;
          end
        end

        ST_E57: begin
          // ASSIGN: A = volume id, unit = M[13] (C# Files.cs).  The attached
          // image is mounted on that unit if it is present, the unit is in
          // the attached 24..39 bank and the id matches (0 = any).
          if (ea_q[10]) begin
            if (e57_m13_unit < DISK_BASE || e57_m13_unit > DISK_LAST) begin
              // M[13] outside the attached disk bank: explicit refusal, the
              // old configured unit is not silently reused.
              fail_unsup_q <= 1'b0;
              state_q      <= ST_FAIL;
            end else if (present_q &&
                         (tape_id_q == 48'd0 || tape_id_q == a_in_q)) begin
              disk_unit_q  <= e57_m13_unit;
              mounted_q    <= 1'b1;
              writable_q   <= ea_q[6];   // 0o100 write permit
              a_q          <= {42'd0, e57_m13_unit};
              result_we_q  <= 1'b1;
              state_q      <= ST_DONE;
            end else begin
              fail_unsup_q <= 1'b0;      // no image/id: explicit trap
              state_q      <= ST_FAIL;
            end
          end else if (ea_q[11]) begin
            // RELEASE: bit 0o40 set means "ready" and skips the release mask.
            if (!ea_q[5] && mounted_q) begin
              e57_rel = disk_unit_q - DISK_BASE;
              if (a_in_q[47 - e57_rel])
                mounted_q <= 1'b0;
            end
            a_q         <= 48'd0;
            result_we_q <= 1'b1;
            state_q     <= ST_DONE;
          end else begin
            // FIND: return the unit of a mounted tape with this id, else 0.
            if (mounted_q && (tape_id_q == 48'd0 || tape_id_q == a_in_q))
              a_q <= {42'd0, disk_unit_q};
            else
              a_q <= 48'd0;
            result_we_q <= 1'b1;
            state_q     <= ST_DONE;
          end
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
