"""Hand-laid-out SVG architecture diagrams for the BESM-6 SoC.

Flat schematic style: white blocks, black borders, bold titles, orthogonal
continuous edges, red accents for clock/reset/fault, dashed for external/
future. Coordinates are on a 10 px grid and specified explicitly so blocks
and lines stay aligned.

Run:  python -X utf8 docs/diagrams/gen_svgs.py
"""

from __future__ import annotations
import html
import pathlib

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


def esc(s: str) -> str:
    return html.escape(s, quote=False)


class Canvas:
    def __init__(self, w: int, h: int, title: str, subtitle: str = ""):
        self.w, self.h = w, h
        self.parts: list[str] = []
        self.title = title
        self.subtitle = subtitle

    # ---------- primitives ----------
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

    def box(self, x, y, w, h, title, body=(), accent=False, dash=None,
            fill="#ffffff", stroke=None, tcol=INK):
        stroke = RED if accent else (stroke or INK)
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

    def label(self, x, y, s, size=11.5, fill=BODY, accent=False):
        w = max(14, len(s) * 6.6)
        self.parts.append(
            f'<rect x="{x - w / 2 - 3}" y="{y - 11}" width="{w + 6}" height="16" '
            f'fill="#ffffff" stroke="none"/>'
        )
        self.text(x, y, s, size=size, fill=RED if accent else fill)

    def edge(self, pts, dash=None, color=LINE, arrow=True, lx=None, ly=None,
             ltext=None):
        p = " ".join(f"{x},{y}" for x, y in pts)
        d = f' stroke-dasharray="{dash}"' if dash else ""
        m = ' marker-end="url(#arrow)"' if arrow else ""
        self.parts.append(
            f'<polyline points="{p}" fill="none" stroke="{color}" '
            f'stroke-width="1.6" stroke-linejoin="miter"{d}{m}/>'
        )
        if ltext and lx is not None and ly is not None:
            self.label(lx, ly, ltext)

    def box_blue(self, x, y, w, h, title, body=()):
        self.box(x, y, w, h, title, body, fill=BLUE_FILL, stroke=BLUE_STROKE, tcol="#1f2d3d")

    def box_green(self, x, y, w, h, title, body=(), light=False):
        self.box(x, y, w, h, title, body,
                 fill=GREEN_L if light else GREEN,
                 stroke="#8faa5a" if light else "#6f8f3f",
                 tcol="#33421c" if light else "#ffffff")

    def bus(self, pts, lx=None, ly=None, ltext=None):
        p = " ".join(f"{x},{y}" for x, y in pts)
        self.parts.append(
            f'<polyline points="{p}" fill="none" stroke="{BLUE}" stroke-width="7" '
            'stroke-linejoin="miter" marker-end="url(#arrowBlue)"/>'
        )
        if ltext and lx is not None and ly is not None:
            self.label(lx, ly, ltext, size=12)

    def vlabel(self, x, y, s, size=13, fill=BLUE):
        self.parts.append(
            f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
            f'font-weight="bold" fill="{fill}" text-anchor="middle" '
            f'transform="rotate(-90 {x} {y})">{esc(s)}</text>'
        )

    def badge(self, x, y, s, fill="#7aa23f"):
        self.parts.append(f'<rect x="{x}" y="{y}" width="26" height="18" rx="2" fill="{fill}"/>')
        self.text(x + 13, y + 13, s, size=11, weight="bold", fill="#ffffff")

    # ---------- output ----------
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
            f'<marker id="arrowBlue" markerWidth="12" markerHeight="12" refX="10" refY="5" '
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
# 1. General SoC
# =====================================================================
def general():
    c = Canvas(1900, 980, "БЭСМ-6: общая архитектура SoC",
               "U1 = besm6_soc_complete_top · поток слева-направо · память справа")

    c.group(20, 280, 170, 460, "Входы / управление")
    c.box(35, 320, 140, 50, "sys CSR / DMA")
    c.box(35, 400, 140, 50, "irq / supervisor")
    c.box(35, 560, 140, 45, "reset", accent=True)
    c.box(35, 650, 140, 50, "X1 · clk 33 МГц", accent=True)

    c.group(210, 110, 1300, 800, "U1 — besm6_soc_complete_top")
    c.box(240, 160, 200, 55, "besm6_boot_rom", ["overlay + 21-word"])
    c.box(240, 240, 200, 50, "besm6_boot_copy")
    c.box(240, 340, 200, 85, "besm6_xc_wrapper", ["math *50-56 · print *64", "media *57/70/71"])
    c.box(240, 480, 200, 85, "besm6_periph_bridge", ["irq · supervisor", "uart · timer · guest MMIO"])
    c.box(560, 420, 220, 90, "besm6_cpu_top", ["golden / pipeline core"])
    c.box(850, 300, 240, 85, "MMU fetch", ["PTE present/mod/ref", "r/w/x · supervisor · ppn"])
    c.box(850, 500, 240, 85, "MMU data", ["PTE present/mod/ref", "r/w/x · supervisor · ppn"])
    c.box(1150, 410, 160, 70, "besm6_bus", ["48-bit data"])
    c.box(1360, 410, 160, 70, "besm6_mem_controller", ["PA 15/16/17"])
    c.box(560, 680, 220, 80, "besm6_service_arbiter", ["boot > xc > ext DMA"])

    c.group(1560, 110, 320, 120, "Память")
    c.box(1580, 160, 280, 55, "U2 · main memory", ["32/64/128K × 48"])

    c.group(1560, 600, 320, 340, "Выходы / интерфейсы")
    c.box(1580, 650, 280, 60, "X2 · console UART", ["115200 8N1"])
    c.box(1580, 740, 280, 60, "SD media backend", ["6 B/word · page 1024"])
    c.box(1580, 830, 280, 60, "debug / watchpoints")

    # inputs
    c.edge([(175, 675), (520, 675), (520, 465), (560, 465)])
    c.edge([(175, 582), (670, 582), (670, 510)])
    c.edge([(175, 345), (210, 345), (210, 510), (240, 510)])
    c.edge([(175, 425), (218, 425), (218, 545), (240, 545)])
    # cpu -> mmu
    c.edge([(780, 450), (815, 450), (815, 342), (850, 342)])
    c.edge([(780, 480), (820, 480), (820, 542), (850, 542)])
    # mmu -> bus
    c.edge([(1090, 342), (1120, 342), (1120, 430), (1150, 430)])
    c.edge([(1090, 542), (1125, 542), (1125, 450), (1150, 450)])
    # bus -> mc -> mem
    c.edge([(1310, 445), (1360, 445)])
    c.edge([(1520, 445), (1545, 445), (1545, 187), (1580, 187)], lx=1535, ly=300, ltext="48-bit")
    # boot
    c.edge([(440, 187), (600, 187), (600, 420)], dash="5 4")
    c.label(530, 177, "read-data overlay")
    c.edge([(440, 265), (490, 265), (490, 700), (560, 700)], lx=475, ly=480, ltext="boot writes")
    c.edge([(670, 680), (670, 620), (1200, 620), (1200, 480)], lx=900, ly=610, ltext="service port")
    # xc
    c.edge([(440, 382), (500, 382), (500, 720), (560, 720)])
    c.edge([(440, 360), (540, 360), (540, 438), (560, 438)], lx=500, ly=350, ltext="extracode bus")
    c.edge([(440, 420), (460, 420), (460, 905), (1720, 905), (1720, 800)], lx=700, ly=895, ltext="6 B/word")
    # periph -> cpu/uart
    c.edge([(440, 520), (540, 520), (540, 490), (560, 490)])
    c.edge([(440, 545), (470, 545), (470, 600), (1540, 600), (1540, 680), (1580, 680)], lx=700, ly=590, ltext="115200")
    # cpu outputs
    c.edge([(780, 435), (800, 435), (800, 400), (1720, 400), (1720, 650)], lx=1000, ly=390, ltext="chars")
    c.edge([(820, 500), (820, 930), (1560, 930), (1560, 860), (1580, 860)])

    c.save("01-general-soc")


# =====================================================================
# 2. Address / paging
# =====================================================================
def paging():
    c = Canvas(1620, 520, "БЭСМ-6: тракт виртуального адреса и paging",
               "PAGE_SIZE = 1024 слова · PHYS_PAGES = 32/64/128 · PPN_W = 5/6/7")

    c.box(40, 200, 170, 60, "15-bit virtual address")
    c.box(270, 120, 160, 55, "vpage[14:10]")
    c.box(270, 290, 160, 55, "offset[9:0]")
    c.box(490, 120, 250, 95, "PTE lookup", ["present · modified · referenced", "r/w/x · supervisor · ppn"])
    c.box(820, 60, 200, 70, "page-fault", ["cause + addr (sticky)"], accent=True)
    c.box(820, 170, 160, 55, "ppn 5/6/7 bit")
    c.box(820, 310, 210, 60, "direct physical", ["default 32K path"])
    c.box(1060, 200, 220, 60, "paddr = ppn*1024 + offset")
    c.box(1340, 200, 220, 60, "U2 · main memory", ["32/64/128K × 48"])

    c.edge([(210, 220), (270, 220), (270, 175)])
    c.edge([(210, 240), (270, 240), (270, 290)])
    c.edge([(430, 147), (490, 147)])
    c.edge([(740, 155), (820, 155), (820, 95)], lx=780, ly=145, ltext="present=0")
    c.edge([(740, 175), (820, 175), (820, 197)])
    c.edge([(980, 197), (1060, 197), (1060, 200)])
    c.edge([(430, 317), (1000, 317), (1000, 250), (1060, 250)])
    c.edge([(1280, 230), (1340, 230)], lx=1310, ly=220, ltext="PA")
    c.edge([(615, 215), (615, 340), (820, 340)], dash="5 4")
    c.label(700, 330, "assignment_blocked / bypass")
    c.edge([(1030, 340), (1150, 340), (1150, 260)], lx=1120, ly=330, ltext="default 32K")

    c.save("02-address-paging")


# =====================================================================
# 3. A200T
# =====================================================================
def a200t():
    c = Canvas(1700, 760, "БЭСМ-6 на Artix-7 XC7A200T",
               "U1 = XC7A200T · 32/64/128K B-SRAM · SD media · paging opt-in")

    c.group(20, 220, 180, 260, "Входы")
    c.box(35, 260, 150, 55, "X1 · clk 33 МГц", accent=True)
    c.box(35, 340, 150, 50, "reset / flush", accent=True)

    c.group(220, 60, 1000, 640, "U1 — XC7A200T · besm6_a200t_top")
    c.box(250, 300, 180, 70, "besm6_a200t_top")
    c.box(500, 270, 260, 100, "besm6_soc_complete_top", ["MEM_WORDS · PHYS_ADDR_W", "PAGED_MMU"])
    c.box(250, 130, 220, 75, "paged-MMU bundle", ["PTE/RP/RZ · page_fault"])
    c.box(800, 380, 200, 70, "besm6_media_sd_store", ["6 B/word · page 1024"])
    c.box(1040, 380, 150, 70, "besm6_sd_spi", ["SPI"])
    c.box(800, 480, 200, 60, "besm6_sd_catalog", ["3 E57 slots"])
    c.box(1040, 250, 150, 60, "besm6_uart", ["console"])

    c.group(1250, 60, 320, 140, "Память")
    c.box(1270, 110, 280, 60, "U2 · besm6_mem_bsram", ["32/64/128K × 48"])

    c.group(1250, 220, 320, 440, "Выходы / разъёмы")
    c.box(1270, 270, 280, 55, "X2 · USB-UART", ["115200 8N1"])
    c.box(1270, 350, 280, 55, "X3 · microSD", ["SPI ~8 МГц"])
    c.box(1270, 430, 280, 50, "D1 · LED[3:0]")

    c.edge([(185, 287), (220, 287), (220, 335), (250, 335)])
    c.edge([(185, 365), (215, 365), (215, 350), (250, 350)])
    c.edge([(430, 335), (500, 335)])
    c.edge([(760, 300), (1240, 300), (1240, 140), (1270, 140)], lx=1000, ly=290, ltext="PA 15/16/17 · 48-bit")
    c.edge([(760, 340), (900, 340), (900, 380)], lx=840, ly=330, ltext="6 B/word")
    c.edge([(1000, 415), (1040, 415)])
    c.edge([(1190, 415), (1220, 415), (1220, 377), (1270, 377)], lx=1230, ly=405, ltext="SPI")
    c.edge([(760, 360), (780, 360), (780, 510), (800, 510)], lx=790, ly=450, ltext="E57 catalog")
    c.edge([(760, 320), (1115, 320), (1115, 310)], lx=900, ly=312, ltext="uart")
    c.edge([(1190, 280), (1270, 280)], lx=1230, ly=270, ltext="115200")
    c.edge([(430, 370), (430, 640), (1220, 640), (1220, 455), (1270, 455)], lx=800, ly=630, ltext="LED")
    c.edge([(470, 175), (500, 175), (500, 270)], dash="5 4")
    c.label(520, 195, "opt-in")

    c.save("03-a200t")


# =====================================================================
# 4. Zynq-7020
# =====================================================================
def zynq():
    c = Canvas(1700, 760, "БЭСМ-6 на Zynq-7020 (PS + PL)",
               "PS = ARM (SD/FAT, swap) · PL = BESM-6 SoC · AXI4-Lite")

    c.group(20, 60, 420, 640, "PS — ARM Cortex-A9")
    c.box(40, 110, 180, 70, "Linux / bare-metal", ["SD/FAT + swap policy"])
    c.box(250, 110, 170, 60, "X1 · SD card")
    c.box(40, 220, 180, 70, "M_AXI_GP0", ["AXI4-Lite 64-bit"])
    c.box(250, 220, 170, 60, "PS DDR", ["media image"])

    c.group(460, 60, 760, 640, "U1 — XC7Z020 · besm6_zynq_top")
    c.box(490, 120, 240, 100, "besm6_zynq_axil_ctrl", ["boot/status · FIFO · catalog", "mem window · PTE/RP/RZ"])
    c.box(800, 120, 220, 70, "besm6_zynq_mem", ["PS/CPU arbiter"])
    c.box(1060, 80, 140, 65, "besm6_mem_bsram", ["32/64K"])
    c.box(1060, 170, 140, 65, "besm6_mem_extsram", ["128K"])
    c.box(800, 300, 220, 90, "besm6_soc_complete_top")
    c.box(800, 450, 220, 70, "besm6_zynq_media_axi", ["64-bit · 48-bit word"])
    c.box(1060, 300, 140, 60, "besm6_uart")

    c.group(1240, 60, 340, 640, "Выходы / разъёмы")
    c.box(1260, 200, 300, 55, "X2 · UART")
    c.box(1260, 380, 300, 60, "X3 · external SRAM", ["128K × 48"], dash="6 4")

    c.edge([(130, 180), (130, 220)])
    c.edge([(220, 145), (250, 145)], lx=235, ly=135, ltext="SD/FAT")
    c.edge([(220, 255), (490, 255)], lx=350, ly=245, ltext="AXI4-Lite")
    c.edge([(730, 170), (760, 170), (760, 330), (800, 330)], lx=745, ly=250, ltext="CSR")
    c.edge([(1020, 330), (1040, 330), (1040, 155), (1020, 155)], lx=1035, ly=255, ltext="PA")
    c.edge([(1020, 140), (1060, 115)], lx=1040, ly=130, ltext="48-bit")
    c.edge([(1020, 175), (1060, 200)], lx=1040, ly=190, ltext="48-bit")
    c.edge([(1200, 200), (1220, 200), (1220, 410), (1260, 410)], lx=1225, ly=300, ltext="128K")
    c.edge([(910, 390), (910, 450)], lx=910, ly=425, ltext="6 B/word")
    c.edge([(1020, 485), (1050, 485), (1050, 40), (300, 40), (300, 220)], lx=700, ly=30, ltext="AXI4-Lite → PS DDR")
    c.edge([(1020, 340), (1060, 330)], lx=1040, ly=330, ltext="uart")
    c.edge([(1200, 330), (1230, 330), (1230, 227), (1260, 227)], lx=1235, ly=300, ltext="115200")

    c.save("04-zynq7020")


# =====================================================================
# 5. Tang 138K
# =====================================================================
def tang():
    c = Canvas(1700, 720, "БЭСМ-6 на Tang Mega 138K (GW5AST)",
               "U1 = GW5AST-LV138PG484A · 32/64K B-SRAM · 128K external/DDR3 seam")

    c.group(20, 220, 180, 260, "Входы")
    c.box(35, 260, 150, 55, "X1 · clk_33m_i", accent=True)
    c.box(35, 340, 150, 50, "reset", accent=True)

    c.group(220, 60, 1140, 600, "U1 — GW5AST-LV138PG484A · besm6_tang138k_top")
    c.box(250, 300, 180, 70, "besm6_tang138k_top")
    c.box(500, 280, 240, 90, "besm6_soc_complete_top")
    c.box(800, 300, 120, 70, "MEM_PROFILE")
    c.box(1000, 120, 180, 65, "besm6_mem_bsram", ["32/64K"])
    c.box(1000, 220, 180, 65, "besm6_mem_extsram", ["128K, backend=1"])
    c.box(1000, 320, 180, 75, "besm6_mem_ddr3", ["placeholder, backend=0"], dash="6 4")
    c.box(500, 440, 220, 70, "besm6_media_sd_store", ["6 B/word · page 1024"])
    c.box(800, 440, 160, 65, "besm6_sd_spi", ["SPI"])
    c.box(250, 130, 220, 70, "paged-MMU bundle", ["PTE/RP/RZ · page_fault"])
    c.box(800, 120, 180, 70, "RISC-V AE350", ["optional, not built"], dash="6 4")

    c.group(1400, 60, 280, 600, "Выходы / разъёмы")
    c.box(1420, 100, 240, 55, "X2 · UART")
    c.box(1420, 190, 240, 55, "X3 · SD (SPI)")
    c.box(1420, 280, 240, 60, "X4 · external SRAM", dash="6 4")
    c.box(1420, 370, 240, 60, "X5 · 1 GB DDR3", dash="6 4")

    c.edge([(185, 287), (220, 287), (220, 335), (250, 335)])
    c.edge([(185, 365), (215, 365), (215, 350), (250, 350)])
    c.edge([(430, 335), (500, 335)])
    c.edge([(740, 325), (800, 335)])
    c.edge([(920, 320), (960, 320), (960, 152), (1000, 152)], lx=945, ly=250, ltext="0/1")
    c.edge([(920, 335), (960, 335), (960, 252), (1000, 252)], lx=950, ly=300, ltext="2, backend=1")
    c.edge([(920, 350), (960, 350), (960, 357), (1000, 357)], lx=955, ly=365, ltext="2, backend=0")
    c.edge([(1180, 252), (1210, 252), (1210, 310), (1420, 310)], lx=1310, ly=245, ltext="128K × 48")
    c.edge([(1180, 357), (1220, 357), (1220, 400), (1420, 400)], lx=1310, ly=350, ltext="placeholder")
    c.edge([(620, 370), (620, 440)], lx=620, ly=410, ltext="6 B/word")
    c.edge([(720, 475), (800, 475)], lx=760, ly=465, ltext="SPI")
    c.edge([(960, 475), (1200, 475), (1200, 217), (1420, 217)], lx=1300, ly=465, ltext="SPI")
    c.edge([(900, 190), (470, 190), (470, 475), (500, 475)], dash="5 4")
    c.label(690, 180, "future SD/FAT/swap")
    c.edge([(430, 335), (450, 335), (450, 400), (1350, 400), (1350, 127), (1420, 127)], lx=900, ly=390, ltext="uart")
    c.edge([(470, 165), (500, 165), (500, 280)], dash="5 4")
    c.label(520, 195, "opt-in")

    c.save("05-tang138k")


# =====================================================================
# 6. Processor structure (blue/green schematic style)
# =====================================================================
def processor():
    c = Canvas(1600, 920, "БЭСМ-6: структура процессора",
               "4 стадии IF/ID/EX/WB · 48-bit · M[1..15] · FPU E50-E56 · толстая линия = шина")

    # buses
    c.bus([(100, 790), (100, 150)])
    c.vlabel(78, 470, "I BUS (fetch)")
    c.bus([(900, 600), (900, 160)])
    c.vlabel(878, 380, "A BUS")
    c.bus([(1240, 680), (1240, 160)])
    c.vlabel(1262, 420, "D BUS (48-bit)")

    # left: fetch/decode
    c.box_blue(40, 800, 200, 75, "K counter", ["15-bit · program counter"])
    c.badge(40, 782, "+1")
    c.box_blue(160, 180, 200, 80, "INSTR FIFO", ["fetch queue"])
    c.box_blue(160, 305, 200, 80, "INSTR DECODER", ["opcode · fields"])
    c.box_blue(160, 430, 200, 85, "CONTROL / HAZARD", ["FSM · stalls · flush"])

    # middle: address/index/execute
    c.box_blue(440, 305, 200, 90, "ADDRESS UNIT", ["EA · M[] indexing"])
    c.box_blue(440, 440, 200, 90, "M[1..15]", ["15-bit index registers"])
    c.badge(440, 422, "±")
    c.box_green(440, 620, 200, 100, "LOGIC", ["48-bit ALU"])
    c.box_green(680, 620, 180, 100, "FPU", ["E50-E56"], light=True)
    c.box_blue(680, 430, 180, 90, "supervisor / IRQ", ["M17 · modes"])

    # right: memory/data/registers
    c.box_blue(960, 180, 220, 100, "MEMORY IF", ["data RAM 32/64/128K"])
    c.box_blue(960, 320, 220, 80, "C / FLAGS", ["carry · overflow"])
    c.box_blue(960, 440, 220, 90, "A / Y registers", ["48-bit accumulator"])
    c.box_blue(960, 580, 220, 90, "EXTRACODE", ["E57 · E64 · E70 · E71"])

    # fetch path (thick)
    c.bus([(140, 800), (140, 790), (100, 790)])
    c.bus([(100, 220), (160, 220)])
    c.bus([(260, 260), (260, 305)])
    # decode/control (thin)
    c.edge([(260, 385), (260, 430)])
    c.edge([(360, 465), (400, 465), (400, 350), (440, 350)])
    c.edge([(360, 490), (410, 490), (410, 485), (440, 485)])
    c.edge([(360, 505), (410, 505), (410, 670), (440, 670)])
    c.edge([(360, 445), (380, 445), (380, 145), (960, 145), (960, 180)], lx=650, ly=135, ltext="mem req")
    # address path (thick)
    c.bus([(640, 350), (900, 350)])
    c.bus([(900, 220), (960, 220)])
    c.bus([(1180, 220), (1240, 220)])
    c.bus([(1240, 485), (1180, 485)])
    # index/operand
    c.edge([(540, 395), (540, 440)])
    c.bus([(540, 530), (540, 620)])
    c.bus([(640, 670), (680, 670)])
    # register bus to A/Y
    c.bus([(540, 720), (540, 760), (1200, 760), (1200, 530), (1180, 530)])
    c.bus([(770, 720), (770, 760)])
    # flags / supervisor
    c.edge([(540, 620), (540, 600), (920, 600), (920, 400), (960, 400)], lx=800, ly=590, ltext="flags")
    c.edge([(770, 430), (770, 410), (360, 410), (360, 430)])
    c.bus([(1180, 625), (1240, 625)])

    # legend (top, clear of the K counter)
    c.rect(40, 98, 26, 14, fill=BLUE_FILL, stroke=BLUE_STROKE, sw=1.2)
    c.text(74, 110, "блок данных", size=11, anchor="start")
    c.rect(200, 98, 26, 14, fill=GREEN, stroke="#6f8f3f", sw=1.2)
    c.text(234, 110, "исполнение", size=11, anchor="start")
    c.parts.append(
        f'<polyline points="360,105 400,105" fill="none" stroke="{BLUE}" stroke-width="7"/>'
    )
    c.text(410, 110, "шина", size=11, anchor="start")
    c.parts.append(
        f'<polyline points="500,105 540,105" fill="none" stroke="{LINE}" stroke-width="1.6"/>'
    )
    c.text(550, 110, "управление", size=11, anchor="start")

    c.save("06-processor")


if __name__ == "__main__":
    general()
    paging()
    a200t()
    zynq()
    tang()
    processor()
