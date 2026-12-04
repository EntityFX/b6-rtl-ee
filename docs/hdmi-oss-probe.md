# HDMI/TMDS OSS-flow probe on the Tang Mega 60K Dock

Status: **probe only. No working HDMI output is claimed, and no board result
exists.**  The open-source flow synthesizes, packs and places a Gowin `PLLA` +
`OSER10` + true-LVDS output, but it **cannot route the 5× pixel clock into the
`OSER10` `FCLK` input** on the Dock TMDS pins.  The smallest failing step is
`nextpnr-himbaechel` full routing; `--pack-only` and `--no-route` succeed.

Scope: `GW5AT-LV60PG484AC1/I0`, Tang Mega 60K Dock TMDS pins
(J14/H14, J15/H15, K17/J17, G15/G16).  This document records a throw-away
probe, not a board build.  It deliberately does not commit any Gowin/Sipeed
vendor IP or bitstream.

Related documents:

- [`hdmi-tx.md`](hdmi-tx.md) — wrapper, clocking, vendor-IP option, prior OSS blocker.
- [`board-bringup.md`](board-bringup.md) — VGA vs HDMI split, VCCX note.
- [`dock-pinout.md`](dock-pinout.md) — TMDS/HPD pins and 50 MHz V22.
- Probe files: [`../fpga/tang60k/probe/`](../fpga/tang60k/probe/).

---

## 1. Verdict

| Question | Result |
|---|---|
| Does Yosys elaborate `PLLA` + `OSER10` + differential output? | **Measured: yes.** |
| Does `nextpnr-himbaechel --pack-only` pack `PLLA` and `OSER10`? | **Measured: yes**, `PLLA 1/3`, `IOLOGICO 1/306`. |
| Does `nextpnr-himbaechel --no-route` place them? | **Measured: yes**, PLL at `X144Y37/PLL` (`PLL_R[0]`), `OSER10` at `X146Y25/IOLOGICAO`. |
| Does full routing connect the PLL 5× output to `OSER10.FCLK`? | **Measured: no.** `clk_5x` cannot reach `X146Y25/FCLKA`. |
| Can an ordinary input pin drive `OSER10.FCLK` instead? | **Measured: no.** Same `FCLKA` dead end. |
| Can `CLKDIV2`/`CLKDIV`/`BUFG`/global-clock workarounds reach `FCLKA`? | **Measured: no.** All fail with the exact errors in §6. |
| Can `gowin_pack` be reached? | **Measured: no** for a routed design. It fails on the unrouted JSON. |
| Is there any working OSS HDMI/TMDS data path today? | **No.** The clock lane alone (no `OSER10`) routes and packs, but the data serializer does not. |
| Recommended path | **Gowin EDA vendor flow** for HDMI, or **VGA** (`PLL_IMPL=0`) as the OSS fallback. |

---

## 2. Environment

Recorded from the host used for the probe:

| Item | Value |
|---|---|
| Base commit | `48dfa6e` (`feat/hdmi-oss-probe` worktree) |
| Probe date | 2026-12-05 |
| nextpnr | `nextpnr-0.11.1-134-ge8cf7979` (`nextpnr-himbaechel`) |
| Yosys | `0.71+140 (git sha1 0aea618d4)` |
| Device | `GW5AT-LV60PG484AC1/I0` |
| Chipdb | `.../share/nextpnr/himbaechel/gowin/chipdb-GW5AT-60B.bin`, 20,549,508 bytes |
| apycula data inspected | `GW5AT-60B.msgpack.xz` from the same OSS CAD Suite |

`--vopt family=GW5A` **without** `--chipdb` fails (`chipdb-GW5A.bin` is not
present).  Use the device auto-detection, `--vopt family=GW5AT-60B`, or an
explicit `--chipdb` path.

---

## 3. Design under test

The probe is intentionally one data lane, one PLL, one 10-bit serializer, and
one differential clock output.  Nothing from the BESM-6 SoC is included.

| File | Role |
|---|---|
| `fpga/tang60k/probe/tmds_pll_probe.sv` | `PLLA` + `OSER10` + `ELVDS_OBUF`; PLLA forced to `PLL_R[0]` with `(* BEL = "X144Y37/PLL" *)`. |
| `fpga/tang60k/probe/tmds_pll_probe_tlvds.sv` | Same with `TLVDS_OBUF` (Dock TMDS pins are true-LVDS pins). |
| `fpga/tang60k/probe/tmds_probe.cst` | `clk` V22, `tmds_d_p` J14/H14, `tmds_clk_p` G15/G16, lock LED R14. |
| `fpga/tang60k/probe/tmds_clk_probe.sv` / `.cst` | Control without a PLL: `PCLK` = V22, `FCLK` = another input pin. |
| `fpga/tang60k/probe/tmds_clkonly_probe.sv` / `.cst` | Control with `PLLA` + `TLVDS_OBUF` clock lane only, no `OSER10`. |
| `fpga/tang60k/probe/run_probe.ps1` | Exact command sequence for the recorded runs. |

The PLL in these files is a **probe PLL**, not a board-valid 640×480 clock
plan.  Its `IDIV/FBDIV/ODIV/MDIV` values came from the throw-away prior probe
and are not claimed to be the correct 25.175/125.875 MHz set; routing is
independent of the exact frequency.  A board build must regenerate the PLL in
Gowin IP Core Generator.

---

## 4. Measured results

All commands below were run in a temp directory with the probe files copied
from `fpga/tang60k/probe/`.  Logs are summarised; the failing lines are quoted
verbatim.

### 4.1 Synthesis — succeeds

```powershell
yosys -p "read_verilog -sv tmds_pll_probe.sv; synth_gowin -family gw5a -top tmds_pll_probe -json tmds_pll_probe.json"
```

Result: one `PLLA`, one `OSER10`, two `ELVDS_OBUF` (or `TLVDS_OBUF`).  No
error.

### 4.2 Pack-only — succeeds

```powershell
nextpnr-himbaechel --device GW5AT-LV60PG484AC1/I0 `
  --chipdb C:\tools\b6-toolchain\oss-cad-suite\share\nextpnr\himbaechel\gowin\chipdb-GW5AT-60B.bin `
  --json tmds_pll_probe.json --vopt family=GW5AT-60B --vopt cst=tmds_probe.cst `
  --pack-only --write tmds_pll_packed.json -l tmds_pll_pack.log
```

Tail of the log:

```text
Info: Device utilisation:
Info:                  IOB:      16/    285     5%
Info:             IOLOGICI:       0/    306     0%
Info:             IOLOGICO:       1/    306     0%
Info:                 PLLA:       1/      3    33%
Info:                 BUFG:       1/     16     6%
Info: Program finished normally.
```

### 4.3 Placement-only (`--no-route`) — succeeds

Same command with `--no-route --write tmds_pll_placed.json`.  The routed JSON
contains:

```text
u_pll   PLLA    NEXTPNR_BEL = X144Y37/PLL
u_oser  OSER10  NEXTPNR_BEL = X146Y25/IOLOGICAO
```

`X144Y37/PLL` is the `PLL_R[0]` site (`row 37, col 144`); `X146Y25` is the
IOLOGIC tile next to the J14/H14 TMDS data pair.

### 4.4 Full routing — **the smallest failing step**

```powershell
nextpnr-himbaechel --device GW5AT-LV60PG484AC1/I0 `
  --chipdb C:\tools\b6-toolchain\oss-cad-suite\share\nextpnr\himbaechel\gowin\chipdb-GW5AT-60B.bin `
  --json tmds_pll_probe.json --vopt family=GW5AT-60B --vopt cst=tmds_probe.cst `
  --write tmds_pll_routed.json -l tmds_pll_route.log
```

Exact failure:

```text
Info: Routing globals...
Info: route clock net 'clk_5x', src:u_pll
Warning: Failed to route net 'clk_5x' from X144Y37/MPLLCLKOUT1 to X146Y25/FCLKA using dedicated routing.
Warning: Failed to route net 'u_oser_D9' from X37Y73/F5 to X146Y26/C3 using dedicated routing.
Warning: Failed to route net 'u_oser_D2' from X39Y73/F5 to X146Y25/C4 using dedicated routing.
Warning: Failed to route net 'clk_pix' from X144Y37/MPLLCLKOUT0 to X146Y23/D1 using dedicated routing.
Warning: Failed to route net 'clk_pix' from X144Y37/MPLLCLKOUT0 to X146Y25/CLK0 using dedicated routing.
Warning: Failed to route net 'clk_pix' from X144Y37/MPLLCLKOUT0 to X146Y26/CLK0 using dedicated routing.
Warning: Failed to find a route for arc 0 of net clk_5x.
ERROR: Routing design failed.
7 warnings, 1 error
```

With `--debug`, the failing arc is explicit:

```text
Routing arc 0 on net clk_5x (1 arcs total):
  source ... X144Y37/MPLLCLKOUT1
  sink ..... X146Y25/FCLKA
Warning: Failed to find a route for arc 0 of net clk_5x.
```

The `u_oser_D9`/`u_oser_D2` warnings are non-fatal dedicated-routing misses
for two data bits; the fatal item is the clock.

The **same failure** occurs if the PLL is left at the placer's default slot
(`X144Y64/MPLLCLKOUT1`, slot 2) or forced to the DDR PLL slot
(`X72Y73/MPLLCLKOUT1`, slot 18).  It is not specific to `PLL_R[0]`.

### 4.5 `gowin_pack` — cannot be reached

`gowin_pack` needs the `ROUTING` attributes that nextpnr writes only after a
successful route.

Pack-only JSON:

```text
File ".../apycula/gowin_pack.py", line 400, in get_pips
    routing = net['attributes']['ROUTING']
KeyError: 'ROUTING'
```

Placed-but-not-routed JSON:

```text
File ".../apycula/gowin_pack.py", line 2173, in set_iologic_bel_fclk
    ... .get(cell.attrs['IOLOGIC_FCLK'], 'UNKNOWN')
KeyError: 'IOLOGIC_FCLK'
```

So `--pack-only` + `gowin_pack` is not a workaround: the packer cannot infer
the missing clock routing or the `IOLOGIC_FCLK` setting.

### 4.6 Controls

**No PLL: drive `FCLK` from an ordinary input pin.**  `tmds_clk_probe.sv`
uses `PCLK=V22`, `FCLK=T3`.  Full routing fails:

```text
Warning: Failed to find a route for arc 0 of net fclk_IBUF_I_O.
ERROR: Routing design failed.
3 warnings, 1 error
```

This is the key control: even a normal I/O pin cannot reach `FCLKA`, so the
problem is the IOLOGIC clock sink, not merely the PLL site.

**CLKDIV2 between the PLL and `FCLK`.**  Adding
`CLKDIV2 u_div2 (.HCLKIN(clk_5x), .RESETN(1'b1), .CLKOUT(clk_fclk))` and using
`clk_fclk` as `OSER10.FCLK` fails during the custom HCLK placer:

```text
Info: CLKDIV2 out:u_div2:CLKOUT
Info: Custom HCLK Placer: Found HCLK user: u_oser
Info: Custom HCLK Placer: Unable to place HCLK cell u_div2; no BELs available to implement cell type CLKDIV2
ERROR: Unable to place cell 'u_div2', no BELs remaining to implement cell type 'CLKDIV2'
```

**Clock-only build (no `OSER10`).**  A PLL + `TLVDS_OBUF` on G15/G16 routes and
packs:

```text
Info: PLLA: 1/3  33%
Warning: Failed to route net 'clk_pix' from X144Y37/MPLLCLKOUT0 to X146Y23/D1 using dedicated routing.
Info: Program finished normally.
1 warning, 0 errors
```

`gowin_pack -d GW5AT-60B` then exits 0 and writes a 17,308,110-byte `.fs`.
The same works for `TLVDS_OBUF` on the data pair J14/H14.  This proves the PLL
and true-LVDS output path are buildable; **only the `OSER10` data lane fails.**

---

## 5. Constraint-syntax findings (measured on this nextpnr)

The Gowin CST parser in this nextpnr build only implements `IO_LOC`,
`IO_PORT`, `CLOCK_LOC`, `INS_LOC ...SIDE[n]` (for `CLKDIV`), and
`USE_ADC_SRC`.  The results:

| Constraint | Result |
|---|---|
| `INS_LOC "u_pll" PLL_R[0];` | `Warning: Invalid constraint: INS_LOC "u_pll" PLL_R[0];` — ignored. |
| `INS_LOC "u_pll" R37C144[0][A];` | Parsed but **no-op** for a PLL; `Constrained 0 LUTFF pairs`, PLL stays at the placer site. |
| `IO_LOC "u_pll" PLL_R[0];` | `ERROR: Pin PLL_R[0] not found (pin# style)`. |
| `INS_LOC "clk" R37C144[0][A];` | No-op; does not place the clock. |
| `CLOCK_LOC "clk" BUFG[0];` | Marks the net as a clock; does not place or move the PLL. |
| `(* BEL = "X144Y37/PLL" *) PLLA ...` | **Works**: Yosys propagates the `BEL` attribute and nextpnr binds the PLL to `X144Y37/PLL` (`PLL_R[0]`).  Routing still fails. |

The Sipeed `NEO_DOCK.cst` uses the vendor form:

```text
INS_LOC "u_tmds_pll/PLLA_inst" PLL_R[0];
INS_LOC "Gowin_PLL_m0/PLLA_inst" PLL_B[1];
```

Those named-site constraints cannot be translated directly into this
nextpnr; only the Yosys `BEL` attribute reached `PLL_R[0]`.  The `BEL`
attribute is a probe aid, not a fix.

OSER10/IOLOGIC placement itself cannot be constrained directly: it follows
the constrained output pad.  `IO_LOC "tmds_d_p" J14,H14` + `IO_PORT ...
IO_TYPE=LVCMOS33D` is the only site-selection mechanism; there is no
`IO_LOC`/`INS_LOC` form for `FCLK`/`PCLK`.

---

## 6. Workarounds tried

| Workaround | Result |
|---|---|
| Force PLL to `PLL_R[0]` via `(* BEL = "X144Y37/PLL" *)` | Places there; `clk_5x → FCLKA` still fails. |
| Force PLL to slot 2 (`X144Y64/PLL`) | Same failure. |
| Force PLL to slot 18 (`X72Y73/PLL`, `PLL_B[1]`) | Same failure. |
| `--vopt disable_gp_clock_routing` | Same failure; BUFG count 0/16. |
| `CLOCK_LOC "clk_pix" BUFG[0]; CLOCK_LOC "clk_5x" BUFG[1];` | BUFG 3/16; `clk_5x` from `X0Y32/CLK1` to `FCLKA` still fails: `ERROR: Can't route the clk_5x net. It might be worth removing the BUFG buffer flag.` |
| `CLKDIV2` between PLL and `FCLK` | `Unable to place ... no BELs available to implement cell type 'CLKDIV2'`. |
| `--placer-heap-beta 0.8` | Same `clk_5x → FCLKA` failure; the placer is not the issue. |
| Drive `FCLK` from an ordinary input pin (no PLL) | Same `FCLKA` dead end. |
| `gowin_pack` on pack-only / no-route JSON | Fails with `KeyError: 'ROUTING'` / `KeyError: 'IOLOGIC_FCLK'`. |
| `ELVDS_OBUF` on the Dock TMDS pins | `gowin_pack` rejects it: `X146Y23/IOBA (tmds_clk_p_OBUF_O) cannot be placed - location is a True LVDS pin`. |
| `TLVDS_OBUF` on the Dock TMDS pins | Fixes the pack-time true-LVDS check; clock lane packs, data lane still fails at `FCLKA`. |

No tested CST/option combination makes the OSS flow route `PLL → IOLOGIC
FCLK` on this device/chipdb.

---

## 7. Static chipdb analysis (why it fails)

These are source/data inspections, not new P&R runs:

1. `apycula/chipdb.py` lists exactly three `GW5AT-60B` PLL slots:
   `(64,144,2,'old_style')`, `(37,144,3,'old_style')`, `(73,72,18,'PllRB')`.
   Its comment identifies `(37,144)` as the Sipeed `cam_dvi` TMDS PLL
   (`PLL_R[0]`) and `(73,72)` as the DDR PLL (`PLL_B[1]`).  The PLL is a
   synthetic `PLL` bel at that grid cell.
2. `gowin_arch_gen.py` maps the IOLOGIC `FCLK` port to wire `FCLKA`
   (`IOLOGICA`) or `FCLKB` (`IOLOGICB`).  On the J14/H14 tile nextpnr packs
   `OSER10` into `IOLOGICAO`, so its fast-clock input is `FCLKA`.
3. In the shipped `GW5AT-60B.msgpack.xz`, `len(device.hclk_pips) == 0`, and a
   full scan of `pips`, `clock_pips`, and `alonenode` finds **no pip whose
   source or destination is `FCLK`**.  The HCLK switch matrix that would feed
   `FCLKA` is not present in this chipdb.
4. Consequently, `GowinUtils::find_connected_bels()` from the `OSER10.FCLK`
   pin finds no `CLKDIV2` candidates (confirmed by the `no BELs available`
   error), and `route_direct_net()` cannot connect `MPLLCLKOUT1` to `FCLKA`.
5. `pack_pll()` only pre-places a PLL when `get_pll_bel(CLKIN driver)`
   returns a direct pad connection.  For V22 that lookup returns `NULL`
   (`PLL clkin driver:clk_IBUF_I at X116Y73/IOBB, PLL bel:NULL`), so the
   PLLA is left to the general placer.  The placer has no notion of which
   PLL slot can reach the TMDS IOLOGIC `FCLK`.
6. `cst.cc` matches `INS_LOC "...R#C#[z][A/B]"` and `INS_LOC
   "...SIDE[n]"`, but the `insloc` case is not implemented in the switch;
   only `CLKDIV`/HCLK handling uses the location.  Named sites such as
   `PLL_R[0]` fail the regex and produce `Invalid constraint`.

This explains both observations: the PLL can be packed/placed and the
clock-only lane can be routed, but the `OSER10` `FCLK` sink is unreachable.

---

## 8. What works, what does not

**Measured to work (in this probe):**

- Yosys `synth_gowin -family gw5a` of `PLLA` + `OSER10` + `ELVDS_OBUF` /
  `TLVDS_OBUF`.
- `nextpnr-himbaechel --pack-only`: `PLLA 1/3`, `IOLOGICO 1/306`.
- `nextpnr-himbaechel --no-route`: PLL and OSER10 placement.
- `PLLA` + `TLVDS_OBUF` clock lane (no `OSER10`) routes and `gowin_pack`
  produces a bitstream.
- `TLVDS_OBUF` on the Dock true-LVDS pins avoids the apycula
  `ELVDS` placement error.

**Measured not to work:**

- Any clock (PLL output, `BUFG`/global clock, `CLKDIV2`, or ordinary input
  pin) reaching `OSER10.FCLK` at `X146Y25/FCLKA`.
- Full routing of the TMDS data lane.
- `gowin_pack` on an unrouted design.
- Direct use of the Sipeed `PLL_R[0]`/`PLL_B[1]` named-site CST syntax.

**Not claimed:**

- No working HDMI/DVI output, monitor detection, eye diagram, or board test.
- No correct 640×480 PLL frequency plan (the probe PLL values are not the
  board plan).
- No timing closure, PLL lock on hardware, VCCX/electrical check, or
  bitstream validity for the data lane.
- No claim that the clock-only `.fs` would produce a useful HDMI clock on a
  board (it has no data lanes and the probe PLL is not the board PLL).

---

## 9. Precise next step

### 9.1 Primary: Gowin EDA vendor flow (only path currently known to route PLL→IOLOGIC)

1. In Gowin IP Core Generator, generate a `PLLA` from the Dock 50 MHz (V22)
   with `CLKOUT0` ≈ 25.175/25.2 MHz and `CLKOUT1` ≈ 125.875/126 MHz.
2. Use the Gowin DVI TX IP (or a Gowin-EDA `OSER10` + `TLVDS_OBUF` PHY) and
   the `INS_LOC ... PLL_R[0]` site constraint that Gowin EDA accepts.
3. Add the Dock TMDS pins, set **VCCX = 1.8 V** (a P&R device setting; keep
   the TMDS bank at 3.3 V), and HPD K13.  See [`hdmi-tx.md`](hdmi-tx.md) §6.
4. Fit, program, and test with a 640×480-capable monitor.  Until then, no
   HDMI claim.

### 9.2 OSS fix required before any OSS HDMI claim

This is a **chipdb/tool gap**, not an RTL bug:

1. nextpnr/apicula must populate the `GW5AT-60B` HCLK→IOLOGIC `FCLK`
   routing (`hclk_pips` / clock pips), so an `OSER10.FCLK` can be driven by a
   PLL, `CLKDIV2`, or `BUFG`.
2. nextpnr must accept the vendor named-site form
   `INS_LOC "cell" PLL_R[0]` (or document a supported `BEL` attribute), and
   ideally make the PLL placer aware of the IOLOGIC `FCLK` it serves.
3. The wrapper should use `TLVDS_OBUF` (not `ELVDS_OBUF`) on the Dock
   true-LVDS TMDS pins, or the CST must select the true-LVDS buffer variant.
4. Then rerun the exact failing command in §4.4.  No HDMI claim until it
   routes, `gowin_pack` succeeds, and a board test passes.

### 9.3 Fallback: VGA

The VGA path (`PLL_IMPL=0`, 25 MHz divide-by-2 stub, R-2R DAC) remains the
OSS-buildable video path.  It is not HDMI and has its own analog caveats
(see [`board-bringup.md`](board-bringup.md)).

---

## 10. Measured / inferred / not claimed

| Statement | Label |
|---|---|
| Yosys elaborates and `--pack-only` packs `PLLA`+`OSER10` | **Measured** |
| `--no-route` places PLL at `X144Y37/PLL` and `OSER10` at `X146Y25/IOLOGICAO` | **Measured** |
| Full route fails at `clk_5x` → `X146Y25/FCLKA` | **Measured** (exact log in §4.4) |
| An ordinary input pin also cannot drive `FCLKA` | **Measured** |
| `CLKDIV2` cannot be placed to serve `FCLKA` | **Measured** |
| `BUFG`/`CLOCK_LOC` still cannot reach `FCLKA` | **Measured** |
| PLL-slot variants all fail identically | **Measured** |
| `gowin_pack` fails without routing (`ROUTING`/`IOLOGIC_FCLK`) | **Measured** |
| `PLLA` + `TLVDS_OBUF` clock-only lane routes and packs | **Measured** (17,308,110-byte `.fs`) |
| `ELVDS_OBUF` is rejected on the true-LVDS Dock pins | **Measured** |
| `INS_LOC PLL_R[0]` is not supported; `R#C#[A/B]` is a no-op for PLL | **Measured + source-inspected** |
| `(* BEL = "X144Y37/PLL" *)` moves the PLL to `PLL_R[0]` | **Measured** |
| The `GW5AT-60B` chipdb has no HCLK→`FCLK` pips | **Static inspection** (apycula data + source) |
| The OSS flow can build working HDMI today | **Not claimed / false** |
| Board test, timing closure, PLL lock, VCCX | **Not claimed** |

---

## 11. Reproduction

The probe files are in [`../fpga/tang60k/probe/`](../fpga/tang60k/probe/).
`run_probe.ps1` contains the full sequence.  The smallest failing command is
reproduced in §4.4.

Key gotchas found while constructing the probe:

- Leave `PLLA.MDRDO` unconnected.  Attaching it to an unused wire produced
  `ERROR: No wire found for port MDRDO0 on source cell u_pll` before any
  clock routing was attempted.  This is a probe-construction issue, not an
  RTL/board blocker.
- `--vopt family=GW5A` without `--chipdb` tries `chipdb-GW5A.bin` (missing).
  Use `family=GW5AT-60B` (or omit `family`, which auto-detects the device).
- Do not run the probe while a large synthesis job is using host RAM; the
  design is tiny but nextpnr still allocates a few hundred MB.

---

## 12. Licensing / provenance

- The probe RTL/CST/script in `fpga/tang60k/probe/` are original MIT-licensed
  probe files.  No Sipeed RTL, Gowin DVI TX IP, generated PLL wrapper, or
  Sipeed bitstream is committed.
- The `GW5AT-60B` PLL-slot facts and the `cam_dvi` `PLL_R[0]`/`PLL_B[1]`
  mapping come from the apycula chipdb comments (open source), not from
  vendored Sipeed files.
- The Sipeed CST is referenced only for the named-site syntax and pin facts;
  it is not copied.
