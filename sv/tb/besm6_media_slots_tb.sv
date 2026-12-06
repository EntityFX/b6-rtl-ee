// Media-only wrapper that instantiates the directed media testbench with a
// larger catalog.  It proves the VOLUME_SLOTS / MEDIA_ADDR_W parameters in
// besm6_media and besm6_media_mem_sim: five dense volume slots need 22-bit
// word addressing (24 drums + 6 dense images).  All legacy directed checks
// still run; the testbench additionally exercises ASSIGN/E70 on slot 4,
// first/second writable private copies on absent slots 2/3, isolation,
// release/reuse and dirty-source refusal.
//
// iverilog -g2012 -DBESM6_SIM_PRELOAD -s besm6_media_slots_tb \
//   sv/rtl/services/besm6_media.sv sv/tb/besm6_ram.sv \
//   sv/tb/besm6_media_mem_sim.sv sv/tb/besm6_media_tb.sv \
//   sv/tb/besm6_media_slots_tb.sv
`ifndef BESM6_MEDIA_SLOTS_TB_SV
`define BESM6_MEDIA_SLOTS_TB_SV

module besm6_media_slots_tb;
  besm6_media_tb #(
    .VOLUME_SLOTS(5),
    .MEDIA_ADDR_W(22)
  ) u_tb ();
endmodule

`endif  // BESM6_MEDIA_SLOTS_TB_SV
