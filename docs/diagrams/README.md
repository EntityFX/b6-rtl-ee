# Architecture diagrams (draw.io sources)

Editable source for the detailed **pipeline + SoC** diagram:

- `besm6-pipeline-soc.drawio` — draw.io / diagrams.net source (generated from
  `../../besm6-pipeline-soc-architecture.svg` with
  `tools/svg_to_drawio.py`, then intended for manual cleanup).

Simple overview diagrams remain at the repository root as SVG:

- `../../besm6-machine-architecture.svg` — machine with peripherals.
- `../../besm6-core-architecture.svg` — pipeline stages only.

## Editing

Open the `.drawio` file in draw.io desktop or <https://app.diagrams.net>.
Suggested layout pass:

1. Widen the dense boxes (`besm6_arch_regs`, `EX — branch resolve`,
   `EX — экстракоды`, `Стадии и латентности`) by 20–30 px.
2. Shorten the rotated stage labels or move them beside the yellow strips.
3. Re-route the dashed control edges so they do not cross text.
4. Keep the legend colors: blue = data/stages, yellow = pipeline registers,
   green = control/hazard/formal, violet = memory/SoC/services,
   magenta = extracode services.

## Facts that must not regress

- `A[47:0]`, `Y[47:0]`, `R[5:0]`, **`C[14:0]`**, **`M0..M15[14:0]`**
  (C and M are 15-bit; M0 has no storage).
- Single commit point = MEM-WB; IF/ID/EX never write architectural state.
- Measured status must stay labelled: Tang routed pixel **19.206 MHz**
  (fails 25), SoC **8.603 MHz**; integrated pre-route pixel **29.18 MHz**
  (not routed); fetch retime **+0.213 CPI**, not merged.

## Export

Export **SVG** (text as text) and **PNG at 2×** into
`docs/images/architecture/` and reference the exported files from
`docs/architecture.md`. Keep the `.drawio` source next to this README.

## Conversion limitations

`tools/svg_to_drawio.py` groups SVG `<text>` lines into the rectangle that
contains them and turns `<line>`/`<polyline>` into floating edges with
waypoints. Rotated labels become horizontal, and edges are not attached to
shapes. Expect a short manual cleanup; do not treat the generated file as a
pixel-perfect import.
