#!/usr/bin/env python3
"""Build, run and compare the Verilator and Icarus video-capture paths.

For every directed scene this script runs:

  * the Verilator harness (``verilator/video/sim_video_main.cpp`` built by
    ``build_video.ps1``);
  * the independent Icarus control (``tb_video_capture_icarus.sv``);

then compares the P6 frames byte-for-byte and reports wall time and peak RSS.

The acceptance run is ``acpu_early`` at the real 640x480 geometry.  MENU,
DEBUG>MEMORY and scrollback use the reduced 350x260 visible window; their
pixel counters are still real, only the scan-out window is smaller.

Usage (from the repository root):

    python -X utf8 verilator/video/compare_capture.py
    python -X utf8 verilator/video/compare_capture.py --no-build
    python -X utf8 verilator/video/compare_capture.py --only acpu_early

Simulation only.  A Verilator image is not a hardware capture.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is used by the repo tooling
    psutil = None

ROOT = Path(__file__).resolve().parents[2]
VIDEO = ROOT / "verilator" / "video"
RTL = ROOT / "sv" / "rtl"
BUILD = ROOT / "artifacts" / "video_verilator"

SOURCES = [
    RTL / "common" / "besm6_pkg.sv",
    RTL / "video" / "besm6_video_pkg.sv",
    RTL / "soc" / "besm6_uart.sv",
    RTL / "video" / "besm6_font8x16.sv",
    RTL / "video" / "besm6_font5x10.sv",
    RTL / "video" / "besm6_video_text.sv",
    RTL / "soc" / "besm6_debug_mem.sv",
    RTL / "common" / "besm6_cdc_word_fifo.sv",
    RTL / "input" / "besm6_ps2_rx.sv",
    RTL / "input" / "besm6_ui_keys.sv",
    RTL / "input" / "besm6_uart_key.sv",
    RTL / "common" / "besm6_cdc_char_fifo.sv",
    RTL / "common" / "besm6_cdc_bundle.sv",
    RTL / "input" / "besm6_tang_input.sv",
    RTL / "input" / "besm6_input_frontend.sv",
    RTL / "video" / "besm6_tang_video_ui.sv",
    VIDEO / "video_scene.sv",
    VIDEO / "video_capture_top.sv",
]

GEOMETRIES = {
    "full": {
        "H_VISIBLE": 640, "H_FRONT": 16, "H_SYNC": 96, "H_BACK": 48,
        "V_VISIBLE": 480, "V_FRONT": 10, "V_SYNC": 2, "V_BACK": 33,
    },
    "short": {
        "H_VISIBLE": 350, "H_FRONT": 16, "H_SYNC": 96, "H_BACK": 48,
        "V_VISIBLE": 250, "V_FRONT": 10, "V_SYNC": 2, "V_BACK": 33,
    },
}

RUNS = [
    {"name": "acpu_early", "scene": 0, "variant": "full",
     "note": "real 640x480 acceptance frame, 30 ACPU records"},
    {"name": "menu", "scene": 1, "variant": "short",
     "note": "MENU page via UART F4, reduced window"},
    {"name": "debug_mem", "scene": 2, "variant": "short",
     "note": "DEBUG > MEMORY via UART F3 + M, reduced window"},
    {"name": "scroll_new", "scene": 3, "variant": "short",
     "note": "ACPU newest window after 60 records"},
    {"name": "scroll_home", "scene": 4, "variant": "short",
     "note": "ACPU after Home (scrollback moved)"},
    {"name": "term", "scene": 5, "variant": "short",
     "note": "TERM page fed through the UART key/terminal path"},
    {"name": "debug_regs", "scene": 6, "variant": "short",
     "note": "DEBUG register page via UART F3"},
]

# Existing Icarus capture baseline from docs/images/sim/manifest.txt.  It is a
# different scene mix (10 frames, wide+narrow), quoted only for scale.
BASELINE = {
    "source": "docs/images/sim/manifest.txt",
    "wide_wall_s": 435.1,
    "wide_peak_rss_mib": 10.6,
    "wide_frames": 8,
    "narrow_wall_s": 129.6,
    "narrow_peak_rss_mib": 10.4,
    "narrow_frames": 2,
    "compile_peak_rss_mib": 18.1,
}

METRIC_RE = re.compile(r"^VIDEO_(?:VERILATOR|ICARUS)\s+(.*)$")


def locate_iverilog() -> tuple[Path, Path]:
    env_bin = os.environ.get("IVERILOG_BIN")
    candidates: list[Path] = []
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(os.environ.get("TEMP", "")) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        if not directory:
            continue
        iv = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vv = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iv.exists() and vv.exists():
            return iv, vv
    raise SystemExit(
        "iverilog/vvp not found. Install Icarus Verilog or set IVERILOG_BIN "
        "to the directory containing iverilog.exe and vvp.exe."
    )


def parse_metrics(text: str) -> dict[str, str]:
    metrics: dict[str, str] = {}
    for line in text.splitlines():
        m = METRIC_RE.match(line.strip())
        if not m:
            continue
        body = m.group(1)
        for token in body.split():
            if "=" in token:
                key, value = token.split("=", 1)
                metrics[key] = value
    return metrics


def run_process(cmd: list[str], cwd: Path, timeout: float,
                label: str) -> dict:
    """Run a process, stream nothing, measure wall and peak RSS."""
    start = time.perf_counter()
    peak = 0
    output: list[str] = []
    frame_events: list[tuple[float, str]] = []
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, encoding="utf-8",
        errors="replace",
    )

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            now = time.perf_counter()
            output.append(line)
            stripped = line.strip()
            if "frame_begin" in stripped:
                frame_events.append((now, "begin"))
            elif "frame_end" in stripped:
                frame_events.append((now, "end"))
            if stripped.startswith("VIDEO_"):
                print(f"[{label}] {stripped}")

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()

    ps = None
    if psutil is not None:
        try:
            ps = psutil.Process(proc.pid)
        except Exception:
            ps = None

    while proc.poll() is None:
        if ps is not None:
            try:
                peak = max(peak, ps.memory_info().rss)
            except Exception:
                pass
        if time.perf_counter() - start > timeout:
            proc.kill()
            proc.wait()
            break
        time.sleep(0.05)

    thread.join(timeout=5)
    wall = time.perf_counter() - start
    if proc.returncode is None:
        proc.kill()
        proc.wait()

    frame_wall = None
    for i in range(len(frame_events) - 1):
        if frame_events[i][1] == "begin" and frame_events[i + 1][1] == "end":
            frame_wall = frame_events[i + 1][0] - frame_events[i][0]
            break

    return {
        "cmd": [str(c) for c in cmd],
        "returncode": proc.returncode,
        "wall_s": wall,
        "peak_rss_mib": peak / (1024 * 1024),
        "frame_wall_s": frame_wall,
        "output": "".join(output),
    }


def build_verilator(clean: bool = False, fast: bool = False) -> None:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", str(VIDEO / "build_video.ps1"), "-Variant", "all"]
    if clean:
        cmd.append("-Clean")
    if fast:
        cmd.append("-Fast")
    print("$ " + subprocess.list2cmdline(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def compile_icarus(iverilog: Path, variant: str) -> Path:
    BUILD.mkdir(parents=True, exist_ok=True)
    out = BUILD / f"tb_video_{variant}.vvp"
    g = GEOMETRIES[variant]
    cmd = [str(iverilog), "-g2012", "-I", str(RTL), "-I", str(VIDEO),
           "-s", "tb_video_capture_icarus", "-o", str(out)]
    for key, value in g.items():
        cmd.append(f"-Ptb_video_capture_icarus.{key}={value}")
    cmd += [str(p) for p in SOURCES]
    cmd.append(str(VIDEO / "tb_video_capture_icarus.sv"))
    print("$ " + subprocess.list2cmdline(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)
    return out


def read_ppm(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    if not data.startswith(b"P6"):
        raise ValueError(f"{path} is not a P6 PPM")
    # P6\n<w> <h>\n255\n
    parts = data.split(b"\n", 3)
    if len(parts) != 4 or parts[0] != b"P6":
        raise ValueError(f"{path} has an unexpected P6 header")
    width, height = (int(x) for x in parts[1].split())
    if parts[2] != b"255":
        raise ValueError(f"{path} is not 8-bit P6")
    return width, height, parts[3]


def compare_ppm(a: Path, b: Path) -> dict:
    wa, ha, pa = read_ppm(a)
    wb, hb, pb = read_ppm(b)
    result = {
        "width": wa, "height": ha,
        "verilator_bytes": len(pa), "icarus_bytes": len(pb),
        "match": False, "diff_bytes": 0, "first_diff": None,
    }
    if (wa, ha) != (wb, hb):
        result["geometry_match"] = False
        return result
    result["geometry_match"] = True
    if pa == pb:
        result["match"] = True
        return result
    n = min(len(pa), len(pb))
    first = None
    diffs = 0
    for i in range(n):
        if pa[i] != pb[i]:
            diffs += 1
            if first is None:
                first = i
    if len(pa) != len(pb):
        diffs += abs(len(pa) - len(pb))
    result["diff_bytes"] = diffs
    if first is not None:
        pixel = first // 3
        channel = first % 3
        result["first_diff"] = {
            "byte": first,
            "x": pixel % wa,
            "y": pixel // wa,
            "channel": "RGB"[channel],
            "verilator": pa[first],
            "icarus": pb[first],
        }
    return result


def run_icarus_reference(runs: list[dict], iverilog: Path, vvp: Path,
                         timeout: float) -> int:
    """Measure the independent Icarus control without building Verilator."""
    vvp_paths = {v: compile_icarus(iverilog, v)
                 for v in {r["variant"] for r in runs}}
    results = []
    for run in runs:
        name = run["name"]
        variant = run["variant"]
        out_i = BUILD / f"{name}.icarus.ppm"
        if out_i.exists():
            out_i.unlink()
        cmd_i = [str(vvp), str(vvp_paths[variant]),
                 f"+SCENE={run['scene']}", f"+OUT={out_i}"]
        print(f"\n=== Icarus reference: {name} ({variant}) ===")
        ri = run_process(cmd_i, ROOT, timeout, f"{name}/icarus")
        entry = {
            "name": name,
            "scene": run["scene"],
            "variant": variant,
            "note": run["note"],
            "geometry": GEOMETRIES[variant],
            "icarus": {
                "wall_s": ri["wall_s"],
                "peak_rss_mib": ri["peak_rss_mib"],
                "frame_wall_s": ri["frame_wall_s"],
                "returncode": ri["returncode"],
                "metrics": parse_metrics(ri["output"]),
            },
            "icarus_ok": "VIDEO_ICARUS PASS" in ri["output"],
            "frame_exists": out_i.exists(),
        }
        results.append(entry)
        print(f"{name}: icarus_ok={entry['icarus_ok']} "
              f"frame_wall_s={ri['frame_wall_s']}")

    scroll_compare = {}
    for a, b in (("scroll_new", "scroll_home"),):
        pa = BUILD / f"{a}.icarus.ppm"
        pb = BUILD / f"{b}.icarus.ppm"
        if pa.exists() and pb.exists():
            scroll_compare[f"{a}_vs_{b}"] = compare_ppm(pa, pb)

    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "mode": "icarus-reference",
        "baseline": BASELINE,
        "reference": results,
        "scroll_compare": scroll_compare,
    }
    (BUILD / "icarus_reference.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    write_icarus_reference(report)

    overall = all(e["icarus_ok"] and e["frame_exists"] for e in results)
    for comp in scroll_compare.values():
        if comp.get("diff_bytes") == 0:
            overall = False
    print(f"\nICARUS_REFERENCE {'PASS' if overall else 'FAIL'}")
    print(f"reference: {BUILD / 'icarus_reference.md'}")
    return 0 if overall else 1


def write_icarus_reference(report: dict) -> None:
    lines: list[str] = []
    lines.append("# Icarus video-capture reference")
    lines.append("")
    lines.append("Independent Icarus control for the Verilator path.  This file "
                 "is recorded without building or running Verilator.")
    lines.append("")
    lines.append(f"Generated: {report['generated']}")
    lines.append("")
    lines.append("| scene | geometry | wall | frame wall | peak RSS | "
                 "DE | nz | X | sync | pass |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | "
                 ":---: | :---: |")
    for e in report["reference"]:
        g = e["geometry"]
        geom = f"{g['H_VISIBLE']}x{g['V_VISIBLE']}"
        i = e["icarus"]
        m = i["metrics"]
        fw = i.get("frame_wall_s")
        lines.append(
            f"| `{e['name']}` | {geom} | {i['wall_s']:.3f} s | "
            f"{fw:.4f} s | {i['peak_rss_mib']:.1f} MiB | "
            f"{m.get('de', '-')} | {m.get('nz', '-')} | {m.get('x', '-')} | "
            f"{m.get('h_period', '-')}/{m.get('h_low', '-')} "
            f"{m.get('v_period', '-')}/{m.get('v_low', '-')} | "
            f"{'yes' if e['icarus_ok'] else 'NO'} |"
        )
    lines.append("")
    b = report["baseline"]
    lines.append("Existing Icarus gallery baseline from "
                 f"`{b['source']}` (different scene mix): wide "
                 f"{b['wide_wall_s']} s / {b['wide_frames']} frames / "
                 f"{b['wide_peak_rss_mib']} MiB peak RSS; narrow "
                 f"{b['narrow_wall_s']} s / {b['narrow_frames']} frames / "
                 f"{b['narrow_peak_rss_mib']} MiB; compile peak RSS "
                 f"{b['compile_peak_rss_mib']} MiB.")
    lines.append("")
    if report["scroll_compare"]:
        lines.append("## Scroll movement (Icarus frames)")
        lines.append("")
        for key, comp in report["scroll_compare"].items():
            lines.append(f"- `{key}`: {comp.get('diff_bytes')} differing bytes")
        lines.append("")
    lines.append(f"Overall: **{'PASS' if all(e['icarus_ok'] for e in report['reference']) else 'FAIL'}**")
    lines.append("")
    (BUILD / "icarus_reference.md").write_text("\n".join(lines),
                                               encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="store_true",
                        help="force a Verilator rebuild first")
    parser.add_argument("--clean", action="store_true",
                        help="clean Verilator build directories first")
    parser.add_argument("--no-build", action="store_true",
                        help="use existing Verilator executables")
    parser.add_argument("--only", action="append", default=[],
                        help="run only these scene names (repeatable)")
    parser.add_argument("--icarus-only", action="store_true",
                        help="run only the Icarus control and write a reference "
                             "measurement (do not build or run Verilator)")
    parser.add_argument("--timeout", type=float, default=900.0,
                        help="per-process wall timeout (s)")
    parser.add_argument("--fast", action="store_true",
                        help="use the FAST/DEV build (build_*_fast dirs)")
    args = parser.parse_args()

    want = set(args.only)
    runs = [r for r in RUNS if not want or r["name"] in want]
    if not runs:
        raise SystemExit(f"no runs selected (known: {[r['name'] for r in RUNS]})")

    suffix = "_fast" if args.fast else ""

    BUILD.mkdir(parents=True, exist_ok=True)
    iverilog, vvp = locate_iverilog()

    if args.icarus_only:
        return run_icarus_reference(runs, iverilog, vvp, args.timeout)

    if not args.no_build or args.build or args.clean:
        build_verilator(clean=args.clean, fast=args.fast)
    else:
        for variant in {r["variant"] for r in runs}:
            exe = VIDEO / f"build_{variant}{suffix}" / "Vvideo_capture_top.exe"
            if not exe.exists():
                raise SystemExit(f"missing {exe}; run without --no-build")

    vvp_paths = {v: compile_icarus(iverilog, v) for v in {r["variant"] for r in runs}}

    results = []
    for run in runs:
        name = run["name"]
        variant = run["variant"]
        geometry = GEOMETRIES[variant]
        out_v = BUILD / f"{name}.verilator.ppm"
        out_i = BUILD / f"{name}.icarus.ppm"
        if out_v.exists():
            out_v.unlink()
        if out_i.exists():
            out_i.unlink()

        exe = VIDEO / f"build_{variant}{suffix}" / "Vvideo_capture_top.exe"
        cmd_v = [str(exe), "--scene", str(run["scene"]), "--out", str(out_v)]
        print(f"\n=== {name} ({variant}) ===")
        rv = run_process(cmd_v, ROOT, args.timeout, f"{name}/verilator")

        cmd_i = [str(vvp), str(vvp_paths[variant]),
                 f"+SCENE={run['scene']}", f"+OUT={out_i}"]
        ri = run_process(cmd_i, ROOT, args.timeout, f"{name}/icarus")

        entry = {
            "name": name,
            "scene": run["scene"],
            "variant": variant,
            "note": run["note"],
            "geometry": geometry,
            "verilator": {
                "wall_s": rv["wall_s"],
                "peak_rss_mib": rv["peak_rss_mib"],
                "returncode": rv["returncode"],
                "metrics": parse_metrics(rv["output"]),
            },
            "icarus": {
                "wall_s": ri["wall_s"],
                "peak_rss_mib": ri["peak_rss_mib"],
                "frame_wall_s": ri["frame_wall_s"],
                "returncode": ri["returncode"],
                "metrics": parse_metrics(ri["output"]),
            },
            "verilator_ok": "VIDEO_VERILATOR PASS" in rv["output"],
            "icarus_ok": "VIDEO_ICARUS PASS" in ri["output"],
        }
        # The harness self-reports the Windows peak working set; psutil polling
        # may miss the peak of a short Verilator run.  Keep the larger value.
        try:
            own_peak = float(entry["verilator"]["metrics"].get("peak_rss_mib", 0))
            entry["verilator"]["peak_rss_mib"] = max(
                entry["verilator"]["peak_rss_mib"], own_peak)
        except ValueError:
            pass

        if out_v.exists() and out_i.exists():
            entry["compare"] = compare_ppm(out_v, out_i)
        else:
            entry["compare"] = {
                "match": False, "diff_bytes": None,
                "error": "missing frame output",
                "verilator_exists": out_v.exists(),
                "icarus_exists": out_i.exists(),
            }
        results.append(entry)

        comp = entry["compare"]
        print(f"{name}: match={comp.get('match')} "
              f"diff_bytes={comp.get('diff_bytes')} "
              f"verilator_ok={entry['verilator_ok']} icarus_ok={entry['icarus_ok']}")

    # Scrollback proof: the Home frame must differ from the newest frame.
    scroll_changed = None
    by_name = {r["name"]: r for r in results}
    if "scroll_new" in by_name and "scroll_home" in by_name:
        p_new = BUILD / "scroll_new.verilator.ppm"
        p_home = BUILD / "scroll_home.verilator.ppm"
        if p_new.exists() and p_home.exists():
            scroll_changed = compare_ppm(p_new, p_home)
            print(f"scroll_new vs scroll_home: "
                  f"diff_bytes={scroll_changed['diff_bytes']}")

    report = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "baseline": BASELINE,
        "results": results,
        "scroll_changed": scroll_changed,
    }
    (BUILD / "compare.json").write_text(json.dumps(report, indent=2),
                                        encoding="utf-8")

    overall = all(
        e["verilator_ok"] and e["icarus_ok"] and e["compare"].get("match")
        for e in results
    )
    if scroll_changed is not None and scroll_changed["diff_bytes"] == 0:
        overall = False

    write_report(report, overall)
    print(f"\nVERILATOR_ICARUS {'PASS' if overall else 'FAIL'}")
    print(f"report: {BUILD / 'report.md'}")
    return 0 if overall else 1


def write_report(report: dict, overall: bool) -> None:
    lines: list[str] = []
    lines.append("# Verilator video capture: Icarus cross-check")
    lines.append("")
    lines.append("Simulation only.  A Verilator image is not a hardware capture.")
    lines.append("")
    lines.append(f"Generated: {report['generated']}")
    lines.append("")
    lines.append("## Results")
    lines.append("")
    lines.append("| scene | geometry | Verilator wall | Verilator frame | "
                 "Verilator peak RSS | Icarus wall | Icarus frame | Icarus peak RSS | "
                 "bit-exact | diff bytes |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: |")
    for e in report["results"]:
        g = e["geometry"]
        geom = f"{g['H_VISIBLE']}x{g['V_VISIBLE']}"
        v = e["verilator"]
        i = e["icarus"]
        c = e["compare"]
        vm = v["metrics"]
        iw = i.get("frame_wall_s")
        vw = vm.get("frame_wall_s")
        vframe = f"{float(vw):.4f} s" if vw is not None else "-"
        iframe = f"{iw:.4f} s" if iw is not None else "-"
        lines.append(
            f"| `{e['name']}` | {geom} | {v['wall_s']:.3f} s | {vframe} | "
            f"{v['peak_rss_mib']:.1f} MiB | {i['wall_s']:.3f} s | {iframe} | "
            f"{i['peak_rss_mib']:.1f} MiB | "
            f"{'yes' if c.get('match') else 'NO'} | "
            f"{c.get('diff_bytes')} |"
        )
    lines.append("")
    lines.append("## Existing Icarus capture baseline")
    lines.append("")
    b = report["baseline"]
    lines.append(f"From `{b['source']}`: wide run {b['wide_wall_s']} s for "
                 f"{b['wide_frames']} frames, peak RSS {b['wide_peak_rss_mib']} MiB; "
                 f"narrow run {b['narrow_wall_s']} s for {b['narrow_frames']} frames, "
                 f"peak RSS {b['narrow_peak_rss_mib']} MiB; compile peak RSS "
                 f"{b['compile_peak_rss_mib']} MiB.")
    lines.append("")
    lines.append("## Details")
    lines.append("")
    for e in report["results"]:
        lines.append(f"### `{e['name']}`")
        lines.append("")
        lines.append(f"{e['note']}.")
        lines.append("")
        vm = e["verilator"]["metrics"]
        im = e["icarus"]["metrics"]
        lines.append(f"- frame wall: Verilator `{vm.get('frame_wall_s', '-')}` s, "
                     f"Icarus `{e['icarus'].get('frame_wall_s')}` s")
        for key in ("frame_vid_clocks", "vid_clocks_per_s",
                    "total_wall_s", "peak_rss_mib", "de", "nz", "blank_nz",
                    "x", "h_period", "h_low", "v_period", "v_low"):
            if key in vm or key in im:
                lines.append(f"- {key}: Verilator `{vm.get(key, '-')}`, "
                             f"Icarus `{im.get(key, '-')}`")
        c = e["compare"]
        lines.append(f"- bit-exact: {c.get('match')}, diff bytes: "
                     f"{c.get('diff_bytes')}")
        if c.get("first_diff"):
            d = c["first_diff"]
            lines.append(f"- first difference: byte {d['byte']} at "
                         f"({d['x']},{d['y']}) channel {d['channel']}: "
                         f"Verilator 0x{d['verilator']:02x}, "
                         f"Icarus 0x{d['icarus']:02x}")
        lines.append("")
    sc = report.get("scroll_changed")
    if sc is not None:
        lines.append("## Scrollback movement")
        lines.append("")
        lines.append(f"`scroll_new` vs `scroll_home` differ by "
                     f"{sc.get('diff_bytes')} bytes; a zero difference would mean "
                     f"Home did not move the retained-history window.")
        lines.append("")
    lines.append(f"Overall: **{'PASS' if overall else 'FAIL'}**")
    lines.append("")
    (BUILD / "report.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
