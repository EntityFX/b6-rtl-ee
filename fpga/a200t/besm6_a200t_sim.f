// Simulation source list for the A200T SD media store smoke test.
//
// Adds the testbench-only memory-backed block device and the store testbench.
// The SD SPI controller is compiled too (elaboration check), but this test
// drives the store through besm6_block_mem_sim because no SD card exists in
// the simulator.
+incdir+sv/rtl

sv/rtl/besm6_sd_zone_store.sv
sv/rtl/besm6_sd_spi.sv
sv/rtl/besm6_sd_catalog.sv
sv/tb/besm6_block_mem_sim.sv
sv/tb/tb_besm6_sd_zone_store.sv
