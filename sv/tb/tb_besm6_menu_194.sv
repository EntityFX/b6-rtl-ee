// tb_besm6_menu_194 -- wrapper that reuses tb_besm6_menu_boot with the compact
// 194-entry example-card media base (LBA 4096).  The inner bench still prints
// TB_BESM6_MENU_BOOT PASS/FAIL and uses the same transcript/word checks.
`ifndef TB_BESM6_MENU_194_SV
`define TB_BESM6_MENU_194_SV

module tb_besm6_menu_194;
  tb_besm6_menu_boot #(
    .BASE_SECTOR(4096)
  ) u_tb ();
endmodule

`endif  // TB_BESM6_MENU_194_SV
