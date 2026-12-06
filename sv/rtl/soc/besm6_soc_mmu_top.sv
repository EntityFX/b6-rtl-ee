// besm6_soc_mmu_top -- SoC slice with the MMU inside the real CPU address path.
//
// Unlike besm6_soc_top (which only observes the MMU), this top places two
// besm6_mmu instances between the frozen besm6_cpu_top and the shared bus:
//
//   CPU fetch_addr (K) -> u_mmu_fetch -> bus fetch_addr_i
//   CPU mem_addr       -> u_mmu_data  -> bus data_addr_i
//
// The two instances make it possible for a fetch and an operand cycle to be
// translated independently in the same cycle.  Both page tables receive the
// same CSR write (broadcast), so software sees one map.
//
// Page entry format (13 bits, identical to besm6_mmu.csr_wdata_i):
//
//   [12] supervisor-only
//   [11] execute permission
//   [10] write permission
//   [9]  read permission
//   [8:0] physical page number (PPN)
//
// An entry is mapped iff any of bits [12:9] is set (matching besm6_mmu).  The
// virtual address is {page[4:0], offset[9:0]} and the translated paddr is
// {PPN[8:0], offset[9:0]}.  The bus is zero-extended from the MMU paddr_o
// (15 bits) to 24 bits; sys_addr_o carries the full 24-bit PPN||offset form for
// integration/debug.  The current 32Kx48 memory controller only consumes the
// low 15 bits.
//
// Fault handling:
//   * a faulted fetch is NOT issued on the bus; the CPU receives
//     fetch_ready=1, fetch_error=1 so the existing fault/trap path fires.
//   * a faulted operand cycle is NOT issued on the bus; the CPU receives
//     mem_ready=1, mem_error=1 so the existing fault/trap path fires.
//   * the fault code and the last latched fault are exported for observation.
//
// All other blocks (besm6_bus, besm6_mem_controller, SRAM adapter) are the same
// slice used by besm6_soc_top.  Boot is the CPU K/H load port; IRQ is the native
// CPU level/vector boundary.  No boot ROM, supervisor policy block or IRQ
// controller is instantiated here, keeping this top focused on the MMU path.
`ifndef BESM6_SOC_MMU_TOP_SV
`define BESM6_SOC_MMU_TOP_SV

module besm6_soc_mmu_top (
  input  logic        clk,
  input  logic        rst,

  // Machine/CPU control.
  input  logic        clear_i,
  input  logic        privileged_i,
  // MMU supervisor view.  It is ORed with privileged_i and the CPU interrupt
  // supervisor state, so either the SoC CSR or the CPU can enter supervisor
  // access.  The default (0) keeps normal user protection in force.
  input  logic        supervisor_i = 1'b0,
  input  logic        boot_load_i,
  input  logic [14:0] boot_k_i,
  input  logic        boot_h_i,

  // Native CPU interrupt boundary (no controller is embedded here).
  input  logic        irq_i,
  input  logic [8:0]  irq_vector_i,
  output logic        irq_ack_o,
  output logic [14:0] irq_return_k_o,
  output logic        irq_return_h_o,
  output logic        irq_supervisor_o,

  // Refresh hook into the shared bus.
  input  logic        refresh_req_i,
  output logic        refresh_ack_o,

  // MMU CSR/control boundary.  The same write is broadcast to both page
  // tables.  bypass_i defaults high (identity bring-up).
  input  logic        mmu_bypass_i = 1'b1,
  input  logic        mmu_csr_we_i = 1'b0,
  input  logic [5:0]  mmu_csr_addr_i = 6'd0,
  input  logic [12:0] mmu_csr_wdata_i = 13'd0,
  input  logic        mmu_rom_en_i = 1'b0,
  input  logic [5:0]  mmu_rom_base_i = 6'd0,
  input  logic [5:0]  mmu_rom_end_i = 6'd0,

  // MMU observability.  The fetch/data fault outputs are request-qualified;
  // mmu_last_fault_o latches the most recent one until reset/clear.
  output logic [14:0] mmu_fetch_paddr_o,
  output logic [23:0] mmu_fetch_sys_addr_o,
  output logic        mmu_fetch_fault_o,
  output logic [2:0]  mmu_fetch_fault_code_o,
  output logic [14:0] mmu_data_paddr_o,
  output logic [23:0] mmu_data_sys_addr_o,
  output logic        mmu_data_fault_o,
  output logic [2:0]  mmu_data_fault_code_o,
  output logic        mmu_fault_o,
  output logic [2:0]  mmu_fault_code_o,
  output logic        mmu_last_fault_o,
  output logic [2:0]  mmu_last_fault_code_o,
  output logic        mmu_fetch_active_o,
  output logic        mmu_data_active_o,
  output logic        mmu_active_o,

  // Single-port SRAM adapter (or external SRAM pins in a real build).
  output logic        sram_req_o,
  output logic        sram_write_o,
  output logic [14:0] sram_addr_o,
  output logic [47:0] sram_wdata_o,
  output logic [5:0]  sram_be_o,
  input  logic        sram_ready_i,
  input  logic [47:0] sram_rdata_i,
  input  logic        sram_error_i,

  // Memory-controller status hooks.
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o,

  // Commit / terminal / architectural observability.
  output logic        commit_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic        valid_o,
  output logic        hold_o,
  output logic [63:0] retired_o,
  output logic [6:0]  opcode_o,
  output logic [1:0]  stage_o,
  output logic [47:0] a_o,
  output logic [47:0] y_o,
  output logic [5:0]  r_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [14:0] c_o,
  output logic        c_active_o,
  output logic [14:0] ea_o,
  output logic [14:0] effective_addr_o,
  output logic [224:0] m_flat_o
);
  localparam logic [1:0] AK_FETCH = 2'd0;
  localparam logic [1:0] AK_READ  = 2'd1;
  localparam logic [1:0] AK_WRITE = 2'd2;

  localparam logic [1:0] MC_SRC_REFRESH = 2'd0;
  localparam logic [1:0] MC_SRC_FETCH   = 2'd1;

  // CPU fetch port.
  logic [14:0] cpu_fetch_addr;
  logic        cpu_fetch_req;
  logic        cpu_fetch_ready;
  logic [47:0] cpu_fetch_data;
  logic        cpu_fetch_error;

  // CPU operand port.
  logic        cpu_mem_req;
  logic        cpu_mem_write;
  logic [14:0] cpu_mem_addr;
  logic [47:0] cpu_mem_wdata;
  logic [5:0]  cpu_mem_be;
  logic [1:0]  cpu_mem_size;
  logic        cpu_mem_ready;
  logic [47:0] cpu_mem_rdata;
  logic        cpu_mem_error;

  // Per-domain MMU results.
  logic [14:0] fetch_mmu_paddr;
  logic [23:0] fetch_mmu_sys_addr;
  logic        fetch_mmu_fault;
  logic [2:0]  fetch_mmu_fault_code;
  logic [14:0] data_mmu_paddr;
  logic [23:0] data_mmu_sys_addr;
  logic        data_mmu_fault;
  logic [2:0]  data_mmu_fault_code;

  // Request-qualified faults (a stale MMU address must not raise one).  The
  // _now signals are combinational request qualifiers; the _seen_q bits turn
  // them into a registered ready+error response.  Feeding the level directly
  // into the CPU fault input would create a combinational loop through the
  // control unit (fault -> mem_req -> fault).
  logic fetch_fault_now;
  logic data_fault_now;
  logic fetch_fault_seen_q;
  logic data_fault_seen_q;
  logic mmu_supervisor;

  // Bus masters.
  logic        bus_fetch_req;
  logic        bus_fetch_ready;
  logic [47:0] bus_fetch_rdata;
  logic        bus_fetch_error;
  logic        bus_data_req;
  logic        bus_data_ready;
  logic [47:0] bus_data_rdata;
  logic        bus_data_error;

  // Single bus -> memory-controller port.
  logic        mc_req;
  logic        mc_write;
  logic [23:0] mc_addr;
  logic [47:0] mc_wdata;
  logic [5:0]  mc_be;
  logic [1:0]  mc_size;
  logic [1:0]  mc_src;
  logic        mc_ready;
  logic [47:0] mc_rdata;
  logic        mc_error;

  logic        mc_fetch_req;
  logic        mc_fetch_ready;
  logic [47:0] mc_fetch_rdata;
  logic        mc_fetch_error;
  logic        mc_data_req;
  logic        mc_data_ready;
  logic [47:0] mc_data_rdata;
  logic        mc_data_error;

  // ---------------------------------------------------------------------
  // Two page tables.  Both see the same CSR write; fetch and data lookups are
  // independent and combinational.
  // ---------------------------------------------------------------------
  assign mmu_supervisor = supervisor_i | privileged_i | irq_supervisor_o;

  besm6_mmu u_mmu_fetch (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    .csr_we_i(mmu_csr_we_i),
    .csr_addr_i(mmu_csr_addr_i),
    .csr_wdata_i(mmu_csr_wdata_i),

    .bypass_i(mmu_bypass_i),

    .vaddr_i(cpu_fetch_addr),
    .access_i(AK_FETCH),
    .supervisor_i(mmu_supervisor),

    .rom_en_i(mmu_rom_en_i),
    .rom_base_i(mmu_rom_base_i),
    .rom_end_i(mmu_rom_end_i),

    .paddr_o(fetch_mmu_paddr),
    .sys_addr_o(fetch_mmu_sys_addr),
    .fault_o(fetch_mmu_fault),
    .fault_code_o(fetch_mmu_fault_code)
  );

  besm6_mmu u_mmu_data (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    .csr_we_i(mmu_csr_we_i),
    .csr_addr_i(mmu_csr_addr_i),
    .csr_wdata_i(mmu_csr_wdata_i),

    .bypass_i(mmu_bypass_i),

    .vaddr_i(cpu_mem_addr),
    .access_i(cpu_mem_write ? AK_WRITE : AK_READ),
    .supervisor_i(mmu_supervisor),

    .rom_en_i(mmu_rom_en_i),
    .rom_base_i(mmu_rom_base_i),
    .rom_end_i(mmu_rom_end_i),

    .paddr_o(data_mmu_paddr),
    .sys_addr_o(data_mmu_sys_addr),
    .fault_o(data_mmu_fault),
    .fault_code_o(data_mmu_fault_code)
  );

  assign fetch_fault_now = cpu_fetch_req & fetch_mmu_fault;
  assign data_fault_now  = cpu_mem_req  & data_mmu_fault;

  assign mmu_fetch_paddr_o       = fetch_mmu_paddr;
  assign mmu_fetch_sys_addr_o    = fetch_mmu_sys_addr;
  assign mmu_fetch_fault_o       = fetch_fault_now | fetch_fault_seen_q;
  assign mmu_fetch_fault_code_o  = fetch_fault_now ? fetch_mmu_fault_code :
                                   fetch_fault_seen_q ? fetch_mmu_fault_code : 3'd0;
  assign mmu_data_paddr_o        = data_mmu_paddr;
  assign mmu_data_sys_addr_o     = data_mmu_sys_addr;
  assign mmu_data_fault_o        = data_fault_now | data_fault_seen_q;
  assign mmu_data_fault_code_o   = data_fault_now ? data_mmu_fault_code :
                                   data_fault_seen_q ? data_mmu_fault_code : 3'd0;
  assign mmu_fault_o             = fetch_fault_now | data_fault_now;
  assign mmu_fault_code_o        = data_fault_now ? data_mmu_fault_code :
                                   fetch_fault_now ? fetch_mmu_fault_code : 3'd0;
  assign mmu_fetch_active_o      = cpu_fetch_req;
  assign mmu_data_active_o       = cpu_mem_req;
  assign mmu_active_o            = !mmu_bypass_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst || clear_i) begin
      fetch_fault_seen_q    <= 1'b0;
      data_fault_seen_q     <= 1'b0;
      mmu_last_fault_o      <= 1'b0;
      mmu_last_fault_code_o <= 3'd0;
    end else begin
      // Hold the fault response until the CPU drops the request.  The CPU then
      // consumes ready+error exactly once and enters its existing trap path.
      if (fetch_fault_now)
        fetch_fault_seen_q <= 1'b1;
      else if (!cpu_fetch_req)
        fetch_fault_seen_q <= 1'b0;

      if (data_fault_now)
        data_fault_seen_q <= 1'b1;
      else if (!cpu_mem_req)
        data_fault_seen_q <= 1'b0;

      if (mmu_fault_o) begin
        mmu_last_fault_o      <= 1'b1;
        mmu_last_fault_code_o <= mmu_fault_code_o;
      end
    end
  end

  // ---------------------------------------------------------------------
  // CPU <-> bus adaptation with the MMU in the address path.
  // Faulted requests are answered locally with registered ready+error and
  // never reach the bus, so a protection fault shows up as a CPU memory/fetch
  // error without a combinational loop through the control unit.
  // ---------------------------------------------------------------------
  assign bus_fetch_req = cpu_fetch_req & ~fetch_fault_now &
                         ~fetch_fault_seen_q;
  assign bus_data_req  = cpu_mem_req   & ~data_fault_now &
                         ~data_fault_seen_q;

  assign cpu_fetch_ready = fetch_fault_seen_q | bus_fetch_ready;
  assign cpu_fetch_error = fetch_fault_seen_q | bus_fetch_error;
  assign cpu_fetch_data  = fetch_fault_seen_q ? 48'd0 : bus_fetch_rdata;

  assign cpu_mem_ready = data_fault_seen_q | bus_data_ready;
  assign cpu_mem_error = data_fault_seen_q | bus_data_error;
  assign cpu_mem_rdata = data_fault_seen_q ? 48'd0 : bus_data_rdata;

  // ---------------------------------------------------------------------
  // CPU.
  // ---------------------------------------------------------------------
  besm6_cpu_top u_cpu (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),

    .fetch_addr_o(cpu_fetch_addr),
    .fetch_req_o(cpu_fetch_req),
    .fetch_ready_i(cpu_fetch_ready),
    .fetch_data_i(cpu_fetch_data),
    .fetch_error_i(cpu_fetch_error),

    .mem_req_o(cpu_mem_req),
    .mem_write_o(cpu_mem_write),
    .mem_addr_o(cpu_mem_addr),
    .mem_wdata_o(cpu_mem_wdata),
    .mem_be_o(cpu_mem_be),
    .mem_size_o(cpu_mem_size),
    .mem_ready_i(cpu_mem_ready),
    .mem_rdata_i(cpu_mem_rdata),
    .mem_error_i(cpu_mem_error),

    // No extracode service block is part of this slice.
    .xc_done_i(1'b0),
    .xc_a_i(48'd0),
    .xc_a_we_i(1'b0),
    .xc_r_i(6'd0),
    .xc_r_we_i(1'b0),
    .xc_halt_i(1'b0),
    .xc_trap_i(1'b0),
    .xc_unsupported_i(1'b0),
    .xc_vector_i(1'b0),

    .irq_i(irq_i),
    .irq_vector_i(irq_vector_i),
    .irq_ack_o(irq_ack_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
    .irq_supervisor_o(irq_supervisor_o),

    // Debug watch is not wired in this slice.
    .dbg_arm_valid_i(1'b0),
    .dbg_arm_xfer_i(15'd0),
    .dbg_arm_mode_i(2'd0),
    .dbg_arm_watch_i(15'd0),
    .dbg_arm_cont_i(15'd0),

    .commit_o(commit_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(valid_o),
    .hold_o(hold_o),
    .retired_o(retired_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(effective_addr_o),
    .m_flat_o(m_flat_o)
  );

  // ---------------------------------------------------------------------
  // Shared bus.  Fetch/data addresses come from the translated MMU paddr,
  // zero-extended to the 24-bit bus address.
  // ---------------------------------------------------------------------
  besm6_bus u_bus (
    .clk(clk),
    .rst(rst),
    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .fetch_req_i(bus_fetch_req),
    .fetch_write_i(1'b0),
    .fetch_addr_i({9'd0, fetch_mmu_paddr}),
    .fetch_wdata_i(48'd0),
    .fetch_be_i(6'h3F),
    .fetch_size_i(2'b00),
    .fetch_ready_o(bus_fetch_ready),
    .fetch_rdata_o(bus_fetch_rdata),
    .fetch_error_o(bus_fetch_error),

    .data_req_i(bus_data_req),
    .data_write_i(cpu_mem_write),
    .data_addr_i({9'd0, data_mmu_paddr}),
    .data_wdata_i(cpu_mem_wdata),
    .data_be_i(cpu_mem_be),
    .data_size_i(cpu_mem_size),
    .data_ready_o(bus_data_ready),
    .data_rdata_o(bus_data_rdata),
    .data_error_o(bus_data_error),

    // No service/DMA master in this slice.
    .service_req_i(1'b0),
    .service_write_i(1'b0),
    .service_addr_i(24'd0),
    .service_wdata_i(48'd0),
    .service_be_i(6'd0),
    .service_size_i(2'd0),

    .mc_req_o(mc_req),
    .mc_write_o(mc_write),
    .mc_addr_o(mc_addr),
    .mc_wdata_o(mc_wdata),
    .mc_be_o(mc_be),
    .mc_size_o(mc_size),
    .mc_src_o(mc_src),
    .mc_ready_i(mc_ready),
    .mc_rdata_i(mc_rdata),
    .mc_error_i(mc_error)
  );

  // ---------------------------------------------------------------------
  // Bus mc_src demux onto the controller's two ports.
  // ---------------------------------------------------------------------
  assign mc_fetch_req = mc_req && (mc_src == MC_SRC_FETCH);
  assign mc_data_req  = mc_req && (mc_src != MC_SRC_FETCH);

  assign mc_ready = (mc_src == MC_SRC_FETCH) ? mc_fetch_ready : mc_data_ready;
  assign mc_rdata = (mc_src == MC_SRC_FETCH) ? mc_fetch_rdata : mc_data_rdata;
  assign mc_error = (mc_src == MC_SRC_FETCH) ? mc_fetch_error : mc_data_error;

  besm6_mem_controller u_mc (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    .data_req_i(mc_data_req),
    .data_write_i(mc_write),
    .data_addr_i(mc_addr),
    .data_wdata_i(mc_wdata),
    .data_be_i(mc_be),
    .data_size_i(mc_size),
    .data_ready_o(mc_data_ready),
    .data_rdata_o(mc_data_rdata),
    .data_error_o(mc_data_error),

    .fetch_req_i(mc_fetch_req),
    .fetch_addr_i(mc_addr),
    .fetch_ready_o(mc_fetch_ready),
    .fetch_rdata_o(mc_fetch_rdata),
    .fetch_error_o(mc_fetch_error),

    .mem_req_o(sram_req_o),
    .mem_write_o(sram_write_o),
    .mem_addr_o(sram_addr_o),
    .mem_wdata_o(sram_wdata_o),
    .mem_be_o(sram_be_o),
    .mem_ready_i(sram_ready_i),
    .mem_rdata_i(sram_rdata_i),
    .mem_error_i(sram_error_i),

    // The MMU owns protection now; the controller's legacy stub stays off.
    .page_write_protect_i(1'b0),
    .refresh_busy_i(1'b0),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o)
  );

endmodule

`endif  // BESM6_SOC_MMU_TOP_SV
