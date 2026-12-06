// Reusable simulation checkers for the BESM-6 SoC blocks.
//
// Design rules (kept deliberately conservative for Icarus Verilog 12):
//   * no host/file calls, no DPI, no $readmemh/$readmemb, no initial blocks;
//   * every check is a clocked `always_ff @(posedge clk or posedge rst)`
//     invariant sampled from the block's real ports;
//   * each module has a documented `enable_i`: when it is low the counters
//     hold and no new violation is reported.  Enable must be high for the
//     whole monitored run (the TB ties it high);
//   * violations increment a 32-bit `errors_o` counter and call `$error`.
//     The counter makes the negative controls self-checking: a deliberately
//     corrupted model must produce errors_o > 0.
//
// The checkers are observers.  They never drive the DUT and they do not rely
// on hierarchical references, so they can be bound or instantiated next to a
// real block.  `besm6_mmu_checker` keeps its own shadow page table by snooping
// the CSR write port; `besm6_boot_checker` keeps the constant MONSYS image.
`ifndef BESM6_CHECKERS_SV
`define BESM6_CHECKERS_SV

// ---------------------------------------------------------------------------
// Bus / memory-controller protocol checker.
//
// Contract under test (see sv/rtl/soc/besm6_bus.sv):
//   * at most one memory transaction is outstanding;
//   * mc_* payload is held stable until mc_ready_i;
//   * a master is completed at most once per held request (no duplicate
//     completion until it drops req);
//   * ready is a one-cycle pulse for exactly the master encoded by mc_src_o;
//   * a master error is only valid together with that master's ready.
//
// mc_src_o encoding: 0 = refresh, 1 = fetch, 2 = data, 3 = service/DMA.
// ---------------------------------------------------------------------------
module besm6_bus_checker (
  input  logic        clk,
  input  logic        rst,
  input  logic        enable_i,

  // Refresh hook.
  input  logic        refresh_req_i,
  input  logic        refresh_ack_i,

  // Fetch master.
  input  logic        fetch_req_i,
  input  logic        fetch_ready_i,
  input  logic        fetch_error_i,

  // Data (operand) master.
  input  logic        data_req_i,
  input  logic        data_ready_i,
  input  logic        data_error_i,

  // Service / DMA master.
  input  logic        service_req_i,
  input  logic        service_ready_i,
  input  logic        service_error_i,

  // Memory-controller port.
  input  logic        mc_req_i,
  input  logic        mc_write_i,
  input  logic [23:0] mc_addr_i,
  input  logic [47:0] mc_wdata_i,
  input  logic [5:0]  mc_be_i,
  input  logic [1:0]  mc_size_i,
  input  logic [1:0]  mc_src_i,
  input  logic        mc_ready_i,
  input  logic        mc_error_i,

  output logic [31:0] errors_o
);
  localparam logic [1:0] SRC_REFRESH = 2'd0;
  localparam logic [1:0] SRC_FETCH   = 2'd1;
  localparam logic [1:0] SRC_DATA    = 2'd2;
  localparam logic [1:0] SRC_SERVICE = 2'd3;

  logic [31:0] errs;
  logic [31:0] add;

  // Previous-cycle observation.
  logic        prev_mc_req;
  logic        prev_mc_write;
  logic [23:0] prev_mc_addr;
  logic [47:0] prev_mc_wdata;
  logic [5:0]  prev_mc_be;
  logic [1:0]  prev_mc_size;

  // In-flight transaction and per-master completed latches.
  logic        active_q;
  logic        fetch_done_q;
  logic        data_done_q;
  logic        service_done_q;
  logic        refresh_done_q;

  logic [3:0]  ready_count;

  assign errors_o = errs;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      errs           <= 32'd0;
      prev_mc_req    <= 1'b0;
      prev_mc_write  <= 1'b0;
      prev_mc_addr   <= 24'd0;
      prev_mc_wdata  <= 48'd0;
      prev_mc_be     <= 6'd0;
      prev_mc_size   <= 2'd0;
      active_q       <= 1'b0;
      fetch_done_q   <= 1'b0;
      data_done_q    <= 1'b0;
      service_done_q <= 1'b0;
      refresh_done_q <= 1'b0;
    end else begin
      add = 32'd0;

      if (enable_i) begin
        // ---- One outstanding transaction and stable payload ---------------
        if (active_q && !mc_ready_i) begin
          if (!mc_req_i) begin
            add = add + 32'd1;
            $error("BUS: mc_req_i dropped before mc_ready_i");
          end
          if ((mc_write_i !== prev_mc_write) ||
              (mc_addr_i  !== prev_mc_addr)  ||
              (mc_wdata_i !== prev_mc_wdata) ||
              (mc_be_i    !== prev_mc_be)    ||
              (mc_size_i  !== prev_mc_size)) begin
            add = add + 32'd1;
            $error("BUS: mc payload changed while waiting for mc_ready_i");
          end
        end
        if (mc_req_i && !prev_mc_req && active_q) begin
          add = add + 32'd1;
          $error("BUS: second transaction issued while one is outstanding");
        end

        // ---- A held request is completed at most once ---------------------
        if (fetch_ready_i && fetch_done_q) begin
          add = add + 32'd1;
          $error("BUS: duplicate fetch completion for a held request");
        end
        if (data_ready_i && data_done_q) begin
          add = add + 32'd1;
          $error("BUS: duplicate data completion for a held request");
        end
        if (service_ready_i && service_done_q) begin
          add = add + 32'd1;
          $error("BUS: duplicate service completion for a held request");
        end
        if (refresh_ack_i && refresh_done_q) begin
          add = add + 32'd1;
          $error("BUS: duplicate refresh acknowledge for a held request");
        end

        // ---- Ready is legal and selects exactly one master ----------------
        ready_count = {3'd0, refresh_ack_i} + {3'd0, fetch_ready_i} +
                      {3'd0, data_ready_i} + {3'd0, service_ready_i};
        if (ready_count > 4'd1) begin
          add = add + 32'd1;
          $error("BUS: more than one master completed in the same cycle");
        end
        if (fetch_ready_i && !(mc_req_i && mc_ready_i)) begin
          add = add + 32'd1;
          $error("BUS: fetch_ready_i without an active mc transaction");
        end
        if (data_ready_i && !(mc_req_i && mc_ready_i)) begin
          add = add + 32'd1;
          $error("BUS: data_ready_i without an active mc transaction");
        end
        if (service_ready_i && !(mc_req_i && mc_ready_i)) begin
          add = add + 32'd1;
          $error("BUS: service_ready_i without an active mc transaction");
        end
        if (refresh_ack_i && !(mc_req_i && mc_ready_i)) begin
          add = add + 32'd1;
          $error("BUS: refresh_ack_i without an active mc transaction");
        end
        if (fetch_ready_i && (mc_src_i !== SRC_FETCH)) begin
          add = add + 32'd1;
          $error("BUS: fetch_ready_i while mc_src_i is not fetch");
        end
        if (data_ready_i && (mc_src_i !== SRC_DATA)) begin
          add = add + 32'd1;
          $error("BUS: data_ready_i while mc_src_i is not data");
        end
        if (service_ready_i && (mc_src_i !== SRC_SERVICE)) begin
          add = add + 32'd1;
          $error("BUS: service_ready_i while mc_src_i is not service");
        end
        if (refresh_ack_i && (mc_src_i !== SRC_REFRESH)) begin
          add = add + 32'd1;
          $error("BUS: refresh_ack_i while mc_src_i is not refresh");
        end

        // ---- Error is only valid with ready -------------------------------
        if (fetch_error_i && !fetch_ready_i) begin
          add = add + 32'd1;
          $error("BUS: fetch_error_i without fetch_ready_i");
        end
        if (data_error_i && !data_ready_i) begin
          add = add + 32'd1;
          $error("BUS: data_error_i without data_ready_i");
        end
        if (service_error_i && !service_ready_i) begin
          add = add + 32'd1;
          $error("BUS: service_error_i without service_ready_i");
        end

        errs <= errs + add;
      end

      // ---- Protocol history is tracked even while checks are disabled ----
      prev_mc_req   <= mc_req_i;
      prev_mc_write <= mc_write_i;
      prev_mc_addr  <= mc_addr_i;
      prev_mc_wdata <= mc_wdata_i;
      prev_mc_be    <= mc_be_i;
      prev_mc_size  <= mc_size_i;

      if (mc_ready_i)
        active_q <= 1'b0;
      else if (mc_req_i && !prev_mc_req)
        active_q <= 1'b1;

      if (!fetch_req_i)
        fetch_done_q <= 1'b0;
      else if (fetch_ready_i)
        fetch_done_q <= 1'b1;

      if (!data_req_i)
        data_done_q <= 1'b0;
      else if (data_ready_i)
        data_done_q <= 1'b1;

      if (!service_req_i)
        service_done_q <= 1'b0;
      else if (service_ready_i)
        service_done_q <= 1'b1;

      if (!refresh_req_i)
        refresh_done_q <= 1'b0;
      else if (refresh_ack_i)
        refresh_done_q <= 1'b1;
    end
  end
endmodule

// ---------------------------------------------------------------------------
// MMU translation / protection checker.
//
// The checker snoops the same CSR write port as the DUT and maintains a shadow
// page table.  Every cycle it independently recomputes the expected result and
// compares it with the DUT ports:
//   * paddr_o == {ppn, vaddr[9:0]} for a successful translation;
//   * sys_addr_o == {5'b0, ppn, vaddr[9:0]};
//   * fault code and fault priority exactly match the documented order
//     (unmapped > supervisor > bad access > ROM write > permission);
//   * a fault drives paddr_o/sys_addr_o to zero;
//   * no bus request may be presented while fault_o is asserted
//     (`bus_req_i` is the TB's request-to-bus gate);
//   * mapped / supervisor-only / ROM-window rules are part of the reference
//     model, so a missing or extra fault is reported.
//
// `inject_paddr_xor_i` is a test-only negative-control port.  It perturbs the
// *expected* paddr in the comparison (not the DUT).  A non-zero value on a
// successful translation must make errors_o increase, which proves the
// checker is comparing rather than always passing.  Leave it at zero in
// production / positive runs.
// ---------------------------------------------------------------------------
module besm6_mmu_checker (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        enable_i,

  // CSR page-entry write port (snooped).
  input  logic        csr_we_i,
  input  logic [5:0]  csr_addr_i,
  input  logic [12:0] csr_wdata_i,

  // Request.
  input  logic        bypass_i,
  input  logic [14:0] vaddr_i,
  input  logic [1:0]  access_i,
  input  logic        supervisor_i,
  input  logic        rom_en_i,
  input  logic [5:0]  rom_base_i,
  input  logic [5:0]  rom_end_i,

  // DUT result.
  input  logic [14:0] paddr_i,
  input  logic [23:0] sys_addr_i,
  input  logic        fault_i,
  input  logic [2:0]  fault_code_i,

  // True when the request is actually presented on the bus.
  input  logic        bus_req_i,

  // Test-only negative-control injection.
  input  logic [14:0] inject_paddr_xor_i,

  output logic [31:0] errors_o
);
  localparam logic [1:0] AK_FETCH = 2'd0;
  localparam logic [1:0] AK_READ  = 2'd1;
  localparam logic [1:0] AK_WRITE = 2'd2;

  localparam logic [2:0] FC_NONE       = 3'd0;
  localparam logic [2:0] FC_UNMAPPED   = 3'd1;
  localparam logic [2:0] FC_SUPERVISOR = 3'd2;
  localparam logic [2:0] FC_ROM_WRITE  = 3'd3;
  localparam logic [2:0] FC_WRITE      = 3'd4;
  localparam logic [2:0] FC_READ       = 3'd5;
  localparam logic [2:0] FC_EXEC       = 3'd6;
  localparam logic [2:0] FC_BAD_ACCESS = 3'd7;

  // Entry layout: {supervisor, execute, write, read, ppn[8:0]}.
  localparam int E_R   = 9;
  localparam int E_W   = 10;
  localparam int E_X   = 11;
  localparam int E_SUP = 12;

  logic [12:0] ref_page [0:63];
  logic [31:0] errs;
  logic [31:0] add;

  // Combinational reference computation.
  logic [5:0]  page_sel;
  logic [12:0] entry;
  logic        mapped;
  logic        entry_r, entry_w, entry_x, entry_sup;
  logic        in_rom;
  logic        exp_fault;
  logic [2:0]  exp_code;
  logic [14:0] exp_paddr;
  logic [23:0] exp_sys;
  logic [14:0] exp_paddr_eff;

  assign errors_o = errs;

  always_ff @(posedge clk or posedge rst) begin
    if (rst || clear_i) begin
      for (int i = 0; i < 64; i++)
        ref_page[i] <= 13'd0;
      if (rst)
        errs <= 32'd0;
    end else begin
      add = 32'd0;

      if (enable_i) begin
        page_sel = {1'b0, vaddr_i[14:10]};
        entry    = ref_page[page_sel];
        entry_r  = entry[E_R];
        entry_w  = entry[E_W];
        entry_x  = entry[E_X];
        entry_sup = entry[E_SUP];
        mapped   = entry_sup | entry_x | entry_w | entry_r;
        in_rom   = rom_en_i && (page_sel >= rom_base_i) &&
                   (page_sel <= rom_end_i);

        exp_fault  = 1'b0;
        exp_code   = FC_NONE;
        exp_paddr  = {entry[8:0], vaddr_i[9:0]};
        exp_sys    = {5'd0, entry[8:0], vaddr_i[9:0]};

        // Priority order is the DUT's documented order.
        if (bypass_i) begin
          exp_paddr = vaddr_i;
          exp_sys   = {9'd0, vaddr_i};
        end else if (!mapped) begin
          exp_fault = 1'b1;
          exp_code  = FC_UNMAPPED;
        end else if (!supervisor_i && entry_sup) begin
          exp_fault = 1'b1;
          exp_code  = FC_SUPERVISOR;
        end else if (access_i > AK_WRITE) begin
          exp_fault = 1'b1;
          exp_code  = FC_BAD_ACCESS;
        end else if ((access_i == AK_WRITE) && in_rom) begin
          exp_fault = 1'b1;
          exp_code  = FC_ROM_WRITE;
        end else if (!supervisor_i) begin
          case (access_i)
            AK_FETCH: if (!entry_x) begin
              exp_fault = 1'b1;
              exp_code  = FC_EXEC;
            end
            AK_READ: if (!entry_r) begin
              exp_fault = 1'b1;
              exp_code  = FC_READ;
            end
            AK_WRITE: if (!entry_w) begin
              exp_fault = 1'b1;
              exp_code  = FC_WRITE;
            end
            default: begin
              exp_fault = 1'b1;
              exp_code  = FC_BAD_ACCESS;
            end
          endcase
        end

        if (exp_fault) begin
          exp_paddr = 15'd0;
          exp_sys   = 24'd0;
        end

        exp_paddr_eff = exp_paddr ^ inject_paddr_xor_i;

        // ---- Fault flag and priority code ---------------------------------
        if (fault_i !== exp_fault) begin
          add = add + 32'd1;
          $error("MMU: fault=%b expected %b (vc=%05h ak=%0d sup=%b)",
                 fault_i, exp_fault, vaddr_i, access_i, supervisor_i);
        end
        if (fault_code_i !== exp_code) begin
          add = add + 32'd1;
          $error("MMU: fault_code=%0d expected %0d", fault_code_i, exp_code);
        end

        // ---- Address composition ------------------------------------------
        if (!exp_fault) begin
          if (paddr_i !== exp_paddr_eff) begin
            add = add + 32'd1;
            $error("MMU: paddr=%05h expected %05h", paddr_i, exp_paddr_eff);
          end
          if (sys_addr_i !== exp_sys) begin
            add = add + 32'd1;
            $error("MMU: sys_addr=%06h expected %06h", sys_addr_i, exp_sys);
          end
          if (sys_addr_i[14:0] !== paddr_i) begin
            add = add + 32'd1;
            $error("MMU: sys_addr low bits differ from paddr");
          end
        end else begin
          if (paddr_i !== 15'd0) begin
            add = add + 32'd1;
            $error("MMU: faulted paddr is not zero (%05h)", paddr_i);
          end
          if (sys_addr_i !== 24'd0) begin
            add = add + 32'd1;
            $error("MMU: faulted sys_addr is not zero (%06h)", sys_addr_i);
          end
        end

        // ---- No bus request on a fault ------------------------------------
        if (fault_i && bus_req_i) begin
          add = add + 32'd1;
          $error("MMU: bus request presented while fault_o is asserted");
        end

        // ---- Explicit priority spot checks (redundant, for diagnostics) --
        // ROM write loses to supervisor/unmapped/bad-access, and a
        // supervisor page rejects user access before ROM/permission checks.
        if (!bypass_i && mapped && !supervisor_i && entry_sup &&
            (access_i <= AK_WRITE) && !(fault_i && (fault_code_i == FC_SUPERVISOR))) begin
          add = add + 32'd1;
          $error("MMU: user access to a supervisor page was not FC_SUPERVISOR");
        end
        if (!bypass_i && mapped && (access_i == AK_WRITE) && in_rom &&
            !(!supervisor_i && entry_sup) && (access_i <= AK_WRITE) &&
            !(fault_i && (fault_code_i == FC_ROM_WRITE))) begin
          add = add + 32'd1;
          $error("MMU: ROM-window write was not FC_ROM_WRITE");
        end

        errs <= errs + add;
      end

      // Snoop the CSR write exactly like the DUT (registered update).
      if (csr_we_i)
        ref_page[csr_addr_i] <= csr_wdata_i;
    end
  end
endmodule

// ---------------------------------------------------------------------------
// Interrupt-controller checker.
//
// Checks against the DUT ports every cycle:
//   * irq_o / irq_valid_o == |(pending_o & irq_mask_i) (masked sources do
//     not request);
//   * irq_index_o is the highest-priority visible bit (bit 7 first) and
//     irq_vector_o == irq_vector_base_i + that index; with nothing visible the
//     vector is the bare base;
//   * an acknowledge is accepted only when a visible pending bit exists;
//   * one ack per pending event: a second ack for a bit that was already
//     served (and has not produced a new pending rise) is an error;
//   * pending clears on ack: on the cycle after an ack the acknowledged bit
//     must be zero (a held source is blocked by the DUT, so it must not
//     immediately recreate the same cause).
//
// `inject_vector_xor_i` is the test-only negative control: it perturbs the
// expected vector, so a non-zero value during a visible interrupt must raise
// errors_o.  Leave it at zero in positive runs.
// ---------------------------------------------------------------------------
module besm6_irq_checker (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        enable_i,

  input  logic [7:0]  irq_src_i,
  input  logic [7:0]  irq_mask_i,
  input  logic        irq_ack_i,
  input  logic [8:0]  irq_vector_base_i,

  input  logic        irq_o_i,
  input  logic [8:0]  irq_vector_i,
  input  logic [7:0]  pending_i,
  input  logic [2:0]  irq_index_i,
  input  logic        irq_valid_i,

  input  logic [8:0]  inject_vector_xor_i,

  output logic [31:0] errors_o
);
  logic [31:0] errs;
  logic [31:0] add;

  logic [7:0]  visible;
  logic [2:0]  sel;
  logic        found;
  logic [8:0]  exp_vector;
  integer      i;

  logic [7:0]  pending_prev_q;
  logic [7:0]  served_q;       // bit already acknowledged for the current cause
  logic        ack_valid_q;
  logic [2:0]  ack_sel_q;

  assign errors_o = errs;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      errs          <= 32'd0;
      pending_prev_q <= 8'd0;
      served_q      <= 8'd0;
      ack_valid_q   <= 1'b0;
      ack_sel_q     <= 3'd0;
    end else if (clear_i) begin
      // The DUT drops captured causes; the observed history restarts too.
      pending_prev_q <= 8'd0;
      served_q      <= 8'd0;
      ack_valid_q   <= 1'b0;
      ack_sel_q     <= 3'd0;
    end else begin
      add = 32'd0;

      if (enable_i) begin
        visible = pending_i & irq_mask_i;
        sel     = 3'd0;
        found   = 1'b0;
        for (i = 0; i < 8; i = i + 1) begin
          if (visible[i]) begin
            sel   = i[2:0];
            found = 1'b1;
          end
        end
        exp_vector = found ? (irq_vector_base_i + {6'd0, sel})
                           : irq_vector_base_i;

        // ---- Masked sources do not request --------------------------------
        if (irq_o_i !== found) begin
          add = add + 32'd1;
          $error("IRQ: irq_o=%b expected %b (pending=%02h mask=%02h)",
                 irq_o_i, found, pending_i, irq_mask_i);
        end
        if (irq_valid_i !== found) begin
          add = add + 32'd1;
          $error("IRQ: irq_valid_o does not match the visible pending set");
        end

        // ---- Vector = base + selected index -------------------------------
        if (irq_index_i !== (found ? sel : 3'd0)) begin
          add = add + 32'd1;
          $error("IRQ: index=%0d expected %0d", irq_index_i,
                 found ? sel : 3'd0);
        end
        if (irq_vector_i !== (exp_vector ^ inject_vector_xor_i)) begin
          add = add + 32'd1;
          $error("IRQ: vector=%03h expected %03h", irq_vector_i,
                 exp_vector ^ inject_vector_xor_i);
        end

        // ---- Ack legality and one ack per pending event -------------------
        if (irq_ack_i && !found) begin
          add = add + 32'd1;
          $error("IRQ: acknowledge with no visible pending source");
        end
        if (irq_ack_i && found && served_q[sel]) begin
          add = add + 32'd1;
          $error("IRQ: duplicate acknowledge for the same pending event");
        end

        // ---- Pending clears on ack ----------------------------------------
        if (ack_valid_q && pending_i[ack_sel_q]) begin
          add = add + 32'd1;
          $error("IRQ: pending bit %0d did not clear after acknowledge",
                 ack_sel_q);
        end

        errs <= errs + add;
      end

      // ---- History ------------------------------------------------------
      pending_prev_q <= pending_i;
      for (i = 0; i < 8; i = i + 1) begin
        // A new cause re-arms its "already served" latch.
        if (pending_i[i] && !pending_prev_q[i])
          served_q[i] <= 1'b0;
      end
      if (irq_ack_i && found) begin
        served_q[sel] <= 1'b1;
        ack_valid_q   <= 1'b1;
        ack_sel_q     <= sel;
      end else begin
        ack_valid_q <= 1'b0;
      end
    end
  end
endmodule

// ---------------------------------------------------------------------------
// Boot / MONSYS bootstrap checker.
//
// Checks:
//   * reset vector is exactly K = 1032 (0o2010), H = 0 on every cycle;
//   * the copy loader performs exactly 21 writes, in the documented ascending
//     order, alternating no other addresses than 1032..1043 and 1536..1544,
//     with the constant image words;
//   * copy payload (address + data) is stable while copy_valid_o is high and
//     copy_ready_i is low (backpressure);
//   * copy_valid_o only rises with copy_busy_o, and no write is accepted after
//     copy_done_o;
//   * copy_done_o is only seen after exactly 21 handshakes;
//   * no CPU fetch request is presented before boot_done_i (the TB drives
//     boot_done_i from copy_done_o; in an SoC this is the boot hand-off).
//
// There is no negative-control injection port: the directed TB drives a
// second checker instance with a synthetic pre-boot fetch to prove the
// no-fetch check fires.
// ---------------------------------------------------------------------------
module besm6_boot_checker (
  input  logic        clk,
  input  logic        rst,
  input  logic        enable_i,

  // Reset vector from the ROM.
  input  logic [14:0] reset_k_i,
  input  logic        reset_h_i,

  // Copy loader handshake.
  input  logic        copy_start_i,
  input  logic        copy_busy_i,
  input  logic        copy_done_i,
  input  logic        copy_valid_i,
  input  logic [14:0] copy_addr_i,
  input  logic [47:0] copy_wdata_i,
  input  logic        copy_ready_i,

  // CPU boot gate.
  input  logic        fetch_req_i,
  input  logic [23:0] fetch_addr_i,
  input  logic        boot_done_i,

  output logic [31:0] errors_o
);
  localparam logic [14:0] RESET_K     = 15'd1032;
  localparam logic [14:0] LOADER_BASE = 15'd1032;
  localparam logic [14:0] TABLE_BASE  = 15'd1536;
  localparam int unsigned COPY_WORDS  = 21;

  logic [31:0] errs;
  logic [31:0] add;

  logic [5:0]  wr_count_q;
  logic        valid_prev_q;
  logic        ready_prev_q;
  logic        done_prev_q;
  logic [14:0] prev_addr_q;
  logic [47:0] prev_wdata_q;

  assign errors_o = errs;

  // -------------------------------------------------------------------------
  // Constant image reference (same 21 words as besm6_boot_rom.sv).
  // -------------------------------------------------------------------------
  function automatic logic [14:0] ref_addr(input logic [5:0] index);
    begin
      if (index < 6'd12)
        ref_addr = LOADER_BASE + {9'd0, index};
      else
        ref_addr = TABLE_BASE + {9'd0, index} - 15'd12;
    end
  endfunction

  function automatic logic [47:0] ref_word(input logic [5:0] index);
    begin
      case (index)
        6'd0:  ref_word = 48'h1A7FFB038602;
        6'd1:  ref_word = 48'h0080FF000608;
        6'd2:  ref_word = 48'h0080F3000040;
        6'd3:  ref_word = 48'hFA5701090000;
        6'd4:  ref_word = 48'h138608090000;
        6'd5:  ref_word = 48'h1F840C02200F;
        6'd6:  ref_word = 48'h0001CE0381CF;
        6'd7:  ref_word = 48'h00800F02000E;
        6'd8:  ref_word = 48'hE0000200B601;
        6'd9:  ref_word = 48'h00000F008600;
        6'd10: ref_word = 48'hE00000DA03BB;
        6'd11: ref_word = 48'hFC0000090000;
        6'd12: ref_word = 48'hA6EC35D2386C;
        6'd13: ref_word = 48'h000000000008;
        6'd14: ref_word = 48'h80C000011081;
        6'd15: ref_word = 48'h000000010000;
        6'd16: ref_word = 48'h00C000011007;
        6'd17: ref_word = 48'h000000011000;
        6'd18: ref_word = 48'h00C000011008;
        6'd19: ref_word = 48'h000000011001;
        6'd20: ref_word = 48'h00C00001101D;
        default: ref_word = 48'd0;
      endcase
    end
  endfunction

  function automatic logic in_window(input logic [14:0] addr);
    begin
      in_window = ((addr >= LOADER_BASE) && (addr <= 15'd1043)) ||
                  ((addr >= TABLE_BASE)  && (addr <= 15'd1544));
    end
  endfunction

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      errs        <= 32'd0;
      wr_count_q  <= 6'd0;
      valid_prev_q <= 1'b0;
      ready_prev_q <= 1'b0;
      done_prev_q <= 1'b0;
      prev_addr_q <= 15'd0;
      prev_wdata_q <= 48'd0;
    end else begin
      add = 32'd0;

      if (enable_i) begin
        // ---- Reset vector ------------------------------------------------
        if (reset_k_i !== RESET_K) begin
          add = add + 32'd1;
          $error("BOOT: reset_k=%0d expected %0d", reset_k_i, RESET_K);
        end
        if (reset_h_i !== 1'b0) begin
          add = add + 32'd1;
          $error("BOOT: reset_h is not zero");
        end

        // ---- No CPU fetch before boot_done -------------------------------
        if (!boot_done_i && fetch_req_i) begin
          add = add + 32'd1;
          $error("BOOT: CPU fetch (addr=%06h) before boot_done", fetch_addr_i);
        end

        // ---- Copy stream -------------------------------------------------
        if (valid_prev_q && !ready_prev_q && !copy_valid_i) begin
          add = add + 32'd1;
          $error("BOOT: copy valid dropped under backpressure");
        end
        if (copy_valid_i) begin
          if (!copy_busy_i) begin
            add = add + 32'd1;
            $error("BOOT: copy_valid_o without copy_busy_o");
          end
          if (!in_window(copy_addr_i)) begin
            add = add + 32'd1;
            $error("BOOT: copy write outside the two ROM windows (%0d)",
                   copy_addr_i);
          end
          if (copy_done_i) begin
            add = add + 32'd1;
            $error("BOOT: copy write accepted after copy_done_o");
          end
          if (wr_count_q >= COPY_WORDS) begin
            add = add + 32'd1;
            $error("BOOT: more than %0d copy writes", COPY_WORDS);
          end else begin
            if (copy_addr_i !== ref_addr(wr_count_q)) begin
              add = add + 32'd1;
              $error("BOOT: copy address %0d expected %0d (index %0d)",
                     copy_addr_i, ref_addr(wr_count_q), wr_count_q);
            end
            if (copy_wdata_i !== ref_word(wr_count_q)) begin
              add = add + 32'd1;
              $error("BOOT: copy data mismatch at index %0d", wr_count_q);
            end
          end
          if (valid_prev_q && !ready_prev_q) begin
            if (copy_addr_i !== prev_addr_q) begin
              add = add + 32'd1;
              $error("BOOT: copy address changed under backpressure");
            end
            if (copy_wdata_i !== prev_wdata_q) begin
              add = add + 32'd1;
              $error("BOOT: copy data changed under backpressure");
            end
          end
        end

        // ---- Completion ---------------------------------------------------
        if (copy_done_i && !done_prev_q && (wr_count_q !== COPY_WORDS)) begin
          add = add + 32'd1;
          $error("BOOT: copy_done after %0d writes, expected %0d",
                 wr_count_q, COPY_WORDS);
        end
        if (copy_done_i && copy_valid_i) begin
          add = add + 32'd1;
          $error("BOOT: copy_done_o and copy_valid_o asserted together");
        end

        errs <= errs + add;
      end

      // ---- History ------------------------------------------------------
      valid_prev_q <= copy_valid_i;
      ready_prev_q <= copy_ready_i;
      if (copy_valid_i) begin
        prev_addr_q  <= copy_addr_i;
        prev_wdata_q <= copy_wdata_i;
      end
      done_prev_q <= copy_done_i;
      if (copy_valid_i && copy_ready_i && !copy_done_i &&
          (wr_count_q < COPY_WORDS))
        wr_count_q <= wr_count_q + 6'd1;
    end
  end
endmodule

`endif  // BESM6_CHECKERS_SV
