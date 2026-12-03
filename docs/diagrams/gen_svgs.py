"""Architecture diagrams for the BESM-6 SoC.

Five diagrams (SoC, paging, A200T, Zynq, Tang) are laid out by ELK with
orthogonal edge routing, which minimises crossings and keeps lines continuous.
The processor schematic is hand-placed (bus rails).

Run:  python -X utf8 docs/diagrams/gen_svgs.py
Requires Node with elkjs; NODE_PATH must point at a node_modules that has it.
"""

from __future__ import annotations
import html
import json
import os
import pathlib
import subprocess
import tempfile

OUT = pathlib.Path(__file__).resolve().parent
FONT = "Segoe UI, Arial, sans-serif"
INK = "#111111"
LINE = "#1a1a1a"
RED = "#c0392b"
GREY = "#666666"
BODY = "#333333"
BLUE = "#4a7ebb"
BLUE_FILL = "#b8cce4"
BLUE_STROKE = "#5b7fa6"
GREEN = "#9bbb59"
GREEN_L = "#d6e3bc"

STYLES = {
    "white": ("#ffffff", INK, INK),
    "blue": (BLUE_FILL, BLUE_STROKE, "#1f2d3d"),
    "green": (GREEN, "#6f8f3f", "#ffffff"),
    "greenlight": (GREEN_L, "#8faa5a", "#33421c"),
    "red": ("#ffffff", RED, "#7b241c"),
    "grey": ("#f7f7f7", INK, INK),
    "dash": ("#ffffff", "#666666", INK),
}


def esc(s: str) -> str:
    return html.escape(s, quote=False)


class Canvas:
    def __init__(self, w: int, h: int, title: str, subtitle: str = ""):
        self.w, self.h = w, h
        self.parts: list[str] = []
        self.title = title
        self.subtitle = subtitle

    def rect(self, x, y, w, h, stroke=INK, fill="#ffffff", sw=1.8, dash=None, rx=2):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>'
        )

    def text_el(self, x, y, s, size=12, weight="normal", fill=BODY, anchor="middle"):
        return (
            f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{esc(s)}</text>'
        )

    def text(self, x, y, s, size=12, weight="normal", fill=BODY, anchor="middle"):
        self.parts.append(self.text_el(x, y, s, size, weight, fill, anchor))

    def group(self, x, y, w, h, title, dash=None):
        self.rect(x, y, w, h, stroke="#cfcfcf", fill="#fcfcfc", sw=1.2, dash=dash, rx=4)
        self.text(x + 12, y + 20, title, size=13, weight="bold", fill="#444444", anchor="start")

    def box(self, x, y, w, h, title, body=(), dash=None, fill="#ffffff",
            stroke=INK, tcol=INK, accent=False):
        stroke = RED if accent else stroke
        self.rect(x, y, w, h, stroke=stroke, sw=2.0 if accent else 1.8, dash=dash, fill=fill)
        cy = y + h / 2
        n = len(body)
        if n == 0:
            self.text(x + w / 2, cy + 5, title, size=14, weight="bold", fill=tcol)
            return
        first = cy - (n - 1) * 7.5
        self.text(x + w / 2, first - 4, title, size=14, weight="bold", fill=tcol)
        for i, line in enumerate(body):
            self.text(x + w / 2, first + 13 + i * 15, line, size=11.5, fill=tcol)

    def label(self, x, y, s, size=11.5, fill=BODY):
        w = max(14, len(s) * 6.6)
        self.parts.append(
            f'<rect x="{x - w / 2 - 3}" y="{y - 11}" width="{w + 6}" height="16" '
            'fill="#ffffff" stroke="none"/>'
        )
        self.text(x, y, s, size=size, fill=fill)

    def poly(self, pts, color=LINE, width=1.6, dash=None, arrow=True, marker="arrow"):
        p = " ".join(f"{x},{y}" for x, y in pts)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        m = f' marker-end="url(#{marker})"' if arrow else ""
        self.parts.append(
            f'<polyline points="{p}" fill="none" stroke="{color}" '
            f'stroke-width="{width}" stroke-linejoin="miter"{d}{m}/>'
        )

    # processor-specific helpers
    def bus(self, pts):
        self.poly(pts, color=BLUE, width=7, marker="arrowBlue")

    def vlabel(self, x, y, s, size=13, fill=BLUE):
        self.parts.append(
            f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
            f'font-weight="bold" fill="{fill}" text-anchor="middle" '
            f'transform="rotate(-90 {x} {y})">{esc(s)}</text>'
        )

    def badge(self, x, y, s, fill="#7aa23f"):
        self.parts.append(f'<rect x="{x}" y="{y}" width="26" height="18" rx="2" fill="{fill}"/>')
        self.text(x + 13, y + 13, s, size=11, weight="bold", fill="#ffffff")

    def render(self) -> str:
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}">'
        )
        defs = (
            '<defs>'
            f'<marker id="arrow" markerWidth="9" markerHeight="9" refX="8" refY="3" '
            'orient="auto" markerUnits="strokeWidth">'
            f'<path d="M0,0 L8,3 L0,6 z" fill="{LINE}"/></marker>'
            '<marker id="arrowBlue" markerWidth="12" markerHeight="12" refX="10" refY="5" '
            'orient="auto" markerUnits="userSpaceOnUse">'
            f'<path d="M0,0 L12,5 L0,10 z" fill="{BLUE}"/></marker>'
            '</defs>'
        )
        bg = f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="#ffffff"/>'
        title = self.text_el(30, 42, self.title, size=23, weight="bold", fill=INK, anchor="start")
        sub = self.text_el(30, 66, self.subtitle, size=12.5, fill=GREY, anchor="start")
        ver = self.text_el(self.w - 24, self.h - 16, "v1.0 · 2026-12-03", size=11, fill=GREY, anchor="end")
        return "\n".join([head, defs, bg, *self.parts, title, sub, ver, "</svg>"])

    def save(self, name: str):
        (OUT / f"{name}.svg").write_text(self.render(), encoding="utf-8")
        print("wrote", name + ".svg")


# =====================================================================
# ELK layout + generic renderer
# =====================================================================
def node(nid, title, body=(), style="white", w=None, h=None, dash=None):
    tw = max([len(title)] + [len(b) for b in body]) * 6.8 + 28
    w = w or max(150, min(290, tw))
    h = h or (36 + 16 * len(body) if body else 48)
    return dict(id=nid, title=title, body=body, style=style, w=w, h=h, dash=dash)


def edge(src, dst, label=None, dash=None, width=1.6, color=LINE):
    return dict(id=f"{src}__{dst}", src=src, dst=dst, label=label, dash=dash,
                width=width, color=color)


def elk_layout(nodes, edges, direction="RIGHT"):
    payload = {
        "direction": direction,
        "nodes": [{"id": n["id"], "w": n["w"], "h": n["h"]} for n in nodes],
        "edges": [{"id": e["id"], "src": e["src"], "dst": e["dst"], "label": e.get("label")}
                  for e in edges],
    }
    fi = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    fi.write(json.dumps(payload))
    fi.close()
    fo = fi.name + ".out.json"
    env = os.environ.copy()
    node_paths = [
        env.get("NODE_PATH", ""),
        str(OUT / "node_modules"),
        str(OUT.parent.parent / "node_modules"),
        os.path.join(env.get("TEMP", ""), "opencode", "svg2png", "node_modules"),
    ]
    env["NODE_PATH"] = os.pathsep.join([p for p in node_paths if p])
    subprocess.run(["node", str(OUT / "elk_layout.js"), fi.name, fo], check=True, env=env)
    return json.loads(pathlib.Path(fo).read_text(encoding="utf-8"))


def render_elk(name, title, subtitle, nodes, edges, groups=None, direction="RIGHT"):
    lay = elk_layout(nodes, edges, direction)
    ox, oy = 30, 80
    w = int(lay.get("width", 1200) + ox + 30)
    h = int(lay.get("height", 700) + oy + 40)
    c = Canvas(w, h, title, subtitle)
    pos = {k: (v["x"] + ox, v["y"] + oy, v["w"], v["h"]) for k, v in lay["nodes"].items()}

    if groups:
        for gname, members in groups.items():
            pts = [pos[m] for m in members if m in pos]
            if not pts:
                continue
            x0 = min(p[0] for p in pts) - 16
            y0 = min(p[1] for p in pts) - 30
            x1 = max(p[0] + p[2] for p in pts) + 16
            y1 = max(p[1] + p[3] for p in pts) + 18
            c.group(x0, y0, x1 - x0, y1 - y0, gname)

    # nodes first, edges on top (ELK keeps edges out of node interiors)
    for n in nodes:
        x, y, ww, hh = pos[n["id"]]
        fill, stroke, tcol = STYLES[n["style"]]
        c.box(x, y, ww, hh, n["title"], n["body"], dash=n.get("dash"),
              fill=fill, stroke=stroke, tcol=tcol)

    by_id = {e["id"]: e for e in edges}
    for eid, einfo in lay["edges"].items():
        e = by_id.get(eid)
        if not e:
            continue
        for sec in einfo.get("sections", []):
            pts = [(sec["start"]["x"] + ox, sec["start"]["y"] + oy)]
            pts += [(b["x"] + ox, b["y"] + oy) for b in sec.get("bends", [])]
            pts += [(sec["end"]["x"] + ox, sec["end"]["y"] + oy)]
            arrow = "arrowBlue" if e.get("width", 1.6) > 4 else "arrow"
            c.poly(pts, color=e.get("color", LINE), width=e.get("width", 1.6),
                   dash=e.get("dash"), marker=arrow)
        for lab in einfo.get("labels", []):
            c.label(lab["x"] + ox + lab["w"] / 2, lab["y"] + oy + lab["h"] * 0.78, lab["text"])
    c.save(name)


# =====================================================================
# 1. General SoC
# =====================================================================
def general():
    nodes = [
        node("sys", "sys CSR / DMA"), node("irq", "irq / supervisor"),
        node("clk", "X1 · clk 33 МГц / reset", style="red"),
        node("rom", "besm6_boot_rom", ["overlay + 21-word", "read-data → CPU"]),
        node("copy", "besm6_boot_copy"),
        node("xc", "besm6_xc_wrapper", ["math *50-56 · print *64", "media *57/70/71"]),
        node("per", "besm6_periph_bridge", ["irq · supervisor", "uart · timer · guest MMIO"]),
        node("cpu", "besm6_cpu_top", ["golden / pipeline core"], style="grey"),
        node("mf", "MMU fetch", ["PTE present/mod/ref", "r/w/x · supervisor · ppn"]),
        node("md", "MMU data", ["PTE present/mod/ref", "r/w/x · supervisor · ppn"]),
        node("bus", "besm6_bus", ["48-bit"]),
        node("mc", "besm6_mem_controller", ["PA 15/16/17"]),
        node("mem", "U2 · main memory", ["32/64/128K × 48"]),
        node("arb", "besm6_service_arbiter", ["boot > xc > ext DMA"]),
        node("uart", "X2 · console UART", ["115200 8N1"]),
        node("sdm", "SD media backend", ["6 B/word · page 1024"]),
        node("dbg", "debug / watchpoints"),
    ]
    edges = [
        edge("clk", "cpu", "33 МГц · reset"),
        edge("sys", "per"), edge("irq", "per"),
        edge("cpu", "mf", "15-bit VA"), edge("cpu", "md", "15-bit VA"),
        edge("mf", "bus", "PA 15/16/17"), edge("md", "bus", "PA 15/16/17"),
        edge("bus", "mc", "48-bit"), edge("mc", "mem", "48-bit"),
        edge("copy", "arb", "boot writes"), edge("xc", "arb"),
        edge("xc", "cpu", "extracode bus"), edge("xc", "sdm", "6 B/word"),
        edge("per", "cpu"), edge("per", "uart", "115200"),
        edge("cpu", "dbg"), edge("arb", "bus", "service port"),
    ]
    groups = {
        "U1 — besm6_soc_complete_top": ["rom", "copy", "xc", "per", "cpu", "mf", "md", "bus", "mc", "arb"],
        "Память": ["mem"],
        "Выходы / интерфейсы": ["uart", "sdm", "dbg"],
        "Входы": ["sys", "irq", "reset", "clk"],
    }
    render_elk("01-general-soc", "БЭСМ-6: общая архитектура SoC",
               "U1 = besm6_soc_complete_top · поток слева-направо",
               nodes, edges, None, "RIGHT")


# =====================================================================
# 2. Address / paging
# =====================================================================
def paging():
    nodes = [
        node("va", "15-bit virtual address"),
        node("vp", "vpage[14:10]"), node("off", "offset[9:0]"),
        node("pte", "PTE lookup", ["present · modified · referenced", "r/w/x · supervisor · ppn"]),
        node("flt", "page-fault", ["cause + addr (sticky)"], style="red"),
        node("ppn", "ppn 5/6/7 bit"),
        node("direct", "direct physical", ["default 32K path"]),
        node("pa", "paddr = ppn*1024 + offset"),
        node("mem", "U2 · main memory", ["32/64/128K × 48"]),
    ]
    edges = [
        edge("va", "vp"), edge("va", "off"), edge("vp", "pte"),
        edge("pte", "flt", "present=0"), edge("pte", "ppn"),
        edge("ppn", "pa"), edge("off", "pa"),
        edge("pa", "mem", "PA 15/16/17"),
        edge("pte", "direct", "assignment_blocked / bypass", dash="5 4"),
        edge("direct", "pa", "default 32K"),
    ]
    render_elk("02-address-paging", "БЭСМ-6: тракт виртуального адреса и paging",
               "PAGE_SIZE = 1024 слова · PHYS_PAGES = 32/64/128 · PPN_W = 5/6/7",
               nodes, edges, None, "RIGHT")


# =====================================================================
# 3. A200T
# =====================================================================
def a200t():
    nodes = [
        node("clk", "X1 · clk 33 МГц", style="red"), node("rst", "reset / flush", style="red"),
        node("top", "besm6_a200t_top", style="blue"),
        node("soc", "besm6_soc_complete_top", ["MEM_WORDS · PHYS_ADDR_W", "PAGED_MMU"], style="grey"),
        node("pg", "paged-MMU bundle", ["PTE/RP/RZ · page_fault"]),
        node("mem", "U2 · besm6_mem_bsram", ["32/64/128K × 48"]),
        node("store", "besm6_media_sd_store", ["6 B/word · page 1024"]),
        node("spi", "besm6_sd_spi", ["SPI"]),
        node("cat", "besm6_sd_catalog", ["3 E57 slots"]),
        node("con", "besm6_uart", ["console"]),
        node("x2", "X2 · USB-UART", ["115200 8N1"]),
        node("x3", "X3 · microSD", ["SPI ~8 МГц"]),
        node("d1", "D1 · LED[3:0]"),
    ]
    edges = [
        edge("clk", "top", "33 МГц"), edge("rst", "top"), edge("top", "soc"),
        edge("soc", "mem", "PA 15/16/17 · 48-bit"),
        edge("soc", "store", "6 B/word"), edge("store", "spi", "SPI"),
        edge("spi", "x3", "SPI ~8 МГц"), edge("soc", "cat", "E57"),
        edge("soc", "con", "uart"), edge("con", "x2", "115200"),
        edge("top", "d1", "LED"), edge("pg", "soc", "opt-in", dash="5 4"),
    ]
    groups = {
        "U1 — XC7A200T · besm6_a200t_top": ["top", "soc", "pg", "store", "spi", "cat", "con"],
        "Память": ["mem"],
        "Выходы / разъёмы": ["x2", "x3", "d1"],
        "Входы": ["clk", "rst"],
    }
    render_elk("03-a200t", "БЭСМ-6 на Artix-7 XC7A200T",
               "U1 = XC7A200T · 32/64/128K B-SRAM · SD media · paging opt-in",
               nodes, edges, None, "RIGHT")


# =====================================================================
# 4. Zynq-7020
# =====================================================================
def zynq():
    nodes = [
        node("arm", "Linux / bare-metal", ["SD/FAT + swap policy"]),
        node("x1", "X1 · SD card"),
        node("gp0", "M_AXI_GP0", ["AXI4-Lite 64-bit"]),
        node("ddr", "PS DDR", ["media image"]),
        node("ctrl", "besm6_zynq_axil_ctrl", ["boot/status · FIFO · catalog", "mem window · PTE/RP/RZ"]),
        node("soc", "besm6_soc_complete_top", style="grey"),
        node("memarb", "besm6_zynq_mem", ["PS/CPU arbiter"]),
        node("bram", "besm6_mem_bsram", ["32/64K"]),
        node("ext", "besm6_mem_extsram", ["128K"]),
        node("maxi", "besm6_zynq_media_axi", ["64-bit · 48-bit word"]),
        node("uart", "besm6_uart"),
        node("x2", "X2 · UART"),
        node("x3", "X3 · external SRAM", ["128K × 48"], style="dash"),
    ]
    edges = [
        edge("arm", "gp0", "AXI4-Lite 64-bit"), edge("gp0", "ctrl"),
        edge("arm", "x1", "SD/FAT"), edge("ctrl", "soc", "CSR"),
        edge("soc", "memarb", "PA 15/16/17"),
        edge("memarb", "bram", "48-bit"), edge("memarb", "ext", "48-bit"),
        edge("ext", "x3", "128K"), edge("soc", "maxi", "6 B/word"),
        edge("maxi", "ddr", "AXI4-Lite → PS DDR"),
        edge("soc", "uart"), edge("uart", "x2", "115200"),
    ]
    groups = {
        "PS — ARM Cortex-A9": ["arm", "x1", "gp0", "ddr"],
        "U1 — XC7Z020 · besm6_zynq_top": ["ctrl", "soc", "memarb", "bram", "ext", "maxi", "uart"],
        "Выходы / разъёмы": ["x2", "x3"],
    }
    render_elk("04-zynq7020", "БЭСМ-6 на Zynq-7020 (PS + PL)",
               "PS = ARM (SD/FAT, swap) · PL = BESM-6 SoC · AXI4-Lite",
               nodes, edges, None, "RIGHT")


# =====================================================================
# 5. Tang 138K
# =====================================================================
def tang():
    nodes = [
        node("clk", "X1 · clk_33m_i", style="red"), node("rst", "reset", style="red"),
        node("top", "besm6_tang138k_top", style="blue"),
        node("soc", "besm6_soc_complete_top", style="grey"),
        node("mux", "MEM_PROFILE"),
        node("bsram", "besm6_mem_bsram", ["32/64K"]),
        node("exts", "besm6_mem_extsram", ["128K, backend=1"]),
        node("ddri", "besm6_mem_ddr3", ["placeholder, backend=0"], style="dash"),
        node("store", "besm6_media_sd_store", ["6 B/word · page 1024"]),
        node("spi", "besm6_sd_spi", ["SPI"]),
        node("ae", "RISC-V AE350", ["optional, not built"], style="dash"),
        node("pg", "paged-MMU bundle", ["PTE/RP/RZ · page_fault"]),
        node("x2", "X2 · UART"), node("x3", "X3 · SD (SPI)"),
        node("x4", "X4 · external SRAM", style="dash"),
        node("x5", "X5 · 1 GB DDR3", style="dash"),
    ]
    edges = [
        edge("clk", "top", "33 МГц"), edge("rst", "top"), edge("top", "soc"),
        edge("soc", "mux"), edge("mux", "bsram", "0/1"),
        edge("mux", "exts", "2, backend=1"), edge("mux", "ddri", "2, backend=0"),
        edge("exts", "x4", "128K × 48"), edge("ddri", "x5", "placeholder"),
        edge("soc", "store", "6 B/word"), edge("store", "spi", "SPI"),
        edge("spi", "x3", "SPI"), edge("ae", "store", "future SD/FAT/swap", dash="5 4"),
        edge("top", "x2", "uart"), edge("pg", "soc", "opt-in", dash="5 4"),
    ]
    groups = {
        "U1 — GW5AST-LV138PG484A · besm6_tang138k_top":
            ["top", "soc", "mux", "bsram", "exts", "ddri", "store", "spi", "ae", "pg"],
        "Выходы / разъёмы": ["x2", "x3", "x4", "x5"],
        "Входы": ["clk", "rst"],
    }
    render_elk("05-tang138k", "БЭСМ-6 на Tang Mega 138K (GW5AST)",
               "U1 = GW5AST-LV138PG484A · 32/64K B-SRAM · 128K external/DDR3 seam",
               nodes, edges, None, "RIGHT")


# =====================================================================
# 6. Processor structure (hand-placed bus rails)
# =====================================================================
def processor():
    c = Canvas(1600, 920, "БЭСМ-6: структура процессора",
               "4 стадии IF/ID/EX/WB · 48-bit · M[1..15] · FPU E50-E56 · толстая линия = шина")

    c.bus([(100, 790), (100, 150)])
    c.vlabel(78, 470, "I BUS (fetch)")
    c.bus([(900, 600), (900, 160)])
    c.vlabel(878, 380, "A BUS")
    c.bus([(1240, 680), (1240, 160)])
    c.vlabel(1262, 420, "D BUS (48-bit)")

    c.box(40, 800, 200, 75, "K counter", ["15-bit · program counter"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.badge(40, 782, "+1")
    c.box(160, 180, 200, 80, "INSTR FIFO", ["fetch queue"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(160, 305, 200, 80, "INSTR DECODER", ["opcode · fields"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(160, 430, 200, 85, "CONTROL / HAZARD", ["FSM · stalls · flush"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    c.box(440, 305, 200, 90, "ADDRESS UNIT", ["EA · M[] indexing"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(440, 440, 200, 90, "M[1..15]", ["15-bit index registers"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.badge(440, 422, "±")
    c.box(440, 620, 200, 100, "LOGIC", ["48-bit ALU"], fill=GREEN, stroke="#6f8f3f", tcol="#ffffff")
    c.box(680, 620, 180, 100, "FPU", ["E50-E56"], fill=GREEN_L, stroke="#8faa5a", tcol="#33421c")
    c.box(680, 430, 180, 90, "supervisor / IRQ", ["M17 · modes"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    c.box(960, 180, 220, 100, "MEMORY IF", ["data RAM 32/64/128K"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(960, 320, 220, 80, "C / FLAGS", ["carry · overflow"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(960, 440, 220, 90, "A / Y registers", ["48-bit accumulator"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(960, 580, 220, 90, "EXTRACODE", ["E57 · E64 · E70 · E71"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    c.bus([(140, 800), (140, 790), (100, 790)])
    c.bus([(100, 220), (160, 220)])
    c.bus([(260, 260), (260, 305)])
    c.poly([(260, 385), (260, 430)])
    c.poly([(360, 465), (400, 465), (400, 350), (440, 350)])
    c.poly([(360, 490), (410, 490), (410, 485), (440, 485)])
    c.poly([(360, 505), (410, 505), (410, 670), (440, 670)])
    c.poly([(360, 445), (380, 445), (380, 145), (960, 145), (960, 180)])
    c.label(650, 135, "mem req")
    c.bus([(640, 350), (900, 350)])
    c.bus([(900, 220), (960, 220)])
    c.bus([(1180, 220), (1240, 220)])
    c.bus([(1240, 485), (1180, 485)])
    c.poly([(540, 395), (540, 440)])
    c.bus([(540, 530), (540, 620)])
    c.bus([(640, 670), (680, 670)])
    c.bus([(540, 720), (540, 760), (1200, 760), (1200, 530), (1180, 530)])
    c.bus([(770, 720), (770, 760)])
    c.poly([(560, 620), (560, 600), (920, 600), (920, 400), (960, 400)])
    c.label(800, 590, "flags")
    c.poly([(770, 430), (770, 270), (390, 270), (390, 430), (360, 430)])
    c.bus([(1180, 625), (1240, 625)])

    c.rect(40, 98, 26, 14, fill=BLUE_FILL, stroke=BLUE_STROKE, sw=1.2)
    c.text(74, 110, "блок данных", size=11, anchor="start")
    c.rect(200, 98, 26, 14, fill=GREEN, stroke="#6f8f3f", sw=1.2)
    c.text(234, 110, "исполнение", size=11, anchor="start")
    c.parts.append(f'<polyline points="360,105 400,105" fill="none" stroke="{BLUE}" stroke-width="7"/>')
    c.text(410, 110, "шина", size=11, anchor="start")
    c.parts.append(f'<polyline points="500,105 540,105" fill="none" stroke="{LINE}" stroke-width="1.6"/>')
    c.text(550, 110, "управление", size=11, anchor="start")

    c.save("06-processor")


# =====================================================================
# 7. Pipeline structure (hand-placed)
# =====================================================================
def pipeline():
    c = Canvas(1900, 820, "БЭСМ-6: конвейер IF / ID / EX / MEM-WB",
               "4 стадии · forwarding · 2-stage FPU · fetch FIFO 4 · точный commit")

    def stage(x, y, w, h, title):
        c.group(x, y, w, h, title)

    def reg(x, y, w, h, label):
        c.rect(x, y, w, h, fill="#e8eef6", stroke=BLUE_STROKE, sw=1.4, rx=2)
        c.vlabel(x + w / 2, y + h / 2, label, size=9, fill="#1f2d3d")

    # stages
    stage(40, 160, 360, 260, "IF — instruction fetch")
    c.box(60, 210, 140, 50, "K / H PC", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(60, 280, 140, 50, "MMU fetch", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(220, 210, 160, 120, "fetch FIFO 4", ["65-bit entry", "invalidate"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    reg(410, 180, 50, 220, "IF/ID")

    stage(470, 160, 340, 260, "ID — decode / operands")
    c.box(490, 210, 140, 50, "decoder W", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(490, 280, 140, 50, "A/Y/R/C/M", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(650, 210, 140, 120, "address unit", ["EA = C + I[r]"], fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    reg(820, 180, 50, 220, "ID/EX")

    stage(880, 160, 340, 260, "EX — execute")
    c.box(900, 210, 140, 50, "ALU 48-bit", fill=GREEN, stroke="#6f8f3f", tcol="#ffffff")
    c.box(900, 280, 140, 50, "FPU S1", fill=GREEN_L, stroke="#8faa5a", tcol="#33421c")
    c.box(1060, 210, 140, 50, "branch resolve", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(1060, 280, 140, 50, "load / store", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    reg(1230, 180, 60, 220, "EX/MEM-WB")

    stage(1300, 160, 360, 260, "MEM-WB — commit")
    c.box(1320, 210, 150, 50, "memory wait", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(1320, 280, 150, 50, "FPU S2", fill=GREEN_L, stroke="#8faa5a", tcol="#33421c")
    c.box(1490, 210, 150, 50, "commit / retired++", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")
    c.box(1490, 280, 150, 50, "redirect", fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    c.box(1700, 240, 160, 120, "arch regs / SRAM", ["A/Y/R/C/M", "memory"], fill="#ffffff", stroke=INK, tcol=INK)

    # control blocks
    c.group(40, 540, 360, 140, "branch / flush")
    c.text(220, 590, "resolve in EX", size=11.5, fill=BODY)
    c.text(220, 610, "flush IF + FIFO", size=11.5, fill=BODY)
    c.text(220, 630, "redirect K/H", size=11.5, fill=BODY)

    c.group(470, 540, 400, 140, "hazard / forwarding")
    c.text(670, 590, "RAW: EX→EX, WB→EX", size=11.5, fill=BODY)
    c.text(670, 610, "load-use stall", size=11.5, fill=BODY)
    c.text(670, 630, "C/ApplyC stall", size=11.5, fill=BODY)

    c.group(900, 540, 260, 140, "FPU slow FSM")
    c.text(1030, 590, "DIV 42", size=11.5, fill=BODY)
    c.text(1030, 610, "PACK/COUNT/ANX 50", size=11.5, fill=BODY)
    c.text(1030, 630, "busy / result_valid", size=11.5, fill=BODY)

    c.group(1200, 540, 300, 140, "memory")
    c.text(1350, 590, "SRAM 1-cycle", size=11.5, fill=BODY)
    c.text(1350, 610, "posted writes", size=11.5, fill=BODY)
    c.text(1350, 630, "store→load fwd", size=11.5, fill=BODY)

    # main stage flow (through stage registers)
    c.bus([(400, 300), (410, 300)])
    c.bus([(460, 300), (470, 300)])
    c.bus([(810, 300), (820, 300)])
    c.bus([(870, 300), (880, 300)])
    c.bus([(1220, 300), (1230, 300)])
    c.bus([(1290, 300), (1300, 300)])
    c.bus([(1660, 300), (1700, 300)])

    # FPU two stages
    c.poly([(1040, 330), (1040, 345), (1395, 345), (1395, 330)], color=GREEN, width=3, dash="5 3")
    c.label(1210, 362, "FPU S1 → S2", size=11, fill="#4a6b2a")

    # FPU slow result
    c.poly([(1030, 680), (1030, 720), (1520, 720), (1520, 420)], color=GREEN, width=2.2, dash="5 3")
    c.label(1270, 710, "result_valid", size=11, fill="#4a6b2a")

    # memory wait / store
    c.poly([(1350, 540), (1350, 420)], color=BLUE, width=3)
    c.label(1350, 480, "wait / store", size=11, fill=BLUE)

    # branch / flush
    c.poly([(220, 540), (220, 420)], color=RED, width=2.4, dash="6 4")
    c.label(220, 480, "flush / redirect", size=11, fill=RED)
    c.poly([(1060, 420), (1060, 540)], color=LINE, width=1.8)
    c.label(1060, 480, "branch", size=11)

    # hazard / forwarding
    c.poly([(600, 540), (600, 420)], color=LINE, width=1.8)
    c.poly([(700, 540), (700, 430)], color=LINE, width=1.8)
    c.label(650, 480, "stall / forward", size=11)

    # commit to arch/memory
    c.bus([(1640, 235), (1700, 235)])

    # legend
    c.rect(40, 748, 26, 14, fill=BLUE_FILL, stroke=BLUE_STROKE, sw=1.2)
    c.text(74, 760, "стадия / данные", size=11, anchor="start")
    c.rect(220, 748, 26, 14, fill=GREEN, stroke="#6f8f3f", sw=1.2)
    c.text(254, 760, "исполнение / FPU", size=11, anchor="start")
    c.parts.append(f'<polyline points="440,755 480,755" fill="none" stroke="{BLUE}" stroke-width="6"/>')
    c.text(490, 760, "data", size=11, anchor="start")
    c.parts.append(f'<polyline points="600,755 640,755" fill="none" stroke="{RED}" stroke-width="2.4" stroke-dasharray="6 4"/>')
    c.text(650, 760, "flush", size=11, anchor="start")
    c.parts.append(f'<polyline points="760,755 800,755" fill="none" stroke="{LINE}" stroke-width="1.8"/>')
    c.text(810, 760, "stall / branch", size=11, anchor="start")
    c.rect(940, 748, 22, 14, fill="#e8eef6", stroke=BLUE_STROKE, sw=1.2)
    c.text(972, 760, "stage register", size=11, anchor="start")

    c.save("07-pipeline")


if __name__ == "__main__":
    general()
    paging()
    a200t()
    zynq()
    tang()
    processor()
    pipeline()
