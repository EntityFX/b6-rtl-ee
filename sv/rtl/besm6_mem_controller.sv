// Parameterized 32K/64K/128K x 48 memory controller for the BESM-6 SoC.
//
// The default ADDR_W = 15 keeps the historical 32K x 48 behaviour and port
// widths.  A top may instantiate the controller with ADDR_W = 16 or 17 to
// address 64K or 128K words; the 24-bit bus request address is truncated to
// the configured physical width only at the SRAM adapter boundary.
//
// One CPU operand (data) port, one instruction fetch port and one single-port
// SRAM adapter.  Stores are posted into an 8-entry write queue: the data port
// answers ready as soon as a queue slot is free.  A later read of an address
// that still has a queued store is served from the newest matching queue
// entry (store-to-load forwarding) without waiting for the queue to drain.
//
// The fetch port has priority over write-queue drain: in the idle state a
// fetch request is selected before a data read and before an older queued
// write.  A write that has already started is completed (no preemption).
//
// The zero-operand rule (address 0 reads as zero, stores are dropped) is a CPU
// rule enforced before this controller; physical address 0 here is ordinary
// memory, matching besm6_ram and external media/DMA behaviour.
//
// Page map, protection and refresh are explicit hook points only:
//   * page_index_o exposes addr[23:15] of the current request;
//   * page_write_protect_i blocks stores to non-zero pages, returns ready with
//     data_error_o and latches page_fault_o (stub, not a real page map);
//   * refresh_busy_i prevents a new memory cycle from starting in the idle
//     state (an already started cycle finishes).  Drive it from the refresh
//     controller in a real SoC.
// There is no initial block and no $readmemh here; the SRAM adapter ports
// connect to a synthesizable SRAM or to the testbench array.
//
// Byte enables (be) are metadata for the SRAM adapter: BESM-6 words are 48-bit
// full words, so forwarding and the queue bypass be/size.  size is accepted and
// ignored (documented, no sub-word access on this path).
`ifndef BESM6_MEM_CONTROLLER_SV
`define BESM6_MEM_CONTROLLER_SV

module besm6_mem_controller #(
  // Physical word-address width.  15 => 32K, 16 => 64K, 17 => 128K.
  parameter int ADDR_W = 15
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // CPU operand data port.
  input  logic        data_req_i,
  input  logic        data_write_i,
  input  logic [23:0] data_addr_i,
  input  logic [47:0] data_wdata_i,
  input  logic [5:0]  data_be_i,
  input  logic [1:0]  data_size_i,
  output logic        data_ready_o,
  output logic [47:0] data_rdata_o,
  output logic        data_error_o,

  // Instruction fetch port; priority over write-queue drain.
  input  logic        fetch_req_i,
  input  logic [23:0] fetch_addr_i,
  output logic        fetch_ready_o,
  output logic [47:0] fetch_rdata_o,
  output logic        fetch_error_o,

  // Single-port SRAM adapter.
  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [ADDR_W-1:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  output logic [5:0]  mem_be_o,
  input  logic        mem_ready_i,
  input  logic [47:0] mem_rdata_i,
  input  logic        mem_error_i,

  // Page map / protection / refresh hooks (stubs, see header).
  input  logic        page_write_protect_i,
  input  logic        refresh_busy_i,
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o
);
  localparam logic [1:0] CS_IDLE  = 2'd0;
  localparam logic [1:0] CS_FETCH = 2'd1;
  localparam logic [1:0] CS_LOAD  = 2'd2;
  localparam logic [1:0] CS_WRITE = 2'd3;

  // Fixed 8-entry posted-write queue (head is 3 bits, count is 4 bits).
  localparam int unsigned QUEUE_DEPTH = 8;
  // Sized copies for the 3/4-bit queue arithmetic.  head + count is at most
  // 7 + 8 = 15, so a 4-bit sum is exact and (sum % 8) is 0..7.
  localparam logic [3:0]  QUEUE_DEPTH_4 = 4'd8;
  localparam logic [2:0]  QUEUE_LAST    = 3'd7;

  logic [1:0] state;

  // Write queue storage.  q_valid is kept alongside count so that a drained
  // slot can never be mistaken for a live entry.
  logic [ADDR_W-1:0] q_addr [0:QUEUE_DEPTH-1];
  logic [47:0] q_data  [0:QUEUE_DEPTH-1];
  logic [5:0]  q_be    [0:QUEUE_DEPTH-1];
  logic        q_valid [0:QUEUE_DEPTH-1];
  logic [2:0]  head;
  logic [3:0]  count;
  logic [3:0]  queue_used;   // head + count, 0..15
  logic [3:0]  q_slot;       // forwarding scan slot, 0..7
  logic [3:0]  wr_slot;      // write slot before explicit narrowing, 0..7
  logic [2:0]  wr_idx;       // write slot
  logic [3:0]  fi;           // forwarding scan, 1..8
  logic        fwd_hit;
  logic [47:0] fwd_data;

  logic store_space;
  logic store_blocked;
  logic store_fire;
  logic pop_fire;
  logic load_req;
  logic fwd_ready;
  logic load_done;
  logic fetch_done;

  // ---------------------------------------------------------------------
  // Queue write index and store-to-load forwarding (newest entry first).
  // ---------------------------------------------------------------------
  assign queue_used = {1'b0, head} + count;
  // Modulo 8 gives a 4-bit result whose top bit is always zero; narrow it with
  // an explicit slice so the 8-entry array index is exactly 3 bits.
  assign wr_slot = queue_used % QUEUE_DEPTH_4;
  assign wr_idx  = wr_slot[2:0];
  always @* begin
    fwd_hit  = 1'b0;
    fwd_data = 48'd0;
    q_slot   = 4'd0;
    for (fi = 4'd1; fi <= QUEUE_DEPTH_4; fi = fi + 4'd1) begin
      if (!fwd_hit && (fi <= count)) begin
        q_slot = (queue_used - fi) % QUEUE_DEPTH_4;
        if (q_valid[q_slot[2:0]] &&
            (q_addr[q_slot[2:0]] == data_addr_i[ADDR_W-1:0])) begin
          fwd_hit  = 1'b1;
          fwd_data = q_data[q_slot[2:0]];
        end
      end
    end
  end

  assign store_space   = (count < QUEUE_DEPTH_4);
  // Protection stub: only non-zero pages are write-protected.  A blocked
  // store is acknowledged with an error and never enters the queue.  Page 0
  // (including physical address 0) stays writable.
  assign store_blocked = data_req_i && data_write_i &&
                         page_write_protect_i && (data_addr_i[23:15] != 9'd0);
  assign store_fire    = data_req_i && data_write_i && !store_blocked &&
                         store_space;
  assign pop_fire      = (state == CS_WRITE) && mem_ready_i;
  assign load_req      = data_req_i && !data_write_i;
  assign fwd_ready     = load_req && fwd_hit && (state == CS_IDLE);
  assign load_done     = (state == CS_LOAD) && mem_ready_i;
  assign fetch_done    = (state == CS_FETCH) && mem_ready_i;

  assign data_ready_o  = store_fire || store_blocked || fwd_ready || load_done;
  assign data_error_o  = store_blocked || (load_done && mem_error_i);
  assign data_rdata_o  = fwd_ready ? fwd_data :
                         (load_done ? mem_rdata_i : 48'd0);

  assign fetch_ready_o = fetch_done;
  assign fetch_rdata_o = mem_rdata_i;
  assign fetch_error_o = fetch_done && mem_error_i;

  // ---------------------------------------------------------------------
  // Single SRAM port.  The port is driven for the whole memory cycle; the
  // refresh hook is sampled only when starting a new cycle.
  // ---------------------------------------------------------------------
  assign mem_req_o   = (state != CS_IDLE);
  assign mem_write_o = (state == CS_WRITE);
  assign mem_addr_o  = (state == CS_FETCH) ? fetch_addr_i[ADDR_W-1:0] :
                       (state == CS_LOAD)  ? data_addr_i[ADDR_W-1:0]  :
                                             q_addr[head];
  assign mem_wdata_o = (state == CS_WRITE) ? q_data[head] : 48'd0;
  assign mem_be_o    = (state == CS_WRITE) ? q_be[head]   : 6'h3F;

  assign page_index_o = fetch_req_i ? fetch_addr_i[23:15]
                                    : data_addr_i[23:15];

  // ---------------------------------------------------------------------
  // State, queue and sticky hook flags.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state        <= CS_IDLE;
      head         <= 3'd0;
      count        <= 4'd0;
      page_fault_o <= 1'b0;
      write_error_o <= 1'b0;
      for (int i = 0; i < QUEUE_DEPTH; i = i + 1) begin
        q_addr[i]  <= '0;
        q_data[i]  <= 48'd0;
        q_be[i]    <= 6'd0;
        q_valid[i] <= 1'b0;
      end
    end else if (clear_i) begin
      // Flush the queue.  A memory cycle in progress is dropped; an SRAM that
      // had already accepted the write keeps it (documented controller flush).
      state         <= CS_IDLE;
      head          <= 3'd0;
      count         <= 4'd0;
      page_fault_o  <= 1'b0;
      write_error_o <= 1'b0;
      for (int i = 0; i < QUEUE_DEPTH; i = i + 1) begin
        q_valid[i] <= 1'b0;
      end
    end else begin
      if (store_fire) begin
        q_addr[wr_idx]  <= data_addr_i[ADDR_W-1:0];
        q_data[wr_idx]  <= data_wdata_i;
        q_be[wr_idx]    <= data_be_i;
        q_valid[wr_idx] <= 1'b1;
      end

      if (pop_fire) begin
        q_valid[head] <= 1'b0;
        head <= (head == QUEUE_LAST) ? 3'd0 : head + 3'd1;
      end

      case ({store_fire, pop_fire})
        2'b10:   count <= count + 4'd1;
        2'b01:   count <= count - 4'd1;
        default: count <= count;
      endcase

      if (store_blocked)
        page_fault_o <= 1'b1;
      if (pop_fire && mem_error_i)
        write_error_o <= 1'b1;

      case (state)
        CS_IDLE: begin
          if (!refresh_busy_i) begin
            if (fetch_req_i)
              state <= CS_FETCH;        // fetch beats load and drain
            else if (load_req && !fwd_hit)
              state <= CS_LOAD;
            else if (count != 4'd0)
              state <= CS_WRITE;
          end
        end
        CS_FETCH: if (mem_ready_i) state <= CS_IDLE;
        CS_LOAD:  if (mem_ready_i) state <= CS_IDLE;
        CS_WRITE: if (mem_ready_i) state <= CS_IDLE;
        default:  state <= CS_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_MEM_CONTROLLER_SV
