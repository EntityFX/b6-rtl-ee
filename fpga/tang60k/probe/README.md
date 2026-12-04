# HDMI/TMDS OSS-flow probe — throw-away files

Status: **probe only. No working HDMI output is claimed.**  These files exist
to reproduce the result in [`docs/hdmi-oss-probe.md`](../../../docs/hdmi-oss-probe.md):
the OSS flow synthesizes and packs a Gowin `PLLA` + `OSER10` + true-LVDS
output, but cannot route the 5× clock into the `OSER10` `FCLK` input on the
Tang Mega 60K Dock TMDS pins.

| File | Purpose |
|---|---|
| `tmds_pll_probe.sv` | `PLLA` + one `OSER10` + `ELVDS_OBUF`; PLLA forced to `PLL_R[0]` via `(* BEL = "X144Y37/PLL" *)`. |
| `tmds_pll_probe_tlvds.sv` | Same, but `TLVDS_OBUF` (the Dock TMDS pins are true-LVDS pins). |
| `tmds_probe.cst` | Dock clock V22, TMDS data J14/H14, TMDS clock G15/G16, lock LED. |
| `tmds_clk_probe.sv` / `.cst` | Control: no PLL; `PCLK` from V22, `FCLK` from another input pin. |
| `tmds_clkonly_probe.sv` / `.cst` | Control: `PLLA` + `TLVDS_OBUF` clock lane only, no `OSER10`. This one routes and packs. |
| `run_probe.ps1` | Exact command sequence used for the recorded logs. |

Do **not** treat these as a board design, a bitstream source, or an HDMI
claim.  Do not run `run_probe.ps1` while a large synthesis job is using the
host's memory.
