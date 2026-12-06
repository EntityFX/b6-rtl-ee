#!/usr/bin/env python3
"""Static readiness checks for a nextpnr routed JSON (Tang GW5AST-138C).

This is a read-only checker.  It does not run nextpnr, Yosys or gowin_pack.
It looks for the primitive classes that can stop or silently corrupt the
Gowin `.fs` step:

  * CLKDIV2 cells (packer/placer has no BELs left in the observed run);
  * DSP cells (GW5AST-138C gowin_pack has no MULT12X12/MULTALU27X18/
    MULTADDALU12X12 fuse methods);
  * un-normalized BSRAM X9 types (SPX9/DPX9B/SDPX9B): gowin_pack has only
    get_SP/get_SDP/get_DP and would silently emit empty fuses;
  * missing BSRAM_SUBTYPE attributes;
  * BUFG/GSR/PINCFG counts (must be exactly one each);
  * LUT/DFF/ALU/BSRAM buckets versus the mapped expected counts.

Exit codes:
  0  all checks pass
  1  one or more blockers (non-zero is intentional)
  2  input/parse error (missing or non-routed JSON)

Usage:
  python -X utf8 tools/check_routed_primitives.py <routed.json>
  python -X utf8 tools/check_routed_primitives.py <routed.json> \
      --expected-stat <stat-8m33.json>
  python -X utf8 tools/check_routed_primitives.py <routed.json> \
      --allow-un-normalized-x9          # demote X9 mismatch to warning

The JSON is scanned in chunks; it is not loaded into memory.  The routed JSON
from nextpnr is typically hundreds of MB.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

# Mapped 8.33 MHz full-machine buckets (stat-8m33.json).  These are the
# pre-pack Yosys counts; the routed JSON may expand LUT4/ALU slightly.
DEFAULT_EXPECTED = {
    "lut": 60_434,
    "dff": 17_751,
    "alu": 11_233,
    "bsram": 222,
}

# Tolerance per bucket.  LUT/ALU are expanded by packing; DFF/BSRAM should be
# essentially exact.  A gross mismatch is a blocker.
TOLERANCE = {
    "lut": 0.30,
    "dff": 0.05,
    "alu": 0.25,
    "bsram": 0.05,
}

LUT_TYPES = {"LUT1", "LUT2", "LUT3", "LUT4", "LUT5", "LUT6", "LUT7", "LUT8"}
BSRAM_NORMALIZED = {"SP", "SDP", "DP", "ROM"}
BSRAM_UNNORMALIZED_X9 = {"SPX9", "DPX9B", "SDPX9B"}
BSRAM_OTHER = {"DPB", "SDPB", "SPX9B", "SDPX9B", "DPX9", "SDPX9", "ROMX9"}
BSRAM_ALL = BSRAM_NORMALIZED | BSRAM_UNNORMALIZED_X9 | BSRAM_OTHER
EXACT_ONE = {"BUFG", "GSR", "PINCFG"}
CONST_TYPES = {"VCC", "GND", "GOWIN_VCC", "GOWIN_GND"}
DSP_PREFIXES = ("MULT", "PADD")

TYPE_RE = re.compile(rb'"type"\s*:\s*"([^"]+)"')


def scan_json(path: Path) -> tuple[Counter, int, int]:
    """Return (type counts, BSRAM_SUBTYPE tokens, total type tokens)."""
    counts: Counter[str] = Counter()
    subtype_tokens = 0
    total_tokens = 0
    remain = b""
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 22)
            if not chunk:
                break
            data = remain + chunk
            for m in TYPE_RE.finditer(data):
                counts[m.group(1).decode("ascii", "replace")] += 1
                total_tokens += 1
            subtype_tokens += data.count(b"BSRAM_SUBTYPE")
            # Keep a short overlap for a token split across the chunk edge.
            remain = data[-64:]
    return counts, subtype_tokens, total_tokens


def expected_from_stat(path: Path) -> dict[str, int]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    for module in data.get("modules", {}).values():
        types = module.get("num_cells_by_type")
        if not types:
            continue
        lut = sum(v for k, v in types.items() if k in LUT_TYPES)
        dff = sum(v for k, v in types.items() if k.startswith("DFF"))
        alu = int(types.get("ALU", 0))
        bsram = sum(v for k, v in types.items() if k in BSRAM_ALL)
        return {"lut": lut, "dff": dff, "alu": alu, "bsram": bsram}
    raise ValueError(f"no num_cells_by_type in {path}")


def fmt_count(counts: Counter, names: set[str]) -> str:
    parts = [f"{n}={counts.get(n, 0)}" for n in sorted(names) if counts.get(n, 0)]
    return " ".join(parts) if parts else "none"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Static readiness checks for a nextpnr routed JSON."
    )
    ap.add_argument("json", type=Path, help="nextpnr routed JSON")
    ap.add_argument(
        "--expected-stat",
        type=Path,
        default=None,
        help="mapped stat JSON (num_cells_by_type) for the expected buckets",
    )
    ap.add_argument(
        "--allow-un-normalized-x9",
        action="store_true",
        help="demote SPX9/DPX9B/SDPX9B from blocker to warning",
    )
    ap.add_argument(
        "--list-types",
        type=int,
        default=40,
        metavar="N",
        help="print the N most common cell types (default 40; 0 = none)",
    )
    args = ap.parse_args(argv)

    path: Path = args.json
    if not path.is_file():
        print(f"ERROR: routed JSON not found: {path}", file=sys.stderr)
        return 2
    size = path.stat().st_size
    if size < 1024:
        print(f"ERROR: {path} is too small to be a routed JSON", file=sys.stderr)
        return 2

    try:
        expected = (
            expected_from_stat(args.expected_stat)
            if args.expected_stat
            else dict(DEFAULT_EXPECTED)
        )
    except Exception as exc:  # noqa: BLE001 - CLI should report the reason
        print(f"ERROR: cannot read expected stat: {exc}", file=sys.stderr)
        return 2

    counts, subtype_tokens, total_tokens = scan_json(path)
    if total_tokens == 0:
        print(
            f"ERROR: no \"type\" cells found; not a nextpnr routed JSON: {path}",
            file=sys.stderr,
        )
        return 2

    blockers: list[str] = []
    warnings: list[str] = []

    # ------------------------------------------------------------------
    # 1. CLKDIV2 / DSP
    # ------------------------------------------------------------------
    clkdiv2 = counts.get("CLKDIV2", 0)
    if clkdiv2:
        blockers.append(
            f"CLKDIV2 present ({clkdiv2}); the observed packer had no BELs "
            "remaining for this cell type"
        )

    dsp_counts = {
        k: v
        for k, v in counts.items()
        if v and k.startswith(DSP_PREFIXES)
    }
    if dsp_counts:
        blockers.append(
            "DSP cells present: "
            + " ".join(f"{k}={v}" for k, v in sorted(dsp_counts.items()))
            + "; GW5AST-138C gowin_pack has no MULT12X12/MULTALU27X18/"
            "MULTADDALU12X12 fuse methods"
        )

    # ------------------------------------------------------------------
    # 2. BSRAM types / subtype
    # ------------------------------------------------------------------
    normalized = {k: counts.get(k, 0) for k in BSRAM_NORMALIZED}
    unnormalized = {k: counts.get(k, 0) for k in BSRAM_UNNORMALIZED_X9}
    other = {k: counts.get(k, 0) for k in BSRAM_OTHER}
    bsram_total = sum(normalized.values()) + sum(unnormalized.values()) + sum(
        other.values()
    )
    unnormalized_total = sum(unnormalized.values())

    if unnormalized_total:
        detail = " ".join(
            f"{k}={v}" for k, v in sorted(unnormalized.items()) if v
        )
        msg = (
            f"un-normalized BSRAM X9 types: {detail}; gowin_pack has only "
            "get_SP/get_SDP/get_DP and can silently emit empty fuses"
        )
        if args.allow_un_normalized_x9:
            warnings.append(msg + " (allowed by flag)")
        else:
            blockers.append(msg)

    if bsram_total and subtype_tokens == 0:
        blockers.append(
            f"{bsram_total} BSRAM cells but no BSRAM_SUBTYPE attribute; "
            "9-bit modes would be packed as the wrong width"
        )
    elif bsram_total and subtype_tokens < bsram_total:
        warnings.append(
            f"BSRAM_SUBTYPE tokens {subtype_tokens} < BSRAM cells "
            f"{bsram_total}; verify the 36-bit cells do not need a subtype"
        )

    # ------------------------------------------------------------------
    # 3. Exactly one BUFG / GSR / PINCFG
    # ------------------------------------------------------------------
    for name in sorted(EXACT_ONE):
        n = counts.get(name, 0)
        if n != 1:
            blockers.append(f"{name} count is {n}, expected exactly 1")

    # ------------------------------------------------------------------
    # 4. LUT / DFF / ALU / BSRAM buckets
    # ------------------------------------------------------------------
    actual = {
        "lut": sum(v for k, v in counts.items() if k in LUT_TYPES),
        "dff": sum(v for k, v in counts.items() if k.startswith("DFF")),
        "alu": counts.get("ALU", 0),
        "bsram": bsram_total,
    }
    bucket_lines: list[str] = []
    for key in ("lut", "dff", "alu", "bsram"):
        want = expected[key]
        got = actual[key]
        tol = TOLERANCE[key]
        if want <= 0:
            bucket_lines.append(f"{key.upper():5s} {got:7d} (no expected value)")
            continue
        ratio = got / want
        ok = (1.0 - tol) <= ratio <= (1.0 + tol)
        bucket_lines.append(
            f"{key.upper():5s} {got:7d} vs {want:7d} "
            f"({ratio:.2f}x, tol ±{tol * 100:.0f}%) {'OK' if ok else 'MISMATCH'}"
        )
        if not ok:
            blockers.append(
                f"{key.upper()} bucket {got} vs expected {want} "
                f"({ratio:.2f}x, tol ±{tol * 100:.0f}%)"
            )

    # ------------------------------------------------------------------
    # Report
    # ------------------------------------------------------------------
    print(f"routed JSON : {path}")
    print(f"size        : {size:,} bytes")
    print(f"type tokens : {total_tokens:,}")
    if args.list_types > 0:
        print("cell types  :")
        for name, n in counts.most_common(args.list_types):
            print(f"  {name:24s} {n:8d}")

    print("\nblocker checks:")
    print(f"  CLKDIV2                : {clkdiv2} {'OK' if clkdiv2 == 0 else 'BLOCKER'}")
    print(
        "  DSP (MULT*/PADD*)      : "
        + (fmt_count(counts, {k for k in counts if k.startswith(DSP_PREFIXES)})
           if dsp_counts else "none")
        + (" OK" if not dsp_counts else " BLOCKER")
    )
    print(
        "  BSRAM normalized       : "
        + fmt_count(counts, BSRAM_NORMALIZED)
        + f"  total={bsram_total}"
    )
    print(
        "  BSRAM un-normalized X9 : "
        + (fmt_count(counts, BSRAM_UNNORMALIZED_X9) if unnormalized_total else "none")
        + (" OK" if not unnormalized_total else (" WARN" if args.allow_un_normalized_x9 else " BLOCKER"))
    )
    print(
        f"  BSRAM_SUBTYPE tokens   : {subtype_tokens} / {bsram_total} "
        f"{'OK' if subtype_tokens >= bsram_total else 'CHECK'}"
    )
    for name in sorted(EXACT_ONE):
        n = counts.get(name, 0)
        print(f"  {name:22s} : {n} {'OK' if n == 1 else 'BLOCKER'}")
    consts = fmt_count(counts, CONST_TYPES)
    print(f"  constants              : {consts or 'none'}")
    extras = [k for k in counts if k in {"SPINE_SELECT", "DCS", "DQCE", "DHCEN"}]
    if extras:
        print("  clock/other            : " + fmt_count(counts, set(extras)))

    print("\nbuckets:")
    for line in bucket_lines:
        print("  " + line)

    if warnings:
        print("\nwarnings:")
        for msg in warnings:
            print(f"  WARN: {msg}")

    if blockers:
        print("\nverdict: FAIL")
        for msg in blockers:
            print(f"  BLOCKER: {msg}")
        return 1

    print("\nverdict: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
