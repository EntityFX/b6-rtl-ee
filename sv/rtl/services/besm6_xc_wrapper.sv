// besm6_xc_wrapper -- external machine wrapper for BESM-6 extracodes.
//
// This module is NOT part of the CPU and contains no fetch/decode/register
// semantics.  besm6_core publishes a clean CPU-side extracode bus
// (ext_req/opcode/ea/m14/a) and owns only local *74 halt, *60/*62/*66 traps and
// the *20/*21 guest vectors.  Everything else is classified by the included
// besm6_service_dispatch/supervisor seam before any service runs:
//
//   native profile (0)      -> guest vector 0x140+opcode (0x170/0x171 for
//                              *20/*21); no external service is selected;
//   hosted profile (1)      -> external service only when the opcode's
//                              service-present bit is set; a clear bit traps;
//   supervisor boundary     -> guest vector 0x140+opcode in both profiles;
//   unknown opcode (> 79)   -> explicit trap.
//
// Defaults are the legacy hosted/all-present configuration, so unmodified
// wrapper and machine instantiations keep the existing service behavior.  The
// services dispatched in the hosted profile are:
//
//   *50..*56  -> besm6_math     (exact value ops / HostedMathService subset)
//   *64       -> besm6_print    (E64 formatting and char stream)
//   *57,*70,*71 -> besm6_media  (simplified tape/drum/disk/terminal)
//   *61,*63,*65,*67,*72,*73,*75,*76 -> tables/ops in this wrapper
//       *65 ALLTOISO 3072..3199 is the full 128-entry C# EncodingTables.AllToIso
//       table.  Other *65 subcommands keep the C#/block_io case subset; an
//       unlisted subcommand is an explicit unsupported trap.
//       *75 stores A at EA != 0.  EA == 16 additionally requests the CPU
//       arithmetic intercept (C# HostedSystemService.E75).  This wrapper only
//       emits a one-cycle intercept_set_o request; the CPU owns the
//       InterceptCount state and the overflow/div-zero redirect.
//   *60,*62,*66 -> explicit trap      (CPU normally owns these)
//   *74         -> explicit halt      (CPU normally owns this)
//   *20,*21     -> CPU-owned vector boundary; defensive refusal here
//   *77         -> guest/supervisor MMIO service (see ABI below)
//   other       -> explicit trap + unsupported
//
// Build options (all off by default; no define keeps every service):
//
//   BESM6_EXTERNAL_SERVICES  math/print/media all tied off (area/release).
//   BESM6_NO_HOSTED_MATH     math tied off; print and media stay present.
//   BESM6_PRINT_ONLY         math and media tied off; print stays present.
//                            *57/*70/*71 and *50..*56 trap, *64 works.
//   BESM6_MEDIA_ONLY         math and print tied off; media stays present.
//                            *64 and *50..*56 trap.  The E71 terminal print
//                            flush is immediately acked.
//   BESM6_PRINT_ONLY + BESM6_MEDIA_ONLY are mutually exclusive; defining both
//   leaves every service tied off (use BESM6_EXTERNAL_SERVICES for that).
//
// BESM6_EXTERNAL_SERVICES wins over the fine-grained options.
//
// ---------------------------------------------------------------------------
// *77 guest/supervisor MMIO ABI
// ---------------------------------------------------------------------------
// The BESM-6 CPU only produces 15-bit fetch/operand addresses, so a guest
// handler cannot name a 24-bit MMIO word address with a load/store.  Instead,
// *77 is a dedicated service window.  It is routed through the service
// dispatcher/supervisor exactly like the other hosted services; a clear
// service-present bit traps before this block is entered.
//
// A 24-bit word address is latched once, then read/written by subsequent *77
// calls (the extracode itself is still one CPU instruction per call):
//
//   EA[3:0] = 0  MMIO_SET_ADDR : latched_addr <= A[23:0]; done (A unchanged)
//   EA[3:0] = 1  MMIO_WRITE    : bridge write latched_addr, data = A[47:0]
//   EA[3:0] = 2  MMIO_READ     : bridge read latched_addr, A[47:0] = rdata
//   EA[3:0] >= 3 reserved      : explicit trap + unsupported
//   EA[14:4]                   : reserved and ignored (use a direct address
//                                field so this is normally zero)
//
// The 24-bit word address is fully software supplied; no CPU load/store is
// invented and the CPU's 15-bit fetch/operand path is untouched.
//
// The transaction is a full 48-bit word (BE = 6'h3F, size = 0); the bridge
// applies its own byte-lane merge for narrower CSR fields.  Completion uses
// the normal extracode done/a/a_we handshake: a successful read asserts
// a_we_o with the read word, a write/set-address leaves A unchanged, and an
// unmapped address or bridge error raises trap_o (never a successful done).
// The address latch is reset by rst/clear and is independent of CPU state.
//
// The service memory bus is multiplexed onto one req/ready port.  Character
// output is forwarded from print/media unchanged.  There are no host calls,
// no DPI, no plusargs and no guest-OS substitute.
//
// Important ABI limitation: the CPU ext bus has no separate "unsupported"
// input and no ext_r_o.  Therefore a service unsupported_o is raised on the
// CPU bus as trap_o (never as a successful done), and r_o is tied to zero on
// the way into every service.  The wrapper still exposes unsupported_o for
// machine-level observation.
`ifndef BESM6_XC_WRAPPER_SV
`define BESM6_XC_WRAPPER_SV

// The supervisor/policy seam is included by guarded include because
// besm6_supervisor.sv is intentionally not part of besm6_rtl.f.  This keeps
// the existing machine compile list working without a new top-level module.
`include "services/besm6_service_dispatch.sv"

module besm6_xc_wrapper #(
  // SoC clock rate for the time-of-day divider.  Board tops with a non-25 MHz
  // SoC clock should override this parameter.
  parameter int          CLK_HZ       = 25_000_000,
  parameter logic [47:0] RTC_INIT_DATE = 48'h101C92345560,
  // Elaboration-time service selection. Legacy BESM6_* defines can still
  // force a service off and take precedence over these parameters.
  parameter bit          ENABLE_MATH  = 1'b1,
  parameter bit          ENABLE_PRINT = 1'b1,
  parameter bit          ENABLE_MEDIA = 1'b1,
  // Which E50..E56 sub-op classes are built into besm6_math and selected by
  // default.  BESM6_MATH_HW_MASK sets this; the native profile defaults to
  // sqrt + RTC.  A clear bit routes that class to the guest vector 0500+op.
  parameter logic [5:0]  MATH_HW_MASK = `BESM6_MATH_HW_DEFAULT
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // Native (0) / hosted (1) profile and the 80-bit service-present bitmap.
  // All defaults preserve the legacy wrapper behavior: hosted profile with
  // every canonical service present.  Select native mode by writing
  // profile_hosted_i=0 with profile_we_i, or by driving profile_hosted_rst_i=0.
  input  logic        profile_hosted_i = 1'b1,
  input  logic        profile_we_i = 1'b0,
  input  logic        profile_hosted_rst_i = 1'b1,
  output logic        profile_hosted_o,
  input  logic [79:0] service_present_i = {80{1'b1}},
  input  logic        service_present_we_i = 1'b0,
  input  logic [79:0] service_present_rst_i = {80{1'b1}},
  output logic [79:0] service_present_o,
  // Hardware-backed device map.  A set bit selects the external service in
  // both profiles (the native E70 disk/drum hook); zero preserves the pure
  // guest-vector native policy.
  input  logic [79:0] hardware_service_mask_i = 80'd0,
  // Runtime math sub-op mask.  It resets to MATH_HW_MASK, is ANDed with the
  // build mask so software cannot enable an engine that was gated out, and
  // can be written by a board CSR/menu.  The Tang board leaves it at reset.
  input  logic [5:0]  math_hw_mask_i = 6'h3F,
  input  logic        math_hw_mask_we_i = 1'b0,
  output logic [5:0]  math_hw_mask_o,

  // CPU supervisor classification for the current extracode request.
  input  logic        xc_supervisor_i = 1'b0,
  input  logic        xc_privileged_i = 1'b0,
  input  logic        supervisor_ret_i = 1'b0,
  // Supervisor decision observable at the wrapper boundary.  xc_vector_valid_o
  // is asserted with done_o for a guest-vector route; xc_service_o marks a
  // hosted external-service route.
  output logic        xc_vector_valid_o,
  output logic [8:0]  xc_vector_o,
  output logic        xc_service_o,
  output logic        privileged_o,
  output logic        saved_privileged_o,

  // CPU-side extracode request bus (level until done_o is accepted).
  input  logic        req_i,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [14:0] m14_i,
  input  logic [47:0] a_i,
  // The CPU ext bus does not carry R; the services reachable here do not use
  // it.  Keep the port so a future CPU revision can wire it without a wrapper
  // change.
  input  logic [5:0]  r_i,
  // M0..M15 for *64 pointer start/end register indexing.
  input  logic [224:0] m_flat_i,
  // *67 E67 debug-watch fields latched from the debug word.  The CPU-side
  // debug-watch owner (besm6_core) consumes these; the wrapper only decodes
  // the word.  cont is the CPU K after the extracode half advance.
  output logic        dbg_arm_valid_o,
  output logic [14:0] dbg_arm_xfer_o,
  output logic        dbg_arm_print_o,
  output logic [1:0]  dbg_arm_mode_o,
  output logic [14:0] dbg_arm_watch_o,
  output logic [14:0] dbg_arm_cont_o,
  input  logic [14:0] dbg_k_i = 15'd0,
  input  logic        dbg_h_i = 1'b0,

  // Result/terminal handshake back to the CPU boundary controller.
  output logic        done_o,
  output logic [47:0] a_o,
  output logic        a_we_o,
  output logic [5:0]  r_o,
  output logic        r_we_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  // One-cycle *75 EA==16 request.  The CPU owns the C# InterceptCount state;
  // this wrapper only reports that the E75 store completed at intercept arm.
  output logic        intercept_set_o,
  output logic        busy_o,

  // GOST/terminal character stream (print *64 and media *71).
  output logic [7:0]  char_o,
  output logic        char_we_o,

  // Deferred print lifecycle.  Default 0 keeps the historical per-call E64
  // finish.  Set 1 for C# whole-run ordering: every *64 call is E64Full
  // (finish_i=0), and a one-cycle print_finish_now_i at machine stop runs the
  // E64Finish flush. Pulse only while the wrapper is idle and keep it
  // quiescent until print_finished_o acknowledges the flush.
  input  logic        print_deferred_i = 1'b0,
  input  logic        print_finish_now_i = 1'b0,
  output logic        print_finished_o,

  // Multiplexed service memory port.
  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,

  // Media attachment configuration only; image storage is external.
  input  logic        media_config_we_i,
  input  logic [5:0]  media_unit_i,
  input  logic [47:0] media_tape_id_i,
  input  logic        media_present_i,
  input  logic        media_writable_i,

  // External volume catalog for E57 ASSIGN.  A one-cycle query handshake scans
  // slots 0..2; the catalog owns id/presence/write permission.
  output logic        volume_query_req_o,
  output logic [1:0]  volume_query_index_o,
  input  logic        volume_query_ack_i = 1'b0,
  input  logic [47:0] volume_query_id_i = 48'd0,
  input  logic        volume_query_present_i = 1'b0,
  input  logic        volume_query_writable_i = 1'b0,
  // Observability of the last successful dynamic attach.
  output logic [1:0]  volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,

  // External E57 file catalog for 0o77777 SEARCH/OPEN/SCRATCH.  The catalog
  // owns file metadata and nominates the dense slot for mounted bytes; the RTL
  // never performs host file I/O.  A missing ack is an explicit trap.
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
  input  logic [1:0]  file_slot_i = 2'd0,
  input  logic        file_slot_valid_i = 1'b0,
  input  logic [8:0]  file_slot_zones_i = 9'd288,
  output logic        release_pulse_o,
  output logic [47:0] release_mask_o,
  output logic        attach_pulse_o,
  output logic [47:0] attach_mask_o,
  output logic [5:0]  attach_unit_o,
  output logic [1:0]  attach_slot_o,
  output logic        attach_writable_o,
  output logic [1:0]  attach_kind_o,
  output logic        attach_zero_o,

  // External media image memory (single outstanding request per direction).
  // Defaults keep legacy compile-only harnesses harmless; a real SoC must
  // attach besm6_media_mem_sim or a media DRAM controller here.
  output logic        media_mem_rd_req_o,
  output logic [20:0] media_mem_rd_addr_o,
  input  logic        media_mem_rd_ready_i = 1'b1,
  input  logic [47:0] media_mem_rd_rdata_i = 48'd0,
  input  logic        media_mem_rd_error_i = 1'b0,
  output logic        media_mem_wr_req_o,
  output logic [20:0] media_mem_wr_addr_o,
  output logic [47:0] media_mem_wr_wdata_o,
  input  logic        media_mem_wr_ready_i = 1'b1,
  input  logic        media_mem_wr_error_i = 1'b0,

  // Guest/supervisor *77 MMIO master to besm6_periph_bridge's sys_* slave.
  // An unconnected instance completes immediately with error_i high, so an
  // accidental *77 traps instead of hanging.  A real SoC wires these to the
  // bridge (normally through besm6_guest_mmio).
  output logic        mmio_req_o,
  output logic        mmio_write_o,
  output logic [23:0] mmio_addr_o,
  output logic [47:0] mmio_wdata_o,
  output logic [5:0]  mmio_be_o,
  output logic [1:0]  mmio_size_o,
  input  logic        mmio_ready_i = 1'b1,
  input  logic [47:0] mmio_rdata_i = 48'd0,
  input  logic        mmio_error_i = 1'b1
);

  // Canonical compact opcode indices (short *50..*77 equal their octal code).
  localparam logic [6:0] C_S50 = 7'd40;
  localparam logic [6:0] C_S56 = 7'd46;
  localparam logic [6:0] C_S57 = 7'd47;
  localparam logic [6:0] C_S60 = 7'd48;
  localparam logic [6:0] C_S61 = 7'd49;
  localparam logic [6:0] C_S62 = 7'd50;
  localparam logic [6:0] C_S63 = 7'd51;
  localparam logic [6:0] C_S64 = 7'd52;
  localparam logic [6:0] C_S65 = 7'd53;
  localparam logic [6:0] C_S66 = 7'd54;
  localparam logic [6:0] C_S67 = 7'd55;
  localparam logic [6:0] C_S70 = 7'd56;
  localparam logic [6:0] C_S71 = 7'd57;
  localparam logic [6:0] C_S72 = 7'd58;
  localparam logic [6:0] C_S73 = 7'd59;
  localparam logic [6:0] C_S74 = 7'd60;
  localparam logic [6:0] C_S75 = 7'd61;
  localparam logic [6:0] C_S76 = 7'd62;
  localparam logic [6:0] C_S77 = 7'd63;

  localparam logic [2:0] W_IDLE   = 3'd0;
  localparam logic [2:0] W_START  = 3'd1;  // one-cycle start pulse to a service
  localparam logic [2:0] W_WAIT   = 3'd2;  // service owns the memory/char bus
  localparam logic [2:0] W_SYS    = 3'd3;  // table/simple system service
  localparam logic [2:0] W_MEMREQ = 3'd4;  // *67 read / *75 write until ready
  localparam logic [2:0] W_DONE   = 3'd5;  // hold done until CPU drops req
  localparam logic [2:0] W_MMIO   = 3'd6;  // *77 guest MMIO transaction

  // *77 EA[3:0] subcommands.
  localparam logic [3:0] MMIO_SET_ADDR = 4'd0;
  localparam logic [3:0] MMIO_WRITE    = 4'd1;
  localparam logic [3:0] MMIO_READ     = 4'd2;

  localparam logic [2:0] SEL_NONE  = 3'd0;
  localparam logic [2:0] SEL_MATH  = 3'd1;
  localparam logic [2:0] SEL_PRINT = 3'd2;
  localparam logic [2:0] SEL_MEDIA = 3'd3;
  localparam logic [2:0] SEL_SYS   = 3'd4;

  // -------------------------------------------------------------------------
  // Service build policy.  Defines are compatibility overrides: an explicit
  // legacy restriction always wins over an enabled parameter.  This block is
  // placed before the FSM includes so MATH_ENABLED can gate the sub-op policy.
  // Defining both *_ONLY options retains the historical result: all three
  // services are tied off.
  // -------------------------------------------------------------------------
`ifdef BESM6_EXTERNAL_SERVICES
  localparam bit LEGACY_MATH_ENABLED = 1'b0;
  localparam bit LEGACY_PRINT_ENABLED = 1'b0;
  localparam bit LEGACY_MEDIA_ENABLED = 1'b0;
`else
  `ifdef BESM6_NO_HOSTED_MATH
    localparam bit LEGACY_MATH_ENABLED = 1'b0;
  `elsif BESM6_PRINT_ONLY
    localparam bit LEGACY_MATH_ENABLED = 1'b0;
  `elsif BESM6_MEDIA_ONLY
    localparam bit LEGACY_MATH_ENABLED = 1'b0;
  `else
    localparam bit LEGACY_MATH_ENABLED = 1'b1;
  `endif
  `ifdef BESM6_MEDIA_ONLY
    localparam bit LEGACY_PRINT_ENABLED = 1'b0;
  `else
    localparam bit LEGACY_PRINT_ENABLED = 1'b1;
  `endif
  `ifdef BESM6_PRINT_ONLY
    localparam bit LEGACY_MEDIA_ENABLED = 1'b0;
  `else
    localparam bit LEGACY_MEDIA_ENABLED = 1'b1;
  `endif
`endif  // BESM6_EXTERNAL_SERVICES

  localparam bit MATH_ENABLED = ENABLE_MATH && LEGACY_MATH_ENABLED;

  `include "services/besm6_xc_service_decls.svh"
  `include "services/besm6_xc_state.svh"
  `include "services/besm6_xc_supervisor.svh"
  `include "services/besm6_xc_math_policy.svh"
  `include "services/besm6_xc_sys_tables.svh"
  `include "services/besm6_xc_start_mux.svh"
  `include "services/besm6_xc_mem_mux.svh"
  `include "services/besm6_xc_mmio.svh"
  `include "services/besm6_xc_fsm.svh"
  // -------------------------------------------------------------------------
  // Time-of-day / elapsed-time clock (E50 067 DATE*, CTIME/STIME).
  // -------------------------------------------------------------------------
  besm6_rtc #(
    .CLK_HZ   (CLK_HZ),
    .DATE_INIT(RTC_INIT_DATE)
  ) u_rtc (
    .clk        (clk),
    .rst        (rst),
    .date_word_o(rtc_date_word),
    .seconds_o  (rtc_seconds),
    .tick_o     ()
  );

  // -------------------------------------------------------------------------
  // Service instances.
  // -------------------------------------------------------------------------
  generate
    if (ENABLE_MATH && LEGACY_MATH_ENABLED) begin : g_math
  besm6_math u_math (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .start_i(math_start),
    .opcode_i(op_q),
    .ea_i(ea_q),
    .a_i(a_q),
    .r_i(r_q),
    .m14_i(m14_q),
    .m_flat_i(m_flat_i),
    .date_word_i(rtc_date_word),
    .time_seconds_i(rtc_seconds),
    .busy_o(math_busy),
    .done_o(math_done),
    .a_o(math_a),
    .a_we_o(math_a_we),
    .y_o(math_y),
    .y_we_o(math_y_we),
    .r_o(math_r),
    .r_we_o(math_r_we),
    .m14_o(math_m14),
    .m14_we_o(math_m14_we),
    .halt_o(math_halt),
    .trap_o(math_trap),
    .unsupported_o(math_unsup),
    .char_o(math_char),
    .char_we_o(math_char_we),
    .mem_req_o(math_mem_req),
    .mem_write_o(math_mem_write),
    .mem_addr_o(math_mem_addr),
    .mem_wdata_o(math_mem_wdata),
    .mem_rdata_i(mem_rdata_i),
    .mem_ready_i(mem_ready_i)
  );
    end else begin : g_math_disabled
  assign math_busy = 1'b0;
  assign math_done = 1'b0;
  assign math_a = 48'd0;
  assign math_a_we = 1'b0;
  assign math_y = 48'd0;
  assign math_y_we = 1'b0;
  assign math_r = 6'd0;
  assign math_r_we = 1'b0;
  assign math_m14 = 15'd0;
  assign math_m14_we = 1'b0;
  assign math_halt = 1'b0;
  assign math_trap = 1'b1;
  assign math_unsup = 1'b1;
  assign math_char = 8'd0;
  assign math_char_we = 1'b0;
  assign math_mem_req = 1'b0;
  assign math_mem_write = 1'b0;
  assign math_mem_addr = 15'd0;
  assign math_mem_wdata = 48'd0;
    end

    if (ENABLE_PRINT && LEGACY_PRINT_ENABLED) begin : g_print
  besm6_print u_print (
    .clk(clk),
    .rst(rst),
    .clear_i(print_clear),
    .start_i(print_start),
    .finish_i(print_finish_i),
    .finish_now_i(print_finish_now),
    .finish_resume_i(print_finish_resume),
    .opcode_i(op_q),
    .ea_i(ea_q),
    .a_i(a_q),
    .r_i(r_q),
    .m14_i(m14_q),
    .m_flat_i(m_flat_i),
    .busy_o(print_busy),
    .done_o(print_done),
    .finished_o(print_finished_o),
    .a_o(print_a),
    .a_we_o(print_a_we),
    .y_o(print_y),
    .y_we_o(print_y_we),
    .r_o(print_r),
    .r_we_o(print_r_we),
    .m14_o(print_m14),
    .m14_we_o(print_m14_we),
    .halt_o(print_halt),
    .trap_o(print_trap),
    .unsupported_o(print_unsup),
    .char_o(print_char),
    .char_we_o(print_char_we),
    .mem_req_o(print_mem_req),
    .mem_write_o(print_mem_write),
    .mem_addr_o(print_mem_addr),
    .mem_wdata_o(print_mem_wdata),
    .mem_rdata_i(mem_rdata_i),
    .mem_ready_i(mem_ready_i)
  );
    end else begin : g_print_disabled
  assign print_busy = 1'b0;
  assign print_done = 1'b0;
  assign print_a = 48'd0;
  assign print_a_we = 1'b0;
  assign print_y = 48'd0;
  assign print_y_we = 1'b0;
  assign print_r = 6'd0;
  assign print_r_we = 1'b0;
  assign print_m14 = 15'd0;
  assign print_m14_we = 1'b0;
  assign print_halt = 1'b0;
  assign print_trap = 1'b1;
  assign print_unsup = 1'b1;
  assign print_char = 8'd0;
  assign print_char_we = 1'b0;
  assign print_mem_req = 1'b0;
  assign print_mem_write = 1'b0;
  assign print_mem_addr = 15'd0;
  assign print_mem_wdata = 48'd0;
  assign print_finished_o = 1'b1;
    end

    if (ENABLE_MEDIA && LEGACY_MEDIA_ENABLED) begin : g_media
`ifdef BESM6_HYBRID_MEDIA
  // Hybrid speed harness: media semantics live behind a DPI-C model.  The
  // real besm6_media remains the default and the Icarus signoff reference.
  besm6_media_dpi u_media (
`else
  besm6_media u_media (
`endif
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .start_i(media_start),
    .opcode_i(op_q),
    .ea_i(ea_q),
    .a_i(a_q),
    .r_i(r_q),
    .m14_i(m14_q),
    .m_flat_i(m_flat_i),
    .busy_o(media_busy),
    .done_o(media_done),
    .a_o(media_a),
    .a_we_o(media_a_we),
    .y_o(media_y),
    .y_we_o(media_y_we),
    .r_o(media_r),
    .r_we_o(media_r_we),
    .m14_o(media_m14),
    .m14_we_o(media_m14_we),
    .halt_o(media_halt),
    .trap_o(media_trap),
    .unsupported_o(media_unsup),
    .char_o(media_char),
    .char_we_o(media_char_we),
`ifdef BESM6_MEDIA_PRINT_FLUSH
    .print_flush_req_o(media_print_flush_req),
    .print_flush_ack_i(print_finished_o),
`endif
    .mem_req_o(media_mem_req),
    .mem_write_o(media_mem_write),
    .mem_addr_o(media_mem_addr),
    .mem_wdata_o(media_mem_wdata),
    .mem_rdata_i(mem_rdata_i),
    .mem_ready_i(mem_ready_i),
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
    .volume_attach_index_o(volume_attach_index_o),
    .volume_attach_unit_o(volume_attach_unit_o),
    .volume_attach_writable_o(volume_attach_writable_o),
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
    .release_pulse_o(release_pulse_o),
    .release_mask_o(release_mask_o),
    .attach_pulse_o(attach_pulse_o),
    .attach_mask_o(attach_mask_o),
    .attach_unit_o(attach_unit_o),
    .attach_slot_o(attach_slot_o),
    .attach_writable_o(attach_writable_o),
    .attach_kind_o(attach_kind_o),
    .attach_zero_o(attach_zero_o),
    // Probe observability is unused here; drive the probe unit explicitly
    // instead of relying on the input-port default.
    .media_probe_unit_i(6'd24),
    .media_probe_valid_o(),
    .media_probe_writable_o(),
    .media_probe_findable_o(),
    .media_probe_zero_o(),
    .media_probe_slot_o(),
    .media_probe_zones_o(),
    .media_probe_tape_id_o(),
    .media_valid_mask_o(),
    .media_writable_mask_o(),
    .media_findable_mask_o(),
    .media_slot_owned_mask_o(),
    .mem_rd_req_o(media_mem_rd_req_o),
    .mem_rd_addr_o(media_mem_rd_addr_o),
    .mem_rd_ready_i(media_mem_rd_ready_i),
    .mem_rd_rdata_i(media_mem_rd_rdata_i),
    .mem_rd_error_i(media_mem_rd_error_i),
    .mem_wr_req_o(media_mem_wr_req_o),
    .mem_wr_addr_o(media_mem_wr_addr_o),
    .mem_wr_wdata_o(media_mem_wr_wdata_o),
    .mem_wr_ready_i(media_mem_wr_ready_i),
    .mem_wr_error_i(media_mem_wr_error_i)
  );
    end else begin : g_media_disabled
  assign media_busy = 1'b0;
  assign media_done = 1'b0;
  assign media_a = 48'd0;
  assign media_a_we = 1'b0;
  assign media_y = 48'd0;
  assign media_y_we = 1'b0;
  assign media_r = 6'd0;
  assign media_r_we = 1'b0;
  assign media_m14 = 15'd0;
  assign media_m14_we = 1'b0;
  assign media_halt = 1'b0;
  assign media_trap = 1'b1;
  assign media_unsup = 1'b1;
  assign media_char = 8'd0;
  assign media_char_we = 1'b0;
  assign media_mem_req = 1'b0;
  assign media_mem_write = 1'b0;
  assign media_mem_addr = 15'd0;
  assign media_mem_wdata = 48'd0;

  // Service-side external interfaces are quiescent in the area config.
  assign volume_query_req_o = 1'b0;
  assign volume_query_index_o = '0;
  assign volume_attach_index_o = '0;
  assign volume_attach_unit_o = '0;
  assign volume_attach_writable_o = 1'b0;
  assign file_req_o = 1'b0;
  assign file_op_o = '0;
  assign file_disc_o = '0;
  assign file_name_o = '0;
  assign file_unit_o = '0;
  assign file_index_o = '0;
  assign file_zones_o = '0;
  assign file_write_o = 1'b0;
  assign release_pulse_o = 1'b0;
  assign release_mask_o = '0;
  assign attach_pulse_o = 1'b0;
  assign attach_mask_o = '0;
  assign attach_unit_o = '0;
  assign attach_slot_o = '0;
  assign attach_writable_o = 1'b0;
  assign attach_kind_o = '0;
  assign attach_zero_o = 1'b0;
  assign media_mem_rd_req_o = 1'b0;
  assign media_mem_rd_addr_o = '0;
  assign media_mem_wr_req_o = 1'b0;
  assign media_mem_wr_addr_o = '0;
  assign media_mem_wr_wdata_o = '0;
`ifdef BESM6_MEDIA_PRINT_FLUSH
      // No media engine can request a flush in this configuration.
      assign media_print_flush_req = 1'b0;
`endif
    end
  endgenerate

endmodule

`endif  // BESM6_XC_WRAPPER_SV
