# Zynq-7020 BESM-6 block-design skeleton (Vivado IP Integrator Tcl).
#
# NOT RUN IN THIS REPOSITORY: there is no Vivado installation here, so this
# file is a documented integration recipe, not a verified build script.  It
# creates the PS7 + AXI interconnect + PL top structure and the address map
# described in fpga/zynq/README.md.  Adjust part, FCLK frequency, DDR base and
# board pins for the actual carrier.
#
# Usage (on a Vivado machine):
#   vivado -mode batch -source fpga/zynq/bd/zynq7020_bd.tcl
#
# Profile switches below: MEM_WORDS = 32768/65536/131072,
# PHYS_ADDR_W = 15/16/17, EXTERNAL_SRAM = 0/1, PAGED_MMU = 0/1.

set design_name besm6_zynq
set part       xc7z020clg400-1
set mem_words  32768
set phys_w     15
set ext_sram   0
set paged_mmu  0
# Reserved DDR byte base for the 16 MB media image (Linux memmap=).
set media_ddr_base 0x1F000000

create_bd_design $design_name

# ---------------------------------------------------------------------------
# PS7.
# ---------------------------------------------------------------------------
create_bd_cell -type ip -vlnv xilinx.com:ip:processing_system7 ps7
set_property -dict [list \
  CONFIG.PCW_USE_M_AXI_GP0 {1} \
  CONFIG.PCW_USE_S_AXI_HP0 {1} \
  CONFIG.PCW_USE_FABRIC_INTERRUPT {1} \
  CONFIG.PCW_IRQ_F2P_INTR {1} \
  CONFIG.PCW_FPGA0_PERIPHERAL_FREQMHZ {100} \
  CONFIG.PCW_UART1_PERIPHERAL_ENABLE {0} \
] [get_bd_cells ps7]
apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 \
  -config {make_external "FIXED_IO, DDR" apply_board_preset "1"} [get_bd_cells ps7]

# ---------------------------------------------------------------------------
# PL top.
# ---------------------------------------------------------------------------
create_bd_cell -type module -reference besm6_zynq_top pl
set_property -dict [list \
  CONFIG.MEM_WORDS $mem_words \
  CONFIG.PHYS_ADDR_W $phys_w \
  CONFIG.EXTERNAL_SRAM $ext_sram \
  CONFIG.PAGED_MMU $paged_mmu \
  CONFIG.MEDIA_AXI_BASE $media_ddr_base \
] [get_bd_cells pl]

# Clock and reset.
connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins pl/pl_clk]
connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [get_bd_pins pl/pl_resetn]

# UART pins to the carrier.
create_bd_port -dir O uart_tx
create_bd_port -dir I uart_rx
connect_bd_net [get_bd_pins pl/uart_tx] [get_bd_ports uart_tx]
connect_bd_net [get_bd_ports uart_rx] [get_bd_pins pl/uart_rx]

# ---------------------------------------------------------------------------
# Control plane: PS M_AXI_GP0 -> AXI interconnect -> pl/s_axi (AXI4-Lite).
# ---------------------------------------------------------------------------
create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect ctrl_sc
set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {1}] [get_bd_cells ctrl_sc]
connect_bd_intf_net [get_bd_intf_pins ps7/M_AXI_GP0] [get_bd_intf_pins ctrl_sc/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins ctrl_sc/M00_AXI] [get_bd_intf_pins pl/s_axi]
connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins ctrl_sc/aclk]
connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [get_bd_pins ctrl_sc/aresetn]

# 0x43C0_0000, 4 KiB register window.
create_bd_addr_seg -range 0x00001000 -offset 0x43C00000 \
  [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs pl/s_axi/reg0] SEG_ctrl

# ---------------------------------------------------------------------------
# Media plane: PL m_axi_media (AXI4-Lite) -> protocol converter -> S_AXI_HP0.
# HP0 reaches PS DDR; MEDIA_AXI_BASE offsets the 16 MB media image.
# ---------------------------------------------------------------------------
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_protocol_converter media_pc
set_property -dict [list \
  CONFIG.SI_PROTOCOL {AXI4LITE} \
  CONFIG.MI_PROTOCOL {AXI3} \
  CONFIG.ADDR_WIDTH {32} \
  CONFIG.DATA_WIDTH {64} \
] [get_bd_cells media_pc]
connect_bd_intf_net [get_bd_intf_pins pl/m_axi_media] [get_bd_intf_pins media_pc/S_AXI]
connect_bd_intf_net [get_bd_intf_pins media_pc/M_AXI] [get_bd_intf_pins ps7/S_AXI_HP0]
connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins media_pc/aclk]
connect_bd_net [get_bd_pins ps7/FCLK_RESET0_N] [get_bd_pins media_pc/aresetn]

# ---------------------------------------------------------------------------
# Interrupt: PL level (file mailbox / E57/E70/E71 doorbell / swap) -> PS.
# ---------------------------------------------------------------------------
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconcat irq_concat
set_property -dict [list CONFIG.NUM_PORTS {1}] [get_bd_cells irq_concat]
connect_bd_net [get_bd_pins pl/pl_irq] [get_bd_pins irq_concat/In0]
connect_bd_net [get_bd_pins irq_concat/dout] [get_bd_pins ps7/IRQ_F2P]

# ---------------------------------------------------------------------------
# 128K external SRAM pins (only when EXTERNAL_SRAM=1).  The board wrapper
# drives the physical inout DQ bus through IOBUFs.
# ---------------------------------------------------------------------------
if {$ext_sram} {
  foreach p {ext_sram_addr ext_sram_dq_o ext_sram_dq_i ext_sram_dq_oe \
             ext_sram_be_n ext_sram_cs_n ext_sram_oe_n ext_sram_we_n} {
    create_bd_port -dir IO $p
    connect_bd_net [get_bd_pins pl/$p] [get_bd_ports $p]
  }
}

validate_bd_design
save_bd_design_as -force [file join [pwd] ${design_name}.bd]
puts "NOTE: skeleton only; add the carrier XDC, run synthesis/implementation"
puts "      and verify timing on the actual board.  No fmax is claimed here."
