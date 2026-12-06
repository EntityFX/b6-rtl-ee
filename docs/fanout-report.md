# Static net fan-out report

Source netlist: `C:\projects\b6-rtl-ee-138k-pnr\fpga\tang138k\logs\138k-8m33\besm6_tang138k_full_meas_8m33.json`  
Top module: `besm6_tang138k_full_meas_8m33_top`

Loads are input-pin connections in the mapped Yosys netlist. This is a
static structural count, not a delay or fmax measurement.

The table is the **pre-replication** mapped netlist (`_8m33.json`), not the
routed timing report.  The load counts below therefore show what the router
had to distribute before the RTL changes described later in this document.

| # | loads | class | clock | net | driver | source |
|---:|---:|---|---|---|---|---|
| 1 | 15,290 | clock | `dut.dut.clk_50m_i` | `dut.dut.clk_soc` | `DFF dut.dut.u_clock.g_stub.g_soc_div.soc_clk_q_DFF_Q.Q` | `besm6_tang_clock.sv` |
| 2 | 8,912 | reset | `dut.dut.clk_soc` | `dut.dut.dock_rst_n_i_LUT1_I0_F_DFFCE...FCE_CE_Q_LUT4_I1_F_MUX2_LUT5_I1_O` | `MUX2_LUT5 dut.dut.dock_rst_n_i_LUT1_...FCE_CE_Q_LUT4_I1_F_MUX2_LUT5_I1.O` | `besm6_print.sv (x1999)` |
| 3 | 5,062 | reset | `dut.dut.clk_soc` | `sd_cs_n_o_OBUF_O_I_LUT4_F_I2_LUT3_I0_F_DFFCE_CE_Q` | `MUX2_LUT5 dut.dut.dock_rst_n_i_LUT1_...FCE_CE_Q_LUT4_I3_F_MUX2_LUT5_I0.O` | `besm6_dub_menu.sv (x1705)` |
| 4 | 2,702 | clock | `dut.dut.clk_50m_i` | `dut.dut.clk_pix` | `DFF dut.dut.u_clock.g_stub.pix_clk_q_DFF_Q.Q` | `besm6_tang_clock.sv` |
| 5 | 2,611 | reset | `dut.dut.clk_pix` | `dut.dut.dock_rst_n_i_LUT2_I0_F_DFFCE...CE_DFFCE_CE_Q_LUT4_I3_F_LUT2_I1_F` | `LUT2 dut.dut.dock_rst_n_i_LUT2_I0_F_...CE_DFFCE_CE_Q_LUT4_I3_F_LUT2_I1.F` | `besm6_cdc_bundle.sv (x1241)` |
| 6 | 1,550 | logic | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide...1_F_LUT2_I1_F_LUT3_F_I2_LUT3_I1_F` | `LUT3 dut.dut.g_video_ui.u_video_ui.u...1_F_LUT2_I1_F_LUT3_F_I2_LUT3_I1.F` | `(techmap)` |
| 7 | 1,239 | clock-enable | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.dump_r...F_DFFCE_Q_CE_DFFCE_CE_Q_LUT4_I2_F` | `LUT4 dut.dut.g_video_ui.u_video_ui.d...F_DFFCE_Q_CE_DFFCE_CE_Q_LUT4_I2.F` | `besm6_tang_video_ui.sv (x729)` |
| 8 | 1,239 | clock-enable | `dut.dut.clk_pix` | `led_o_OBUF_O_7_I_LUT4_F_I2_LUT2_I1_F_DFFCE_D_Q_DFFCE_D_CE` | `LUT2 led_o_OBUF_O_7_I_LUT4_F_I2_LUT2_I1_F_DFFCE_D_Q_DFFCE_D_CE_LUT2_F.F` | `besm6_cdc_bundle.sv (x1239)` |
| 9 | 641 | logic | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide..._I1_LUT3_F_I2_LUT2_I1_F_LUT4_I3_F` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...I1_F_LUT3_F_I2_LUT3_I1_F_LUT2_F.F` | `(techmap)` |
| 10 | 584 | logic | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...LUT4_F_2_I0_DFFCE_Q_CE_DFFPE_CE_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui....SUM_LUT2_I0_F_DFFCE_D_Q_DFFCE_Q.Q` | `besm6_print.sv` |
| 11 | 530 | logic | `-` | `dut.dut.g_bsram.u_mem.mem.0.0_DI_LUT4_F_I3_LUT4_F_I0` | `ALU dut.dut.g_bsram.u_mem.mem.0.117_...UT3_I1_F_ALU_SUM_CIN_ALU_COUT.SUM` | `besm6_mem_controller.sv` |
| 12 | 496 | logic | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...LUT4_F_2_I0_DFFCE_Q_CE_DFFPE_CE_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui...._ALU_COUT_SUM_LUT2_I0_F_DFFCE_D.Q` | `besm6_print.sv` |
| 13 | 486 | reset | `dut.dut.clk_soc` | `sd_cs_n_o_OBUF_O_I_LUT4_F_I2_LUT3_I0..._F_DFFCE_D_Q_DFFCE_CE_Q_LUT2_I1_F` | `LUT2 sd_cs_n_o_OBUF_O_I_LUT4_F_I2_LU..._F_DFFCE_D_Q_DFFCE_CE_Q_LUT2_I1.F` | `besm6_media_sd_store.sv (x273)` |
| 14 | 465 | logic | `-` | `dut.dut.g_video_ui.u_video_ui.u_video.phys_gen1_DFFRE_Q_D_LUT3_F_I0` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...ALU_SUM_COUT_ALU_CIN_SUM_LUT2_F.F` | `(techmap)` |
| 15 | 453 | logic | `-` | `dut.dut.g_video_ui.u_video_ui.u_video.phys_gen0_DFFRE_Q_D_LUT3_F_I0` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...ALU_SUM_COUT_ALU_CIN_SUM_LUT2_F.F` | `(techmap)` |
| 16 | 432 | logic | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.dump_r..._I2_DFFCE_Q_D_DFFCE_Q_D_DFFCE_D_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui...._ALU_COUT_SUM_LUT4_I2_F_DFFCE_Q.Q` | `besm6_fpu_unit.sv` |
| 17 | 412 | clock-enable | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...Q_DFFCE_Q_1_D_LUT3_F_I2_LUT3_I2_F` | `LUT3 dut.dut.g_video_ui.u_video_ui.u...Q_DFFCE_Q_1_D_LUT3_F_I2_LUT3_I2.F` | `besm6_core_pipe.sv (x412)` |
| 18 | 271 | logic | `-` | `dut.dut.g_bsram.u_mem.mem.0.2_DI_LUT4_F_I3_LUT4_F_I1_LUT3_I1_F` | `ALU dut.dut.g_bsram.u_mem.mem.0.117_...LUT4_F_1_I1_LUT3_I1_F_ALU_SUM.SUM` | `besm6_mem_controller.sv` |
| 19 | 269 | logic | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide..._I1_LUT4_F_I3_LUT4_F_I3_LUT4_F_I1` | `LUT4 dut.dut.g_video_ui.u_video_ui.u...I2_LUT3_F_1_I2_LUT3_I2_F_LUT4_F.F` | `(techmap)` |
| 20 | 267 | logic | `-` | `dut.dut.g_video_ui.u_video_ui.u_vide...2_F_LUT4_F_I3_LUT4_F_I3_LUT3_I1_F` | `LUT4 dut.dut.g_video_ui.u_video_ui.u...ALU_SUM_CIN_ALU_COUT_SUM_LUT4_F.F` | `(techmap)` |
| 21 | 263 | clock-enable | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...D_LUT3_F_I2_LUT2_I1_F_LUT2_I1_2_F` | `LUT2 dut.dut.g_video_ui.u_video_ui.u...D_LUT3_F_I2_LUT2_I1_F_LUT2_I1_2.F` | `besm6_core_pipe.sv (x260)` |
| 22 | 260 | logic | `-` | `dut.dut.g_bsram.u_mem.mem.0.5_DI_LUT4_F_I3_LUT4_F_I1_LUT3_I1_F` | `ALU dut.dut.g_bsram.u_mem.mem.0.117_...3_LUT4_F_I1_LUT3_I1_F_ALU_SUM.SUM` | `besm6_mem_controller.sv` |
| 23 | 257 | logic | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...1_F_LUT2_I1_F_LUT3_F_I2_LUT3_I1_F` | `DFFCE dut.dut.g_video_ui.u_video_ui....1_F_LUT3_F_I2_LUT3_I1_F_DFFCE_Q.Q` | `besm6_print.sv` |
| 24 | 257 | logic | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide..._F_DFFCE_CE_Q_LUT4_I3_F_DFFCE_D_Q` | `DFFCE dut.dut.g_video_ui.u_video_ui...._F_DFFCE_CE_Q_LUT4_I3_F_DFFCE_D.Q` | `besm6_print.sv` |
| 25 | 257 | logic | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide...3_LUT4_F_I3_LUT4_F_I3_LUT4_F_1_I0` | `DFFCE dut.dut.g_video_ui.u_video_ui....1_Q_LUT3_I2_F_LUT4_I3_F_DFFCE_D.Q` | `besm6_print.sv` |
| 26 | 257 | logic | `dut.dut.clk_soc` | `dut.dut.g_video_ui.u_video_ui.u_vide..._LUT4_F_I3_LUT4_F_1_I0_LUT4_I2_I1` | `DFFCE dut.dut.g_video_ui.u_video_ui....2_F_LUT2_F_I1_LUT4_I2_F_DFFCE_D.Q` | `besm6_print.sv` |
| 27 | 249 | logic | `-` | `dut.dut.g_bsram.u_mem.mem.0.88_DI_LU...3_LUT4_I3_F_LUT3_F_1_I2_LUT2_I1_F` | `MUX2_LUT5 dut.dut.g_bsram.u_mem.mem...._F_1_I2_LUT2_I1_2_F_MUX2_LUT5_O.O` | `(techmap)` |
| 28 | 248 | logic | `-` | `dut.dut.g_video_ui.u_video_ui.dump_r..._I3_LUT4_F_I3_LUT4_F_I3_LUT4_F_I3` | `LUT2 dut.dut.g_sd_menu.u_sd_menu.u_l..._D_DFFCE_D_Q_DFFCE_D_Q_LUT2_F_1.F` | `(techmap)` |
| 29 | 246 | menu | `dut.dut.clk_soc` | `dut.dut.g_sd_menu.u_sd_menu.u_loader...B_3_LUT3_F_I2_LUT4_F_I2_DFFCE_Q_D` | `DFFCE dut.dut.g_sd_menu.u_sd_menu.u_...U_COUT_CIN_ALU_COUT_SUM_DFFCE_Q.Q` | `besm6_fat_dir_reader.sv` |
| 30 | 246 | menu | `dut.dut.clk_soc` | `dut.dut.g_sd_menu.u_sd_menu.u_loader...I1_LUT4_F_I1_DFFCE_Q_D_ALU_I0_SUM` | `DFFCE dut.dut.g_sd_menu.u_sd_menu.u_...COUT_CIN_ALU_COUT_SUM_DFFCE_Q_1.Q` | `besm6_fat_dir_reader.sv` |

## Reading the table

The post-flatten names are generated by Yosys/nextpnr, so the `net` and
`driver` columns are truncated.  The useful signal is the load count and the
consumer-pin mix:

- **Rows 1 and 4 are clocks.** `clk_soc` (15,290 loads) and `clk_pix`
  (2,702) stay on the clock network; they are not converted to enables and
  are not replicated here.
- **Row 2 is the SoC reset.** It is `soc_rst = rst | menu_hold`, in the
  `clk_soc` domain, with 8,912 loads.  Its consumers are the CPU/core-pipe,
  print/peripheral bridge, media, FPU, memory controller and MMU/boot
  registers (the source-file counts confirm this).
- **Row 3 is the always-on reset.** It is the raw `rst` synchronizer output
  in the `clk_soc` domain, with 5,062 loads.  Its consumers are the SD
  menu/loader, video/UI, CDC bundle and CDC FIFOs.
- **Row 5 is the pixel-domain reset.** It is `vid_rst` inside
  `besm6_tang_video_ui` (2,611 loads, `clk_pix`), split between the video
  text core and the bundled-data / character CDC destinations.
- **Row 13 is a local reset inside `besm6_media_sd_store`** (486 loads); it is
  not one of the top-level reset distribution nets and was left alone.
- **Rows 6, 9-12, 14-16, 18-20 and 22-28 are wide data/logic nets**
  (LUT/MUX/ALU inputs), not resets or enables.  The two 1,550/641-load nets
  are print/video pixel data; the rest are BSRAM/FPU/FAT data paths.
- **Rows 7, 8, 17 and 21 are clock-enable nets.**  The two 1,239-load
  enables are the bundled-data CDC scheduler (`bundle_send` / destination
  capture) in `besm6_tang_video_ui` and `besm6_cdc_bundle`.  They are
  combinational functions of the scheduler registers, not simple
  one-register enables.  More clock-enable nets appear below the top 30.
- **`menu` in the class column is a region hint from the generated name**,
  not a control-net classification.  Rows 29-30 are FAT directory/loader
  data nets; further loader data nets appear below the top 30.
- **`page_sel` / `fb_page_q` and `menu_active` are not top-30 nets.**  The
  largest `fb_page_q` net has only 57 loads; those control signals are local
  to the video/UI blocks.

## Replication implemented

The logic function is unchanged; only the physical distribution changes.

1. A reusable `besm6_reset_sync` module was added to
   `sv/rtl/platform/besm6_tang_clock.sv`.  It is the old inline
   `rst_sync_q`/`por_cnt_q` synchronizer, with `(* keep *)` on the state so
   Yosys `opt_merge` cannot fold the copies back together.
2. `sv/rtl/platform/besm6_tang138k_top.sv` builds **eight** copies
   (`rst_copy[0..7]`), all clocked by `clk_soc` and asynchronously asserted
   by `rst_async`:
   - `rst_copy[0..3]` -> four `soc_rst` copies (`| menu_hold`) passed to the
     SoC top;
   - `rst_copy[4]` -> BSRAM/DDR3/ext-SRAM memory;
   - `rst_copy[5]` -> SD menu, loader and media store;
   - `rst_copy[6]` -> video/UI (`besm6_tang_video_ui`);
   - `rst_copy[7]` -> drum store.
   The few top-level registers and the `soc_rst`/`uart_rx` logic keep the
   compatibility name `rst` (copy 0).
3. `sv/rtl/soc/besm6_soc_complete_top.sv` takes an optional `rst_repl_i[3:0]`.
   Its 19 submodules are split into four groups: CPU/bus, boot/MMU/service/
   supervisor/XC, memory controller, and peripheral bridge/UART/timer.
   Each group uses `rst_use[i] = rst_repl_i[i] | rst`, so an integration that
   ties `rst_repl_i` to `rst` (A200T, MONSYS, all testbenches) behaves exactly
   as before.
4. `sv/rtl/video/besm6_tang_video_ui.sv` builds **four** copies of the pixel-domain
   synchronizer (`vid_rst_copy[0..3]`):
   - copy 0 -> scroll/ready/dump control;
   - copy 1 -> status bundle CDC;
   - copy 2 -> dump/print/term FIFO CDC;
   - copy 3 -> `besm6_video_text` core.

All copies in a domain share the same clock and the same asynchronous reset
input, so they release on the same clock edge.  No reset is moved between
`clk_soc` and `clk_pix`, and no clock was converted to a clock-enable.

### What was deliberately not replicated

- The 1,239-load CDC enables are combinational scheduler decisions
  (`bundle_send` and the destination capture condition), not a simple driver
  register.  Duplicating them would duplicate the toggle-handshake state and
  risk changing CDC sequencing, so they were left alone.  They are reported
  here as the next candidate if a routed build shows them on a critical path.
- `page_sel`/`menu_active` are low-fanout local control signals and do not
  need physical replication.
- The 486-load local reset inside `besm6_media_sd_store` is internal to that
  block and was not touched in this change.

## Expected timing effect (not measured)

The 8.33 MHz profile-SDC P&R was still running when this change was made, so
**no fmax, WNS, TNS or routed-delay number is claimed**.  The next routed
build should show the reset nets split roughly as follows:

- `soc_rst`: 8,912 loads -> four groups, the largest being the CPU/bus group;
- always-on `rst`: 5,062 loads -> memory / menu / video / drum groups;
- `vid_rst`: 2,611 loads -> four pixel-domain groups.

That should lower reset net capacitance and routing congestion, and may
recover some of the reset-dominated delay, but only the next routed report can
confirm it.  The boot smoke, elaboration and paging checks only prove that the
reset function is unchanged.

## Verification performed

- `pwsh -NoProfile -File fpga/tang138k/run_checks.ps1` (Icarus only, no
  Yosys): 10/10 elaborations pass; boot smoke passes at 25 MHz and at
  8.33 MHz SoC / 25 MHz pixel (`boot cycles=111`); paging integration passes.
- `pytest -q tests/test_besm6_cdc.py tests/test_besm6_soc_complete.py
  tests/test_besm6_tang_video_ui.py tests/test_besm6_tang_clock.py`: 41 passed.
- `pytest -q tests/test_besm6_a200t.py tests/test_besm6_service_fabric.py`:
  pass (the unrelated `test_besm6_soc_monsys.py` still hits its pre-existing
  Icarus declaration-after-use errors in `tb_besm6_soc_monsys.sv`).

