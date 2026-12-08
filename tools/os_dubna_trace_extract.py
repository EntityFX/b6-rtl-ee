#!/usr/bin/env python3
"""Extract a compact ODT/1 trace from SIMH `besm6` debug output.

The SIMH debug stream (see `docs/Simh_Simulator.md` and `besm6_trace.c`) is
large: it contains every instruction, register change and memory access.  This
tool keeps only what the RTL/hybrid platform has to match:

* `002` accesses: register/address, direction, accumulator, supervisor bit;
* `033` accesses: address, direction, accumulator, decoded device;
* `032` with `set cpu ext32` (OS Dubna printer driver) as a 033 alias;
* ГРП/ПРП reads, masks and bit changes;
* console characters written/read through `033 0174/4174`;
* extracodes `050..077`, `020/021` with the `M14` function word;
* console milestones from the `tty25` log.

Output is JSON Lines plus a small summary JSON.  The format is documented in
`docs/os-dubna-traces.md`.

Usage
-----
    python -X utf8 tools/os_dubna_trace_extract.py \
        --debug-dir %TEMP%/opencode/os-dubna-trace \
        --windows %TEMP%/opencode/os-dubna-trace/windows.json \
        --console %TEMP%/opencode/os-dubna-trace/tty25.txt \
        --milestones docs/os-dubna-milestones.json \
        --out %TEMP%/opencode/os-dubna-trace/trace.jsonl \
        --summary %TEMP%/opencode/os-dubna-trace/summary.json

`--self-test` runs without SIMH against a synthetic debug stream.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from os_dubna_source_scan import MOD_NAMES, EXT_NAMES, _classify
except Exception:  # pragma: no cover - standalone fallback
    MOD_NAMES = {}
    EXT_NAMES = {}

    def _classify(op, value, raw):  # type: ignore
        return ("?", f"{op}_{value}", "unknown")


# ---------------------------------------------------------------------------
# GRP / PRP bit names (docs/Peripherals.md)
# ---------------------------------------------------------------------------

GRP_BITS = {
    48: "PRN1_SYNC", 47: "PRN2_SYNC",
    46: "DRUM1_FREE", 45: "DRUM2_FREE",
    44: "VU1_SYNC", 43: "VU2_SYNC",
    42: "FS1_SYNC", 41: "FS2_SYNC",
    40: "TIMER", 39: "PRN1_ZERO", 38: "PRN2_ZERO",
    37: "SLAVE", 36: "CHAN3_DONE", 35: "CHAN4_DONE",
    34: "CHAN5_DONE", 33: "CHAN6_DONE",
    32: "PANEL_REQ", 31: "TTY_START", 30: "IMITATION",
    29: "CHAN3_FREE", 28: "CHAN4_FREE", 27: "CHAN5_FREE",
    26: "CHAN6_FREE", 25: "CHAN7_FREE",
    23: "DIVZERO", 22: "OVERFLOW", 21: "CHECK",
    20: "OPRND_PROT", 17: "WATCHPT_W", 16: "WATCHPT_R",
    15: "INSN_CHECK", 14: "INSN_PROT", 13: "ILL_INSN",
    12: "BREAKPOINT", 11: "ES_SLOW", 10: "SLOW_CLK",
}

PRP_BITS = {
    22: "VU1_END", 21: "VU2_END",
    20: "PCARD1_CHECK", 19: "PCARD2_CHECK",
    18: "PCARD1_PUNCH", 17: "PCARD2_PUNCH",
    16: "PTAPE1_PUNCH", 15: "PTAPE2_PUNCH",
    12: "CONS1_INPUT", 11: "CONS2_INPUT",
    10: "CONS1_DONE", 9: "CONS2_DONE",
    8: "PLOTTER", 7: "MUX_INPUT", 6: "MUX_DONE",
}


def bit_names(value: int, table: dict[int, str]) -> list[str]:
    return [name for bit, name in table.items() if value & (1 << (bit - 1))]


# ---------------------------------------------------------------------------
# SIMH trace grammar
# ---------------------------------------------------------------------------

RX_INSN = re.compile(
    r"^\s*(?:TRACE\s+)?([0-7]{5})\s+([LR]):\s+"
    r"([0-7]{1,2})\s+([0-7]{2,3})\s+([0-7]{3,5})(?:\s|$)")
RX_XC_EA = re.compile(r"=\s*([0-7]+)\s*$")
RX_REG = re.compile(
    r"^\s+(ACC|RMR|GRP|MGRP|PRP|MPRP|RAU|RUU|RZ)\s*=\s*([0-7 ]+)\s*$")
RX_M = re.compile(r"^\s+M([0-7]+)\s*=\s*([0-7]+)\s*$")
RX_RP = re.compile(r"^\s+RP([0-7])\s*=\s*([0-7 ]+)\s*$")
RX_MEM = re.compile(
    r"^\s+Memory\s+(Read|Write)\s+\[([0-7]+)\]\s*=\s*([0-7 ]+)")
RX_EXC = re.compile(r"^\s*-----\s*([0-7]{5})([LR]):\s*(.*?)\s*-----")
RX_PC_MARK = re.compile(r"^\s*\*\*\*\* PC MARK ([0-7]+)")


def _oct(text: str) -> int:
    return int(text.replace(" ", ""), 8)


def _hex(value: int) -> str:
    return f"0x{value:X}"


def _o(value: int) -> str:
    return f"0o{value:o}"


def _supervisor(ruu: int) -> bool:
    return bool(ruu & (0o004 | 0o010))  # РежЭ | РежПр


class Parser:
    def __init__(self, milestones: list[dict]):
        self.milestones = milestones
        self.events: list[dict] = []
        self.m: dict[int, int] = {}
        self.acc = 0
        self.rmr = 0
        self.grp = 0
        self.mgrp = 0
        self.prp = 0
        self.mprp = 0
        self.rau = 0
        self.ruu = 0o004  # reset: РежЭ set
        self.rz = 0
        self.rp = [0] * 8
        self.pending: dict | None = None
        self.pending_kind: str | None = None
        self.milestone_idx = 0
        self.console_lines: list[str] = []
        self.console_all: list[str] = []
        self.window_for: dict[str, str] = {}

    # -- event helpers -----------------------------------------------------
    def emit(self, event: dict, win: str = "") -> dict:
        event["v"] = 1
        event["seq"] = len(self.events)
        if win:
            event["win"] = win
        self.events.append(event)
        return event

    def _finish_pending(self, value: int) -> None:
        if self.pending is not None:
            self.pending["result"] = _hex(value)
            if self.pending.get("kind") == "io" and self.pending.get("target") == "consul1" \
                    and self.pending.get("dir") == "read":
                self.emit({
                    "kind": "conin",
                    "win": self.pending.get("win", ""),
                    "code": _o(value & 0xFF),
                    "pc": self.pending.get("pc"),
                })
            self.pending = None

    # -- one debug line ----------------------------------------------------
    def feed(self, line: str, win: str) -> None:
        m = RX_PC_MARK.match(line)
        if m:
            self.emit({"kind": "pc", "win": win,
                       "pc": _o(int(m.group(1), 8))})
            return

        m = RX_INSN.match(line)
        if m:
            pc = int(m.group(1), 8)
            half = m.group(2)
            reg = int(m.group(3), 8)
            op = int(m.group(4), 8)
            addr = int(m.group(5), 8)
            xc_ea = None
            xm = RX_XC_EA.search(line)
            if xm:
                xc_ea = int(xm.group(1), 8)
            self._instruction(win, pc, half, reg, op, addr, xc_ea)
            return

        m = RX_MEM.match(line)
        if m:
            # Keep memory accesses only when they are small/interesting.
            # They are useful for breakpoint diagnosis, not for the core trace.
            return

        m = RX_M.match(line)
        if m:
            reg = int(m.group(1), 8)
            self.m[reg] = _oct(m.group(2))
            return

        m = RX_RP.match(line)
        if m:
            self.rp[int(m.group(1), 8)] = _oct(m.group(2))
            return

        m = RX_REG.match(line)
        if m:
            name = m.group(1)
            value = _oct(m.group(2))
            if name == "ACC":
                self._finish_pending(value)
                self.acc = value
            elif name == "RMR":
                self.rmr = value
            elif name == "GRP":
                old = self.grp
                self.grp = value
                if value != old:
                    self.emit({
                        "kind": "irq", "win": win, "reg": "GRP",
                        "op": "set", "value": _hex(value),
                        "set": bit_names(value, GRP_BITS),
                        "cleared": bit_names(old & ~value, GRP_BITS),
                    })
            elif name == "MGRP":
                self.mgrp = value
                self.emit({"kind": "irq", "win": win, "reg": "MGRP",
                           "op": "mask", "value": _hex(value),
                           "set": bit_names(value, GRP_BITS)})
            elif name == "PRP":
                old = self.prp
                self.prp = value
                if value != old:
                    self.emit({
                        "kind": "irq", "win": win, "reg": "PRP",
                        "op": "set", "value": _hex(value),
                        "set": bit_names(value, PRP_BITS),
                        "cleared": bit_names(old & ~value, PRP_BITS),
                    })
            elif name == "MPRP":
                self.mprp = value
                self.emit({"kind": "irq", "win": win, "reg": "MPRP",
                           "op": "mask", "value": _hex(value),
                           "set": bit_names(value, PRP_BITS)})
            elif name == "RAU":
                self.rau = value
            elif name == "RUU":
                self.ruu = value
            elif name == "RZ":
                self.rz = value
            return

        m = RX_EXC.match(line)
        if m:
            self.emit({
                "kind": "fault", "win": win,
                "pc": _o(int(m.group(1), 8)),
                "half": m.group(2),
                "message": m.group(3),
            })
            return

    # -- instruction -------------------------------------------------------
    def _instruction(self, win: str, pc: int, half: str, reg: int, op: int,
                     addr: int, xc_ea: int | None) -> None:
        base = {
            "pc": _o(pc), "half": half, "reg": _o(reg),
            "addr": _o(addr), "op": f"{op:03o}",
            "acc": _hex(self.acc),
            "sup": _supervisor(self.ruu),
            "ruu": _o(self.ruu),
        }

        if op in (0o002, 0o032, 0o033):
            ea = (addr + self.m.get(reg, 0)) & 0o77777
            if op == 0o002:
                direction, target, cls = _classify("MOD", ea, "")
                kind = "reg"
            else:
                direction, target, cls = _classify("EXT", ea, "")
                kind = "io"
            event = {
                "kind": kind, "win": win, **base,
                "ea": _o(ea), "dir": direction,
                "target": target, "class": cls,
            }
            if op == 0o032:
                event["as"] = "033"
                event["ext32"] = True
            if op == 0o002:
                event["regname"] = target
            self.emit(event)
            if direction == "read":
                self.pending = event
                self.pending_kind = "read"
            # Console output is a 033/032 write to 0174/0175.
            if kind == "io" and direction == "write" and target in ("consul1", "consul2"):
                self.emit({
                    "kind": "conout", "win": win,
                    "line": "consul1" if target == "consul1" else "consul2",
                    "code": _o(self.acc & 0xFF), "pc": _o(pc),
                })
            return

        if op in (0o050, 0o051, 0o052, 0o053, 0o054, 0o055, 0o056, 0o057,
                  0o060, 0o061, 0o062, 0o063, 0o064, 0o065, 0o066, 0o067,
                  0o070, 0o071, 0o072, 0o073, 0o074, 0o075, 0o076, 0o077,
                  0o200, 0o210):
            # Short-form extracodes always carry "= EA" in the SIMH trace.
            # A 050..077 opcode without it is a long-address instruction; do
            # not mistake it for an extracode.  Long extracodes 0200/0210
            # land at 0560/0561.
            if op <= 0o077 and xc_ea is None:
                return
            if op <= 0o077:
                fn = xc_ea
                vector = 0o500 + op
            else:
                fn = self.m.get(14, 0)
                vector = 0o540 + (op >> 3)
            event = {
                "kind": "xc", "win": win, **base,
                "ea": _o(fn), "fn": _o(fn), "vector": _o(vector),
                "m14": _o(fn),
            }
            if op == 0o050:
                event["xc"] = "E50"
                event["e50_fn"] = _o(fn)
            self.emit(event)
            return

        # Everything else is deliberately dropped.

    # -- console -----------------------------------------------------------
    def feed_console(self, text: str, win: str) -> None:
        for raw in re.split(r"\r?\n", text):
            line = raw.rstrip("\r")
            if line == "":
                continue
            current = ""
            if self.milestone_idx < len(self.milestones):
                current = self.milestones[self.milestone_idx].get("id", "")
            w = self.window_for.get(current, win)
            self.console_lines.append(line)
            self.console_all.append(line)
            self.emit({"kind": "con", "win": w, "text": line})
            self._check_milestones(w)

    def _check_milestones(self, win: str) -> None:
        # M0/M1 are panel/boot milestones without console text; skip them.
        while self.milestone_idx < len(self.milestones):
            if self.milestones[self.milestone_idx].get("console", {}).get("patterns"):
                break
            self.milestone_idx += 1
        if self.milestone_idx >= len(self.milestones):
            return
        ms = self.milestones[self.milestone_idx]
        patterns = ms.get("console", {}).get("patterns", [])
        text = self.console_lines[-1] if self.console_lines else ""
        for pat in patterns:
            regex = pat.get("regex")
            if not regex:
                continue
            try:
                if re.search(regex, text, re.IGNORECASE):
                    self.emit({
                        "kind": "milestone", "win": win,
                        "id": ms["id"], "title": ms.get("title", ""),
                        "text": text,
                        "pattern": regex,
                    })
                    self.milestone_idx += 1
                    self.console_lines = []
                    return
            except re.error:
                continue


# ---------------------------------------------------------------------------
# High level
# ---------------------------------------------------------------------------

def load_milestones(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["milestones"]


def load_windows(path: Path | None) -> list[dict]:
    if path and path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data.get("windows", [])
        return data
    return []


def parse_console(path: Path | None, parser: Parser, windows: list[dict]) -> None:
    if not path or not path.exists():
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    # Strip ANSI escapes and NULs.
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text).replace("\x00", "")
    # Assign a rough window name from the current milestone.
    win = ""
    if windows:
        idx = min(parser.milestone_idx, len(windows) - 1)
        win = windows[idx].get("name", "")
    parser.feed_console(text, win)
    # The feed_console loop may advance the milestone index; re-tag the
    # console events after the fact is not necessary: the `win` is only a hint.
    for ev in parser.events:
        if ev.get("kind") == "con" and not ev.get("win"):
            ev["win"] = win


def compact_events(events: list[dict]) -> list[dict]:
    """Keep a compact skeleton: first occurrence of each distinct event.

    The full boot polls GRP/READY/PRP thousands of times and writes the same
    RP/RZ value repeatedly.  The skeleton keeps the first occurrence of each
    distinct (op, ea, dir, target, acc, result) and each distinct IRQ value;
    the raw `win*.trace` remains available if the full order is needed.
    """
    out: list[dict] = []
    by_key: dict[tuple, dict] = {}
    for ev in events:
        kind = ev.get("kind")
        key = None
        if kind in ("io", "reg"):
            key = (kind, ev.get("op"), ev.get("ea"), ev.get("dir"),
                   ev.get("target"), ev.get("acc"), ev.get("result"))
        elif kind == "irq":
            key = ("irq", ev.get("reg"), ev.get("value"))
        elif kind == "xc":
            key = ("xc", ev.get("op"), ev.get("fn"))
        elif kind in ("conout", "conin"):
            key = (kind, ev.get("code"), ev.get("line"))
        if key is not None:
            if key in by_key:
                first = by_key[key]
                first["repeat"] = first.get("repeat", 0) + 1
                continue
            by_key[key] = ev
        out.append(ev)
    for i, ev in enumerate(out):
        ev["seq"] = i
    return out


def summarise(parser: Parser, windows: list[dict], debug_dir: Path) -> dict:
    counts = Counter()
    by_op = Counter()
    by_target = Counter()
    by_dir = Counter()
    by_irq_bit = Counter()
    for ev in parser.events:
        counts[ev["kind"]] += 1
        if ev["kind"] in ("io", "reg"):
            by_op[ev.get("op")] += 1
            if ev.get("target"):
                by_target[ev["target"]] += 1
            if ev.get("dir"):
                by_dir[ev["dir"]] += 1
        if ev["kind"] == "irq":
            for bit in ev.get("set", []):
                by_irq_bit[bit] += 1
    milestones = [
        {"id": ev["id"], "seq": ev["seq"], "text": ev.get("text", "")}
        for ev in parser.events if ev["kind"] == "milestone"
    ]
    files = []
    for win in windows:
        path = debug_dir / win["file"]
        files.append({
            "name": win.get("name", Path(win["file"]).stem),
            "file": win["file"],
            "bytes": path.stat().st_size if path.exists() else 0,
            "until": win.get("until", ""),
        })
    return {
        "schema": "odt1-summary/1",
        "generated": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "eventCount": len(parser.events),
        "counts": dict(counts),
        "byOp": dict(by_op),
        "byTarget": dict(by_target),
        "byDir": dict(by_dir),
        "byIrqBit": dict(by_irq_bit),
        "milestones": milestones,
        "milestoneIndex": parser.milestone_idx,
        "consoleLines": len(parser.console_all),
        "windows": files,
    }


def run_extract(args: argparse.Namespace) -> int:
    debug_dir = args.debug_dir
    windows = load_windows(args.windows)
    milestones = load_milestones(args.milestones)
    parser = Parser(milestones)
    parser.window_for = {w.get("until", ""): w.get("name", "") for w in windows}
    if windows:
        for win in windows:
            path = debug_dir / win["file"]
            name = win.get("name", Path(win["file"]).stem)
            if path.exists():
                with path.open("r", encoding="utf-8", errors="ignore") as fh:
                    for line in fh:
                        parser.feed(line, name)
            parser.emit({"kind": "window", "name": name,
                         "until": win.get("until", "")})
    else:
        for path in sorted(debug_dir.glob("*.trace")):
            with path.open("r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    parser.feed(line, path.stem)
            parser.emit({"kind": "window", "name": path.stem, "until": ""})
    parse_console(args.console, parser, windows)
    if not args.no_compact:
        parser.events = compact_events(parser.events)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as fh:
        for ev in parser.events:
            fh.write(json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n")
    summary = summarise(parser, windows, debug_dir)
    args.summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    print(f"wrote {args.out} ({len(parser.events)} events), {args.summary}")
    return 0


# ---------------------------------------------------------------------------
# Self-test: no SIMH required
# ---------------------------------------------------------------------------

SELF_TRACE = """\
00001 L: 00 002 00237  рег 0237
      ACC = 0000 0000 0000 0003
      GRP = 0000 0000 0000 0003
00002 R: 00 002 00037  рег 037
      ACC = 0000 0000 0000 0003
00003 L: 00 002 00036  рег 036
      ACC = 0000 0000 0000 0001
00004 R: 00 002 00020  рег 020
      ACC = 0000 0000 0000 0007
      M16 = 00002
00005 L: 16 033 00000  увв 0
      ACC = 0000 0000 0000 0001
00006 R: 00 033 00174  увв 174
      ACC = 0000 0000 0000 0041
00007 L: 00 033 04174  увв 4174
      ACC = 0000 0000 0000 0042
00010 R: 00 033 04030  увв 4030
      ACC = 0000 0000 0000 0000
00011 L: 00 033 04034  увв 4034
      ACC = 0000 0000 0000 0037
00012 R: 00 033 04031  увв 4031
      ACC = 0000 0000 0000 0000
00013 L: 00 032 00014  увв 14
      ACC = 0000 0000 0000 0006
00014 R: 00 050 00000  э50 = 0
      ACC = 0000 0000 0000 0000
"""

SELF_CONSOLE = """\
ОИЯИ. ОС ДУБНА ОТ 04/04/89
МОNSУS/9 W10
САТАLО/8 W23
!!!
04/04/89 Т=00.00.03
Ж00.00.04 Ж00.00.04
Д-2500  МС-Ф10,
ВЫВОД БУФЕРИЗОВАН
УСТАНОВИТЕ ЛИСТ НА АЦПУ-1, ЗАТЕМ ДАЙТЕ ПРИКАЗ  А1Р
ПЛАНИРОВЩИК
04/04/89 Т=00.01.00
"""


def self_test(milestones_path: Path, out: Path | None = None) -> int:
    import tempfile
    milestones = load_milestones(milestones_path)
    parser = Parser(milestones)
    for line in SELF_TRACE.splitlines():
        parser.feed(line, "selftest")
    parser.emit({"kind": "window", "name": "selftest", "until": "M7"})
    parser.feed_console(SELF_CONSOLE, "selftest")

    io = [e for e in parser.events if e["kind"] == "io"]
    reg = [e for e in parser.events if e["kind"] == "reg"]
    xc = [e for e in parser.events if e["kind"] == "xc"]
    conout = [e for e in parser.events if e["kind"] == "conout"]
    conin = [e for e in parser.events if e["kind"] == "conin"]
    ms = [e for e in parser.events if e["kind"] == "milestone"]
    irq = [e for e in parser.events if e["kind"] == "irq"]

    checks = [
        ("io count", len(io), 7),
        ("reg count", len(reg), 4),
        ("xc count", len(xc), 1),
        ("conout count", len(conout), 1),
        ("conin count", len(conin), 1),
        ("irq count", len(irq) >= 1, True),
        ("E50 fn0", xc[0].get("e50_fn"), "0o0"),
        ("io has drum2", any(e.get("target") == "drum2" for e in io), True),
        ("io has consul1", any(e.get("target") == "consul1" for e in io), True),
        ("io has ready", any(e.get("target") == "READY" for e in io), True),
        ("io has printer via 032", any(e.get("op") == "032" and e.get("as") == "033" for e in io), True),
        ("milestones", [e["id"] for e in ms], ["M2", "M3", "M4", "M5", "M6", "M7"]),
    ]
    bad = 0
    for name, got, want in checks:
        ok = got == want
        print(f"{'PASS' if ok else 'FAIL'} {name}: {got!r} (want {want!r})")
        if not ok:
            bad += 1
    if bad:
        print(f"{bad} self-test checks failed", file=sys.stderr)
        return 1
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "kind": "meta",
                "schema": "odt1/1",
                "synthetic": True,
                "generated": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                "note": "Format fixture from tools/os_dubna_trace_extract.py --self-test; not a SIMH capture.",
            }, ensure_ascii=False, separators=(",", ":")) + "\n")
            for ev in parser.events:
                fh.write(json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(f"wrote {out}")
    print("self-test PASS")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--debug-dir", type=Path, default=Path("."))
    ap.add_argument("--windows", type=Path)
    ap.add_argument("--console", type=Path)
    ap.add_argument("--milestones", type=Path,
                    default=Path("docs/os-dubna-milestones.json"))
    ap.add_argument("--out", type=Path, default=Path("trace.jsonl"))
    ap.add_argument("--summary", type=Path, default=Path("summary.json"))
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-out", type=Path,
                    help="write the synthetic ODT/1 fixture to this path")
    ap.add_argument("--no-compact", action="store_true",
                    help="keep every poll/readback event (large)")
    args = ap.parse_args(argv)
    if args.self_test:
        return self_test(args.milestones, args.self_test_out)
    return run_extract(args)


if __name__ == "__main__":
    raise SystemExit(main())
