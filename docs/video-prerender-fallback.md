# 138K video pre-render fallback (implemented for DEBUG/MENU)

This note specified a fallback for the 25 MHz pixel path.  The status bar and
the DEBUG/MENU page RAM are now implemented; the ACPU/TERM rings are unchanged.

## 1. Why

The static 138K full-machine netlist (00fce95) had a 308-cell longest chain in
`u_video`.  The LUT branch (`opt/138k-lut`, merged into `fix/138k-pnr`) removes
the variable `hc/5`, `hc%5`, `vc/10`, `vc%10` from `fb_rd_addr`/`hc_d1`/
`vc_d1` with registered cell/pixel counters, and also removes the `/10`/`%10`
status-time formatting.  If a long formatter cone remains, it is the
`debug_char` / `mem_char` / `menu_char` function evaluated for every rendered
cell in the same clock as the framebuffer write.

## 2. Scheme

### 2.1 Status bar first (cheap)

The measured merged-branch longest video chain (301 cells) runs through the
CPI 64-bit divider and the status formatter, not `fb_rd_addr`.  The status bar
is only the top two character rows: 2 × 128 × 16 = **4,096 bits**.  Pre-render
those 256 cells once per frame (or once per second for the time/CPI fields)
into 256×16 registers or **1 BSRAM**, and have the scan path read them.  This
removes `status_char`, the CPI/time/page formatting and the CPI divider cone
from the 25 MHz pixel path at a cost of ~1 BSRAM or 256 DFF.

### 2.2 DEBUG/MENU page RAM (implemented)

One shared **pre-render page RAM** serves DEBUG (registers or MEMORY) and MENU:

```
(* ram_style = "block" *) logic [15:0] page_ram [0:PAGE_RAM_CELLS-1];
// 128x48x16 = 98,304 bits in WIDE128; 80x30x16 = 38,400 bits otherwise
```

The format engine runs whenever the framebuffer renderer is idle, at three
pixel clocks per cell (address/read, capture, write).  It fills rows 2..FB_ROWS-1
from the existing `debug_char` / `mem_char` / `menu_char` functions and stores
`{attr, char}`.  A completed pass sets `page_pre_pending`; the vblank render
may start only when that snapshot is ready.  The snapshot is consumed by the
render, then the next pass starts.  The three-clock stage is what keeps the
dump-RAM read and the formatter out of the same edge; on the real 640x480
geometry the 18,432-clock wide pass fits before the 6,144-clock framebuffer
pass inside the ~36,000-clock vblank.  A base/sub-view/page change abandons a
partial pass rather than mixing two snapshots.

The existing renderer then reads `page_ram[rnd_idx]` for pages 2 and 3 exactly
like `page0_mem`/`page1_mem`; `fb_wdata = page_q`.  `debug_char`, `mem_char`
and `menu_char` are no longer referenced from the scan path.

Budget (estimate, module mapping deferred while the 8.33 MHz P&R owns the heavy
lock): 6,144 x 16 = 98,304 bits = **6 DPX9B** minimum for 128x48; the 80x30
array is 2,400 x 16 = 38,400 bits = **3 DPX9B**.  The gathered full-machine
figure is 222/340 BSRAM; adding the already-merged status bar (1), ACPU
scrollback (6) and this page RAM (6) gives **235/340**, 105 free.  This is an
estimate until the next module-level mapping; it is not a fit or P&R result.

Timing: 6,144 cells x 3 clocks = 18,432 clocks = 0.74 ms at 25 MHz; vblank is
~36,000 clocks = 1.44 ms.  The scan phase has no formatter cone.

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

The **status-bar pre-render** is implemented: a 256×16 single-port BSRAM
(1 block) is filled during active video and read by the vblank framebuffer
pass; the 64-bit RET/CYC fields come from sequential digit arrays instead of
`oct_field_char`.

The **DEBUG/MENU page RAM is implemented** in `perf/video-page-ram`: one shared
16-bit page array (page2/page3), formatted by a three-clock-per-cell engine
while the framebuffer renderer is idle, then scanned as `page_q`.  The status
RAM, ACPU scrollback ring, pixel counters and page0/page1 storage are
unchanged.  Directed framebuffer compare against the pre-change RTL gave
**0 differing cells** for DEBUG, MEMORY and MENU at both 128x48 and 80x30
(rows 2..47/29, chars+attributes).

Simulation only; module/full-machine fmax is not measured until the next
routed build.
