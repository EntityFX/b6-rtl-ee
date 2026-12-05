# Tang Mega 60K (GW5AT-60B) — final readiness plan

Status: **plan + acceptance criteria**.  Nothing here is a board claim yet.
This file defines what "готово под 60B" means, the exact artifacts, the
build configuration, and the fallbacks.

## 1. Definition of done (must pass)

A 60B release is ready when **all** of these exist and agree:

1. **Bitstream** `besm6_tang60k_console.fs` built with
   `gowin_pack -d GW5AT-60B` from a routed JSON, plus SHA-256.
2. **P&R report** on `GW5AT-LV60PG484AC1/I0` with the real Dock CST:
   LUT4 ≤ 59,904, ALU ≤ 44,928, BSRAM ≤ 118, DFF ≤ 59,904, and a reported
   fmax/WNS.  `--timing-allow-fail` is acceptable only if fmax/WNS are stated.
3. **Functional RTL configuration**: `MEM_PROFILE=0` (32K), `DRUM_ON_SD=1`,
   `SD_MENU=0` (legacy raw SD; the FAT menu is a 138K feature),
   `PIPE_CORE=1`, `VIDEO_ENABLE=0`, `BESM6_PRINT_ONLY` +
   `BESM6_PRINT_NO_REAL` (print without the 192-bit real formatter; media off).
4. **Tests green**: the SD/media/loader suite, Tang 60K `run_checks.ps1`,
   the core `.dub` regression, and the FPU/CDC suites.
5. **Bring-up pack**: flash instructions, FAT SD image with a `.JOB`, UART
   terminal settings, key/LED map, expected boot log, and a failure-triage
   table.
6. **Docs**: `docs/status.md`, `docs/area-breakdown.md`, `docs/board-bringup.md`
   updated with the measured 60B numbers and the honest non-claims.

Physical board validation is **not** required for this definition; it is
listed as the next step and needs hardware.

## 2. Build configuration

| Knob | 60B value | Why |
|---|---|---|
| `MEM_PROFILE` | `0` (32K) | 32K = 96 BSRAM; 64K/128K do not fit |
| `DRUM_ON_SD` | `1` | no DDR3 on the buildable path |
| `SD_MENU` | `0` for 60B | legacy raw SD; FAT/`.JOB` menu is a 138K feature |
| `PIPE_CORE` | `1` | CPI 2.9194 vs 4.190 |
| `VIDEO_ENABLE` | `0` for the console build | VGA pin map not verified |
| `VIDEO_COMPACT` | `1` if the video stretch is built | 5 BSRAM |
| `BESM6_PRINT_ONLY` + `BESM6_PRINT_NO_REAL` | `1` | print `*64` without the 192-bit real formatter; media off |
| `CLK_HZ` | `25_000_000` | `PLL_IMPL=0` 50/2 stub |
| `PLL_IMPL` | `0` for OSS | Gowin PLLA is a separate vendor build |

BSRAM budget: 96 (32K main) + 3 (SD page cache) = **99/118**; add 5 for
compact video → **104/118**.

## 3. Acceptance artifacts

| Artifact | Path (to be produced) |
|---|---|
| routed JSON | `fpga/tang60k/logs/<run>/…-routed-*.json` |
| P&R report | `fpga/tang60k/logs/<run>/…-report-*.json` |
| bitstream | `fpga/tang60k/logs/<run>/besm6_tang60k_console.fs` |
| SHA-256 | alongside the bitstream |
| bring-up pack | `docs/tang60b-bringup.md` + `tools/` image |
| test log | `docs/status.md` section + raw log path |

## 4. Execution order

1. **Functional console synth** (`BESM6_NO_HOSTED_MATH=1`, print/media,
   `memory_map`) → JSON.  In progress.
2. **P&R 60B**: `GW5AT-LV60PG484AC1/I0`, `tang60k_dock.cst`,
   `--top besm6_tang60k_console_top`, beta 0.5/0.8/1.0, `-NoSdc`, freq 25.
3. **gowin_pack -d GW5AT-60B** → bitstream.
4. **Tests** + **bring-up pack** + **docs**.
5. Optional **video stretch**: compact video with the 2x20P camera-header
   VGA mapping from `docs/vga-ps2-pinmap.md`; only after the console build
   passes, and marked as unverified until the header wiring is confirmed.

## 5. Fallbacks

- **Placement fails at 60B**: retry beta/seed; then reduce features
  (disable print/media or SD menu); the last resort is a 60K "console-min"
  with no video and no services.  Do not claim 60K fit until it routes.
- **Area over 59,904 LUT4**: the SD refactor already removed ~10K LUT4;
  remaining levers are FPU→DSP, `share`/`abc9`, and feature gating.
- **Video blocked**: OSS HDMI is not routable (`docs/hdmi-oss-probe.md`);
  VGA needs the 2x20P header schematic.  The console build is still a
  valid 60B machine (UART terminal + SD disk + keys).

## 6. Honest non-claims

- No physical board, monitor, SD card or keyboard has been tested.
- No HDMI on the OSS flow.
- No hosted transcendental math (`*50..*56`) with `BESM6_NO_HOSTED_MATH`.
- No native OS boot; the hosted `.dub` path is the target.
- 60B fmax/placement are now measured for the **no-service** console build;
  the full print/media console is still unproven.

## 7. Measured 60B result (no-service console)

First successful 60B P&R + `gowin_pack`, 2026-12-05:
`besm6_tang60k_console_top`, `BESM6_EXTERNAL_SERVICES=1` (print/media tied
off), ABC9 flow, `GW5AT-LV60PG484AC1/I0`, Dock CST, beta 0.8, seed 1.
The build used the **legacy SD store** (`SD_MENU=0`); `SD_MENU=1` is now
wired in the console top and requires the next build.

| Metric | Value |
|---|---:|
| LUT4 | **32 816 / 59 904 (54,8 %)** |
| DFF | 6 170 / 59 904 (10,3 %) |
| BSRAM | **99 / 118 (83,9 %)** |
| ALU | 3 024 / 44 928 (6,7 %) |
| fmax (SoC clock) | **26,55 МГц** (target 25, WNS **+2,33 нс**) |
| bitstream | `console_svc_abc9-b0.8-s1.fs`, 20 701 118 B |
| SHA-256 | `58CB389269BD88B06AD0B750F74B519AD9FBC842B5862E5008B4570155999A20` |

Artifacts: `fpga/tang60k/logs/pnr-Full-20261205-143854/` (gitignored build
output).  This is the no-service fit proof.

### 7.1 Final 60B console-min (print-only, legacy SD)

Second 60B P&R + `gowin_pack`, 2026-12-05:
`besm6_tang60k_console_top`, `BESM6_PRINT_ONLY` + `BESM6_PRINT_NO_REAL`,
`SD_MENU=0` (legacy raw SD), ABC9, `GW5AT-LV60PG484AC1/I0`, Dock CST,
beta 0.8, seed 1.

| Metric | Value |
|---|---:|
| LUT4 | **42 662 / 59 904 (71,2 %)** |
| DFF | 7 728 / 59 904 (12,9 %) |
| BSRAM | **99 / 118 (83,9 %)** |
| ALU | 3 544 / 44 928 (7,9 %) |
| fmax (SoC clock) | **26,47 МГц** (target 25, WNS **+2,22 нс**) |
| bitstream | `console_print_abc9-b0.8-s1.fs`, 20 628 934 B |
| SHA-256 | `D321F3552AB3045E8748508382E1960029D4EA6B59E45EDAE4CA104EC11C28C2` |

Artifacts: `fpga/tang60k/logs/pnr-Full-20261205-165057/`.

The full FAT menu + media console does **not** fit 60B: print + SD-menu
placement fails, and `besm6_media` alone is 66 943 LUT1-4.  That is the
138K profile.  The 60B console-min limits are: no FAT/`.JOB` menu (raw SD),
no media extracodes (`*70`), real number formats 3/11 trap, no video/HDMI.
