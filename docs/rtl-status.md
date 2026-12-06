# RTL status (pointer)

Canonical status lives in [`verification.md`](verification.md),
[`performance.md`](performance.md) and
[`release-checklist.md`](release-checklist.md). This file keeps the
machine-readable conservative markers the test suite checks.

verified=false
hardwareOsBootProven=false
timingStatus=unknown

Full-machine routed **measurement-top** bitstream exists (8.33 MHz SoC /
25 MHz pixel attempt). Per-domain routed timing is not closed: `clk_soc`
8.603 MHz passes 8.333, `clk_pix` 19.206 MHz fails 25 MHz in the pre-E1
netlist; the integrated rebuild (E1 + page RAM + reset replication) measured
29.18 MHz pixel pre-route and is being routed. No board bitstream, no board
run and no hardware claim is made.
