  generate
    if (PAGED_MMU) begin : g_paged_mmu
      besm6_mmu_paged #(
        .PAGE_SIZE(1024),
        .VIRT_PAGES(32),
        .PHYS_PAGES(PHYS_PAGES),
        .PHYS_ADDR_W(PHYS_ADDR_W)
      ) u_mmu_fetch (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .vaddr_i(cpu_fetch_addr),
        .fetch_i(1'b1),
        .write_i(1'b0),
        .supervisor_i(mmu_supervisor),
        .assignment_blocked_i(paged_assignment_blocked),
        .protection_blocked_i(paged_protection_blocked),
        .paddr_o(fetch_mmu_paddr),
        .fault_o(fetch_mmu_fault),
        .fault_cause_o(fetch_fault_cause),
        .fault_addr_o(fetch_fault_addr),
        .pte_we_i(pte_we_i),
        .pte_index_i(pte_index_i),
        .pte_wdata_i(pte_wdata_i),
        .pte_rdata_o(fetch_pte_rdata),
        .rp_we_i(rp_we_i),
        .rp_group_i(rp_group_i),
        .rp_wdata_i(rp_wdata_i),
        .rz_we_i(rz_we_i),
        .rz_group_i(rz_group_i),
        .rz_wdata_i(rz_wdata_i),
        .rom_en_i(mmu_rom_en_i),
        .rom_base_i(mmu_rom_base_i[4:0]),
        .rom_end_i(mmu_rom_end_i[4:0])
      );

      besm6_mmu_paged #(
        .PAGE_SIZE(1024),
        .VIRT_PAGES(32),
        .PHYS_PAGES(PHYS_PAGES),
        .PHYS_ADDR_W(PHYS_ADDR_W)
      ) u_mmu_data (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .vaddr_i(cpu_mem_addr),
        .fetch_i(1'b0),
        .write_i(cpu_mem_write),
        .supervisor_i(mmu_supervisor),
        .assignment_blocked_i(paged_assignment_blocked),
        .protection_blocked_i(paged_protection_blocked),
        .paddr_o(data_mmu_paddr),
        .fault_o(data_mmu_fault),
        .fault_cause_o(data_fault_cause),
        .fault_addr_o(data_fault_addr),
        .pte_we_i(pte_we_i),
        .pte_index_i(pte_index_i),
        .pte_wdata_i(pte_wdata_i),
        .pte_rdata_o(data_pte_rdata),
        .rp_we_i(rp_we_i),
        .rp_group_i(rp_group_i),
        .rp_wdata_i(rp_wdata_i),
        .rz_we_i(rz_we_i),
        .rz_group_i(rz_group_i),
        .rz_wdata_i(rz_wdata_i),
        .rom_en_i(mmu_rom_en_i),
        .rom_base_i(mmu_rom_base_i[4:0]),
        .rom_end_i(mmu_rom_end_i[4:0])
      );

      assign fetch_mmu_sys_addr = {{(24-PHYS_ADDR_W){1'b0}}, fetch_mmu_paddr};
      assign data_mmu_sys_addr  = {{(24-PHYS_ADDR_W){1'b0}}, data_mmu_paddr};
      assign fetch_mmu_fault_code = fetch_fault_cause;
      assign data_mmu_fault_code  = data_fault_cause;
      // OR merge is safe because PTE/RP writes are broadcast identically; the
      // only intentionally divergent bits are referenced/modified.
      assign pte_rdata_o = fetch_pte_rdata | data_pte_rdata;
    end else begin : g_direct_mmu
      besm6_mmu #(.PADDR_W(PHYS_ADDR_W)) u_mmu_fetch (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .csr_we_i(mmu_csr_we_i),
        .csr_addr_i(mmu_csr_addr_i),
        .csr_wdata_i(mmu_csr_wdata_i),
        .bypass_i(mmu_bypass_i | PIPE_CORE),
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

      besm6_mmu #(.PADDR_W(PHYS_ADDR_W)) u_mmu_data (
        .clk(clk),
        .rst(rst_boot),
        .clear_i(clear_i),
        .csr_we_i(mmu_csr_we_i),
        .csr_addr_i(mmu_csr_addr_i),
        .csr_wdata_i(mmu_csr_wdata_i),
        .bypass_i(mmu_bypass_i | PIPE_CORE),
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

      assign fetch_fault_cause = 3'd0;
      assign data_fault_cause  = 3'd0;
      assign fetch_fault_addr  = cpu_fetch_addr;
      assign data_fault_addr   = cpu_mem_addr;
      assign pte_rdata_o       = 16'd0;
    end
  endgenerate
