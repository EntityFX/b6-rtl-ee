// besm6_periph_bridge -- SoC peripheral/MMIO bridge skeleton.
//
// This block is the single system-bus slave for the non-memory part of the
// BESM-6 SoC.  It is deliberately a skeleton: it decodes MMIO windows, owns
// the resettable CSR registers, and forwards explicit peripheral requests.  It
// contains no CPU instance, no fetch/decode state and no host hook.
//
// ---------------------------------------------------------------------------
// How the CPU reaches this bridge (important ABI note)
// ---------------------------------------------------------------------------
// The BESM-6 CPU ISA has 15-bit data addresses (K/H + M + ApplyC produce a
// 15-bit word address).  A CPU load/store therefore cannot name a 24-bit MMIO
// address.  MMIO is reached through the service/extracode path:
//
//   CPU ext_req/opcode/ea/a  ->  service dispatcher (for example
//                                besm6_xc_wrapper and its *50..*56 /
//                                *57 / *64 / *70 / *71 selects)
//                            ->  a system-bus master transaction on this
//                                bridge's req/write/addr/wdata/be/size port,
//                                or a direct request-port select below.
//
// The bridge itself does NOT invent a 24-bit CPU load, does not decode CPU
// opcodes, and does not bypass the CPU's 15-bit address view.  The system bus
// master (service/DMA/dispatch engine) owns the 24-bit address and presents it
// here.  The CPU's ordinary 15-bit operand/fetch path remains on the memory
// controller, not on this bridge.
//
// ---------------------------------------------------------------------------
// System-bus slave protocol
// ---------------------------------------------------------------------------
//   * one outstanding transaction;
//   * the master asserts req with stable write/addr/wdata/be/size until it
//     observes ready_o (a one-cycle completion pulse);
//   * rdata_o/error_o are valid in the cycle ready_o is high;
//   * if req stays asserted after ready_o, the bridge does not accept it a
//     second time until req is dropped;
//   * CSR transactions complete in one clock.  A peripheral-window access
//     holds its request port until the selected block returns done_i.
//
// Addresses are 48-bit-word addresses, not byte addresses: one address step
// is one full word.  be_i selects byte lanes *inside* the 48-bit word:
//   be[0] = wdata[7:0] ... be[5] = wdata[47:40].
// size_i is a width/alignment hint checked against be_i:
//   0 = word (any non-zero be)
//   1 = half: be must be 6'b000111 (low 24 bits) or 6'b111000 (high 24 bits)
//   2 = byte: exactly one be bit set
//   3 = reserved -> explicit error
// A width/be mismatch, an unmapped address, or an unimplemented offset inside
// a decoded window completes with error_o high and rdata_o zero.  It is never
// a silent success.  Errors are also appended to the supervisor fault log.
//
// ---------------------------------------------------------------------------
// Narrow-CSR byte-lane contract (P1-1)
// ---------------------------------------------------------------------------
// A CSR with fewer than 48 implemented bits occupies wdata[WIDTH-1:0] and is
// merged field-by-field; merge48 is used only for full 48-bit fields:
//
//   CSR          width  implemented lanes  note
//   UART baud     16    be[1:0]
//   SUP_SVC_HI    32    be[3:0]             sup_service[79:48]
//   MMU entry     13    be[1:0]             top lane is partial; only
//                                           wdata[12:0] is merged
//
// A field byte takes wdata when its be bit is set and holds its old value
// otherwise.  A write that asserts no implemented lane, or that drives
// non-zero data above the implemented field, completes with error_o (fault
// code 2) and leaves the CSR unchanged instead of silently dropping the data.
// A full-word write of a value that already fits the field (all bits above the
// field zero) is accepted and the low field is merged, so existing software
// that writes a 48-bit word still works.
//
// ---------------------------------------------------------------------------
// MMIO map (base 0xFF0000, 24-bit word address)
// ---------------------------------------------------------------------------
// Window select is addr[11:8]; addr[23:12] must be 12'hFF0.
//
//   0x0  supervisor CSRs    0x00 ctrl {profile,privileged}
//                           0x01 service bitmap [47:0]
//                           0x02 service bitmap [79:48] in bits [31:0]
//                           0x03 fault index [1:0]
//                           0x04 fault log entry (RW)
//                           0x05 fault status {overflow,count,last_code}
//   0x1  IRQ CSRs           0x00 mask [7:0]
//                           0x01 pending [7:0] (write 1 clears a bit)
//                           0x02 vector base [8:0]
//                           0x03 acknowledge (write 1 pulses ack)
//                           0x04 status {valid,index}
//   0x2  MMU CSRs           0x00 page index [5:0]
//                           0x01 page entry [12:0] (RW through index)
//                           0x02 control {rom_en,bypass}
//                           0x03 ROM base page [5:0]
//                           0x04 ROM end page [5:0]
//                           0x05 status (reserved, reads zero)
//   0x3  timer              0x00 count [47:0] (RO)
//                           0x01 compare [47:0] (RW)
//                           0x02 control {ack,clear,enable} (clear/ack W1P)
//                           0x03 status {irq,match,enable}
//   0x4  UART               0x00 baud divider [15:0]
//                           0x01 TX data [7:0] (write starts busy)
//                           0x02 RX data [7:0] (read clears rx_valid)
//                           0x03 status {frame_error,rx_valid,tx_busy,tx_ready}
//                           0x04 control bit0 clear (self-clearing)
//   0x5  debug              0x00 ID constant
//                           0x01 control [47:0]
//                           0x02 status {error_count[15:0]}
//                           0x03 last accepted address [23:0]
//                           0x04 last peripheral select [3:0]
//   0x6,0x7                   reserved -> error
//   0x8  math peripheral request window (all offsets forwarded)
//   0x9  print peripheral request window
//   0xA  media peripheral request window
//   0xB  UART peripheral request window (low 8 address bits)
//   0xC  timer peripheral request window (low 8 address bits)
//   0xD..0xF                  reserved -> error
//
// Any other 24-bit address is unmapped and returns error_o.  The lower 32K
// word region used by the CPU/memory controller is outside this bridge.
//
// ---------------------------------------------------------------------------
// Peripheral request ports
// ---------------------------------------------------------------------------
// The math/print/media ports are 15-bit word-address ports (the natural
// memory interface of those services); the bridge drives their low 8 bits
// with the window offset zero-extended.  The UART/timer request ports are
// 8-bit register-offset ports.  Each is a simple held req / done handshake:
//   * req_o and the payload are stable until done_i;
//   * rdata_i is sampled when done_i is high;
//   * periph_sel_o names the selected port explicitly.
// These ports are independent of the CSR registers in windows 0x3/0x4: the
// CSR window owns the CPU-visible timer/UART control/status state, while the
// request windows are a generic path to the external timer/UART blocks.
//
// No host call or simulation system task is used.  All state is reset by rst
// and there is no memory preload; the module is synthesizable RTL.
`ifndef BESM6_PERIPH_BRIDGE_SV
`define BESM6_PERIPH_BRIDGE_SV

module besm6_periph_bridge #(
  // Service request windows are only decodable when the integrator actually
  // attaches that external port.  Leaving them unset makes 0x8/0x9/0xA an
  // explicit unmapped-window error instead of a request that never completes.
  parameter bit ATTACH_MATH  = 1'b0,
  parameter bit ATTACH_PRINT = 1'b0,
  parameter bit ATTACH_MEDIA = 1'b0
) (
  input  logic        clk,
  input  logic        rst,

  // System-bus slave (single outstanding).
  input  logic        req_i,
  input  logic        write_i,
  input  logic [23:0] addr_i,
  input  logic [47:0] wdata_i,
  input  logic [5:0]  be_i,
  input  logic [1:0]  size_i,
  output logic        ready_o,
  output logic [47:0] rdata_o,
  output logic        error_o,

  // Interrupt sources and CSR-visible interrupt result.
  input  logic [7:0]  irq_src_i,
  output logic        irq_o,
  output logic [8:0]  irq_vector_o,

  // UART receive-side model input; a received byte is latched into RX_DATA.
  input  logic        uart_rx_valid_i,
  input  logic [7:0]  uart_rx_data_i,

  // Math service peripheral request port.
  output logic        math_req_o,
  output logic        math_write_o,
  output logic [14:0] math_addr_o,
  output logic [47:0] math_wdata_o,
  input  logic        math_done_i,
  input  logic [47:0] math_rdata_i,

  // Print service peripheral request port.
  output logic        print_req_o,
  output logic        print_write_o,
  output logic [14:0] print_addr_o,
  output logic [47:0] print_wdata_o,
  input  logic        print_done_i,
  input  logic [47:0] print_rdata_i,

  // Media service peripheral request port.
  output logic        media_req_o,
  output logic        media_write_o,
  output logic [14:0] media_addr_o,
  output logic [47:0] media_wdata_o,
  input  logic        media_done_i,
  input  logic [47:0] media_rdata_i,

  // UART block peripheral request port.
  output logic        uart_req_o,
  output logic        uart_write_o,
  output logic [7:0]  uart_addr_o,
  output logic [47:0] uart_wdata_o,
  input  logic        uart_done_i,
  input  logic [47:0] uart_rdata_i,

  // Timer block peripheral request port.
  output logic        timer_req_o,
  output logic        timer_write_o,
  output logic [7:0]  timer_addr_o,
  output logic [47:0] timer_wdata_o,
  input  logic        timer_done_i,
  input  logic [47:0] timer_rdata_i,

  // Explicit decode observation.
  output logic [3:0]  periph_sel_o,
  output logic        periph_busy_o
);

  // Window select values.  The names are also visible on periph_sel_o.
  localparam logic [3:0] SEL_NONE   = 4'd0;
  localparam logic [3:0] SEL_SUP    = 4'd1;
  localparam logic [3:0] SEL_IRQ    = 4'd2;
  localparam logic [3:0] SEL_MMU    = 4'd3;
  localparam logic [3:0] SEL_TIM    = 4'd4;
  localparam logic [3:0] SEL_UART   = 4'd5;
  localparam logic [3:0] SEL_DBG    = 4'd6;
  localparam logic [3:0] SEL_MATH   = 4'd7;
  localparam logic [3:0] SEL_PRINT  = 4'd8;
  localparam logic [3:0] SEL_MEDIA  = 4'd9;
  localparam logic [3:0] SEL_UPORT  = 4'd10;
  localparam logic [3:0] SEL_TPORT  = 4'd11;

  // Supervisor window offsets.
  localparam logic [7:0] SUP_CTRL      = 8'h00;
  localparam logic [7:0] SUP_SVC_LO    = 8'h01;
  localparam logic [7:0] SUP_SVC_HI    = 8'h02;
  localparam logic [7:0] SUP_FAULT_IDX = 8'h03;
  localparam logic [7:0] SUP_FAULT_DAT = 8'h04;
  localparam logic [7:0] SUP_FAULT_STA = 8'h05;

  // IRQ window offsets.
  localparam logic [7:0] IRQ_MASK      = 8'h00;
  localparam logic [7:0] IRQ_PENDING   = 8'h01;
  localparam logic [7:0] IRQ_VEC_BASE  = 8'h02;
  localparam logic [7:0] IRQ_ACK       = 8'h03;
  localparam logic [7:0] IRQ_STATUS    = 8'h04;

  // MMU window offsets.
  localparam logic [7:0] MMU_INDEX     = 8'h00;
  localparam logic [7:0] MMU_ENTRY     = 8'h01;
  localparam logic [7:0] MMU_CTRL      = 8'h02;
  localparam logic [7:0] MMU_ROM_BASE  = 8'h03;
  localparam logic [7:0] MMU_ROM_END   = 8'h04;
  localparam logic [7:0] MMU_STATUS    = 8'h05;

  // Timer CSR window offsets.
  localparam logic [7:0] TIM_COUNT     = 8'h00;
  localparam logic [7:0] TIM_COMPARE   = 8'h01;
  localparam logic [7:0] TIM_CONTROL   = 8'h02;
  localparam logic [7:0] TIM_STATUS    = 8'h03;

  // UART CSR window offsets.
  localparam logic [7:0] UART_BAUD     = 8'h00;
  localparam logic [7:0] UART_TX       = 8'h01;
  localparam logic [7:0] UART_RX       = 8'h02;
  localparam logic [7:0] UART_STATUS   = 8'h03;
  localparam logic [7:0] UART_CONTROL  = 8'h04;

  // Debug window offsets.
  localparam logic [7:0] DBG_ID        = 8'h00;
  localparam logic [7:0] DBG_CTRL      = 8'h01;
  localparam logic [7:0] DBG_STATUS    = 8'h02;
  localparam logic [7:0] DBG_LAST_ADDR = 8'h03;
  localparam logic [7:0] DBG_LAST_SEL  = 8'h04;

  localparam logic [47:0] DEBUG_ID_VALUE = 48'hB6B6_0000_0001;

  // -------------------------------------------------------------------------
  // Pure lane/width helpers.
  // -------------------------------------------------------------------------
  `include "soc/besm6_periph_merge_functions.svh"

  `include "soc/besm6_periph_decode.svh"
  `include "soc/besm6_periph_bus.svh"
  `include "soc/besm6_periph_requests.svh"
  `include "soc/besm6_periph_timer.svh"
  `include "soc/besm6_periph_uart.svh"
  `include "soc/besm6_periph_irq.svh"
  `include "soc/besm6_periph_fsm.svh"
endmodule

`endif  // BESM6_PERIPH_BRIDGE_SV
