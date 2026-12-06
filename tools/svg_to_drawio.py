#!/usr/bin/env python3
"""Convert the architecture SVG (rect/text/line/polyline only) into a draw.io file.

The generated .drawio keeps the SVG coordinates and colors, groups text lines
into the rectangle that contains them, and turns lines/polylines into floating
edges with waypoints.  It is a starting point for manual editing in draw.io,
not a lossless SVG import.
"""
from __future__ import annotations

import argparse
import html
import xml.etree.ElementTree as ET
from pathlib import Path

SVG = "{http://www.w3.org/2000/svg}"


def _f(el, name, default=0.0):
    return float(el.get(name, default))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("svg")
    ap.add_argument("out")
    args = ap.parse_args()

    root = ET.parse(args.svg).getroot()
    rects = []
    for r in root.iter(SVG + "rect"):
        x, y, w, h = _f(r, "x"), _f(r, "y"), _f(r, "width"), _f(r, "height")
        if w * h < 400 or w > 2200:  # skip swatches and the page background
            continue
        rects.append(
            {
                "x": x, "y": y, "w": w, "h": h,
                "fill": r.get("fill", "#ffffff"),
                "stroke": r.get("stroke", "#94a3b8"),
                "texts": [],
            }
        )

    free_texts = []
    for t in root.iter(SVG + "text"):
        # Rotated field lists become unreadable when the transform is dropped;
        # the stage strip already has a short horizontal label, so skip them.
        if "rotate" in (t.get("transform") or ""):
            continue
        x, y = _f(t, "x"), _f(t, "y")
        content = "".join(t.itertext()).strip()
        if not content:
            continue
        fs = float(t.get("font-size", 11))
        bold = (t.get("font-weight") in ("bold", "700")) or fs >= 13
        owner = None
        best = None
        for r in rects:
            if r["x"] - 2 <= x <= r["x"] + r["w"] + 2 and r["y"] - 2 <= y <= r["y"] + r["h"] + 4:
                area = r["w"] * r["h"]
                if best is None or area < best:
                    best, owner = area, r
        if owner is not None:
            owner["texts"].append((y, x, content, fs, bold))
        else:
            free_texts.append((x, y, content, fs, bold))

    cells = []
    n = 0

    def add(vertex_xml: str) -> None:
        nonlocal n
        cells.append(vertex_xml)

    for r in rects:
        r["texts"].sort(key=lambda v: (v[0], v[1]))
        lines = [v[2] for v in r["texts"]]
        fs = max((v[3] for v in r["texts"]), default=11)
        value = html.escape("<br>".join(lines), quote=False)
        style = (
            "rounded=1;whiteSpace=wrap;html=1;align=left;verticalAlign=top;"
            f"spacing=6;fillColor={r['fill']};strokeColor={r['stroke']};"
            f"fontSize={fs:g};"
        )
        add(
            f'<mxCell id="b{n}" value="{value}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{r["x"]:g}" y="{r["y"]:g}" width="{r["w"]:g}" height="{r["h"]:g}" as="geometry"/>'
            "</mxCell>"
        )
        n += 1

    for x, y, content, fs, bold in free_texts:
        value = html.escape(content, quote=False)
        weight = "fontStyle=1;" if bold else ""
        style = f"text;html=1;align=left;verticalAlign=middle;fontSize={fs:g};{weight}"
        w = max(40.0, len(content) * fs * 0.55)
        h = fs * 1.6
        add(
            f'<mxCell id="t{n}" value="{value}" style="{style}" vertex="1" parent="1">'
            f'<mxGeometry x="{x:g}" y="{y - fs * 1.2:g}" width="{w:g}" height="{h:g}" as="geometry"/>'
            "</mxCell>"
        )
        n += 1

    for el in list(root.iter(SVG + "line")) + list(root.iter(SVG + "polyline")):
        if el.tag == SVG + "line":
            pts = [(_f(el, "x1"), _f(el, "y1")), (_f(el, "x2"), _f(el, "y2"))]
        else:
            nums = [float(v) for v in el.get("points", "").replace(",", " ").split()]
            pts = list(zip(nums[0::2], nums[1::2]))
        if len(pts) < 2:
            continue
        stroke = el.get("stroke", "#475569")
        dash = ";dashed=1" if el.get("stroke-dasharray") else ""
        style = (
            "endArrow=block;endFill=1;html=1;rounded=0;"
            f"strokeColor={stroke};strokeWidth=2{dash};"
        )
        (sx, sy), (tx, ty) = pts[0], pts[-1]
        way = "".join(
            f'<mxPoint x="{px:g}" y="{py:g}"/>' for px, py in pts[1:-1]
        )
        add(
            f'<mxCell id="e{n}" style="{style}" edge="1" parent="1">'
            f'<mxGeometry relative="1" as="geometry">'
            f'<mxPoint x="{sx:g}" y="{sy:g}" as="sourcePoint"/>'
            f'<mxPoint x="{tx:g}" y="{ty:g}" as="targetPoint"/>'
            + (f'<Array as="points">{way}</Array>' if way else "")
            + "</mxGeometry></mxCell>"
        )
        n += 1

    body = "".join(cells)
    out = (
        '<mxfile host="app.diagrams.net" type="device">'
        '<diagram id="besm6-pipeline-soc" name="Pipeline + SoC">'
        '<mxGraphModel dx="2240" dy="1580" grid="0" gridSize="10" guides="1" '
        'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
        'pageWidth="2240" pageHeight="1580" math="0" shadow="0">'
        "<root>"
        '<mxCell id="0"/>'
        '<mxCell id="1" parent="0"/>'
        f"{body}"
        "</root></mxGraphModel></diagram></mxfile>"
    )
    Path(args.out).write_text(out, encoding="utf-8", newline="\n")
    print(f"wrote {args.out}: {len(rects)} boxes, {len(free_texts)} free texts, {n - len(rects) - len(free_texts)} edges")


if __name__ == "__main__":
    main()
