#!/usr/bin/env python3
"""Compare an OS Dubna ODT/1 trace with the golden milestones / another trace.

The tool answers three questions:

1. Did the boot reach every console milestone in order (M2..M7)?
2. Did the trace contain the device/register sequences each milestone needs?
3. If an RTL/hybrid trace is supplied, where does it first diverge from the
   SIMH golden trace?

Exit code 0 = pass, 1 = fail.  The comparison specification is in
`docs/os-dubna-traces.md`.

Usage
-----
    python -X utf8 tools/os_dubna_trace_compare.py \
        --trace  %TEMP%/opencode/os-dubna-trace/trace.jsonl \
        --rtl-trace %TEMP%/opencode/os-dubna-rtl/trace.jsonl \
        --out    %TEMP%/opencode/os-dubna-trace/compare.json

    python -X utf8 tools/os_dubna_trace_compare.py --self-test
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

# Cyrillic/Latin lookalikes used by OS Dubna (docs/Switch_Registers.md,
# docs/OS_Dubna_Tutorial.md "Letters").
LOOKALIKES = {
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H",
    "О": "O", "Р": "P", "С": "C", "Т": "T", "У": "Y", "Х": "X",
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h",
    "о": "o", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x",
}

# Polling/readback tokens that repeat in loops.  Keep the first occurrence,
# ignore the rest; the first occurrence is what the milestone requires.
NOISE_TOKENS = {
    "REG:002:read:GRP",
    "REG:002:write:GRP_CLEAR",
    "REG:002:read:MGRP",
    "IO:033:read:READY",
    "IO:033:read:READY2",
    "IO:033:read:PRP_HI",
    "IO:033:read:PRP_LO",
    "IO:033:read:ERROR_OSHM",
    "IO:033:read:tty_poll",
    "IO:033:read:disk3_status",
    "IO:033:read:disk4_status",
    "IO:033:read:tape3_status",
    "IO:033:read:tape4_status",
}


def fold(text: str) -> str:
    """Fold Cyrillic/Latin lookalikes, uppercase and collapse whitespace."""
    out = []
    for ch in text:
        out.append(LOOKALIKES.get(ch, ch))
    folded = "".join(out).upper()
    return re.sub(r"\s+", " ", folded).strip()


def fold_pattern(pattern: str) -> str:
    """Fold lookalikes in a regex without destroying escapes or case."""
    out = []
    for ch in pattern:
        out.append(LOOKALIKES.get(ch, ch))
    folded = "".join(out)
    # Collapse literal runs of spaces; leave \s and character classes alone.
    folded = re.sub(r" +", " ", folded)
    return folded


def pattern_ok(pattern: str, text: str, cursor: int) -> tuple[bool, int, str]:
    p = fold_pattern(pattern)
    t = fold(text)
    try:
        m = re.search(p, t[cursor:], re.IGNORECASE)
    except re.error:
        return (False, cursor, "bad regex")
    if not m:
        return (False, cursor, "")
    return (True, cursor + m.end(), m.group(0))


def load_trace(path: Path) -> list[dict]:
    events = []
    with path.open("r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            events.append(json.loads(line))
    return events


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def console_text(events: list[dict]) -> str:
    return "\n".join(e.get("text", "") for e in events if e.get("kind") == "con")


def evaluate_milestones(milestones: list[dict], events: list[dict],
                        variant: str) -> list[dict]:
    text = console_text(events)
    cursor = 0
    results = []
    for ms in milestones:
        mid = ms["id"]
        patterns = ms.get("console", {}).get("patterns", [])
        if not patterns:
            results.append({"id": mid, "pass": True, "kind": "trace-only",
                            "found": [], "missing": [], "note": "no console pattern"})
            continue

        # Patterns with a variant are alternatives for that variant.
        required = []
        alternatives = []
        for pat in patterns:
            pv = pat.get("variant")
            if pv and pv != variant:
                continue
            if pat.get("min", 1) == 0:
                continue
            if pv:
                alternatives.append(pat)
            else:
                required.append(pat)

        found = []
        missing = []
        ok = True
        # Alternatives: at least one must match.
        if alternatives:
            best = None
            for pat in alternatives:
                good, end, matched = pattern_ok(pat["regex"], text, cursor)
                if good:
                    best = (pat, end, matched)
                    break
            if best:
                found.append({"regex": best[0]["regex"], "matched": best[2]})
                cursor = best[1]
            else:
                missing.append({"regex": alternatives[0]["regex"],
                                "reason": "no variant alternative matched"})
                ok = False
        # Required patterns: all must match in order.
        for pat in required:
            good, end, matched = pattern_ok(pat["regex"], text, cursor)
            if good:
                found.append({"regex": pat["regex"], "matched": matched})
                cursor = end
            else:
                missing.append({"regex": pat["regex"], "reason": "not found after cursor"})
                ok = False
        results.append({"id": mid, "pass": ok, "kind": "console",
                        "found": found, "missing": missing})
    return results


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def event_matches(ev: dict, req: dict) -> bool:
    if ev.get("kind") != req.get("kind"):
        return False
    ops = _as_list(req.get("op"))
    if ops:
        if ev.get("op") not in ops and ev.get("as") not in ops:
            return False
    dirs = _as_list(req.get("dir"))
    if dirs and ev.get("dir") not in dirs:
        return False
    targets = _as_list(req.get("target"))
    if targets:
        if ev.get("target") not in targets:
            return False
    bit = req.get("bit")
    if bit:
        bits = _as_list(bit)
        if not any(b in ev.get("set", []) for b in bits):
            return False
    return True


def window_cutoff(events: list[dict], milestone_id: str) -> int | None:
    cutoff = None
    for ev in events:
        if ev.get("kind") == "window" and ev.get("until") == milestone_id:
            cutoff = ev.get("seq", 0)
    return cutoff


def evaluate_requirements(milestones: list[dict], events: list[dict]) -> list[dict]:
    results = []
    for ms in milestones:
        for req in ms.get("trace_requirements", []):
            before = req.get("before")
            cutoff = window_cutoff(events, before) if before else None
            if cutoff is None:
                # Fallback: everything before the milestone console event.
                cutoff = len(events)
                for ev in events:
                    if ev.get("kind") == "milestone" and ev.get("id") == ms["id"]:
                        cutoff = ev.get("seq", len(events))
                        break
            count = 0
            first = None
            for ev in events:
                if ev.get("seq", 0) > cutoff:
                    break
                if event_matches(ev, req):
                    count += 1 + ev.get("repeat", 0)
                    if first is None:
                        first = ev.get("seq")
            need = int(req.get("min", 1))
            results.append({
                "milestone": ms["id"],
                "kind": req.get("kind"),
                "op": req.get("op"),
                "dir": req.get("dir"),
                "target": req.get("target"),
                "bit": req.get("bit"),
                "before": before,
                "min": need,
                "count": count,
                "firstSeq": first,
                "pass": count >= need,
            })
    return results


def canonical_tokens(events: list[dict]) -> list[str]:
    tokens = []
    seen_noise = set()
    for ev in events:
        kind = ev.get("kind")
        token = None
        if kind == "io":
            op = "033" if ev.get("op") in ("032", "033") else ev.get("op")
            token = f"IO:{op}:{ev.get('dir')}:{ev.get('target')}"
        elif kind == "reg":
            token = f"REG:{ev.get('op')}:{ev.get('dir')}:{ev.get('target')}"
        elif kind == "xc":
            token = f"XC:{ev.get('op')}:{ev.get('fn')}"
        if not token:
            continue
        if token in NOISE_TOKENS:
            if token in seen_noise:
                continue
            seen_noise.add(token)
        if tokens and tokens[-1] == token:
            continue
        tokens.append(token)
    return tokens


def expected_tokens(milestones: list[dict]) -> list[str]:
    out = []
    seen_noise = set()
    for ms in milestones:
        for req in ms.get("trace_requirements", []):
            if int(req.get("min", 1)) <= 0:
                continue
            kind = req.get("kind")
            token = None
            if kind == "io":
                op = _as_list(req.get("op"))[0]
                op = "033" if op in ("032", "033") else op
                direction = _as_list(req.get("dir"))[0] if req.get("dir") else "?"
                target = _as_list(req.get("target"))[0] if req.get("target") else "?"
                token = f"IO:{op}:{direction}:{target}"
            elif kind == "reg":
                op = _as_list(req.get("op"))[0]
                direction = _as_list(req.get("dir"))[0] if req.get("dir") else "?"
                target = _as_list(req.get("target"))[0] if req.get("target") else "?"
                token = f"REG:{op}:{direction}:{target}"
            if not token:
                continue
            if token in NOISE_TOKENS:
                if token in seen_noise:
                    continue
                seen_noise.add(token)
            if out and out[-1] == token:
                continue
            out.append(token)
    return out


def subsequence_coverage(gold: list[str], cand: list[str]) -> tuple[float, list[str]]:
    """Fraction of gold tokens found in order in cand (greedy)."""
    if not gold:
        return 1.0, []
    j = 0
    missing = []
    for token in gold:
        while j < len(cand) and cand[j] != token:
            j += 1
        if j < len(cand):
            j += 1
        else:
            missing.append(token)
    return (len(gold) - len(missing)) / len(gold), missing


def expected_groups(milestones: list[dict]) -> list[list[str]]:
    """Alternative-token groups for each required trace event."""
    groups: list[list[str]] = []
    for ms in milestones:
        for req in ms.get("trace_requirements", []):
            if int(req.get("min", 1)) <= 0:
                continue
            kind = req.get("kind")
            ops = _as_list(req.get("op"))
            dirs = _as_list(req.get("dir")) or ["?"]
            targets = _as_list(req.get("target")) or ["?"]
            tokens = []
            if kind == "io":
                for op in ops:
                    op = "033" if op in ("032", "033") else op
                    for direction in dirs:
                        for target in targets:
                            tokens.append(f"IO:{op}:{direction}:{target}")
            elif kind == "reg":
                for op in ops:
                    for direction in dirs:
                        for target in targets:
                            tokens.append(f"REG:{op}:{direction}:{target}")
            if tokens:
                groups.append(sorted(set(tokens)))
    return groups


def groups_coverage(groups: list[list[str]], cand: list[str]) -> tuple[float, list[list[str]]]:
    """Presence coverage: each required group needs one of its tokens.

    The I/O order inside one milestone is not fixed (the OS may write GRP,
    then MGRP, or the reverse), so presence is the stable criterion.  The
    per-milestone window cutoffs still enforce that the event happened before
    the milestone.
    """
    if not groups:
        return 1.0, []
    cand_set = set(cand)
    missing = [group for group in groups
               if not any(token in cand_set for token in group)]
    return (len(groups) - len(missing)) / len(groups), missing


def compare_expected(groups: list[list[str]], cand: list[str]) -> dict:
    coverage, missing = groups_coverage(groups, cand)
    flat = [g[0] for g in groups]
    sm = difflib.SequenceMatcher(a=flat, b=cand, autojunk=False)
    first = None
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            first = {
                "op": tag,
                "goldRange": [i1, i2],
                "candRange": [j1, j2],
                "gold": flat[i1:i2][:8],
                "cand": cand[j1:j2][:8],
            }
            break
    return {
        "label": "expected-vs-captured",
        "coverage": round(coverage, 4),
        "missing": missing[:20],
        "similarity": round(sm.ratio(), 4),
        "goldCount": len(groups),
        "candidateCount": len(cand),
        "firstDivergence": first,
    }


def compare_sequences(gold: list[str], cand: list[str], label: str) -> dict:
    sm = difflib.SequenceMatcher(a=gold, b=cand, autojunk=False)
    ratio = sm.ratio()
    coverage, missing = subsequence_coverage(gold, cand)
    first = None
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            first = {
                "op": tag,
                "goldRange": [i1, i2],
                "candRange": [j1, j2],
                "gold": gold[i1:i2][:8],
                "cand": cand[j1:j2][:8],
            }
            break
    return {
        "label": label,
        "similarity": round(ratio, 4),
        "coverage": round(coverage, 4),
        "missing": missing[:20],
        "goldCount": len(gold),
        "candidateCount": len(cand),
        "firstDivergence": first,
    }


def self_test(out: Path | None = None) -> int:
    # Synthetic events that satisfy every milestone requirement.
    events: list[dict] = []

    def add(**kw):
        kw.setdefault("seq", len(events))
        events.append(kw)

    # win00: pult
    for _ in range(32):
        add(kind="io", op="033", dir="write", target="drum2", seq=len(events))
    add(kind="window", name="win00", until="M2")
    # win01: DD start
    add(kind="reg", op="002", dir="write", target="RP0")
    add(kind="reg", op="002", dir="write", target="MGRP")
    add(kind="reg", op="002", dir="write", target="GRP_CLEAR")
    add(kind="reg", op="002", dir="read", target="GRP")
    add(kind="io", op="033", dir="write", target="consul1")
    add(kind="io", op="033", dir="read", target="READY2")
    add(kind="window", name="win01", until="M2")
    # win02: prompt
    add(kind="io", op="033", dir="read", target="consul1")
    add(kind="io", op="033", dir="write", target="consul1")
    add(kind="io", op="033", dir="read", target="PRP_HI")
    add(kind="io", op="033", dir="read", target="PRP_LO")
    add(kind="reg", op="002", dir="read", target="GRP")
    add(kind="window", name="win02", until="M3")
    # win03: date/time
    add(kind="io", op="033", dir="read", target="consul1")
    add(kind="io", op="033", dir="write", target="consul1")
    add(kind="reg", op="002", dir="read", target="GRP")
    add(kind="window", name="win03", until="M4")
    # win04: ready
    add(kind="io", op="033", dir="read", target="READY")
    add(kind="io", op="033", dir="write", target="disk3")
    add(kind="window", name="win04", until="M5")
    # win05: printer/planner
    add(kind="io", op="033", dir="write", target="printer1")
    add(kind="io", op="032", dir="write", target="printer1_hammers")
    add(kind="io", op="033", dir="read", target="READY")
    add(kind="reg", op="002", dir="read", target="GRP")
    add(kind="window", name="win05", until="M6")
    # win06: acceptance
    add(kind="io", op="033", dir="read", target="consul1")
    add(kind="io", op="033", dir="write", target="consul1")
    add(kind="reg", op="002", dir="read", target="GRP")
    add(kind="window", name="win06", until="M7")

    text = [
        "ОИЯИ. ОС ДУБНА ОТ 04/04/89",
        "МОNSУS/9 W10",
        "САТАLО/8 W23",
        "!!!",
        "04/04/89 Т=00.00.03",
        "Ж00.00.04 Ж00.00.04",
        "Д-2500  МС-Ф10,",
        "ВЫВОД БУФЕРИЗОВАН",
        "УСТАНОВИТЕ ЛИСТ НА АЦПУ-1, ЗАТЕМ ДАЙТЕ ПРИКАЗ  А1Р",
        "ПЛАНИРОВЩИК",
        "04/04/89 Т=00.01.00",
    ]
    for line in text:
        add(kind="con", text=line)

    milestones = load_json(Path("docs/os-dubna-milestones.json"))["milestones"]
    ms_res = evaluate_milestones(milestones, events, "drum25")
    req_res = evaluate_requirements(milestones, events)
    gold = expected_groups(milestones)
    cand = canonical_tokens(events)
    seq = compare_expected(gold, cand)

    ok = (all(r["pass"] for r in ms_res)
          and all(r["pass"] for r in req_res)
          and seq["coverage"] >= 0.8)
    print(f"milestones: {[r['id'] for r in ms_res if r['pass']]}")
    print(f"requirements: {sum(1 for r in req_res if r['pass'])}/{len(req_res)} pass")
    print(f"sequence coverage: {seq['coverage']} (similarity {seq['similarity']})")
    if not ok:
        for r in ms_res:
            if not r["pass"]:
                print("FAIL milestone", r)
        for r in req_res:
            if not r["pass"]:
                print("FAIL requirement", r)
        print("FAIL", seq["firstDivergence"])
        return 1
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "kind": "meta",
                "schema": "odt1/1",
                "synthetic": True,
                "generated": __import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
                "note": "Complete synthetic ODT/1 example from tools/os_dubna_trace_compare.py --self-test; not a SIMH capture.",
            }, ensure_ascii=False, separators=(",", ":")) + "\n")
            for ev in events:
                fh.write(json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n")
        print(f"wrote {out}")
    print("self-test PASS")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--milestones", type=Path,
                    default=Path("docs/os-dubna-milestones.json"))
    ap.add_argument("--trace", type=Path)
    ap.add_argument("--rtl-trace", type=Path)
    ap.add_argument("--out", type=Path, default=Path("compare.json"))
    ap.add_argument("--variant", choices=("drum25", "drum20"), default="drum25")
    ap.add_argument("--min-similarity", type=float, default=0.8,
                    help="minimum coverage of the required token subsequence (default 0.8)")
    ap.add_argument("--fail-on-fault", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-out", type=Path,
                    help="write the complete synthetic ODT/1 example to this path")
    args = ap.parse_args(argv)

    if args.self_test:
        return self_test(args.self_test_out)
    if not args.trace:
        ap.error("--trace is required unless --self-test")

    data = load_json(args.milestones)
    milestones = data["milestones"]
    events = load_trace(args.trace)

    ms_res = evaluate_milestones(milestones, events, args.variant)
    req_res = evaluate_requirements(milestones, events)
    faults = [e for e in events if e.get("kind") == "fault"]

    gold = expected_groups(milestones)
    cand = canonical_tokens(events)
    seq = compare_expected(gold, cand)
    rtl = None
    if args.rtl_trace:
        rtl_events = load_trace(args.rtl_trace)
        rtl = compare_sequences(cand, canonical_tokens(rtl_events),
                                "simh-vs-rtl")

    ms_ok = all(r["pass"] for r in ms_res)
    req_ok = all(r["pass"] for r in req_res)
    seq_ok = seq["coverage"] >= args.min_similarity
    fault_ok = (not args.fail_on_fault) or (not faults)
    rtl_ok = True
    if rtl is not None:
        rtl_ok = rtl["coverage"] >= args.min_similarity
    passed = ms_ok and req_ok and seq_ok and fault_ok and rtl_ok
    report = {
        "schema": "os-dubna-compare/1",
        "trace": str(args.trace),
        "variant": args.variant,
        "pass": passed,
        "milestones": ms_res,
        "requirements": req_res,
        "faults": {
            "count": len(faults),
            "first": faults[:5],
            "failOnFault": args.fail_on_fault,
        },
        "sequence": seq,
        "rtl": rtl,
        "notes": [
            "Console matching folds Cyrillic/Latin lookalikes and whitespace.",
            "Trace requirements count events up to the window that ends at 'before'.",
            "Polling/readback tokens are kept once; repeats are ignored in the sequence.",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(f"{'PASS' if passed else 'FAIL'}: {args.out}")
    for r in ms_res:
        print(f"  {r['id']}: {'ok' if r['pass'] else 'MISSING'}")
    print(f"  requirements: {sum(1 for r in req_res if r['pass'])}/{len(req_res)}")
    print(f"  sequence coverage: {seq['coverage']} (similarity {seq['similarity']})")
    if rtl:
        print(f"  RTL coverage: {rtl['coverage']} (similarity {rtl['similarity']})")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
