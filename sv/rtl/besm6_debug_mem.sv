// besm6_debug_mem -- SoC-side debug-memory scan engine for the MEMORY page.
//
// The engine owns a word-address window and walks it through a read-only debug
// port on the main memory.  It never issues writes and it is not connected to
// the CPU memory port; the memory backend supplies a separate registered read
// port (see besm6_mem_bsram).  Normal CPU traffic is therefore untouched.
//
// Each scan emits an ordered stream into a small CDC word FIFO:
//
//   HEADER  {kind=1, bank, 31'd0, base[16:0]}
//   DATA x N{k=0, bank, rdata[47:0]}
//   COMMIT  {kind=2, bank, 48'd0}
//
// The pixel side writes DATA into the inactive bank of a 2 x N pixel-clock
// RAM, latches the base from HEADER and switches the displayed bank only on
// COMMIT.  A partial/aborted scan can never become visible.
//
// Controls (documented in docs/menu-ui-design.md §9), active only while the
// DEBUG page is in the MEMORY sub-view (page 2, mem_view_i=1):
//   nav up/down        base -=/+= WPR words (one displayed row)
//   nav pgup/pgdn      base -=/+= N words (one window)
//   nav home           base = 0
//   key P / E / N      jump to PC / EA / the selected M register
//   key N              also advances the selected register through the
//                      decimal sequence M1..M15 (M0 is the constant zero)
//   key R              refresh the current window
// A slow background refresh keeps the page live while the CPU writes memory.
`ifndef BESM6_DEBUG_MEM_SV
`define BESM6_DEBUG_MEM_SV

module besm6_debug_mem #(
  parameter int WORDS     = 32768,
  parameter int ADDR_W    = 15,
  parameter int WPR       = 3,    // words per displayed row (grouped octal)
  parameter int ROWS      = 16,   // displayed data rows
  parameter int VIS_WORDS = WPR * ROWS,
  parameter int AW        = 17   // width of the exposed window address
) (
  input  logic              clk,
  input  logic              rst,

  input  logic              active_i,
  input  logic              nav_valid_i,
  input  logic [2:0]        nav_i,
  input  logic              key_valid_i,
  input  logic [7:0]        key_i,

  input  logic [14:0]       pc_i,
  input  logic [14:0]       ea_i,
  input  logic [224:0]      m_i,

  // Idle-cycle main-memory debug port (req/ack; word valid on ack).
  output logic              mem_req_o,
  output logic [AW-1:0]     mem_addr_o,
  input  logic              mem_ack_i,
  input  logic [47:0]       mem_rdata_i,

  // Snapshot stream to the CDC word FIFO.
  output logic              fifo_we_o,
  output logic [50:0]       fifo_data_o,  // {kind[1:0], bank, data[47:0]}
  input  logic              fifo_full_i,

  output logic              busy_o,
  output logic [3:0]        m_sel_o
);

  localparam logic [1:0] K_DATA = 2'd0;
  localparam logic [1:0] K_HDR  = 2'd1;
  localparam logic [1:0] K_CMT  = 2'd2;

  localparam logic [2:0] NAV_UP    = 3'd1;
  localparam logic [2:0] NAV_DOWN  = 3'd2;
  localparam logic [2:0] NAV_PGUP  = 3'd3;
  localparam logic [2:0] NAV_PGDN  = 3'd4;
  localparam logic [2:0] NAV_HOME  = 3'd5;

  localparam logic [2:0] ST_IDLE   = 3'd0;
  localparam logic [2:0] ST_HDR    = 3'd1;
  localparam logic [2:0] ST_READ   = 3'd2;
  localparam logic [2:0] ST_COMMIT = 3'd3;

  logic [2:0]  state_q;
  logic [AW-1:0] base_q;        // latest requested window base
  logic [AW-1:0] scan_base_q;   // base latched for the active scan
  logic [6:0]  scan_idx_q;
  logic        req_q;           // a read request is in flight
  logic        hold_valid_q;    // acked word waiting for FIFO space
  logic [47:0] hold_data_q;
  logic        pending_q;
  logic        bank_q;
  logic [3:0]  m_sel_q;
  logic        active_d_q;
  logic [19:0] refresh_q;

  logic [AW-1:0] base_next;
  logic [3:0]    m_sel_next;
  logic          jump_m;
  logic          jump_ev;
  logic          refresh_ev;
  logic          launch;

  // Packed field index 0..14 is architectural M1..M15 (decimal).  M0 is the
  // constant zero and is not carried in the debug bundle.
  function automatic logic [14:0] m_at(input logic [3:0] idx);
    case (idx)
      4'd0:  m_at = m_i[0   +: 15];
      4'd1:  m_at = m_i[15  +: 15];
      4'd2:  m_at = m_i[30  +: 15];
      4'd3:  m_at = m_i[45  +: 15];
      4'd4:  m_at = m_i[60  +: 15];
      4'd5:  m_at = m_i[75  +: 15];
      4'd6:  m_at = m_i[90  +: 15];
      4'd7:  m_at = m_i[105 +: 15];
      4'd8:  m_at = m_i[120 +: 15];
      4'd9:  m_at = m_i[135 +: 15];
      4'd10: m_at = m_i[150 +: 15];
      4'd11: m_at = m_i[165 +: 15];
      4'd12: m_at = m_i[180 +: 15];
      4'd13: m_at = m_i[195 +: 15];
      4'd14: m_at = m_i[210 +: 15];
      default: m_at = 15'd0;
    endcase
  endfunction

  // Only P/E/M/R are consumed as memory-page commands.  Their event is
  // qualified with page 3 by the caller; this block also checks it.
  always_comb begin
    jump_ev   = 1'b0;
    jump_m    = 1'b0;
    m_sel_next = m_sel_q;
    if (key_valid_i && active_i) begin
      case (key_i)
        8'h50, 8'h70: jump_ev = 1'b1;                 // P / p -> PC
        8'h45, 8'h65: jump_ev = 1'b1;                 // E / e -> EA
        8'h4E, 8'h6E: begin                           // N / n -> selected M
          jump_ev = 1'b1;
          jump_m  = 1'b1;
          m_sel_next = (m_sel_q == 4'd14) ? 4'd0 : (m_sel_q + 4'd1);
        end
        8'h52, 8'h72: jump_ev = 1'b1;                 // R / r -> refresh
        default: ;
      endcase
    end
  end

  always_comb begin
    base_next = base_q;
    if (nav_valid_i && active_i) begin
      case (nav_i)
        NAV_UP:   base_next = base_q - AW'(WPR);
        NAV_DOWN: base_next = base_q + AW'(WPR);
        NAV_PGUP: base_next = base_q - AW'(VIS_WORDS);
        NAV_PGDN: base_next = base_q + AW'(VIS_WORDS);
        NAV_HOME: base_next = {AW{1'b0}};
        default:  base_next = base_q;
      endcase
    end
    if (jump_ev) begin
      case (key_i)
        8'h50, 8'h70: base_next = {{(AW-15){1'b0}}, pc_i};
        8'h45, 8'h65: base_next = {{(AW-15){1'b0}}, ea_i};
        // Jump to the currently selected register (M1 on the first press),
        // then advance the selection for the next press.
        8'h4E, 8'h6E: base_next = {{(AW-15){1'b0}}, m_at(m_sel_q)};
        default: ;
      endcase
    end
    base_next = base_next & AW'(WORDS - 1);
  end

  assign refresh_ev = active_i && (refresh_q == 20'hFFFFF);
  assign launch     = (state_q == ST_IDLE) && pending_q && !fifo_full_i;
  assign busy_o     = (state_q != ST_IDLE);
  assign m_sel_o    = m_sel_q;

  // Snapshot stream and debug read port.
  always_comb begin
    mem_req_o   = 1'b0;
    mem_addr_o  = {AW{1'b0}};
    fifo_we_o   = 1'b0;
    fifo_data_o = 51'd0;

    case (state_q)
      ST_HDR: begin
        if (!fifo_full_i) begin
          fifo_we_o   = 1'b1;
          fifo_data_o = {K_HDR, bank_q, 31'd0, scan_base_q};
        end
      end
      ST_READ: begin
        if (!req_q && !hold_valid_q && !fifo_full_i) begin
          mem_req_o  = 1'b1;
          mem_addr_o = (scan_base_q + AW'(scan_idx_q)) & AW'(WORDS - 1);
        end else if (hold_valid_q && !fifo_full_i) begin
          fifo_we_o   = 1'b1;
          fifo_data_o = {K_DATA, bank_q, hold_data_q};
        end else if (req_q && mem_ack_i && !fifo_full_i) begin
          fifo_we_o   = 1'b1;
          fifo_data_o = {K_DATA, bank_q, mem_rdata_i};
        end
      end
      ST_COMMIT: begin
        if (!fifo_full_i) begin
          fifo_we_o   = 1'b1;
          fifo_data_o = {K_CMT, bank_q, 48'd0};
        end
      end
      default: ;
    endcase
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q     <= ST_IDLE;
      base_q      <= {AW{1'b0}};
      scan_base_q <= {AW{1'b0}};
      scan_idx_q  <= 7'd0;
      req_q       <= 1'b0;
      hold_valid_q <= 1'b0;
      hold_data_q  <= 48'd0;
      pending_q   <= 1'b0;
      bank_q      <= {{(AW-1){1'b0}}, 1'b1};  // first scan writes bank 0
      m_sel_q     <= 4'd0;
      active_d_q  <= 1'b0;
      refresh_q   <= 20'd0;
    end else begin
      active_d_q <= active_i;

      if (active_i && !active_d_q)
        pending_q <= 1'b1;

      if (active_i) begin
        if (refresh_ev) begin
          pending_q <= 1'b1;
          refresh_q <= 20'd0;
        end else begin
          refresh_q <= refresh_q + 20'd1;
        end
      end else begin
        refresh_q <= 20'd0;
      end

      if ((nav_valid_i || jump_ev) && active_i) begin
        base_q    <= base_next;
        pending_q <= 1'b1;
        if (jump_m)
          m_sel_q <= m_sel_next;
      end

      case (state_q)
        ST_IDLE: begin
          req_q <= 1'b0;
          if (launch) begin
            scan_base_q <= base_q;
            scan_idx_q  <= 7'd0;
            req_q       <= 1'b0;
            bank_q      <= ~bank_q;
            pending_q   <= 1'b0;
            state_q     <= ST_HDR;
          end
        end
        ST_HDR: begin
          if (!fifo_full_i) begin
            scan_idx_q <= 7'd0;
            req_q      <= 1'b0;
            state_q    <= ST_READ;
          end
        end
        ST_READ: begin
          if (!req_q && !hold_valid_q && !fifo_full_i)
            req_q <= 1'b1;
          if (req_q && mem_ack_i) begin
            req_q <= 1'b0;
            if (fifo_full_i) begin
              hold_valid_q <= 1'b1;
              hold_data_q  <= mem_rdata_i;
            end else if (scan_idx_q == 7'(VIS_WORDS - 1)) begin
              state_q <= ST_COMMIT;
            end else begin
              scan_idx_q <= scan_idx_q + 7'd1;
            end
          end
          if (hold_valid_q && !fifo_full_i) begin
            hold_valid_q <= 1'b0;
            if (scan_idx_q == 7'(VIS_WORDS - 1))
              state_q <= ST_COMMIT;
            else
              scan_idx_q <= scan_idx_q + 7'd1;
          end
        end
        ST_COMMIT: begin
          if (!fifo_full_i)
            state_q <= ST_IDLE;
        end
        default: state_q <= ST_IDLE;
      endcase
    end
  end

endmodule

`endif  // BESM6_DEBUG_MEM_SV
