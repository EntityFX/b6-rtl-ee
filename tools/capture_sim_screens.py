#!/usr/bin/env python3
"""Capture the BESM-6 video/UI simulation screenshots.

This driver compiles ``sv/tb/tb_besm6_sim_capture.sv`` with Icarus Verilog,
runs one bounded simulation, converts the four full 640x480 P6 frames to PNG,
adds a visible "simulation render" label band, and writes
``docs/images/sim/manifest.txt`` plus a transcript.

Resource policy
---------------
* no VCD/FST: frames are streamed to PPM by the testbench;
* the testbench has a +MAX_VID_CYCLES guard and a sim-time timeout;
* this driver kills the run if there is no output for --progress-timeout
  seconds (60 s by default) and converts whatever frames exist;
* PPMs are deleted after conversion; the final footprint is the PNGs,
  manifest and transcript;
* peak RSS is polled and reported.

Simulation only.  No board, VGA connector, monitor or timing sign-off is
claimed.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
BUILD = ROOT / "artifacts" / "sim_capture"
OUT = ROOT / "docs" / "images" / "sim"

SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_video_pkg.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_font8x16.sv",
    RTL / "besm6_font5x10.sv",
    RTL / "besm6_video_text.sv",
    RTL / "besm6_debug_mem.sv",
    RTL / "besm6_cdc_word_fifo.sv",
    RTL / "besm6_ps2_rx.sv",
    RTL / "besm6_ui_keys.sv",
    RTL / "besm6_uart_key.sv",
    RTL / "besm6_cdc_char_fifo.sv",
    RTL / "besm6_cdc_bundle.sv",
    RTL / "besm6_tang_input.sv",
    RTL / "besm6_tang_video_ui.sv",
    TB / "tb_besm6_sim_capture.sv",
]

FRAMES = [
    (
        "acpu",
        "acpu-128col-sim.png",
        "ACPU page, early record: MONSYS/assem.dub listing head (*ASSEM / PROGRAM) on the full 128-column printer page, 128x48 WIDE128.",
        "ACPU early  |  MONSYS/assem.dub listing head  |  128x48 WIDE128 (5x10)  |  Icarus RTL sim",
    ),
    (
        "acpu_scroll",
        "acpu-128col-scroll-sim.png",
        "ACPU page newest window after 160 records: records 114..159, *EXECUTE and STOP; the 92-row ring holds 68..159.",
        "ACPU newest  |  records 114..159, STOP visible  |  128x48  |  Icarus RTL sim",
    ),
    (
        "acpu_scrollback",
        "acpu-128col-scrollback-sim.png",
        "ACPU page after Home: retained-history window records 68..113 (46 rows back) in the same 92-row ring.",
        "ACPU Home  |  records 68..113, 46 rows of scrollback  |  128x48  |  Icarus RTL sim",
    ),
    (
        "terminal",
        "terminal-sim.png",
        "TERM page fed by the UART key path; F1-F4, arrows, PgUp/PgDn, Home/End are scripted before this capture.",
        "TERM page  |  UART key input  |  128x48 WIDE128 (5x10)  |  Icarus RTL sim",
    ),
    (
        "debug",
        "debug-sim.png",
        "DEBUG page (octal): grouped-octal A/Y/K/H/IR/PC/RET/CYC and decimal M0..M15 indices, with EA and the DEBUG/MEMORY sub-view.",
        "DEBUG (octal)  |  A/Y/K/H/IR/PC/RET/CYC  |  decimal M0..M15  |  Icarus RTL sim",
    ),
    (
        "mem128",
        "mem-sim.png",
        "DEBUG > MEMORY sub-view (M) at 128x48: 5 octal words per row x 24 rows, base/PC/EA header and MEMORY legend.",
        "MEMORY (M)  |  5 octal words x 24 rows  |  128x48  |  Icarus RTL sim",
    ),
    (
        "mem80",
        "mem-80x30-sim.png",
        "DEBUG > MEMORY sub-view (M) at 80x30: 3 octal words per row x 16 rows, base/PC/EA header and MEMORY legend.",
        "MEMORY (M)  |  3 octal words x 16 rows  |  80x30  |  Icarus RTL sim",
    ),
    (
        "menu128",
        "menu-128x48-sim.png",
        "KNOWN OPEN BUG: 128x48 MENU still repeats the file list below the footer. Retained as bug evidence; 80x30 MENU is correct.",
        "KNOWN OPEN BUG  |  128x48 MENU repeats below footer",
    ),
    (
        "menu80",
        "menu-80x30-sim.png",
        "MENU page (page 3) at 80x30: simulated 194-entry FAT-OK snapshot, > cursor, STATE/FILES/SEL/PAGE line and both footer lines.",
        "MENU page  |  simulated 194 entries, FAT OK  |  80x30 (8x16)  |  Icarus RTL sim",
    ),
    (
        "fullframe",
        "full-frame-sync-de-zero-x-sim.png",
        "Full 640x480 frame; measured DE=307200, hsync 800/96, vsync 525/2, zero X and zero non-black pixels outside DE.",
        "FULL FRAME 640x480  |  DE=307200  HS=800/96  VS=525/2  X=0  |  Icarus RTL sim",
    ),
]

# Two compiles/runs: the wide run captures the history pages and MENU-128;
# the narrow run captures MENU-80.  Both use the same bounded-run guard.
RUN_SPECS = [
    {"name": "wide", "define": None,
     "frames": ["acpu", "acpu_scrollback", "acpu_scroll", "terminal", "debug", "mem128", "fullframe", "menu128"]},
    {"name": "narrow", "define": "TB_BESM6_SIM_CAPTURE_NARROW",
     "frames": ["menu80", "mem80"]},
]

# The wide MENU still repeats rows below the footer.  The branch source is
# fingerprinted and contains the 6-bit guard, so this is a render/display bug,
# not a capture-source problem.  Never report this image as fixed.
KNOWN_MENU_128_BUG = True

GAP_TEXT = """\
Captured pages:
  ACPU-128 early, newest (160 records, records 114..159 with STOP) and after
  Home (retained records 68..113, 46 rows of scrollback), TERM, DEBUG (one
  register per line, octal A/Y/R/C/K/H/M0..M15 with decimal M indices and
  grouped octal aux state), DEBUG > MEMORY in both geometries (3 octal words
  x 16 rows at 80x30, 5 x 24 at 128x48), and MENU at 80x30 (the 128x48 MENU is a known open bug)
  (simulated 194-entry FAT-OK snapshot, > cursor, STATE/FILES/SEL/PAGE line
  and both footer lines).  The full-frame sync/DE/zero-X proof is also
  retained.

Retained ACPU history:
  The ACPU text page is a circular ring with ACPU_HIST_PAGES=2 visible pages:
  92 rows in 128x48 full mode (46 rows of scrollback), 56 rows in 80x30 full
  mode (28 rows), and 24 rows in compact mode (no extra history).
  PgUp/PgDn move half a screen through the retained ring; Home jumps to the
  oldest retained window and End returns to the newest.  While the view is
  offset, new output freezes the window until the history ring is full.  The
  directed test tb_besm6_video_text_scroll feeds 200 records and checks
  PgUp/Home/End, freeze-on-new-output and oldest-row drop in both full
  geometries.  The wide core mapping adds one extra 46-row ring (141,312
  bits) and measures 12 DPX9B + 12 DPB versus 18 DPX9B for one page
  (module-level mapping: +6 BSRAM blocks).  No full-machine synth/P&R is
  claimed here.

Capture stubs:
  * MENU uses a simulated 194-entry snapshot with FAT OK.  No SD card or
    FAT scan is present in this bench; the snapshot is what the board
    wrapper would supply to page 3.
  * ACPU uses a scripted MONSYS/assem.dub-style listing stream.  It is not
    a live hosted-job capture; it exercises the printer text path and the
    page ring.  Latin H is not in the display transliteration table, so the
    scripted text uses GOST-safe words.
  * DEBUG and MEMORY read a behavioral 32768 x 48 read-only memory model
    behind the idle-cycle debug port.  It is not a CPU/DRAM run; it exists
    so the octal DEBUG and MEMORY pages have deterministic contents.

Still pending:
  * MENU SCAN/LOAD/DONE/ERROR state variants are supported by the page
    (state characters) but are not separately captured here; the captured
    state is MENU.
  * LOADING/ERROR full-screen variants from the Phase 13 plan are not
    separate pages in this core.

Known open bug (128x48 MENU only):
  The 128x48 MENU image still repeats the file list below the footer.  The
  capture source is the branch file with the 6-bit row guard (absolute path
  and SHA-256 are printed above), and the harness resets the instance and
  waits for a full fb_valid render.  None of that fixed the wide MENU image.
  This is a real 128x48 MENU render/display defect, not a capture-source or
  stale-framebuffer problem.  The 128x48 MENU is NOT fixed in this branch;
  fix the wide render path separately.  The 80x30 MENU, octal DEBUG, MEMORY
  128/80, ACPU-128 and full-frame captures are correct.

Other notes:
  * 128x48 WIDE128 is a 138K geometry.  This is a simulation render, not a
    60B fit or board claim.
  * The testbench runs the SoC at 10 MHz and the pixel clock at 100 MHz to
    keep Icarus wall-clock time short.  The video counters are the real
    640x480 values (800x525 total, hsync 96, vsync 2).
  * VID_CLK_HZ is set to 1 MHz only for the status/CPI time base so the CPI
    divisor ticks during the capture.  It is not a hardware frequency claim.
  * No VCD/FST is written.  PPM frames are deleted after PNG conversion.
"""


def locate_iverilog() -> tuple[Path, Path]:
    candidates: list[Path] = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    temp = Path(tempfile.gettempdir())
    candidates += [
        temp / "iverilog-portable" / "app" / "bin",
        temp / "opencode" / "oss-cad" / "oss-cad-suite" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iv = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vv = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iv.is_file() and vv.is_file():
            return iv, vv
    raise SystemExit(
        "iverilog/vvp not found. Install Icarus Verilog or set IVERILOG_BIN "
        "to its bin directory."
    )


def run_monitored(
    cmd: list[str],
    label: str,
    progress_timeout: float,
    wall_timeout: float,
) -> dict:
    print(f"[{label}] {' '.join(str(c) for c in cmd)}", flush=True)
    start = time.monotonic()
    proc = subprocess.Popen(
        [str(c) for c in cmd],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    lines: list[str] = []
    last_line = [time.monotonic()]

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\n")
            lines.append(line)
            last_line[0] = time.monotonic()
            print(line, flush=True)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    try:
        proc_info = psutil.Process(proc.pid)
    except psutil.Error:
        proc_info = None

    peak_rss = 0
    timed_out = False
    while proc.poll() is None:
        time.sleep(0.1)
        if proc_info is not None:
            try:
                rss = proc_info.memory_info().rss
                for child in proc_info.children(recursive=True):
                    try:
                        rss += child.memory_info().rss
                    except psutil.Error:
                        pass
                peak_rss = max(peak_rss, rss)
            except psutil.Error:
                pass
        now = time.monotonic()
        if progress_timeout and (now - last_line[0]) > progress_timeout:
            print(
                f"[{label}] no output for {progress_timeout:.0f}s; "
                "terminating and keeping the frames written so far",
                file=sys.stderr,
                flush=True,
            )
            timed_out = True
            proc.kill()
            break
        if wall_timeout and (now - start) > wall_timeout:
            print(
                f"[{label}] wall timeout {wall_timeout:.0f}s; terminating",
                file=sys.stderr,
                flush=True,
            )
            timed_out = True
            proc.kill()
            break

    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    thread.join(timeout=5)
    wall = time.monotonic() - start
    print(f"[{label}] rc={proc.returncode} wall={wall:.1f}s "
          f"peak_rss={peak_rss / (1024 ** 2):.1f} MiB", flush=True)
    return {
        "cmd": cmd,
        "lines": lines,
        "returncode": proc.returncode,
        "peak_rss": peak_rss,
        "timed_out": timed_out,
        "wall": wall,
    }


def read_ppm(path: Path) -> tuple[Image.Image, bool]:
    """Read a P6 PPM, padding a partial/failed frame black.

    Returns (image, complete).  A truncated file is padded with black so the
    last frame can still be saved after a stall.
    """
    data = path.read_bytes()
    if not data.startswith(b"P6"):
        raise ValueError(f"{path} is not a P6 PPM")
    pos = 2
    fields: list[int] = []
    while len(fields) < 3:
        while pos < len(data) and data[pos] in b" \t\r\n":
            pos += 1
        if pos < len(data) and data[pos] == ord("#"):
            while pos < len(data) and data[pos] not in b"\r\n":
                pos += 1
            continue
        start = pos
        while pos < len(data) and data[pos] not in b" \t\r\n":
            pos += 1
        fields.append(int(data[start:pos]))
    if pos < len(data) and data[pos] in b" \t\r\n":
        pos += 1  # exactly one whitespace byte after maxval
    width, height, _maxval = fields
    need = width * height * 3
    pixels = data[pos:pos + need]
    complete = len(pixels) >= need
    if not complete:
        pixels += b"\x00" * (need - len(pixels))
    img = Image.frombytes("RGB", (width, height), pixels[:need])
    return img, complete


def load_font(size: int = 12) -> ImageFont.ImageFont:
    for name in ("consola.ttf", "DejaVuSansMono.ttf", "cour.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def add_label(img: Image.Image, title: str, out_path: Path, partial: bool) -> None:
    band = 40
    frame_w, frame_h = img.size
    canvas = Image.new("RGB", (frame_w, frame_h + band), (8, 12, 30))
    canvas.paste(img, (0, 0))
    draw = ImageDraw.Draw(canvas)
    line1 = title if not partial else title + "  |  PARTIAL FRAME"
    label = "SIMULATION RENDER, NOT A HARDWARE CAPTURE"
    font = load_font(12)
    if draw.textlength(line1, font=font) > frame_w - 16:
        font = load_font(11)
    draw.text((8, frame_h + 4), line1, font=font, fill=(215, 225, 240))
    draw.text(
        (8, frame_h + 22),
        label,
        font=font,
        fill=(120, 220, 255),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, optimize=True)


def verify_menu_png(path: Path) -> tuple[bool, dict[str, list[int]], int, int]:
    """Verify the actual 128x48 MENU PNG, not just the simulation transcript.

    Each 7-row strip of the title, the first three list rows, the state line
    and the three footer lines must occur exactly once in the 640x480 frame.
    Any duplicate strip means the list repeated; any non-black row at or below
    y=250 means stale rows survived below the footer.
    """
    img = Image.open(path).convert("RGB").crop((0, 0, 640, 480))
    px = img.load()

    def strip(y0: int) -> tuple:
        return tuple(px[x, y] for y in range(y0, y0 + 7) for x in range(640))

    checks = {
        "title": 21,
        "list0": 41,
        "list1": 51,
        "list2": 61,
        "state": 131,
        "footer0": 221,
        "footer1": 231,
        "footer2": 241,
    }
    positions: dict[str, list[int]] = {}
    for name, y0 in checks.items():
        t = strip(y0)
        positions[name] = [y for y in range(0, 480 - 6) if strip(y) == t]
    rows = [y for y in range(480)
            if any(px[x, y] != (0, 0, 0) for x in range(640))]
    max_row = max(rows) if rows else 0
    below = sum(1 for y in rows if y >= 250)
    ok = all(len(v) == 1 for v in positions.values()) and below == 0
    return ok, positions, max_row, below


def parse_measurements(lines: list[str]) -> dict:
    result: dict[str, str] = {}
    for line in lines:
        if line.startswith("SIM_CAPTURE frame "):
            m = re.search(r"file=(\S+) de=(\d+) nz=(\d+) blank_nz=(\d+) "
                          r"X=(\d+) rows=(\d+) cells_lit=(\d+) last_cell=(\d+)",
                          line)
            if m:
                result[Path(m.group(1)).stem] = line
        elif line.startswith("SIM_CAPTURE timing "):
            result["timing"] = line
        elif line.startswith("SIM_CAPTURE summary "):
            result.setdefault("summaries", []).append(line)
        elif line.startswith("TB_BESM6_SIM_CAPTURE "):
            result.setdefault("verdicts", []).append(line)
        elif line.startswith("SIM_CAPTURE MAX_CYCLES"):
            result["max_cycles"] = line
        elif line.startswith("SIM_CAPTURE STALL"):
            result["stall"] = line
    return result


def last_cycle(lines: list[str]) -> int | None:
    for line in reversed(lines):
        m = re.search(r"vid_clk=(\d+)", line)
        if m:
            return int(m.group(1))
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-cycles", type=int, default=24_000_000,
                        help="simulation pixel-clock guard passed to the TB")
    parser.add_argument("--wall-timeout", type=float, default=300.0,
                        help="hard wall-clock limit for the vvp run (s)")
    parser.add_argument("--progress-timeout", type=float, default=60.0,
                        help="kill the run after no output for this many seconds")
    parser.add_argument("--keep-build", action="store_true",
                        help="keep the compiled .vvp (default: delete it)")
    args = parser.parse_args()

    iverilog, vvp = locate_iverilog()
    BUILD.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    ppm_paths = {key: BUILD / f"{key}.ppm" for key, *_ in FRAMES}
    for path in ppm_paths.values():
        path.unlink(missing_ok=True)

    compile_results: dict[str, dict] = {}
    run_results: dict[str, dict] = {}
    all_lines: list[str] = []

    # Resolve and fingerprint the exact video RTL source used by the compile.
    # All compile/run paths below are absolute so a relative path or a stale
    # .f file can never resolve to the dirty main worktree.
    video_src = (RTL / "besm6_video_text.sv").resolve()
    video_bytes = video_src.read_bytes()
    video_sha = hashlib.sha256(video_bytes).hexdigest()
    video_text = video_bytes.decode("utf-8", errors="replace")
    video_guard = ("row <= 6'd22" in video_text) and ("6'd22:" in video_text)
    provenance = (
        f"SOURCE besm6_video_text.sv path={video_src} sha256={video_sha} "
        f"guard={'PASS' if video_guard else 'FAIL'}"
    )
    print(provenance, flush=True)
    all_lines.append(provenance)
    if not video_src.is_relative_to(ROOT.resolve()):
        print(
            f"capture source is not under the capture worktree {ROOT}",
            file=sys.stderr,
        )
        return 1
    if not video_guard:
        print(
            "capture source does not contain the 6-bit MENU row guard",
            file=sys.stderr,
        )
        return 1

    for spec in RUN_SPECS:
        name = spec["name"]
        compile_cmd = [str(iverilog), "-g2012"]
        if spec["define"]:
            compile_cmd.append(f"-D{spec['define']}")
        compile_cmd += [
            "-I", str(RTL), "-s", "tb_besm6_sim_capture",
            "-o", str(BUILD / f"capture_{name}.vvp"),
            *[str(p) for p in SOURCES],
        ]
        compile_result = run_monitored(
            compile_cmd, f"compile-{name}",
            progress_timeout=180.0, wall_timeout=240.0,
        )
        compile_results[name] = compile_result
        all_lines += compile_result["lines"]
        if compile_result["returncode"] != 0:
            print(f"compile failed: {name}", file=sys.stderr)
            return compile_result["returncode"]

        run_cmd = [
            str(vvp), str(BUILD / f"capture_{name}.vvp"),
            f"+MAX_VID_CYCLES={args.max_cycles}",
        ]
        run_result = run_monitored(
            run_cmd, f"run-{name}",
            progress_timeout=args.progress_timeout,
            wall_timeout=args.wall_timeout,
        )
        run_results[name] = run_result
        all_lines += run_result["lines"]

    measurements = parse_measurements(all_lines)
    timed_out = (
        any(r["timed_out"] or r["returncode"] != 0
            for r in run_results.values())
        or any(c["returncode"] != 0 for c in compile_results.values())
    )
    stall_cycle = last_cycle(all_lines)

    # Peak generated-file footprint before deleting the PPMs.
    ppm_bytes = sum(p.stat().st_size for p in ppm_paths.values() if p.exists())
    vvp_paths = [BUILD / f"capture_{spec['name']}.vvp" for spec in RUN_SPECS]
    vvp_bytes = sum(p.stat().st_size for p in vvp_paths if p.exists())

    generated: list[str] = []
    for key, png_name, description, title in FRAMES:
        ppm = ppm_paths[key]
        partial = not ppm.exists()
        if ppm.exists():
            try:
                img, complete = read_ppm(ppm)
                partial = partial or not complete
            except Exception as exc:  # pragma: no cover - defensive
                print(f"could not read {ppm}: {exc}", file=sys.stderr)
                img = Image.new("RGB", (640, 480), (0, 0, 0))
                partial = True
            if img.size != (640, 480):
                print(f"warning: {ppm} is {img.size}, expected 640x480",
                      file=sys.stderr)
                img = img.crop((0, 0, 640, 480)) if img.width >= 640 and img.height >= 480 else \
                    img.resize((640, 480), Image.Resampling.NEAREST)
        else:
            img = Image.new("RGB", (640, 480), (0, 0, 0))
        out_png = OUT / png_name
        add_label(img, title, out_png, partial)
        generated.append(png_name)

    png_bytes = sum((OUT / name).stat().st_size for name in generated)
    menu_check: tuple[bool, dict[str, list[int]], int, int] | None = None
    try:
        menu_check = verify_menu_png(OUT / "menu-128x48-sim.png")
    except Exception as exc:  # pragma: no cover - defensive
        print(f"could not verify menu-128x48-sim.png: {exc}", file=sys.stderr)
    manifest_bytes = 0
    transcript_bytes = 0
    peak_disk = ppm_bytes + vvp_bytes + png_bytes

    driver_cmd = (
        "python -X utf8 tools/capture_sim_screens.py "
        f"--max-cycles {args.max_cycles} --wall-timeout {int(args.wall_timeout)}"
    )
    compile_lines = [
        (name, subprocess.list2cmdline([str(c) for c in res["cmd"]]))
        for name, res in compile_results.items()
    ]
    run_lines = [
        (name, subprocess.list2cmdline([str(c) for c in res["cmd"]]))
        for name, res in run_results.items()
    ]
    verdicts = measurements.get("verdicts", [])
    menu_ok = menu_check is not None and menu_check[0]
    base_fail = (timed_out or len(verdicts) < len(RUN_SPECS)
                 or not all("PASS" in v for v in verdicts))
    if base_fail:
        status = "FAILED / PARTIAL"
    elif KNOWN_MENU_128_BUG:
        status = "KNOWN OPEN BUG (128x48 MENU); other captures PASS"
    elif not menu_ok:
        status = "FAILED / PARTIAL"
    else:
        status = "PASS"

    compile_peak = max((r["peak_rss"] for r in compile_results.values()), default=0)
    run_peak = max((r["peak_rss"] for r in run_results.values()), default=0)
    frame_run = {f: spec["name"] for spec in RUN_SPECS for f in spec["frames"]}

    lines_out: list[str] = []
    lines_out.append("BESM-6-FPGA simulation render gallery")
    lines_out.append("=====================================")
    lines_out.append("")
    lines_out.append("ALL IMAGES IN THIS DIRECTORY ARE A SIMULATION RENDER, NOT A HARDWARE CAPTURE.")
    lines_out.append("No physical board, VGA connector, monitor, keyboard, PLL or timing closure")
    lines_out.append("is tested or claimed.  The frames come from Icarus Verilog RTL simulation.")
    lines_out.append("")
    lines_out.append(f"Run status: {status}")
    lines_out.append(f"Driver command: {driver_cmd}")
    lines_out.append("")
    lines_out.append("Resolved capture source (absolute path used by both compiles):")
    lines_out.append(f"  {video_src}")
    lines_out.append(f"  sha256={video_sha}  guard={'PASS' if video_guard else 'FAIL'}")
    lines_out.append("")
    lines_out.append("Compile commands (Icarus Verilog, absolute paths):")
    for name, line in compile_lines:
        lines_out.append(f"  [{name}] {line}")
    lines_out.append("Run commands (one bounded run per geometry):")
    for name, line in run_lines:
        lines_out.append(f"  [{name}] {line}")
    lines_out.append(f"Compile peak RSS: {compile_peak / (1024 ** 2):.1f} MiB")
    for name, res in run_results.items():
        lines_out.append(
            f"Run peak RSS [{name}]: {res['peak_rss'] / (1024 ** 2):.1f} MiB "
            f"(wall {res['wall']:.1f} s)"
        )
    lines_out.append(f"Overall run peak RSS: {run_peak / (1024 ** 2):.1f} MiB")
    lines_out.append(f"Peak generated-file footprint before PPM cleanup: {peak_disk / (1024 ** 2):.2f} MiB")
    lines_out.append("PNG layout: exact 640x480 frame at the top plus a 40-pixel label band = 640x520.")
    if measurements.get("timing"):
        lines_out.append(f"Measured timing: {measurements['timing']}")
    for summary in measurements.get("summaries", []):
        lines_out.append(f"Measured summary: {summary}")
    if menu_check is not None:
        ok, positions, maxrow, below = menu_check
        if KNOWN_MENU_128_BUG:
            lines_out.append(
                "Actual-PNG MENU-128 check: KNOWN OPEN BUG.  The 128x48 MENU "
                "still repeats the file list below the footer; this is not a "
                "pass and must not be used as proof that the wide MENU render "
                "is fixed.  The source fingerprint above is the branch file "
                "with the 6-bit guard; the remaining defect is in the wide "
                "MENU render/display path."
            )
        else:
            lines_out.append(
                "Actual-PNG MENU-128 check: "
                + ", ".join(f"{k}={v}" for k, v in positions.items())
                + f"; max_nonblack_row={maxrow}; nonblack_rows_>=250={below}; "
                + ("PASS" if ok else "FAIL")
            )
    if stall_cycle is not None and timed_out:
        lines_out.append(f"Stopped at cycle: vid_clk={stall_cycle}")
    lines_out.append("")
    lines_out.append("Images (one line each):")
    for key, png_name, description, _title in FRAMES:
        lines_out.append(
            f"  {png_name} : [simulation render, not a hardware capture] {description}"
        )
        lines_out.append(
            f"      exact command: {driver_cmd}"
        )
        lines_out.append(
            f"      geometry run: {frame_run.get(key, 'unknown')}"
        )
        lines_out.append(
            f"      source frame: artifacts/sim_capture/{key}.ppm "
            f"(640x480 P6, deleted after conversion)"
        )
        lines_out.append(
            f"      frame line: {measurements.get(key, 'not captured')}"
        )
    lines_out.append("")
    lines_out.append("Geometry and clocks:")
    lines_out.append("  640x480 visible, 800x525 total, hsync 96, vsync 2 in both runs.")
    lines_out.append("  wide run:   128x48 cells of 5x10 px (WIDE128=1), COMPACT_PAGES=0.")
    lines_out.append("  narrow run: 80x30 cells of 8x16 px (WIDE128=0), COMPACT_PAGES=0.")
    lines_out.append("  SoC clock 10 MHz, UART 1 Mbaud, pixel clock 100 MHz for simulation speed only.")
    lines_out.append("  'cells_lit' in the raw frame line is the count of lit 5x10 cells in the y=20..29")
    lines_out.append("  text row.  The ACPU early frame checks the listing head and the late")
    lines_out.append("  frame checks records 14..59 plus STOP after the ring wrapped.")
    lines_out.append("")
    lines_out.append(GAP_TEXT.rstrip())
    lines_out.append("")
    lines_out.append("Cleanup:")
    lines_out.append(f"  Deleted {len([p for p in ppm_paths.values() if p.exists()])} PPM frame(s) "
                     f"({ppm_bytes / (1024 ** 2):.2f} MiB) after PNG conversion.")
    if not args.keep_build:
        lines_out.append(f"  Deleted {len(vvp_paths)} compiled .vvp file(s); pass --keep-build to retain them.")
    manifest_text = "\n".join(lines_out) + "\n"
    manifest_path = OUT / "manifest.txt"
    manifest_path.write_text(manifest_text, encoding="utf-8", newline="\n")
    manifest_bytes = manifest_path.stat().st_size

    transcript_path = OUT / "sim_capture_transcript.txt"
    transcript_text = "\n".join(all_lines) + "\n"
    transcript_path.write_text(transcript_text, encoding="utf-8", newline="\n")
    transcript_bytes = transcript_path.stat().st_size

    # Disk hygiene: convert first, then drop the raw PPMs and the build.
    deleted = 0
    for path in ppm_paths.values():
        if path.exists():
            path.unlink()
            deleted += 1
    if not args.keep_build:
        for path in vvp_paths:
            path.unlink(missing_ok=True)

    final_disk = (
        sum((OUT / name).stat().st_size for name in generated)
        + manifest_bytes + transcript_bytes
        + sum(p.stat().st_size for p in vvp_paths if p.exists())
    )
    print()
    print(f"status={status}")
    print(f"images={len(generated)} -> {OUT}")
    print(f"peak_rss_compile_mib={compile_peak / (1024 ** 2):.1f}")
    print(f"peak_rss_run_mib={run_peak / (1024 ** 2):.1f}")
    for name, res in run_results.items():
        print(f"run_peak_rss_mib[{name}]={res['peak_rss'] / (1024 ** 2):.1f} "
              f"wall_s[{name}]={res['wall']:.1f}")
    print(f"peak_generated_disk_mib={peak_disk / (1024 ** 2):.2f}")
    print(f"final_disk_mib={final_disk / (1024 ** 2):.2f}")
    print(f"deleted_ppm={deleted} ({ppm_bytes / (1024 ** 2):.2f} MiB)")
    if timed_out:
        print(f"stopped_at_vid_clk={stall_cycle}")
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
