# 138K video pre-render fallback (design only)

This note specifies a fallback for the 25 MHz pixel path if the LUT-branch
pixel-counter change does not remove the remaining `debug_char` / `menu_char`
formatter cone.  **It is not implemented**; the existing full 128×48 video
tests must keep passing before this is attempted.

## 1. Why

The static 138K full-machine netlist (00fce95) had a 308-cell longest chain in
`u_video`.  The LUT branch (`opt/138k-lut`, merged into `fix/138k-pnr`) removes
the variable `hc/5`, `hc%5`, `vc/10`, `vc%10` from `fb_rd_addr`/`hc_d1`/
`vc_d1` with registered cell/pixel counters, and also removes the `/10`/`%10`
status-time formatting.  If a long formatter cone remains, it is the
`debug_char` / `mem_char` / `menu_char` function evaluated for every rendered
cell in the same clock as the framebuffer write.

## 2. Scheme

Add one **pre-render page RAM** for the DEBUG/MENU pages:

```
(* ram_style = "block" *) logic [15:0] pre_ram [0:6143];
// 128 columns x 48 rows x {attr[7:0], char[7:0]}
```

Two phases per frame, both inside vertical blanking:

1. **Format phase.** A small FSM iterates all 6144 cells, calls the existing
   `debug_char` / `mem_char` / `menu_char` / `status_char` functions, and writes
   `{attr, char}` into `pre_ram`.  It may take 2 (or more) pixel clocks per
   cell; the formatter path is no longer the pixel scan path, so it can be
   pipelined or run at a slower rate.
2. **Scan phase.** The existing renderer reads `pre_ram[rnd_idx]` exactly like
   `page0_mem`/`page1_mem`, selects it for `rnd_page==2/3`, and writes the
   framebuffer.  The scan path becomes a registered BSRAM read + page mux +
   framebuffer write, the same shape as the ACPU/TERM pages.

Budget: 6144 × 16 = 98,304 bits.  At 18,432 bits per `DPX9B`, that is **6
DPX9B blocks** (minimum 5.33).  The measured merged-branch full machine is
222/340 BSRAM (20 DPX9B + 2 SDPX9B + 192 SP + 8 SPX9); adding 6 gives
**228/340 (67.1 %), 112 free**.  If DEBUG and MENU need separate RAMs because a
page switch must preserve both, the cost is 12 blocks → 234/340 (68.8 %), 106
free.  Prefer one shared RAM and re-render on page change.

Timing: 6144 cells × 2 pixel clocks = 12,288 clocks = 0.49 ms at 25 MHz.  The
640×480 vblank is ~45 lines × 800 pixels = 36,000 clocks = 1.44 ms, so the
format phase plus the existing 6144-clock framebuffer render fits with ample
margin.  The scan phase has no formatter cone.

## 3. Feature and test impact

- ACPU/TERM pages, DEBUG registers, MEMORY dump and MENU remain full-featured;
  the formatter functions are reused, not removed.
- The pre-render RAM is written only during blanking; the scan reads it during
  active video.  A page switch invalidates `fb_valid` and re-runs the format
  phase before the next scan, matching the current behaviour.
- LUT count is roughly unchanged (the formatter logic moves from the scan path
  to the format engine); the win is the removed 25 MHz combinational cone.
- Validation: `tests/test_besm6_video_text.py`, `tests/test_besm6_video_text_wide.py`,
  `tests/test_besm6_tang_video_ui.py`, `tests/test_besm6_sim_screens.py`, plus a
  frame-dump comparison for DEBUG/MENU before and after.
- Do not implement while the 8.33 MHz full-machine bitstream or the current
  video tests are in flight; a page-RAM bug would be a visible regression.

## 4. Status

Design only.  The current branch keeps the existing renderer; the LUT-branch
registered counters are the first-line fix.
