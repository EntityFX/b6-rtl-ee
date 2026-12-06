// HDMI/DVI TX wrapper file list.
//
// This list is intentionally separate from besm6_tang60k.f: the wrapper is
// an optional monitor output, not part of the verified 32K SoC build.
// Paths are relative to the repository root.
+incdir+sv/rtl

sv/rtl/video/besm6_tmds_encoder.sv
sv/rtl/video/besm6_hdmi_tx.sv

// Board build only: set PHY_IMPL=1 and add the generated Gowin PLLA
// (25.175/125.875 MHz or 25.2/126 MHz) or the vendor DVI_TX_Top +
// TMDS_PLL sources.  Neither is committed here; see docs/hdmi-tx.md.
