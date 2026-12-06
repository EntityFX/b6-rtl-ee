# Packer / bitstream readiness — Tang 138K full machine (8.33 MHz)

**Status: static, read-only analysis. This is not a `.fs`, not a fit, not a
route-completion or timing-closure claim.**  No Yosys, nextpnr or `gowin_pack`
run was started for this audit; the 8.33 MHz route owned the heavy job at the
time.  The purpose is to answer one question: *if the route completes, what in
the mapped netlist could still stop or silently corrupt the `.fs` step?*
**Post-route update (2026-12-06):** the route later completed and produced a
routed JSON and a `.fs`; the new `tools/check_routed_primitives.py` passes on
that routed JSON.  See §9.  The artifact is a measurement-top result with the
manifest's `-NoSdc`/pixel-clock caveat; it is not a timing or board claim.

## 1. Inputs and provenance

| Item | Value |
|---|---|
| Mapped JSON | `C:\projects\b6-rtl-ee-138k-pnr\fpga\tang138k\logs\138k-8m33\besm6_tang138k_full_meas_8m33_x0.json` |
| Size / SHA-256 | 266 030 097 B / `239850EA5A8DAC7E8F01F720FE837831B69700883841BBBB5A8E3A6510CEC301` |
| Un-zeroed twin | `besm6_tang138k_full_meas_8m33.json`, SHA-256 `5491C8F2…F83D025D` (same cells; `_x0` is the `setundef -zero` copy) |
| Stat JSON | `stat-8m33.json`, SHA-256 `1C4EA0A9…C95DD521` |
| Packer log (current netlist) | `pnr-20261206-150349\besm6_tang138k_full_meas_8m33-pnr-b0.5-s1.log` |
| Packer log (CLKDIV2 attempt) | `pnr-20261206-144612\besm6_tang138k_full_meas_8m33-pnr-b0.5-s1.log` |
| Route log (in progress) | `138k-8m33-x0\pnr-20261206-152206\…-pnr-b0.5-s1.log` |
| Device | GW5AST-LV138PG484AC1/I0 (`GW5AST-138C`) |
| Chipdb | `C:\tools\b6-toolchain\oss-cad-suite\share\nextpnr\himbaechel\gowin\chipdb-GW5AST-138C.bin` (30 794 553 B) |
| `gowin_pack`/apycula | apycula **0.37.dev7+ge6dc4a6bc** (OSS CAD Suite) |
| Bitstream tool class | `apycula.gowin_pack.GW5AST_138C` (inherits `GW5A`) |

The `_x0` file is the same netlist after `setundef -zero` (`setundef.log`), so
the cell-type counts below apply to both.

## 2. Cell-type enumeration (mapped JSON)

From `stat-8m33.json`.  The `stat` `num_cells` field is **68 933 top-level
cells**; it excludes 28 984 submodule instances.  The flattened
`num_cells_by_type` map sums to **97 917** (68 933 + 28 984).  The physical
groups below sum to **97 916** plus one `$scopeinfo`; the extra `$buf` /
`$specify*` cells found by scanning the JSON are non-physical and are not part
of the `.fs` input.

| Group | Types and counts | Total |
|---|---|---:|
| LUT | `LUT1` 4 177, `LUT2` 6 883, `LUT3` 19 988, `LUT4` 29 386 | **60 434** |
| Wide mux | `MUX2_LUT5` 7 204, `MUX2_LUT6` 691, `MUX2_LUT7` 257, `MUX2_LUT8` 89 | **8 241** |
| ALU | `ALU` 11 233 | **11 233** |
| DFF | `DFF` 3, `DFFCE` 15 252, `DFFE` 427, `DFFPE` 734, `DFFRE` 1 329, `DFFSE` 6 | **17 751** |
| BSRAM | `SP` 192, `SPX9` 8, `DPX9B` 20, `SDPX9B` 2 | **222** |
| I/O | `IBUF` 6, `OBUF` 27 | **33** |
| Constants | `VCC` 1, `GND` 1 | **2** |
| Non-physical | `$scopeinfo` 1 (stat); JSON scan also sees `$buf` 652, `$specify2` 60, `$specify3` 5, `$specrule` 33 | **1 stat / 751 JSON** (not `.fs` input) |
| DSP / clock / PLL / SERDES / DDR | none instantiated (0) | **0** |

The `CLKDIV2`, `MULT12X12` and other names present in the JSON are **blackbox
module definitions** imported from the Gowin model library
(`cells_xtra_gw5a.v`), not instances.  The `stat` cell map and the scan of the
top module show no `CLKDIV2`, no `MULT*`, no `PLL`, no `OSER`/`TLVDS`, no
`IDDR`/`ODDR`, no DDR3 primitive.

## 3. Packer utilisation (nextpnr, current netlist)

The current packer log completes without a packer error.  Its utilisation
report (after packing) is:

| BEL | Used / available | % | Note |
|---|---:|---:|---|
| `LUT4` | 72 574 / 138 240 | 52 % | post-pack LUT4 tiles; **not** the 60 434 mapped LUT1–4 cells |
| `ALU` | 12 140 / 103 680 | 11 % | packer expands some mapped ALU/carry logic |
| `DFF` | 17 751 / 138 240 | 12 % | equals the mapped DFF sum exactly |
| `MUX2_LUT5` | 7 204 / 69 120 | 10 % | |
| `MUX2_LUT6` | 691 / 34 560 | 1 % | |
| `MUX2_LUT7` | 257 / 17 280 | 1 % | |
| `MUX2_LUT8` | 89 / 17 280 | 0 % | |
| `BSRAM` (generic) | **222 / 340** | **65 %** | 192 main + 20 video DP + 8 video SPX9 + 2 SD SDP |
| `IOB` | 33 / 297 | 11 % | 6 IBUF + 27 OBUF, measurement-top CST only |
| `BUFG` | **1 / 1** | **100 %** | single global clock buffer; see §5 |
| `GSR` | 1 / 1 | 100 % | |
| `PINCFG` | 1 / 1 | 100 % | |
| `VCC` / `GND` | 1 / 1 each | 100 % | |
| `MULT12X12` | 0 / 596 | 0 % | no DSP used |
| `MULTALU27X18` | 0 / 298 | 0 % | no DSP used |
| `MULTADDALU12X12` | 0 / 298 | 0 % | no DSP used |
| `RAM16SDP4` | 0 / 17 280 | 0 % | no distributed RAM |

## 4. Support / blocker table (mapped type → packer → `.fs`)

Legend: **OK** = packer accepts and `GW5AST_138C` has a fuse path; **CAUTION** =
accepted but needs a routed-JSON/init check; **BLOCKED** = no `.fs` fuse path
or no placeable BEL in the current flow.

| Mapped type | Count | BEL / packer status | `.fs` (`gowin_pack`) status | Verdict |
|---|---:|---|---|---|
| `LUT1`–`LUT4` | 60 434 | packed into `LUT4`; 72 574/138 240 | `get_LUT1..4_fuses` present | **OK** |
| `MUX2_LUT5..8` | 8 241 | packed as wide muxes; 8 241/… | `get_MUX2_LUT5..8_fuses` present | **OK** |
| `ALU` | 11 233 | packed; 12 140/103 680 | `get_ALU_fuses` present | **OK** |
| `DFF`, `DFFCE`, `DFFE`, `DFFPE`, `DFFRE`, `DFFSE` | 17 751 | packed; 17 751/138 240 | all six `get_DFF*_fuses` present | **OK** |
| `SP` | 192 | generic BSRAM BEL; 222/340 total | `get_SP_fuses`; chipdb `BSRAM_SP` table | **OK** |
| `SPX9` | 8 | generic BSRAM BEL; 222/340 | `get_SP_fuses` + `BSRAM_SUBTYPE=X9`; **no `get_SPX9_fuses`** | **CAUTION** |
| `DPX9B` | 20 | generic BSRAM BEL; 222/340 | `get_DP_fuses` + subtype; **no `get_DPX9B_fuses`** | **CAUTION** |
| `SDPX9B` | 2 | generic BSRAM BEL; 222/340 | `get_SDP_fuses` + subtype; **no `get_SDPX9B_fuses`** | **CAUTION** |
| `DPB` (not instantiated) | 0 | generic DP BEL expected | `get_DP_fuses` | unused |
| `IBUF` / `OBUF` | 33 | packed; 33/297 | `get_IBUF_fuses` / `get_OBUF_fuses` | **OK** |
| `GND` / `VCC` | 2 | packed | constants | **OK** |
| `BUFG` | 1 (packed) | **1/1 used** | `get_BUFG_fuses` | **CAUTION** (at limit) |
| `GSR` / `PINCFG` | 1 / 1 | packed | `get_GSR_fuses` / `get_PINCFG_fuses` | **OK** |
| `CLKDIV2` | **0 current** | **no BELs remaining** in the earlier netlist (`u_pix_clkdiv2`) | `get_CLKDIV2_fuses` present | **BLOCKED historically; current netlist avoids it** |
| `MULT12X12` | 0 | 0/596 | **no `get_MULT12X12_fuses` on `GW5AST_138C`** (GW5A-25A only) | **BLOCKED if enabled** |
| `MULTALU27X18` | 0 | 0/298 | **no `get_MULTALU27X18_fuses` on `GW5AST_138C`** | **BLOCKED if enabled** |
| `MULTADDALU12X12` | 0 | 0/298 | **no `get_MULTADDALU12X12_fuses` on `GW5AST_138C`** | **BLOCKED if enabled** |
| `PLLA`/`rPLL` | 0 | 0 used | `get_PLLA_fuses`, `get_rPLL_fuses` present | unused |
| `OSER10`/`TLVDS` | 0 | 0 used | `get_OSER10_fuses` present; board HDMI not in this netlist | unused |
| `$scopeinfo`, `$specify2/3`, `$specrule`, `$buf` | 751 | non-physical; nextpnr strips/ignores | must not reach `gowin_pack` | **OK after routing** |

### 4.1 The exact primitive list the `.fs` step must accept

The **routed** JSON (the `gowin_pack` input) must contain the following
physical cell types:

```text
IBUF OBUF GND VCC
LUT1 LUT2 LUT3 LUT4
MUX2_LUT5 MUX2_LUT6 MUX2_LUT7 MUX2_LUT8
ALU
DFF DFFCE DFFE DFFPE DFFRE DFFSE
SP SDP DP                 (plus BSRAM_SUBTYPE=X9 for the 9-bit modes)
BUFG GSR PINCFG
```

The **mapped** Yosys types `SPX9`, `DPX9B` and `SDPX9B` must be normalized by
nextpnr to `SP`/`SDP`/`DP` with `BSRAM_SUBTYPE=X9`; `gowin_pack` has
`get_SP_fuses`, `get_SDP_fuses`, `get_DP_fuses` but no `get_SPX9_fuses`,
`get_DPX9B_fuses` or `get_SDPX9B_fuses`.  The BSRAM cells also carry
`BLK_SEL`/`INIT_RAM_*` attributes that `gowin_pack` reads.

`CLKDIV2`, `MULT12X12`, `MULTALU27X18`, `MULTADDALU12X12`, `PLLA`, `OSER10`,
`TLVDS`, `IDDR`, `ODDR` and the DDR3 primitives are **not** part of the current
routed netlist.

## 5. Risks and blockers

1. **CLKDIV2 has no placeable BEL in the earlier netlist.**  The
   `pnr-20261206-144612` run failed with
   `ERROR: Unable to place cell 'dut.dut.u_clock.g_stub.u_pix_clkdiv2', no BELs
   remaining to implement cell type 'CLKDIV2'`.
   `gowin_pack` does have `get_CLKDIV2_fuses`, so this is a **placer/BEL
   resource** problem, not a fuse gap.  The current `stat-8m33` has no
   `CLKDIV2` instance (the clock wrapper uses a DFF toggle for /2 and a counter
   for /N).  A future synthesis that re-maps the divider to `CLKDIV2` can hit
   the same wall.
2. **GW5AST-138C `gowin_pack` has no 12×12/27×18 DSP fuse methods.**  The
   `GW5AST_138C` class has `MULT9X9`, `MULT18X18`, `MULT36X36`,
   `MULTALU18X18`, `MULTALU36X18`, `MULTADDALU18X18`, but **not**
   `MULT12X12`, `MULTALU27X18` or `MULTADDALU12X12` (those are implemented only
   on `GW5A_25A`).  The current netlist uses **0 DSP**, so this is not a
   blocker now.  Enabling `BESM6_GOWIN_DSP` (9× `MULT12X12`) would make
   `gowin_pack` fail with `AttributeError`.
3. **BSRAM X9 type normalization is not proven end-to-end.**  Yosys emits
   `SPX9`/`DPX9B`/`SDPX9B`; `gowin_pack` only has `get_SP_fuses`,
   `get_SDP_fuses`, `get_DP_fuses` and looks up `BSRAM_<type>`.  The chipdb has
   `BSRAM_SP`, `BSRAM_SDP`, `BSRAM_DP`, `BSRAM_ROM` (9-bit is a
   `BSRAM_SUBTYPE` attribute), not `BSRAM_SPX9`/`BSRAM_DPX9B`.  If the routed
   JSON keeps the Yosys type, `get_bsram_fuses` returns an empty set **without
   an error** — a silently unconfigured BSRAM.  The nextpnr packer is expected
   to normalize; the routed JSON must be checked.
4. **BSRAM init data is in the netlist.**  The mapped JSON contains **15 488**
   `INIT_RAM_*` occurrences (boot ROM, fonts, character pages) and 269
   `BLK_SEL` attributes.  `gowin_pack` has an init path
   (`add_bsram_to_init`/`get_bsram_init_map`), but the full 192-SP + video
   BSRAM init has not been round-tripped through `gowin_pack` on this device.
5. **Only one BUFG.**  The packer reports `BUFG 1/1 (100%)`; the design has
   `clk_50m_i`, `clk_soc` and `clk_pix`, and the route log only shows
   `clk_50m_i` routed as a global.  The derived clocks' global/HCLK assignment
   must be checked in the routed JSON.  Any additional global clock (TMDS 5×, a
   second PLL output) would exceed the single BUFG and need a different
   clocking plan.
6. **The mapped JSON is the trimmed measurement top, not the board top.**  It
   has 16 ports / 33 bits and the placeholder VGA CST
   (`tang138k_full_meas_vga.cst`).  A board `.fs` needs the full 138K CST,
   24-bit RGB/pclk, TMDS, and the chosen DDR3/HDMI primitives; none of those are
   in this netlist.
7. **No routed JSON / `.fs` exists yet.**  The current netlist packs and places,
   but the earlier attempt aborted after placement/timing at
   `Assertion failure: d_net != nullptr` (`hwin/gowin.cc:1224`), and the X0
   route log was still mid-route at the time of this audit (≈978 000 arcs,
   ≈8 000 remaining).  Route completion is a prerequisite, not the finish line.

## 6. Packer/run-log findings (already emitted)

- **`pnr-20261206-150349` (current netlist):** all pack stages complete (`Pack
  IOBs`, `Pack FFs`, `Pack wide LUTs`, `Pack ALUs`, `Pack BSRAMs`, `Pack DSP`,
  `Pack buffered nets`, `Pack GSR`, `Pack PINCFG`) with **no packer warning or
  error**.  Utilisation in §3.  Placement and timing complete; the driver then
  hits the `d_net != nullptr` assertion.
- **`pnr-20261206-144612` (earlier CLKDIV2 netlist):** exact error
  `no BELs remaining to implement cell type 'CLKDIV2'`.
- **`138k-8m33-x0` route:** globals routed (`clk_50m_i`), detailed routing in
  progress.  No routed JSON yet.
- **Synthesis warnings:** `brams_map_gw5a.v:114` reports
  `PORT_A_WR_DATA` range selections out of bounds when mapping the 48-bit
  memory.  This is a synthesis/mapping warning to review against the intended
  48-bit word layout; it is not a packer error, but it is on the `.fs` checklist
  for the main memory.
- **`setundef.log`:** `_x0` is `read_json original; setundef -zero; write_json`;
  no cell-type change.

## 7. Checklist before claiming a bitstream

Run only after the 8.33 MHz route is complete and the heavy-job lock is free.

1. **Route completes:** a `*-routed-*.json` exists, nextpnr exits 0, and the
   log contains no `ERROR`, `no BELs remaining`, `unable to pack/place` or
   `assertion_failure`.
2. **Routed-JSON audit:** no `CLKDIV2` instance; no `MULT12X12` /
   `MULTALU27X18` / `MULTADDALU12X12`; exactly one `BUFG`, `GSR`, `PINCFG`;
   BSRAM cells are generic `SP`/`SDP`/`DP` with `BSRAM_SUBTYPE` for the X9
   modes.  If the routed JSON still says `SPX9`/`DPX9B`/`SDPX9B`, stop and
   either normalize or prove `gowin_pack` accepts them.
3. **Run `gowin_pack`:** `gowin_pack -d GW5AST-138C -o <design>.fs
   <routed>.json`; record exit code, tool version (apycula
   `0.37.dev7+ge6dc4a6bc`), `.fs` size and SHA-256.
4. **BSRAM-init round trip:** before the full design, pack/unpack a small
   BSRAM with `INIT_RAM_*` data and compare; then confirm the full `.fs` has the
   boot ROM/font/character init content (or that `gowin_pack`'s init path ran
   with no empty-fuse result).
5. **Clock/resource audit:** confirm the single `BUFG` is the intended global
   clock and the derived `clk_soc`/`clk_pix` are on the intended HCLK/local
   resources; do not add TMDS/5× or a second PLL to this profile.
6. **I/O audit:** all top-level ports in the CST; the measurement top is not a
   board bitstream.  For the board top, add the full Dock CST/TMDS and resolve
   the DDR3/HDMI choices.
7. **Only then** call it a produced bitstream.  Record fmax/WNS separately from
   P&R; a `.fs` is not a timing, board or hardware claim.
8. **Never** enable `BESM6_GOWIN_DSP` on GW5AST-138C until apycula implements
   the 12×12/27×18 fuse methods; the current LUT FPU is the supported path.
9. If a `CLKDIV2` reappears, treat it as a **clock-plan/BEL** issue first; do
   not assume `gowin_pack` will save it.

## 8. Non-claims

This document is static analysis of an existing mapped JSON, the installed
chipdb and the `gowin_pack`/apycula source.  It does **not** claim a fit,
routed design, fmax, WNS, timing closure, `.fs`, board bitstream, PLL lock,
HDMI link or hardware behaviour.  The 8.33 MHz route was still running and no
routed JSON or `.fs` existed when the original audit was taken.

## 9. Post-route checker result (2026-12-06)

The constrained 8.33 MHz run later completed and wrote:

| Item | Value |
|---|---|
| Routed JSON | `…\138k-8m33-x0\pnr-20261206-152206\besm6_tang138k_full_meas_8m33_x0-routed-b0.5-s1.json` |
| Size / SHA-256 | 371 728 199 B / `C7659BA24590A2241EC7B0B5DFF529E3C2870DA43156F8E61372DB1894EBFC22` |
| `.fs` artifact | `…\besm6_tang138k_full_meas_8m33_x0-b0.5-s1.fs`, 41 746 156 B / `F37118BF176530499080772930C881585E6DB25A3956EF51598474074967FC88` |
| Manifest caveat | `-NoSdc`; all clocks compared to 8.333 MHz; pixel domain **FAIL vs 25 MHz**, not checked against 40 ns.  This is **not** timing closure. |

Checker command (read-only; no nextpnr/Yosys/`gowin_pack`):

```powershell
python -X utf8 tools/check_routed_primitives.py `
  C:\projects\b6-rtl-ee-138k-pnr\fpga\tang138k\logs\138k-8m33-x0\pnr-20261206-152206\besm6_tang138k_full_meas_8m33_x0-routed-b0.5-s1.json `
  --expected-stat C:\projects\b6-rtl-ee-138k-pnr\fpga\tang138k\logs\138k-8m33\stat-8m33.json
```

Result: **PASS, exit 0**.

| Check | Result |
|---|---|
| `CLKDIV2` | 0 — OK |
| DSP (`MULT*`/`PADD*`) | none — OK |
| BSRAM types | `SP` 200, `DP` 20, `SDP` 2; total 222 — **normalized** |
| Un-normalized X9 (`SPX9`/`DPX9B`/`SDPX9B`) | none |
| `BSRAM_SUBTYPE` tokens | 222 / 222 — OK |
| `BUFG` / `GSR` / `PINCFG` | 1 / 1 / 1 — OK |
| Constants / clock spine | `GOWIN_GND` 1, `GOWIN_VCC` 1, `SPINE_SELECT` 1 |
| LUT bucket | 71 899 vs 60 434 mapped (**1.19x**) — OK |
| DFF bucket | 17 752 vs 17 751 (**1.00x**) — OK |
| ALU bucket | 12 140 vs 11 233 (**1.08x**) — OK |
| BSRAM bucket | 222 vs 222 (**1.00x**) — OK |

The routed JSON's cell types are `LUT4` 40 851, `LUT3` 19 988, `DFFCE` 15 253,
`ALU` 12 140, `MUX2_LUT5` 7 204, `LUT2` 6 883, `LUT1` 4 177, `DFFRE` 1 329,
`DFFPE` 734, `MUX2_LUT6` 691, `DFFE` 427, `MUX2_LUT7` 257, `SP` 200,
`MUX2_LUT8` 89, `OBUF` 27, `DP` 20, `DFFSE` 6, `IBUF` 6, `DFF` 3, `SDP` 2,
`BUFG` 1, `SPINE_SELECT` 1, `PINCFG` 1, `GSR` 1, `GOWIN_GND` 1, `GOWIN_VCC` 1.

A negative-control run on a synthetic routed JSON containing `CLKDIV2`,
`MULT12X12` and `SPX9` exits **1** and lists the blockers; the checker is not a
no-op.

**Interpretation:** for this routed netlist, the primitive/BEL/fuse-type
preconditions are satisfied: the BSRAM X9 types were normalized by nextpnr,
there is no `CLKDIV2`/DSP, and the single `BUFG`/`GSR`/`PINCFG` are present.
This does **not** validate the `.fs`, the `-NoSdc` timing, the pixel-clock
constraint, the board pinout or the hardware.  The `.fs` exists as an artifact
of the constrained run; no fit/bitstream/timing claim follows.
