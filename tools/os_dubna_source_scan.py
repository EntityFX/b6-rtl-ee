#!/usr/bin/env python3
"""Scan the OS Dubna sources for the real 002/033 sequences and extracode vectors.

This is a *static* companion to the SIMH trace tools.  It walks the OS Dubna
source tree (read-only), finds every `,MOD,` / `,EXT,` instruction, every
`,*NN,` extracode call and the extracode switch table, and writes a compact
JSON catalogue.

The output is deliberately small and versionable; it is a reference for the
RTL/hybrid platform, not a replacement for a SIMH trace.

Usage
-----
    python -X utf8 tools/os_dubna_source_scan.py \
        --os-dubna C:/projects/os-dubna \
        --out docs/os-dubna-source-io.json

Status: the output is STATIC (read from source).  No guest code is executed.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import subprocess
import sys
from pathlib import Path

DEFAULT_OS_DUBNA = Path(r"C:\projects\os-dubna")
DEFAULT_INCLUDE = ("besmdisp", "besmmons", "besml21", "besml22", "besml23")
SOURCE_SUFFIXES = {".dd1", ".dd2", ".dd3", ".dd4", ".ms", ".dd",
                   ".l21", ".l22", ".l23", ".txt", ".asm", ".ts1", ".ts2"}

# ---------------------------------------------------------------------------
# Decoders (from docs/Peripherals.md and docs/Switch_Registers.md)
# ---------------------------------------------------------------------------

MOD_NAMES = {
    0o000: "BRZ0", 0o001: "BRZ1", 0o002: "BRZ2", 0o003: "BRZ3",
    0o004: "BRZ4", 0o005: "BRZ5", 0o006: "BRZ6", 0o007: "BRZ7",
    0o010: "BRZ8?",
    0o020: "RP0", 0o021: "RP1", 0o022: "RP2", 0o023: "RP3",
    0o024: "RP4", 0o025: "RP5", 0o026: "RP6", 0o027: "RP7",
    0o030: "RZ0", 0o031: "RZ1", 0o032: "RZ2", 0o033: "RZ3",
    0o036: "MGRP",
    0o037: "GRP_CLEAR",
    0o100: "RUU_BRO", 0o101: "RUU_BRO+PKP", 0o102: "RUU_PKP",
    0o104: "RUU_BRO+PKL", 0o110: "RUU_PKL", 0o120: "RUU_?",
    0o200: "BRZ0", 0o201: "BRZ1", 0o202: "BRZ2", 0o203: "BRZ3",
    0o204: "BRZ4", 0o205: "BRZ5", 0o206: "BRZ6", 0o207: "BRZ7",
    0o237: "GRP",
}

EXT_NAMES = {
    0o000: "drum_printer",
    0o001: "drum1", 0o002: "drum2",
    0o003: "disk3", 0o004: "disk4",
    0o005: "tape5", 0o006: "tape6",
    0o010: "pta reader1", 0o011: "pta reader2",
    0o014: "printer1", 0o015: "printer2",
    0o020: "?020",
    0o023: "disk3_cmd", 0o024: "disk4_cmd",
    0o030: "PRP_CLEAR", 0o031: "GRP_SIM", 0o032: "KMB_KVU_SIM",
    0o034: "MPRP",
    0o040: "printer1_hammers", 0o041: "printer1_hammers",
    0o042: "printer1_hammers", 0o043: "printer1_hammers",
    0o044: "printer1_hammers", 0o045: "printer1_hammers",
    0o046: "printer1_hammers", 0o047: "printer1_hammers",
    0o050: "printer2_hammers", 0o051: "printer2_hammers",
    0o052: "printer2_hammers", 0o053: "printer2_hammers",
    0o054: "printer2_hammers", 0o055: "printer2_hammers",
    0o056: "printer2_hammers", 0o057: "printer2_hammers",
    0o070: "es_printer0", 0o071: "es_printer1",
    0o100: "tape_ctl", 0o101: "tape_ctl", 0o102: "tape_ctl",
    0o103: "tape_ctl", 0o104: "tape_ctl", 0o105: "tape_ctl",
    0o106: "tape_ctl", 0o107: "tape_ctl", 0o110: "tape_ctl",
    0o111: "tape_ctl", 0o112: "tape_ctl", 0o113: "tape_ctl",
    0o114: "tape_ctl", 0o115: "tape_ctl", 0o116: "tape_ctl",
    0o117: "tape_ctl", 0o120: "tape_ctl", 0o121: "tape_ctl",
    0o122: "tape_ctl", 0o123: "tape_ctl", 0o124: "tape_ctl",
    0o125: "tape_ctl", 0o126: "tape_ctl", 0o127: "tape_ctl",
    0o130: "tape_ctl", 0o131: "tape_ctl", 0o132: "tape_ctl",
    0o133: "tape_ctl", 0o134: "tape_ctl", 0o135: "tape_ctl",
    0o136: "tape_ctl", 0o137: "tape_ctl",
    0o140: "tty_channel", 0o141: "tape_format", 0o142: "PRP_SIM",
    0o143: "mux", 0o147: "power",
    0o150: "card_reader1", 0o151: "card_reader2",
    0o153: "mux_clear",
    0o154: "card_punch1", 0o155: "card_punch2",
    0o160: "card_punch1_sol", 0o161: "card_punch1_sol",
    0o162: "card_punch1_sol", 0o163: "card_punch1_sol",
    0o164: "card_punch1_sol", 0o165: "card_punch1_sol",
    0o166: "card_punch1_sol", 0o167: "card_punch1_sol",
    0o170: "pta_punch1", 0o171: "pta_punch2",
    0o172: "plotter", 0o173: "plotter",
    0o174: "consul1", 0o175: "consul2",
    0o177: "display",
    0o4000: "04000?",
    0o4001: "04001?", 0o4002: "04002?",
    0o4003: "disk3_status", 0o4004: "disk4_status",
    0o4006: "04006?", 0o4007: "04007?",
    0o4014: "pta_reader1_row", 0o4015: "pta_reader2_row",
    0o4016: "04016?", 0o4017: "04017?",
    0o4020: "04020?", 0o4021: "04021?", 0o4022: "04022?", 0o4023: "04023?",
    0o4027: "DRP",
    0o4030: "PRP_HI", 0o4031: "READY",
    0o4034: "PRP_LO", 0o4035: "ERROR_OSHM",
    0o4036: "?4036",
    0o4070: "es_printer0_status", 0o4071: "es_printer1_status",
    0o4100: "tty_poll", 0o4102: "READY2",
    0o4103: "tape3_status", 0o4104: "tape4_status",
    0o4105: "tape5_status", 0o4106: "tape6_status",
    0o4107: "tape_write_check",
    0o4110: "?4110", 0o4115: "es_tape_status", 0o4117: "es_tape_errors",
    0o4143: "mux_read",
    0o4150: "card_reader1", 0o4154: "card_reader2",
    0o4160: "card_punch1_read", 0o4161: "card_punch1_read",
    0o4162: "card_punch1_read", 0o4163: "card_punch1_read",
    0o4164: "card_punch1_read", 0o4165: "card_punch1_read",
    0o4166: "card_punch1_read", 0o4167: "card_punch1_read",
    0o4170: "pta_punch1_check", 0o4171: "pta_punch1_check",
    0o4174: "consul1", 0o4175: "consul2",
    0o4177: "display",
}


def _parse_octal(text: str) -> int | None:
    text = text.strip().upper()
    if not text:
        return 0
    # Drop a trailing B (Madlen octal suffix) and a leading 0.
    if text.endswith("B"):
        text = text[:-1]
    # Handle simple expressions like 100B-30B or 00150B.
    m = re.fullmatch(r"([0-7]+)(?:\s*-\s*([0-7]+))?", text)
    if not m:
        return None
    value = int(m.group(1), 8)
    if m.group(2):
        value -= int(m.group(2), 8)
    return value & 0o77777


def _classify(op: str, value: int | None, raw: str) -> tuple[str, str, str]:
    """Return (direction, name, address_class)."""
    if value is None:
        return ("?", f"{op}_{raw}", "unknown")
    if op == "MOD":
        direction = "read" if (value & 0o200) else "write"
        name = MOD_NAMES.get(value & 0o377, f"MOD_{value & 0o377:03o}")
        if value & 0o200 and (value & 0o377) == 0o237:
            name = "GRP"
        return direction, name, f"002_{value & 0o377:03o}"
    direction = "read" if (value & 0o4000) else "write"
    name = EXT_NAMES.get(value & 0o4177, f"EXT_{value & 0o4177:04o}")
    return direction, name, f"033_{value & 0o4177:04o}"


# ---------------------------------------------------------------------------
# Scanner
# ---------------------------------------------------------------------------

_IO_RE = re.compile(r",\s*(MOD|EXT)\s*,\s*([^ .\t]*)", re.IGNORECASE)
_XC_RE = re.compile(r",\s*\*\s*([0-7]{1,3})\s*,\s*([^ .\t]*)")
_XC_TABLE_RE = re.compile(r":\s*0\s*,\s*(0[5-7][0-7])\s*,")
_LABEL_RE = re.compile(r"^\s*([^\s,:]+)\s*:")
_COMMENT_RE = re.compile(r"\.(\s*[^.]*)$")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _clean_comment(line: str) -> str:
    # Madlen comments start with a dot; strip the dot and whitespace.
    m = _COMMENT_RE.search(line)
    if not m:
        return ""
    text = m.group(1).strip()
    return text[:160]


def scan(root: Path, include: tuple[str, ...], limit: int) -> dict:
    io_entries: list[dict] = []
    xc_entries: list[dict] = []
    xc_table: list[dict] = []
    sqrt_entries: list[dict] = []
    seen_io: set[tuple[str, int]] = set()

    for top in include:
        base = root / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            if path.stat().st_size > 20_000_000:
                continue
            text = _read_text(path)
            if not text:
                continue
            rel = str(path.relative_to(root)).replace("\\", "/")
            for lineno, line in enumerate(text.splitlines(), 1):
                if len(io_entries) >= limit:
                    break
                label_m = _LABEL_RE.match(line)
                label = label_m.group(1) if label_m else ""
                comment = _clean_comment(line)
                m = _IO_RE.search(line)
                if m:
                    op = m.group(1).upper()
                    raw = m.group(2).strip()
                    value = _parse_octal(raw)
                    direction, name, addr_class = _classify(op, value, raw)
                    key = (rel, lineno)
                    if key not in seen_io:
                        seen_io.add(key)
                        io_entries.append({
                            "file": rel,
                            "line": lineno,
                            "label": label,
                            "op": op,
                            "arg": raw,
                            "value_oct": None if value is None else f"{value:04o}",
                            "direction": direction,
                            "target": name,
                            "class": addr_class,
                            "comment": comment,
                        })
                xm = _XC_RE.search(line)
                if xm:
                    op = xm.group(1)
                    raw = xm.group(2).strip()
                    xc_entries.append({
                        "file": rel,
                        "line": lineno,
                        "label": label,
                        "op": f"E{int(op, 8):02o}",
                        "arg": raw,
                        "comment": comment,
                    })
                tm = _XC_TABLE_RE.search(line)
                if tm:
                    xc_table.append({
                        "file": rel,
                        "line": lineno,
                        "op": f"E{int(tm.group(1), 8):02o}",
                        "arg": "",
                        "comment": comment or "extracode info word",
                    })
                if re.search(r"SQRT|KOPEH|КОРЕН", line, re.IGNORECASE):
                    sqrt_entries.append({
                        "file": rel,
                        "line": lineno,
                        "label": label,
                        "text": line.strip()[:180],
                    })

    # Extracode switch table: the UJ MACRO50.. entries and the *547 label.
    switch: list[dict] = []
    for top in ("besmdisp",):
        base = root / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SOURCE_SUFFIXES:
                continue
            text = _read_text(path)
            rel = str(path.relative_to(root)).replace("\\", "/")
            for lineno, line in enumerate(text.splitlines(), 1):
                if "*547" in line or "ПЕРЕКЛЮЧАТЕЛЬ ЭКСТРАКОДОВ" in line:
                    switch.append({"file": rel, "line": lineno,
                                   "text": line.strip()[:180], "kind": "switch-label"})
                m = re.search(r"MACRO(50|51|52|53|54|55|56|57|60|61|63|64|66|67|70|71|72|73|74|75|76|77)", line)
                if m and ("UJ" in line or "VJM" in line or "VZM" in line or "V1M" in line):
                    switch.append({"file": rel, "line": lineno,
                                   "macro": "MACRO" + m.group(1),
                                   "text": line.strip()[:180], "kind": "entry"})
    return {
        "schema": "os-dubna-source-io/1",
        "generated": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "source_root": str(root),
        "include": list(include),
        "io": io_entries,
        "extracode_calls": xc_entries[:300],
        "extracode_info_words": xc_table[:120],
        "extracode_switch": switch[:120],
        "sqrt_mentions": sqrt_entries[:120],
    }


def _git_commit(root: Path) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--os-dubna", type=Path, default=DEFAULT_OS_DUBNA)
    ap.add_argument("--out", type=Path,
                    default=Path("docs/os-dubna-source-io.json"))
    ap.add_argument("--include", default=",".join(DEFAULT_INCLUDE))
    ap.add_argument("--limit", type=int, default=2000,
                    help="maximum 002/033 entries (default 2000)")
    args = ap.parse_args(argv)

    root = args.os_dubna
    if not (root / "BUILD").is_dir():
        print(f"error: {root} does not look like the OS Dubna tree", file=sys.stderr)
        return 2
    include = tuple(x.strip() for x in args.include.split(",") if x.strip())
    data = scan(root, include, args.limit)
    data["os_dubna_commit"] = _git_commit(root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(f"wrote {args.out}  ({len(data['io'])} 002/033, "
          f"{len(data['extracode_calls'])} extracode calls, "
          f"{len(data['extracode_switch'])} switch entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
