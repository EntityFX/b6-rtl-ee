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
`include "besm6_service_dispatch.sv"

module besm6_xc_wrapper #(
  // SoC clock rate for the time-of-day divider.  Board tops with a non-25 MHz
  // SoC clock should override this parameter.
  parameter int          CLK_HZ       = 25_000_000,
  parameter logic [47:0] RTC_INIT_DATE = 48'h101C92345560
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
  // Service instances (external blocks; never part of the CPU).
  // -------------------------------------------------------------------------
  logic        math_start, math_busy, math_done, math_a_we, math_y_we;
  logic [47:0] math_a, math_y;
  logic [5:0]  math_r;
  logic [47:0] rtc_date_word, rtc_seconds;
  logic        math_r_we, math_m14_we, math_halt, math_trap, math_unsup;
  logic [14:0] math_m14;
  logic [7:0]  math_char;
  logic        math_char_we, math_mem_req, math_mem_write;
  logic [14:0] math_mem_addr;
  logic [47:0] math_mem_wdata;

  logic        print_start, print_busy, print_done, print_a_we, print_y_we;
  logic        print_finish_i, print_finish_now, print_clear, print_stop_q;
  logic        print_finish_resume;
  logic [47:0] print_a, print_y;
  logic [5:0]  print_r;
  logic        print_r_we, print_m14_we, print_halt, print_trap, print_unsup;
  logic [14:0] print_m14;
  logic [7:0]  print_char;
  logic        print_char_we, print_mem_req, print_mem_write;
  logic [14:0] print_mem_addr;
  logic [47:0] print_mem_wdata;

  logic        media_start, media_busy, media_done, media_a_we, media_y_we;
  logic [47:0] media_a, media_y;
  logic [5:0]  media_r;
  logic        media_r_we, media_m14_we, media_halt, media_trap, media_unsup;
  logic [14:0] media_m14;
  logic [7:0]  media_char;
  logic        media_char_we, media_mem_req, media_mem_write;
  logic [14:0] media_mem_addr;
  logic [47:0] media_mem_wdata;
  // Media E71 terminal output asks the print service to flush its pending
  // deferred *64 line before the first terminal byte (C# _finishPrint).
  logic        media_print_flush_req;
`ifndef BESM6_MEDIA_PRINT_FLUSH
  // Legacy/minimal media stub without the optional E71 flush ports: no
  // request can be produced, so the print flush path stays inactive.
  assign media_print_flush_req = 1'b0;
`endif

  // -------------------------------------------------------------------------
  // Wrapper state.
  // -------------------------------------------------------------------------
  logic [2:0]  state_q;
  logic [2:0]  sel_q;
  logic [6:0]  op_q;
  logic [14:0] ea_q;
  logic [14:0] m14_q;
  logic [47:0] a_q;
  logic [5:0]  r_q;

  // *77 latched 24-bit MMIO word address.
  logic [23:0] mmio_addr_q;

  // Latched terminal result presented in W_DONE.
  logic [47:0] d_a_q;
  logic        d_a_we_q;
  logic [5:0]  d_r_q;
  logic        d_r_we_q;
  logic        d_halt_q;
  logic        d_trap_q;
  logic        d_unsup_q;

  // Latched *67 E67 watch word.  xfer is the raw word field; the CPU-side
  // debug-watch owner applies the PreviousDebugAbort/cont fallback.
  logic        d_arm_valid_q;
  logic [14:0] d_arm_xfer_q;
  logic        d_arm_print_q;
  logic [1:0]  d_arm_mode_q;
  logic [14:0] d_arm_watch_q;
  logic [14:0] d_arm_cont_q;

  // Supervisor route decision for the request currently on the CPU bus.
  logic        disp_vector_valid;
  logic [8:0]  disp_vector;
  logic        disp_service;
  logic        disp_trap;
  logic [2:0]  disp_fault_count;
  logic        disp_fault_overflow;
  logic [3:0]  disp_fault_code;

  // Latched route result presented with done_o.  A guest-vector route never
  // enters a service; a trap route never looks like a successful service.
  logic        d_vec_valid_q;
  logic [8:0]  d_vec_addr_q;
  logic        d_service_q;

  assign xc_vector_valid_o = d_vec_valid_q;
  assign xc_vector_o       = d_vec_addr_q;
  assign xc_service_o      = d_service_q;

  // -------------------------------------------------------------------------
  // Supervisor decision boundary.  It is combinational while req_i is high,
  // so the FSM can classify a request in the same cycle it is accepted.
  // -------------------------------------------------------------------------
  besm6_service_dispatch u_dispatch (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .profile_hosted_i(profile_hosted_i),
    .profile_we_i(profile_we_i),
    .profile_hosted_rst_i(profile_hosted_rst_i),
    .profile_hosted_o(profile_hosted_o),
    .service_present_i(service_present_i),
    .service_present_we_i(service_present_we_i),
    .service_present_rst_i(service_present_rst_i),
    .service_present_o(service_present_o),
    .hardware_service_mask_i(hardware_service_mask_i),
    .supervisor_ret_i(supervisor_ret_i),
    .privileged_o(privileged_o),
    .saved_privileged_o(saved_privileged_o),
    .xc_req_i(req_i),
    .xc_opcode_i(opcode_i),
    .xc_supervisor_i(xc_supervisor_i),
    .xc_privileged_i(xc_privileged_i),
    .xc_vector_valid_o(disp_vector_valid),
    .xc_vector_o(disp_vector),
    .service_select_o(disp_service),
    .xc_trap_o(disp_trap),
    .fault_count_o(disp_fault_count),
    .fault_overflow_o(disp_fault_overflow),
    .fault_last_code_o(disp_fault_code)
  );

  assign dbg_arm_valid_o = d_arm_valid_q;
  assign dbg_arm_xfer_o  = d_arm_xfer_q;
  assign dbg_arm_print_o = d_arm_print_q;
  assign dbg_arm_mode_o  = d_arm_mode_q;
  assign dbg_arm_watch_o = d_arm_watch_q;
  assign dbg_arm_cont_o  = d_arm_cont_q;

  // -------------------------------------------------------------------------
  // *63 / *65 subcommand tables (hardware/chips/block_io.py _system_extracode).
  // Encoding: [49:48] = 0 invalid, 1 changed (write value), 2 unchanged.
  // -------------------------------------------------------------------------
  function automatic logic [49:0] sys63(input logic [14:0] sub);
    case (sub)
      15'd1:    sys63 = {2'd1, 48'h0000000000CE};  // 206
      15'd3:    sys63 = {2'd2, 48'd0};              // unchanged
      15'd4:    sys63 = {2'd1, 48'h0000000000CE};  // 206
      15'd7:    sys63 = {2'd1, 48'h000A00000000}; // 5 << 33
      15'd322:  sys63 = {2'd1, 48'h000000000400};  // 1024
      15'd324:  sys63 = {2'd1, 48'h000000000000};
      15'd379:  sys63 = {2'd1, 48'h000000000800};  // 2048
      15'd381:  sys63 = {2'd1, 48'h000000000A00};  // 2560
      15'd450:  sys63 = {2'd1, 48'h000000000000};
      15'd452:  sys63 = {2'd1, 48'h080000000000};  // 1 << 43
      15'd496:  sys63 = {2'd1, 48'h000000000600};  // 1536
      15'd497:  sys63 = {2'd1, 48'h000000000600};  // 1536
      15'd501:  sys63 = {2'd1, 48'h6A4F4B43456C};
      15'd502:  sys63 = {2'd1, 48'h4F4320645962};
      15'd1024: sys63 = {2'd1, 48'h000000053977};  // 342391
      15'd1536: sys63 = {2'd1, 48'h000000000000};
      15'd1537: sys63 = {2'd1, 48'h000000000000};
      15'd1544: sys63 = {2'd1, 48'h000000000000};
      15'd1545: sys63 = {2'd1, 48'h000000000000};
      15'd2048: sys63 = {2'd1, 48'h000000000000};
      15'd12273:sys63 = {2'd2, 48'd0};              // unchanged
      default:  sys63 = 50'd0;
    endcase
  endfunction

  // C# EncodingTables.AllToIso, exactly 128 entries, used by E65 subcommands
  // 3072..3199 (C# CosyCodec.AllToIso[addr - 3072]).  The values are the
  // 48-bit A words from the C#/GOST source table; this is not an algorithmic
  // approximation.  Subcommands outside this range are not claimed here.
  function automatic logic [47:0] alltoiso(input logic [6:0] idx);
    case (idx)
        7'd0: alltoiso = 48'hF00F00300000;
        7'd1: alltoiso = 48'hF10F5B312001;
        7'd2: alltoiso = 48'hF20F7E326202;
        7'd3: alltoiso = 48'hF30F00336303;
        7'd4: alltoiso = 48'hF40F00346404;
        7'd5: alltoiso = 48'hF55D00356605;
        7'd6: alltoiso = 48'hF61400366706;
        7'd7: alltoiso = 48'hF70F00376907;
        7'd8: alltoiso = 48'hF80F00382E08;
        7'd9: alltoiso = 48'hF90F24390009;
        7'd10: alltoiso = 48'h4E0F002B2A0A;
        7'd11: alltoiso = 48'h600F002D6A0B;
        7'd12: alltoiso = 48'h610F212F6C0C;
        7'd13: alltoiso = 48'h6B0F0000710D;
        7'd14: alltoiso = 48'h4B4E0000760E;
        7'd15: alltoiso = 48'h404F00002F0F;
        7'd16: alltoiso = 48'hC51B2A0D3010;
        7'd17: alltoiso = 48'h6F0F000A3111;
        7'd18: alltoiso = 48'h4D0F5D1E3212;
        7'd19: alltoiso = 48'h5D0F00183313;
        7'd20: alltoiso = 48'h5C0F00003414;
        7'd21: alltoiso = 48'h7E0F7E003515;
        7'd22: alltoiso = 48'h5E115D003616;
        7'd23: alltoiso = 48'h4A1000203717;
        7'd24: alltoiso = 48'h5A1C005E3818;
        7'd25: alltoiso = 48'h5C5E002A3919;
        7'd26: alltoiso = 48'h7D540000781A;
        7'd27: alltoiso = 48'h7D1A00003A1B;
        7'd28: alltoiso = 48'h7B520000701C;
        7'd29: alltoiso = 48'h4C5500002D1D;
        7'd30: alltoiso = 48'h6E5000112B1E;
        7'd31: alltoiso = 48'h7A530014791F;
        7'd32: alltoiso = 48'hC10FA0417A20;
        7'd33: alltoiso = 48'hBA5B4B624121;
        7'd34: alltoiso = 48'hC25C51424222;
        7'd35: alltoiso = 48'hBF1C55674323;
        7'd36: alltoiso = 48'hBC57E0644424;
        7'd37: alltoiso = 48'hC5564A454525;
        7'd38: alltoiso = 48'hEC5157764626;
        7'd39: alltoiso = 48'hFA1A417A4727;
        7'd40: alltoiso = 48'hCB1258694828;
        7'd41: alltoiso = 48'hCC13466A4929;
        7'd42: alltoiso = 48'hD219594B4A2A;
        7'd43: alltoiso = 48'hCE0A536C4B2B;
        7'd44: alltoiso = 48'hD40D424D4C2C;
        7'd45: alltoiso = 48'hC80B44484D2D;
        7'd46: alltoiso = 48'hD60E5A4F4E2E;
        7'd47: alltoiso = 48'hDC0C45704F2F;
        7'd48: alltoiso = 48'hD70056505030;
        7'd49: alltoiso = 48'hC30143435131;
        7'd50: alltoiso = 48'hE30250545232;
        7'd51: alltoiso = 48'hE80349595333;
        7'd52: alltoiso = 48'hBE0447665434;
        7'd53: alltoiso = 48'hE70552585535;
        7'd54: alltoiso = 48'hBB064C635636;
        7'd55: alltoiso = 48'hFE070A7E5737;
        7'd56: alltoiso = 48'hFB084D7B5838;
        7'd57: alltoiso = 48'hFD094E7D5939;
        7'd58: alltoiso = 48'hEF1F48795A3A;
        7'd59: alltoiso = 48'hEE1620787B3B;
        7'd60: alltoiso = 48'hFC1D4F7C7C3C;
        7'd61: alltoiso = 48'hB8150D607D3D;
        7'd62: alltoiso = 48'hDD1E54717E3E;
        7'd63: alltoiso = 48'hC411C000603F;
        7'd64: alltoiso = 48'hC65EA05D0040;
        7'd65: alltoiso = 48'hC7204B2C0041;
        7'd66: alltoiso = 48'hC922712E0042;
        7'd67: alltoiso = 48'hD13159000043;
        7'd68: alltoiso = 48'hD33FE0400044;
        7'd69: alltoiso = 48'hD5256A280045;
        7'd70: alltoiso = 48'hD84042290046;
        7'd71: alltoiso = 48'hD94141000047;
        7'd72: alltoiso = 48'hE22D783B0048;
        7'd73: alltoiso = 48'hE442665B0049;
        7'd74: alltoiso = 48'hE5437920004A;
        7'd75: alltoiso = 48'hE62A433D004B;
        7'd76: alltoiso = 48'hE944623E004C;
        7'd77: alltoiso = 48'hE02C6400004D;
        7'd78: alltoiso = 48'hC0457A00004E;
        7'd79: alltoiso = 48'hD02E4500004F;
        7'd80: alltoiso = 48'h6A3076000050;
        7'd81: alltoiso = 48'h5046630A0051;
        7'd82: alltoiso = 48'h5B4770180052;
        7'd83: alltoiso = 48'h5F48691A0053;
        7'd84: alltoiso = 48'h7A3267000054;
        7'd85: alltoiso = 48'h7E4950000055;
        7'd86: alltoiso = 48'h6C4A6C000056;
        7'd87: alltoiso = 48'h5B4B0A200057;
        7'd88: alltoiso = 48'h6A354D5F0058;
        7'd89: alltoiso = 48'h6033483F0059;
        7'd90: alltoiso = 48'h6D4C5800005A;
        7'd91: alltoiso = 48'h4F172000005B;
        7'd92: alltoiso = 48'h7F4D4F00005C;
        7'd93: alltoiso = 48'hEE180D00005D;
        7'd94: alltoiso = 48'h7C595400005E;
        7'd95: alltoiso = 48'h7D5AC000005F;
        7'd96: alltoiso = 48'h403DA0000060;
        7'd97: alltoiso = 48'h402028250041;
        7'd98: alltoiso = 48'h402131570062;
        7'd99: alltoiso = 48'h403637470063;
        7'd100: alltoiso = 48'h4024E0440064;
        7'd101: alltoiso = 48'h4025603A0045;
        7'd102: alltoiso = 48'h403432560066;
        7'd103: alltoiso = 48'h40232D5A0067;
        7'd104: alltoiso = 48'h40352F490058;
        7'd105: alltoiso = 48'h40287C4A0069;
        7'd106: alltoiso = 48'h40293600006A;
        7'd107: alltoiso = 48'h402A274C004B;
        7'd108: alltoiso = 48'h402B1E00006C;
        7'd109: alltoiso = 48'h402C184E004D;
        7'd110: alltoiso = 48'h402D2B000048;
        7'd111: alltoiso = 48'h402E3300004F;
        7'd112: alltoiso = 48'h402F3D520070;
        7'd113: alltoiso = 48'h403E3A530071;
        7'd114: alltoiso = 48'h403030000050;
        7'd115: alltoiso = 48'h403138550043;
        7'd116: alltoiso = 48'h40327B460054;
        7'd117: alltoiso = 48'h4033343C0059;
        7'd118: alltoiso = 48'h402629230076;
        7'd119: alltoiso = 48'h40220A000042;
        7'd120: alltoiso = 48'h403B2E270078;
        7'd121: alltoiso = 48'h403A2C270079;
        7'd122: alltoiso = 48'h40277D21007A;
        7'd123: alltoiso = 48'h40382026007B;
        7'd124: alltoiso = 48'h403C3900007C;
        7'd125: alltoiso = 48'h40390D24007D;
        7'd126: alltoiso = 48'h40373551007E;
        7'd127: alltoiso = 48'h400FC000007F;
      default: alltoiso = 48'd0;
    endcase
  endfunction

  function automatic logic [49:0] sys65(input logic [14:0] sub);
    if (sub >= 15'd448 && sub < 15'd496) begin
      // 1 << (495 - sub), range 0..47 (fits the 48-bit A register).
      sys65 = {2'd1, 48'd1 << (495 - sub)};
    end else if (sub >= 15'd3072 && sub < 15'd3200) begin
      // Full C# CosyCodec.AllToIso table (128 entries); see alltoiso above.
      sys65 = {2'd1, alltoiso(sub[6:0])};
    end else begin
      case (sub)
        15'd1:    sys65 = {2'd1, 48'h000000000000};
        15'd2:    sys65 = {2'd1, 48'h000000000000};
        15'd3:    sys65 = {2'd1, 48'h000000000000};
        15'd4:    sys65 = {2'd1, 48'h000000000000};
        15'd5:    sys65 = {2'd1, 48'h000000000000};
        15'd6:    sys65 = {2'd1, 48'h000000000000};
        15'd7:    sys65 = {2'd1, 48'h000000000000};
        15'd322:  sys65 = {2'd1, 48'h000000000400};  // 1024
        15'd342:  sys65 = {2'd1, 48'h000000000C00};  // 3072
        15'd368:  sys65 = {2'd1, 48'h000000000A00};  // 2560
        15'd372:  sys65 = {2'd1, 48'h000000000200};  // 512
        15'd381:  sys65 = {2'd1, 48'h000000001200};  // 4608
        15'd382:  sys65 = {2'd1, 48'h000000000E00};  // 3584
        15'd496:  sys65 = {2'd1, 48'h000800000600};
        15'd497:  sys65 = {2'd1, 48'h000000000800};  // 2048
        15'd498:  sys65 = {2'd1, 48'h000000001000};  // 4096
        15'd500:  sys65 = {2'd1, 48'h82828F5C28F6};
        15'd502:  sys65 = {2'd1, 48'h4F4320645962};
        15'd514:  sys65 = {2'd1, 48'h000000039003};  // 233475
        15'd1024: sys65 = {2'd1, 48'h000000000000};
        15'd1536: sys65 = {2'd1, 48'h000000000000};
        15'd1537: sys65 = {2'd1, 48'h000000000000};
        15'd1541: sys65 = {2'd1, 48'h000000000000};
        15'd2048: sys65 = {2'd1, 48'h000000000000};
        15'd2561: sys65 = {2'd1, 48'h000000000000};
        15'd4608, 15'd4609, 15'd4610, 15'd4611,
        15'd4612, 15'd4613, 15'd4614, 15'd4615,
        15'd4616, 15'd4617, 15'd4618, 15'd4619,
        15'd4620, 15'd4621, 15'd4622, 15'd4623:
          sys65 = {2'd1, 48'h000000000000};
        default:  sys65 = 50'd0;
      endcase
    end
  endfunction

  function automatic logic [2:0] select_for(input logic [6:0] op);
    if (op >= C_S50 && op <= C_S56)      select_for = SEL_MATH;
    else if (op == C_S64)                select_for = SEL_PRINT;
    else if (op == C_S57 || op == C_S70 ||
             op == C_S71)                select_for = SEL_MEDIA;
    else                                 select_for = SEL_SYS;
  endfunction

  // -------------------------------------------------------------------------
  // Service start pulses and terminal multiplexer.
  // -------------------------------------------------------------------------
  assign math_start  = (state_q == W_START) && (sel_q == SEL_MATH);
  assign print_start = (state_q == W_START) && (sel_q == SEL_PRINT);
  assign print_finish_i   = print_deferred_i ? 1'b0 : 1'b1;
  // A machine-stop flush is requested by the machine boundary.  E71 terminal
  // output also requests the same idle E64Finish before its first byte, so a
  // pending deferred *64 line is emitted first, exactly like C#
  // HostedTerminalService's _finishPrint() call.  The media request is only
  // honoured while that service owns the wrapper.  The finished_o gate stops a
  // second empty E64Finish from starting in the ack cycle, while the media
  // still holds its level request for one more edge.
  assign print_finish_now = (print_deferred_i && print_finish_now_i) ||
                            ((state_q == W_WAIT) && (sel_q == SEL_MEDIA) &&
                             media_print_flush_req && !print_finished_o);
  // E71's mid-run flush is followed by more *64 output, so the print service
  // must keep the C# separator debt.  A machine-stop flush has nothing after
  // it and keeps the historical no-debt behaviour.
  assign print_finish_resume = (state_q == W_WAIT) && (sel_q == SEL_MEDIA) &&
                               media_print_flush_req && !print_finished_o;
  // In deferred mode clear_i must not wipe the line buffer before the stop
  // flush completes.  Hold print's clear until finished_o acknowledges.
  assign print_clear      = print_deferred_i ? (print_stop_q ? clear_i : 1'b0)
                                             : clear_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      print_stop_q <= 1'b0;
    else if (!clear_i)
      print_stop_q <= 1'b0;
    else if (print_finished_o)
      print_stop_q <= 1'b1;
  end
  assign media_start = (state_q == W_START) && (sel_q == SEL_MEDIA);

  logic        svc_term, svc_done_t, svc_trap_t, svc_unsup_t, svc_halt_t;
  logic [47:0] svc_a;
  logic        svc_a_we;
  logic [5:0]  svc_r;
  logic        svc_r_we;

  always_comb begin
    svc_term   = 1'b0;
    svc_done_t = 1'b0;
    svc_trap_t = 1'b0;
    svc_unsup_t= 1'b0;
    svc_halt_t = 1'b0;
    svc_a      = 48'd0;
    svc_a_we   = 1'b0;
    svc_r      = 6'd0;
    svc_r_we   = 1'b0;
    case (sel_q)
      SEL_MATH: begin
        svc_term    = math_done | math_trap | math_unsup;
        svc_done_t  = math_done;
        svc_trap_t  = math_trap;
        svc_unsup_t = math_unsup;
        svc_halt_t  = math_halt;
        svc_a       = math_a;
        svc_a_we    = math_a_we;
        svc_r       = math_r;
        svc_r_we    = math_r_we;
      end
      SEL_PRINT: begin
        svc_term    = print_done | print_trap | print_unsup;
        svc_done_t  = print_done;
        svc_trap_t  = print_trap;
        svc_unsup_t = print_unsup;
        svc_halt_t  = print_halt;
        svc_a       = print_a;
        svc_a_we    = print_a_we;
        svc_r       = print_r;
        svc_r_we    = print_r_we;
      end
      SEL_MEDIA: begin
        svc_term    = media_done | media_trap | media_unsup;
        svc_done_t  = media_done;
        svc_trap_t  = media_trap;
        svc_unsup_t = media_unsup;
        svc_halt_t  = media_halt;
        svc_a       = media_a;
        svc_a_we    = media_a_we;
        svc_r       = media_r;
        svc_r_we    = media_r_we;
      end
      default: begin
        svc_term = 1'b0;
      end
    endcase
  end

  // -------------------------------------------------------------------------
  // Service memory multiplexer and character forwarding.
  // -------------------------------------------------------------------------
  always_comb begin
    mem_req_o   = 1'b0;
    mem_write_o = 1'b0;
    mem_addr_o  = 15'd0;
    mem_wdata_o = 48'd0;
    case (sel_q)
      SEL_MATH: begin
        if (state_q == W_WAIT) begin
          mem_req_o   = math_mem_req;
          mem_write_o = math_mem_write;
          mem_addr_o  = math_mem_addr;
          mem_wdata_o = math_mem_wdata;
        end
      end
      SEL_PRINT: begin
        if (state_q == W_WAIT) begin
          mem_req_o   = print_mem_req;
          mem_write_o = print_mem_write;
          mem_addr_o  = print_mem_addr;
          mem_wdata_o = print_mem_wdata;
        end
      end
      SEL_MEDIA: begin
        if (state_q == W_WAIT) begin
          mem_req_o   = media_mem_req;
          mem_write_o = media_mem_write;
          mem_addr_o  = media_mem_addr;
          mem_wdata_o = media_mem_wdata;
        end
      end
      default: begin
        // *67 read or *75 write in the wrapper's own system FSM.  The request
        // is held, including the write strobe, until mem_ready_i.
        if (state_q == W_MEMREQ) begin
          mem_req_o   = 1'b1;
          mem_write_o = (op_q == C_S75);
          mem_addr_o  = ea_q & 15'h7FFF;
          mem_wdata_o = a_q;
        end
      end
    endcase
  end

  always_comb begin
    char_o    = 8'd0;
    char_we_o = 1'b0;
    // A deferred E64Finish runs while the wrapper is idle after machine stop,
    // not in W_WAIT. Forward its character stream as well as normal calls.
    // During a media E71 print-flush, print owns the character stream until it
    // acknowledges; media emits nothing while it holds the flush request.
    if (print_char_we && ((state_q == W_WAIT && sel_q == SEL_PRINT) ||
                          (print_deferred_i && state_q == W_IDLE) ||
                          (state_q == W_WAIT && sel_q == SEL_MEDIA))) begin
      char_o    = print_char;
      char_we_o = 1'b1;
    end else if (state_q == W_WAIT && sel_q == SEL_MEDIA) begin
      char_o    = media_char;
      char_we_o = media_char_we;
    end
  end

  // -------------------------------------------------------------------------
  // *77 guest MMIO request.  A write/read holds the latched address and the
  // write data until the bridge completes.  Set-address issues no bus request.
  // -------------------------------------------------------------------------
  always_comb begin
    mmio_req_o   = 1'b0;
    mmio_write_o = 1'b0;
    mmio_addr_o  = mmio_addr_q;
    mmio_wdata_o = a_q;
    mmio_be_o    = 6'h3F;
    mmio_size_o  = 2'b00;
    if (state_q == W_MMIO) begin
      case (ea_q[3:0])
        MMIO_WRITE: begin
          mmio_req_o   = 1'b1;
          mmio_write_o = 1'b1;
        end
        MMIO_READ: begin
          mmio_req_o   = 1'b1;
          mmio_write_o = 1'b0;
        end
        default: ;
      endcase
    end
  end

  // -------------------------------------------------------------------------
  // Wrapper FSM.
  // -------------------------------------------------------------------------
  assign busy_o        = (state_q != W_IDLE);
  assign done_o        = (state_q == W_DONE);
  // E75 intercept arm is requested in the same cycle the *75 store completes.
  // C# HostedSystemService.E75: addr = M16 & 0x7FFF; store if addr > 0; if
  // addr == 16 (020 oct) set Cpu.InterceptCount = 1.  This is a request only:
  // the CPU owns the count and the overflow/div-zero redirect.
  assign intercept_set_o = (state_q == W_MEMREQ) && (op_q == C_S75) &&
                           mem_ready_i && ((ea_q & 15'h7FFF) == 15'd16);
  assign a_o           = d_a_q;
  assign a_we_o        = d_a_we_q;
  assign r_o           = d_r_q;
  assign r_we_o        = d_r_we_q;
  assign halt_o        = d_halt_q;
  assign trap_o        = d_trap_q;
  assign unsupported_o = d_unsup_q;

  // Pure combinational table lookups for the latched system subcommand.
  logic [49:0] s63_val, s65_val;
  assign s63_val = sys63(ea_q & 15'h7FFF);
  assign s65_val = sys65(ea_q & 15'h7FFF);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q   <= W_IDLE;
      sel_q     <= SEL_NONE;
      op_q      <= 7'd0;
      ea_q      <= 15'd0;
      m14_q     <= 15'd0;
      a_q       <= 48'd0;
      r_q       <= 6'd0;
      mmio_addr_q <= 24'd0;
      d_a_q     <= 48'd0;
      d_a_we_q  <= 1'b0;
      d_r_q     <= 6'd0;
      d_r_we_q  <= 1'b0;
      d_halt_q  <= 1'b0;
      d_trap_q  <= 1'b0;
      d_unsup_q <= 1'b0;
      d_arm_valid_q <= 1'b0;
      d_arm_xfer_q  <= 15'd0;
      d_arm_print_q <= 1'b0;
      d_arm_mode_q  <= 2'd0;
      d_arm_watch_q <= 15'd0;
      d_arm_cont_q  <= 15'd0;
      d_vec_valid_q <= 1'b0;
      d_vec_addr_q  <= 9'd0;
      d_service_q   <= 1'b0;
    end else if (clear_i) begin
      state_q   <= W_IDLE;
      sel_q     <= SEL_NONE;
      mmio_addr_q <= 24'd0;
      d_a_we_q  <= 1'b0;
      d_r_we_q  <= 1'b0;
      d_halt_q  <= 1'b0;
      d_trap_q  <= 1'b0;
      d_unsup_q <= 1'b0;
      d_arm_valid_q <= 1'b0;
      d_arm_xfer_q  <= 15'd0;
      d_arm_print_q <= 1'b0;
      d_arm_mode_q  <= 2'd0;
      d_arm_watch_q <= 15'd0;
      d_arm_cont_q  <= 15'd0;
      d_vec_valid_q <= 1'b0;
      d_vec_addr_q  <= 9'd0;
      d_service_q   <= 1'b0;
    end else begin
      case (state_q)
        W_IDLE: begin
          if (req_i) begin
            op_q  <= opcode_i;
            ea_q  <= ea_i;
            m14_q <= m14_i;
            a_q   <= a_i;
            r_q   <= r_i;
            d_a_q     <= 48'd0;
            d_a_we_q  <= 1'b0;
            d_r_q     <= 6'd0;
            d_r_we_q  <= 1'b0;
            d_halt_q  <= 1'b0;
            d_trap_q  <= 1'b0;
            d_unsup_q <= 1'b0;
            d_arm_valid_q <= 1'b0;
            d_arm_xfer_q  <= 15'd0;
            d_arm_print_q <= 1'b0;
            d_arm_mode_q  <= 2'd0;
            d_arm_watch_q <= 15'd0;
            d_arm_cont_q  <= 15'd0;
            d_vec_valid_q <= 1'b0;
            d_vec_addr_q  <= 9'd0;
            d_service_q   <= 1'b0;
            sel_q         <= SEL_NONE;

            // The supervisor boundary decides the route before any service
            // state is entered: guest vector, external service, or trap.
            if (disp_service) begin
              sel_q        <= select_for(opcode_i);
              d_service_q  <= 1'b1;
              if ((opcode_i >= C_S50 && opcode_i <= C_S56) ||
                  opcode_i == C_S57 || opcode_i == C_S64 ||
                  opcode_i == C_S70 || opcode_i == C_S71) begin
                state_q <= W_START;
              end else if (opcode_i == C_S67) begin
                state_q <= W_MEMREQ;
              end else if (opcode_i == C_S75 &&
                           (ea_i & 15'h7FFF) != 15'd0) begin
                state_q <= W_MEMREQ;
              end else if (opcode_i == C_S77) begin
                // Guest/supervisor MMIO service window (24-bit address is
                // latched by an earlier *77 MMIO_SET_ADDR call).
                state_q <= W_MMIO;
              end else begin
                state_q <= W_SYS;
              end
            end else if (disp_vector_valid) begin
              // Native profile, *20/*21, or a supervisor-boundary opcode:
              // enter the guest handler.  No hosted service is started.
              d_vec_valid_q <= 1'b1;
              d_vec_addr_q  <= disp_vector;
              state_q       <= W_DONE;
            end else begin
              // Hosted absent-service bit or an unknown opcode.  This is an
              // explicit trap, never a silent successful done or fallback.
              d_trap_q  <= 1'b1;
              d_unsup_q <= (opcode_i > C_S77);
              state_q   <= W_DONE;
            end
          end
        end

        W_START: begin
          state_q <= W_WAIT;
        end

        W_WAIT: begin
          if (svc_term) begin
            if (svc_trap_t || svc_unsup_t) begin
              d_a_q     <= 48'd0;
              d_a_we_q  <= 1'b0;
              d_r_q     <= 6'd0;
              d_r_we_q  <= 1'b0;
            end else begin
              d_a_q     <= svc_a;
              d_a_we_q  <= svc_a_we;
              // Hosted *57/*64/*70/*71 are logical-mode services; C# leaves
              // R_LOG in R while preserving NormDisable/RoundDisable/OvfDisable.
              // Keep math/system results as returned by their owner.
              if (op_q == C_S57 || op_q == C_S64 ||
                  op_q == C_S70 || op_q == C_S71) begin
                d_r_q    <= (r_q & 6'b100011) | 6'b000100;
                d_r_we_q <= 1'b1;
              end else begin
                d_r_q    <= svc_r;
                d_r_we_q <= svc_r_we;
              end
            end
            d_halt_q  <= svc_halt_t;
            d_trap_q  <= svc_trap_t | svc_unsup_t;
            d_unsup_q <= svc_unsup_t;
            state_q   <= W_DONE;
          end
        end

        W_SYS: begin
          // Default: successful no-op service completion.
          d_a_q     <= 48'd0;
          d_a_we_q  <= 1'b0;
          d_r_q     <= 6'd0;
          d_r_we_q  <= 1'b0;
          d_halt_q  <= 1'b0;
          d_trap_q  <= 1'b0;
          d_unsup_q <= 1'b0;

          case (op_q)
            C_S61: begin
              // C# HostedTerminalService.E61: non-077777 forms reset A.
              if ((ea_q & 15'h7FFF) == 15'h7FFF) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;  // plotter output is not ported
              end else begin
                d_a_q    <= 48'd0;
                d_a_we_q <= 1'b1;
              end
            end
            C_S63: begin
              if (s63_val[49:48] == 2'd1) begin
                d_a_q    <= s63_val[47:0];
                d_a_we_q <= 1'b1;
              end else if (s63_val[49:48] != 2'd2) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S65: begin
              if (s65_val[49:48] == 2'd1) begin
                d_a_q    <= s65_val[47:0];
                d_a_we_q <= 1'b1;
              end else if (s65_val[49:48] != 2'd2) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S72: begin
              // C# HostedSystemService.E72: subcommand 4 and >= 8 are no-ops.
              if (!((ea_q & 15'h7FFF) == 15'd4 ||
                    (ea_q & 15'h7FFF) >= 15'd8)) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S73: begin
              // C# ExtracodeHandler.E73: ITM/ASS no-op.
            end
            C_S76: begin
              // C# HostedSystemService.E76: 0, 1 and >= 10 are no-ops.
              if (!((ea_q & 15'h7FFF) == 15'd0 ||
                    (ea_q & 15'h7FFF) == 15'd1 ||
                    (ea_q & 15'h7FFF) >= 15'd10)) begin
                d_trap_q  <= 1'b1;
                d_unsup_q <= 1'b1;
              end
            end
            C_S75: begin
              // EA == 0: C# stores nothing when M14 is zero.  EA == 16 is the
              // arithmetic-intercept arm; the store itself already completed
              // in W_MEMREQ and intercept_set_o was raised there.  Every E75
              // form still ends with SetLogical(R).
              d_r_q    <= (r_q & 6'b100011) | 6'b000100;
              d_r_we_q <= 1'b1;
            end
            C_S60, C_S62, C_S66: begin
              // Reserved extracodes: explicit trap, never a silent success.
              d_trap_q <= 1'b1;
            end
            C_S74: begin
              d_halt_q <= 1'b1;
            end
            C_S67: begin
              // Unreachable (routes through W_MEMREQ); defensive trap.
              d_trap_q  <= 1'b1;
              d_unsup_q <= 1'b1;
            end
            default: begin
              // Includes *20/*21, which are CPU-owned vector boundaries, and
              // any unknown/reserved code.  Refuse explicitly.
              d_trap_q  <= 1'b1;
              d_unsup_q <= 1'b1;
            end
          endcase
          state_q <= W_DONE;
        end

        W_MEMREQ: begin
          if (mem_ready_i) begin
            d_halt_q  <= 1'b0;
            d_trap_q  <= 1'b0;
            d_unsup_q <= 1'b0;
            // *67/*75 both finish with C# SetLogical(R); A is not published
            // (E67 leaves A unchanged and *75 only stores it).
            d_a_q     <= 48'd0;
            d_a_we_q  <= 1'b0;
            d_r_q     <= (r_q & 6'b100011) | 6'b000100;
            d_r_we_q  <= 1'b1;
            d_arm_valid_q <= 1'b0;
            if (op_q == C_S67) begin
              // C# HostedSystemService.E67 word:
              //   [38:24]=xfer, [23]=printInfo, [21:20]=mode, [14:0]=watch.
              // The raw xfer is exported; besm6_core applies the
              // PreviousDebugAbort/cont fallback and arms the watchpoint.
              d_arm_xfer_q  <= mem_rdata_i[38:24];
              d_arm_print_q <= mem_rdata_i[23];
              d_arm_mode_q  <= mem_rdata_i[21:20];
              d_arm_watch_q <= mem_rdata_i[14:0];
              d_arm_cont_q  <= dbg_h_i ? (dbg_k_i + 15'd1) : dbg_k_i;
              if (mem_rdata_i[21:20] == 2'd3) begin
                // C# ProcessorDebugWatch rejects mode 3.
                d_trap_q <= 1'b1;
              end else begin
                d_arm_valid_q <= 1'b1;
              end
            end
            state_q  <= W_DONE;
          end
        end

        W_MMIO: begin
          // *77 subcommand dispatch.  Set-address completes locally; write and
          // read hold the bridge request until mmio_ready_i.  A bridge error
          // (unmapped address or bad width) is an explicit trap.
          d_a_q     <= 48'd0;
          d_a_we_q  <= 1'b0;
          d_halt_q  <= 1'b0;
          d_trap_q  <= 1'b0;
          d_unsup_q <= 1'b0;
          d_r_q     <= (r_q & 6'b100011) | 6'b000100;
          d_r_we_q  <= 1'b1;
          case (ea_q[3:0])
            MMIO_SET_ADDR: begin
              mmio_addr_q <= a_q[23:0];
              state_q     <= W_DONE;
            end
            MMIO_WRITE, MMIO_READ: begin
              if (mmio_ready_i) begin
                if (mmio_error_i) begin
                  // Unmapped MMIO or bridge width error: terminal trap.
                  d_trap_q  <= 1'b1;
                  d_a_we_q  <= 1'b0;
                  d_r_we_q  <= 1'b0;
                end else if (ea_q[3:0] == MMIO_READ) begin
                  d_a_q    <= mmio_rdata_i;
                  d_a_we_q <= 1'b1;
                end
                state_q <= W_DONE;
              end
            end
            default: begin
              // Reserved *77 subcommand: explicit unsupported trap.
              d_trap_q  <= 1'b1;
              d_unsup_q <= 1'b1;
              d_r_we_q  <= 1'b0;
              state_q   <= W_DONE;
            end
          endcase
        end

        W_DONE: begin
          // The CPU-side owner latches the arm fields in this cycle.
          d_arm_valid_q <= 1'b0;
          if (!req_i) begin
            state_q   <= W_IDLE;
            sel_q     <= SEL_NONE;
            d_a_we_q  <= 1'b0;
            d_r_we_q  <= 1'b0;
            d_halt_q  <= 1'b0;
            d_trap_q  <= 1'b0;
            d_unsup_q <= 1'b0;
            d_vec_valid_q <= 1'b0;
            d_vec_addr_q  <= 9'd0;
            d_service_q   <= 1'b0;
          end
        end

        default: state_q <= W_IDLE;
      endcase
    end
  end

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
`ifdef BESM6_EXTERNAL_SERVICES
  // Area/release config: math/print/media are external or absent.  The
  // dispatcher still classifies opcodes and traps; no service logic is
  // synthesized.  The default (no define) keeps the exact RTL services.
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
  assign media_valid_mask_o = '0;
  assign media_writable_mask_o = '0;
  assign media_findable_mask_o = '0;
  assign media_slot_owned_mask_o = '0;
  assign media_mem_rd_req_o = 1'b0;
  assign media_mem_rd_addr_o = '0;
  assign media_mem_wr_req_o = 1'b0;
  assign media_mem_wr_addr_o = '0;
  assign media_mem_wr_wdata_o = '0;
`else
  `ifdef BESM6_NO_HOSTED_MATH
    `define BESM6_INTERNAL_MATH_TIED_OFF
  `endif
  `ifdef BESM6_PRINT_ONLY
    `define BESM6_INTERNAL_MATH_TIED_OFF
  `endif
  `ifdef BESM6_MEDIA_ONLY
    `define BESM6_INTERNAL_MATH_TIED_OFF
  `endif

  `ifdef BESM6_INTERNAL_MATH_TIED_OFF
  // Board build: drop the 192-bit hosted math CORDIC (the alumacc/LUT
  // bottleneck); *50..*56 trap.  The fine-grained PRINT_ONLY/MEDIA_ONLY
  // options mean "only that service", so math is tied off there too.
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
  `else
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
  `endif
  `undef BESM6_INTERNAL_MATH_TIED_OFF

`ifdef BESM6_MEDIA_ONLY
  // Fine-grained build: media service only.  Print is tied off exactly like
  // BESM6_EXTERNAL_SERVICES does for all services, so *64 requests trap and no
  // print logic is synthesized.  print_finished_o stays high so the E71
  // terminal flush request is immediately acknowledged (nothing to flush).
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
`else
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
`endif  // BESM6_MEDIA_ONLY

`ifdef BESM6_PRINT_ONLY
  // Fine-grained build: print service only.  Media is tied off exactly like
  // BESM6_EXTERNAL_SERVICES does, so *57/*70/*71 trap and no media logic or
  // external media interface logic is synthesized.  The E71 print-flush request
  // is unused because the media service cannot run.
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
`else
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
`endif  // BESM6_PRINT_ONLY
`endif  // BESM6_EXTERNAL_SERVICES

endmodule

`endif  // BESM6_XC_WRAPPER_SV
