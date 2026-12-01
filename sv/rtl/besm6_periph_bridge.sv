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

module besm6_periph_bridge (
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
  function automatic logic [47:0] lane_mask(input logic [5:0] be);
    lane_mask = {
      be[5] ? 8'hFF : 8'h00,
      be[4] ? 8'hFF : 8'h00,
      be[3] ? 8'hFF : 8'h00,
      be[2] ? 8'hFF : 8'h00,
      be[1] ? 8'hFF : 8'h00,
      be[0] ? 8'hFF : 8'h00
    };
  endfunction

  function automatic logic [47:0] merge48(
      input logic [47:0] old_v,
      input logic [47:0] new_v,
      input logic [5:0]  be);
    merge48 = {
      be[5] ? new_v[47:40] : old_v[47:40],
      be[4] ? new_v[39:32] : old_v[39:32],
      be[3] ? new_v[31:24] : old_v[31:24],
      be[2] ? new_v[23:16] : old_v[23:16],
      be[1] ? new_v[15:8]  : old_v[15:8],
      be[0] ? new_v[7:0]   : old_v[7:0]
    };
  endfunction

  function automatic logic width_ok(input logic [1:0] size, input logic [5:0] be);
    case (size)
      2'd0: width_ok = (be != 6'd0);                 // word, any lanes
      2'd1: width_ok = (be == 6'b000111) ||          // low 24 bits
                       (be == 6'b111000);            // high 24 bits
      2'd2: width_ok = (be == 6'b000001) ||          // exactly one byte
                       (be == 6'b000010) ||
                       (be == 6'b000100) ||
                       (be == 6'b001000) ||
                       (be == 6'b010000) ||
                       (be == 6'b100000);
      default: width_ok = 1'b0;                      // reserved size
    endcase
  endfunction

  function automatic logic [47:0] fault_entry(
      input logic [3:0]  code,
      input logic [23:0] address,
      input logic [7:0]  seq);
    // [47:44] reserved zero, [43:40] code, [39:16] address,
    // [15:8] reserved zero, [7:0] sequence.
    fault_entry = {4'b0000, code, address, 8'h00, seq};
  endfunction

  // -------------------------------------------------------------------------
  // Decode (combinational) and CSR read mux.
  // -------------------------------------------------------------------------
  logic [3:0]  win_c;
  logic [7:0]  off_c;
  logic        mmio_hit_c;
  logic        hit_c;
  logic        is_periph_c;
  logic [3:0]  sel_c;
  logic [47:0] csr_rdata_c;

  assign win_c = addr_i[11:8];
  assign off_c = addr_i[7:0];
  assign mmio_hit_c = (addr_i[23:12] == 12'hFF0);
  assign is_periph_c = (sel_c >= SEL_MATH) && (sel_c <= SEL_TPORT);

  // Timer/UART live values used by the read mux.
  logic        timer_match_c;
  logic [47:0] timer_count_q;
  logic [47:0] timer_compare_q;
  logic        timer_enable_q;
  logic        timer_irq_q;
  logic [15:0] uart_baud_q;
  logic [7:0]  uart_tx_q;
  logic [7:0]  uart_rx_q;
  logic        uart_tx_busy_q;
  logic [15:0] uart_tx_cnt_q;
  logic        uart_rx_valid_q;
  logic        uart_frame_error_q;

  assign timer_match_c = (timer_count_q == timer_compare_q);

  // Supervisor/fault/IRQ/MMU/debug state.
  logic        sup_priv_q;
  logic        sup_profile_q;
  logic [79:0] sup_service_q;
  logic [47:0] sup_service_lo_c;
  logic [31:0] sup_service_hi_c;
  assign sup_service_lo_c = sup_service_q[47:0];
  assign sup_service_hi_c = sup_service_q[79:48];
  logic [1:0]  fault_index_q;
  logic [47:0] fault_log_q [0:3];
  logic [2:0]  fault_count_q;
  logic        fault_ovf_q;
  logic [3:0]  fault_last_code_q;
  logic [7:0]  fault_seq_q;
  logic [1:0]  fault_wr_q;

  logic [7:0]  irq_mask_q;
  logic [7:0]  irq_pending_q;
  logic [8:0]  irq_vector_base_q;
  logic [7:0]  irq_prev_q;

  logic [5:0]  mmu_index_q;
  logic [12:0] mmu_page_q [0:63];
  logic        mmu_bypass_q;
  logic        mmu_rom_en_q;
  logic [5:0]  mmu_rom_base_q;
  logic [5:0]  mmu_rom_end_q;

  logic [47:0] debug_ctrl_q;
  logic [23:0] last_addr_q;
  logic [3:0]  last_sel_q;
  logic [15:0] error_count_q;

  // IRQ priority/visible view.
  logic [7:0]  irq_visible_c;
  logic [2:0]  irq_index_c;
  logic        irq_valid_c;

  always_comb begin
    irq_visible_c = irq_pending_q & irq_mask_q;
    irq_index_c   = 3'd0;
    irq_valid_c   = 1'b0;
    // Ascending order leaves the highest asserted index selected.
    for (int i = 0; i < 8; i = i + 1) begin
      if (irq_visible_c[i]) begin
        irq_index_c = i[2:0];
        irq_valid_c = 1'b1;
      end
    end
  end

  assign irq_o = irq_valid_c;
  assign irq_vector_o = irq_valid_c ? (irq_vector_base_q + {6'd0, irq_index_c})
                                    : irq_vector_base_q;

  always_comb begin
    hit_c      = 1'b0;
    sel_c      = SEL_NONE;
    csr_rdata_c = 48'd0;

    if (mmio_hit_c) begin
      case (win_c)
        4'h0: begin
          sel_c = SEL_SUP;
          case (off_c)
            SUP_CTRL: begin
              hit_c = 1'b1;
              csr_rdata_c = {46'b0, sup_profile_q, sup_priv_q};
            end
            SUP_SVC_LO: begin
              hit_c = 1'b1;
              csr_rdata_c = sup_service_lo_c;
            end
            SUP_SVC_HI: begin
              hit_c = 1'b1;
              csr_rdata_c = {16'b0, sup_service_hi_c};
            end
            SUP_FAULT_IDX: begin
              hit_c = 1'b1;
              csr_rdata_c = {46'b0, fault_index_q};
            end
            SUP_FAULT_DAT: begin
              hit_c = 1'b1;
              csr_rdata_c = fault_log_q[fault_index_q];
            end
            SUP_FAULT_STA: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, fault_ovf_q, fault_count_q,
                             fault_last_code_q};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h1: begin
          sel_c = SEL_IRQ;
          case (off_c)
            IRQ_MASK: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, irq_mask_q};
            end
            IRQ_PENDING: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, irq_pending_q};
            end
            IRQ_VEC_BASE: begin
              hit_c = 1'b1;
              csr_rdata_c = {39'b0, irq_vector_base_q};
            end
            IRQ_ACK: begin
              hit_c = 1'b1;
              csr_rdata_c = 48'd0;
            end
            IRQ_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, irq_valid_c, irq_index_c, 4'b0};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h2: begin
          sel_c = SEL_MMU;
          case (off_c)
            MMU_INDEX: begin
              hit_c = 1'b1;
              csr_rdata_c = {42'b0, mmu_index_q};
            end
            MMU_ENTRY: begin
              hit_c = 1'b1;
              csr_rdata_c = {35'b0, mmu_page_q[mmu_index_q]};
            end
            MMU_CTRL: begin
              hit_c = 1'b1;
              csr_rdata_c = {46'b0, mmu_rom_en_q, mmu_bypass_q};
            end
            MMU_ROM_BASE: begin
              hit_c = 1'b1;
              csr_rdata_c = {42'b0, mmu_rom_base_q};
            end
            MMU_ROM_END: begin
              hit_c = 1'b1;
              csr_rdata_c = {42'b0, mmu_rom_end_q};
            end
            MMU_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = 48'd0;
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h3: begin
          sel_c = SEL_TIM;
          case (off_c)
            TIM_COUNT: begin
              hit_c = 1'b1;
              csr_rdata_c = timer_count_q;
            end
            TIM_COMPARE: begin
              hit_c = 1'b1;
              csr_rdata_c = timer_compare_q;
            end
            TIM_CONTROL: begin
              hit_c = 1'b1;
              csr_rdata_c = {47'b0, timer_enable_q};
            end
            TIM_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {45'b0, timer_irq_q, timer_match_c,
                             timer_enable_q};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h4: begin
          sel_c = SEL_UART;
          case (off_c)
            UART_BAUD: begin
              hit_c = 1'b1;
              csr_rdata_c = {32'b0, uart_baud_q};
            end
            UART_TX: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, uart_tx_q};
            end
            UART_RX: begin
              hit_c = 1'b1;
              csr_rdata_c = {40'b0, uart_rx_q};
            end
            UART_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {44'b0, uart_frame_error_q, uart_rx_valid_q,
                             uart_tx_busy_q, !uart_tx_busy_q};
            end
            UART_CONTROL: begin
              hit_c = 1'b1;
              csr_rdata_c = 48'd0;
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h5: begin
          sel_c = SEL_DBG;
          case (off_c)
            DBG_ID: begin
              hit_c = 1'b1;
              csr_rdata_c = DEBUG_ID_VALUE;
            end
            DBG_CTRL: begin
              hit_c = 1'b1;
              csr_rdata_c = debug_ctrl_q;
            end
            DBG_STATUS: begin
              hit_c = 1'b1;
              csr_rdata_c = {32'b0, error_count_q};
            end
            DBG_LAST_ADDR: begin
              hit_c = 1'b1;
              csr_rdata_c = {24'b0, last_addr_q};
            end
            DBG_LAST_SEL: begin
              hit_c = 1'b1;
              csr_rdata_c = {44'b0, last_sel_q};
            end
            default: hit_c = 1'b0;
          endcase
        end

        4'h8: begin
          sel_c = SEL_MATH;
          hit_c = 1'b1;  // every offset in the window is forwarded
        end
        4'h9: begin
          sel_c = SEL_PRINT;
          hit_c = 1'b1;
        end
        4'hA: begin
          sel_c = SEL_MEDIA;
          hit_c = 1'b1;
        end
        4'hB: begin
          sel_c = SEL_UPORT;
          hit_c = 1'b1;
        end
        4'hC: begin
          sel_c = SEL_TPORT;
          hit_c = 1'b1;
        end
        default: begin
          sel_c = SEL_NONE;
          hit_c = 1'b0;
        end
      endcase
    end
  end

  // -------------------------------------------------------------------------
  // Bus-side state and control pulses.
  // -------------------------------------------------------------------------
  logic        busy_q;
  logic        req_done_q;
  logic [3:0]  periph_sel_q;
  logic        q_write_q;
  logic [23:0] q_addr_q;
  logic [47:0] q_wdata_q;
  logic [5:0]  q_be_q;
  logic [1:0]  q_size_q;
  logic [47:0] q_rd_mask_q;

  logic        width_ok_c;
  logic [47:0] wr_mask_c;
  logic        csr_field_err_c;
  logic        csr_we_c;
  logic        csr_re_c;
  logic        periph_done_c;
  logic [47:0] periph_rdata_c;

  assign width_ok_c = width_ok(size_i, be_i);
  assign wr_mask_c  = lane_mask(be_i);

  // Narrow-CSR byte-lane enforcement (see the header contract).  Reject a
  // write that selects no implemented byte lane, or that drives non-zero data
  // above the implemented field; never let such a write report success while
  // dropping the active lane data.  Zeros above the field are benign so a
  // full-word write of a fitting value keeps working.
  always_comb begin
    csr_field_err_c = 1'b0;
    if (hit_c && !is_periph_c && write_i) begin
      case (sel_c)
        SEL_UART: if (off_c == UART_BAUD)
          csr_field_err_c = !(|be_i[1:0]) ||
                            (|(wdata_i & 48'hFFFF_FFFF_0000));
        SEL_SUP: if (off_c == SUP_SVC_HI)
          csr_field_err_c = !(|be_i[3:0]) ||
                            (|(wdata_i & 48'hFFFF_0000_0000));
        SEL_MMU: if (off_c == MMU_ENTRY)
          csr_field_err_c = !(|be_i[1:0]) ||
                            (|(wdata_i & 48'hFFFF_FFFF_E000));
        default: csr_field_err_c = 1'b0;
      endcase
    end
  end

  assign csr_we_c = req_i && !busy_q && !req_done_q && hit_c &&
                    width_ok_c && write_i && !is_periph_c &&
                    !csr_field_err_c;
  assign csr_re_c = req_i && !busy_q && !req_done_q && hit_c &&
                    width_ok_c && !write_i && !is_periph_c;

  // Peripheral completion multiplexer (explicit select).
  always_comb begin
    periph_done_c  = 1'b0;
    periph_rdata_c = 48'd0;
    case (periph_sel_q)
      SEL_MATH: begin
        periph_done_c  = math_done_i;
        periph_rdata_c = math_rdata_i;
      end
      SEL_PRINT: begin
        periph_done_c  = print_done_i;
        periph_rdata_c = print_rdata_i;
      end
      SEL_MEDIA: begin
        periph_done_c  = media_done_i;
        periph_rdata_c = media_rdata_i;
      end
      SEL_UPORT: begin
        periph_done_c  = uart_done_i;
        periph_rdata_c = uart_rdata_i;
      end
      SEL_TPORT: begin
        periph_done_c  = timer_done_i;
        periph_rdata_c = timer_rdata_i;
      end
      default: begin
        periph_done_c  = 1'b0;
        periph_rdata_c = 48'd0;
      end
    endcase
  end

  // -------------------------------------------------------------------------
  // Peripheral request outputs.  The selected payload is held for the whole
  // transaction because q_* is only reloaded at start.
  // -------------------------------------------------------------------------
  logic        math_sel_c;
  logic        print_sel_c;
  logic        media_sel_c;
  logic        uport_sel_c;
  logic        tport_sel_c;

  assign math_sel_c  = busy_q && (periph_sel_q == SEL_MATH);
  assign print_sel_c = busy_q && (periph_sel_q == SEL_PRINT);
  assign media_sel_c = busy_q && (periph_sel_q == SEL_MEDIA);
  assign uport_sel_c = busy_q && (periph_sel_q == SEL_UPORT);
  assign tport_sel_c = busy_q && (periph_sel_q == SEL_TPORT);

  assign math_req_o   = math_sel_c;
  assign math_write_o = math_sel_c && q_write_q;
  assign math_addr_o  = {7'b0000000, q_addr_q[7:0]};
  assign math_wdata_o = q_wdata_q;

  assign print_req_o   = print_sel_c;
  assign print_write_o = print_sel_c && q_write_q;
  assign print_addr_o  = {7'b0000000, q_addr_q[7:0]};
  assign print_wdata_o = q_wdata_q;

  assign media_req_o   = media_sel_c;
  assign media_write_o = media_sel_c && q_write_q;
  assign media_addr_o  = {7'b0000000, q_addr_q[7:0]};
  assign media_wdata_o = q_wdata_q;

  assign uart_req_o   = uport_sel_c;
  assign uart_write_o = uport_sel_c && q_write_q;
  assign uart_addr_o  = q_addr_q[7:0];
  assign uart_wdata_o = q_wdata_q;

  assign timer_req_o   = tport_sel_c;
  assign timer_write_o = tport_sel_c && q_write_q;
  assign timer_addr_o  = q_addr_q[7:0];
  assign timer_wdata_o = q_wdata_q;

  assign periph_sel_o  = periph_sel_q;
  assign periph_busy_o = busy_q && is_periph_c;

  // -------------------------------------------------------------------------
  // Timer CSR block.  Free-running 48-bit count with compare match and a
  // sticky IRQ.  clear/ack are write-one-pulse command bits.
  // -------------------------------------------------------------------------
  logic timer_cmp_we_c;
  logic timer_enable_we_c;
  logic timer_enable_val_c;
  logic timer_clear_c;
  logic timer_ack_c;
  logic timer_match_d_q;

  assign timer_cmp_we_c = csr_we_c && (sel_c == SEL_TIM) &&
                          (off_c == TIM_COMPARE);
  assign timer_enable_we_c = csr_we_c && (sel_c == SEL_TIM) &&
                             (off_c == TIM_CONTROL) && be_i[0];
  assign timer_enable_val_c = wdata_i[0];
  assign timer_clear_c = csr_we_c && (sel_c == SEL_TIM) &&
                         (off_c == TIM_CONTROL) && be_i[0] && wdata_i[1];
  assign timer_ack_c = csr_we_c && (sel_c == SEL_TIM) &&
                       (off_c == TIM_CONTROL) && be_i[0] && wdata_i[2];

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      timer_count_q   <= 48'd0;
      timer_compare_q <= 48'hFFFF_FFFF_FFFF;
      timer_enable_q  <= 1'b0;
      timer_irq_q     <= 1'b0;
      timer_match_d_q <= 1'b0;
    end else begin
      if (timer_enable_we_c)
        timer_enable_q <= timer_enable_val_c;

      if (timer_clear_c) begin
        timer_count_q   <= 48'd0;
        timer_irq_q     <= 1'b0;
        timer_match_d_q <= 1'b0;
      end else begin
        if (timer_enable_q)
          timer_count_q <= timer_count_q + 48'd1;

        if (timer_cmp_we_c)
          timer_compare_q <= merge48(timer_compare_q, wdata_i, be_i);

        timer_match_d_q <= timer_enable_q && timer_match_c;

        if (timer_ack_c)
          timer_irq_q <= 1'b0;
        else if (timer_enable_q && timer_match_c && !timer_match_d_q)
          timer_irq_q <= 1'b1;
      end
    end
  end

  // -------------------------------------------------------------------------
  // UART CSR block.  This is a register/status model; serial framing belongs
  // to the external UART block reached through the UART request window.
  // -------------------------------------------------------------------------
  logic uart_baud_we_c;
  logic uart_tx_we_c;
  logic uart_ctrl_we_c;
  logic uart_ctrl_clear_c;
  logic uart_rx_read_c;

  // Lane validity is enforced by csr_field_err_c; either of the two
  // implemented lanes may update the 16-bit divider.
  assign uart_baud_we_c = csr_we_c && (sel_c == SEL_UART) &&
                          (off_c == UART_BAUD);
  assign uart_tx_we_c = csr_we_c && (sel_c == SEL_UART) &&
                        (off_c == UART_TX) && be_i[0];
  assign uart_ctrl_we_c = csr_we_c && (sel_c == SEL_UART) &&
                          (off_c == UART_CONTROL) && be_i[0];
  assign uart_ctrl_clear_c = uart_ctrl_we_c && wdata_i[0];
  assign uart_rx_read_c = csr_re_c && (sel_c == SEL_UART) &&
                          (off_c == UART_RX);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      uart_baud_q        <= 16'd0;
      uart_tx_q          <= 8'd0;
      uart_rx_q          <= 8'd0;
      uart_tx_busy_q     <= 1'b0;
      uart_tx_cnt_q      <= 16'd0;
      uart_rx_valid_q    <= 1'b0;
      uart_frame_error_q <= 1'b0;
    end else begin
      if (uart_ctrl_clear_c) begin
        uart_tx_busy_q     <= 1'b0;
        uart_tx_cnt_q      <= 16'd0;
        uart_rx_q          <= 8'd0;
        uart_rx_valid_q    <= 1'b0;
        uart_frame_error_q <= 1'b0;
      end else begin
        if (uart_baud_we_c)
          // 16-bit field: field-specific merge of implemented lanes 0 and 1.
          uart_baud_q <= {
            be_i[1] ? wdata_i[15:8] : uart_baud_q[15:8],
            be_i[0] ? wdata_i[7:0]  : uart_baud_q[7:0]
          };

        if (uart_tx_we_c) begin
          uart_tx_q      <= wdata_i[7:0];
          uart_tx_busy_q <= 1'b1;
          // Keep a useful busy window even for a tiny programmed divider.
          uart_tx_cnt_q  <= (uart_baud_q > 16'd8) ? uart_baud_q : 16'd8;
        end else if (uart_tx_busy_q) begin
          if (uart_tx_cnt_q == 16'd0)
            uart_tx_busy_q <= 1'b0;
          else
            uart_tx_cnt_q <= uart_tx_cnt_q - 16'd1;
        end

        if (uart_rx_valid_i) begin
          uart_rx_q       <= uart_rx_data_i;
          uart_rx_valid_q <= 1'b1;
        end
        if (uart_rx_read_c)
          uart_rx_valid_q <= 1'b0;
      end
    end
  end

  // -------------------------------------------------------------------------
  // IRQ pending block.  A rising edge latches pending even while masked.
  // Acknowledge clears the highest visible pending bit; a pending-register
  // write-one clears selected bits.  A new edge in the same cycle wins.
  // -------------------------------------------------------------------------
  logic       irq_ack_c;
  logic [7:0] irq_w1c_c;
  logic [7:0] irq_clear_c;

  assign irq_ack_c = csr_we_c && (sel_c == SEL_IRQ) &&
                     (off_c == IRQ_ACK) && be_i[0] && wdata_i[0];
  assign irq_w1c_c = (csr_we_c && (sel_c == SEL_IRQ) &&
                      (off_c == IRQ_PENDING) && be_i[0]) ? wdata_i[7:0]
                                                         : 8'd0;
  assign irq_clear_c = irq_w1c_c |
                       (irq_ack_c ? (8'b0000_0001 << irq_index_c) : 8'd0);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      irq_prev_q    <= 8'd0;
      irq_pending_q <= 8'd0;
    end else begin
      irq_prev_q    <= irq_src_i;
      irq_pending_q <= (irq_pending_q & ~irq_clear_c) |
                       (irq_src_i & ~irq_prev_q);
    end
  end

  // -------------------------------------------------------------------------
  // Main bus FSM, supervisor/IRQ/MMU/debug CSRs and fault logging.
  // -------------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      ready_o        <= 1'b0;
      rdata_o        <= 48'd0;
      error_o        <= 1'b0;
      busy_q         <= 1'b0;
      req_done_q     <= 1'b0;
      periph_sel_q   <= SEL_NONE;
      q_write_q      <= 1'b0;
      q_addr_q       <= 24'd0;
      q_wdata_q      <= 48'd0;
      q_be_q         <= 6'd0;
      q_size_q       <= 2'd0;
      q_rd_mask_q    <= 48'd0;

      sup_priv_q     <= 1'b0;
      sup_profile_q  <= 1'b0;
      sup_service_q  <= 80'd0;

      fault_index_q  <= 2'd0;
      fault_count_q  <= 3'd0;
      fault_ovf_q    <= 1'b0;
      fault_last_code_q <= 4'd0;
      fault_seq_q    <= 8'd0;
      fault_wr_q     <= 2'd0;
      for (int i = 0; i < 4; i = i + 1)
        fault_log_q[i] <= 48'd0;

      irq_mask_q        <= 8'd0;
      irq_vector_base_q <= 9'd0;

      mmu_index_q    <= 6'd0;
      mmu_bypass_q   <= 1'b0;
      mmu_rom_en_q   <= 1'b0;
      mmu_rom_base_q <= 6'd0;
      mmu_rom_end_q  <= 6'd0;
      for (int i = 0; i < 64; i = i + 1)
        mmu_page_q[i] <= 13'd0;

      debug_ctrl_q <= 48'd0;
      last_addr_q  <= 24'd0;
      last_sel_q   <= SEL_NONE;
      error_count_q <= 16'd0;
    end else begin
      // Completion pulses are one cycle wide.
      ready_o <= 1'b0;
      error_o <= 1'b0;

      if (!req_i)
        req_done_q <= 1'b0;

      // Observation of the most recent accepted address/select.
      if (req_i && !busy_q && !req_done_q) begin
        last_addr_q <= addr_i;
        last_sel_q  <= sel_c;
      end

      if (busy_q) begin
        if (periph_done_c) begin
          ready_o    <= 1'b1;
          error_o    <= 1'b0;
          rdata_o    <= q_write_q ? 48'd0 : (periph_rdata_c & q_rd_mask_q);
          busy_q     <= 1'b0;
          req_done_q <= 1'b1;
        end
      end else if (req_i && !req_done_q) begin
        if (!hit_c || !width_ok_c || csr_field_err_c) begin
          // Explicit unmapped / bad-width / out-of-field-lane error.
          ready_o     <= 1'b1;
          error_o     <= 1'b1;
          rdata_o     <= 48'd0;
          req_done_q  <= 1'b1;
          error_count_q <= error_count_q + 16'd1;
          fault_log_q[fault_wr_q] <= fault_entry(
              !hit_c ? 4'd1 : 4'd2, addr_i, fault_seq_q);
          fault_last_code_q <= !hit_c ? 4'd1 : 4'd2;
          fault_seq_q  <= fault_seq_q + 8'd1;
          fault_wr_q   <= fault_wr_q + 2'd1;
          if (fault_count_q != 3'd4)
            fault_count_q <= fault_count_q + 3'd1;
          else
            fault_ovf_q <= 1'b1;
        end else if (is_periph_c) begin
          // Hold one peripheral request until its done_i.
          busy_q       <= 1'b1;
          periph_sel_q <= sel_c;
          q_write_q    <= write_i;
          q_addr_q     <= addr_i;
          q_wdata_q    <= wdata_i;
          q_be_q       <= be_i;
          q_size_q     <= size_i;
          q_rd_mask_q  <= wr_mask_c;
        end else begin
          // CSR access completes in this cycle.
          ready_o    <= 1'b1;
          error_o    <= 1'b0;
          rdata_o    <= write_i ? 48'd0 : (csr_rdata_c & wr_mask_c);
          req_done_q <= 1'b1;
        end
      end

      // CSR writes (the read mux above returns the pre-write value).
      if (csr_we_c) begin
        case (sel_c)
          SEL_SUP: begin
            case (off_c)
              SUP_CTRL: begin
                if (be_i[0]) begin
                  sup_priv_q    <= wdata_i[0];
                  sup_profile_q <= wdata_i[1];
                end
              end
              SUP_SVC_LO: begin
                sup_service_q[47:0] <= merge48(sup_service_q[47:0],
                                               wdata_i, be_i);
              end
              SUP_SVC_HI: begin
                // 32-bit field [79:48]: field-specific merge of lanes 0..3.
                sup_service_q[79:48] <= {
                  be_i[3] ? wdata_i[31:24] : sup_service_q[79:72],
                  be_i[2] ? wdata_i[23:16] : sup_service_q[71:64],
                  be_i[1] ? wdata_i[15:8]  : sup_service_q[63:56],
                  be_i[0] ? wdata_i[7:0]   : sup_service_q[55:48]
                };
              end
              SUP_FAULT_IDX: begin
                if (be_i[0])
                  fault_index_q <= wdata_i[1:0];
              end
              SUP_FAULT_DAT: begin
                fault_log_q[fault_index_q] <=
                    merge48(fault_log_q[fault_index_q], wdata_i, be_i);
                if (fault_count_q < ({1'b0, fault_index_q} + 3'd1))
                  fault_count_q <= {1'b0, fault_index_q} + 3'd1;
                if (be_i[5])
                  fault_last_code_q <= wdata_i[43:40];
              end
              default: ; // read-only/status
            endcase
          end

          SEL_IRQ: begin
            case (off_c)
              IRQ_MASK: begin
                if (be_i[0])
                  irq_mask_q <= wdata_i[7:0];
              end
              IRQ_VEC_BASE: begin
                if (be_i[0])
                  irq_vector_base_q <= wdata_i[8:0];
              end
              default: ; // pending/ack handled in the IRQ block
            endcase
          end

          SEL_MMU: begin
            case (off_c)
              MMU_INDEX: begin
                if (be_i[0])
                  mmu_index_q <= wdata_i[5:0];
              end
              MMU_ENTRY: begin
                if (be_i[0] || be_i[1])
                  // 13-bit field: only wdata[12:0] is merged.  Lane 1 is
                  // partial; non-zero wdata[15:13] was already rejected above.
                  mmu_page_q[mmu_index_q] <= {
                    be_i[1] ? wdata_i[12:8] : mmu_page_q[mmu_index_q][12:8],
                    be_i[0] ? wdata_i[7:0]  : mmu_page_q[mmu_index_q][7:0]
                  };
              end
              MMU_CTRL: begin
                if (be_i[0]) begin
                  mmu_bypass_q <= wdata_i[0];
                  mmu_rom_en_q <= wdata_i[1];
                end
              end
              MMU_ROM_BASE: begin
                if (be_i[0])
                  mmu_rom_base_q <= wdata_i[5:0];
              end
              MMU_ROM_END: begin
                if (be_i[0])
                  mmu_rom_end_q <= wdata_i[5:0];
              end
              default: ; // status/reserved
            endcase
          end

          SEL_DBG: begin
            if (off_c == DBG_CTRL)
              debug_ctrl_q <= merge48(debug_ctrl_q, wdata_i, be_i);
          end

          default: ; // timer/UART writes live in their own blocks
        endcase
      end
    end
  end

endmodule

`endif  // BESM6_PERIPH_BRIDGE_SV
