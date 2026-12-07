#!/usr/bin/env python3
"""Run every BESM-6 .dub example through the C# reference and classify it.

Usage:
  python tools/csharp_all_dubs.py [--root DIR] [--out DIR] [--limit N]
                                  [--timeout S] [--workers N]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

DEFAULT_REPO = Path(r"C:\projects\besm6.net")
DEFAULT_EXE = Path(r"C:\projects\b6-rtl-ee\tools\CSharpBridge\bin\Release\net8.0\CSharpBridge.exe")


def classify(returncode: int, outdir: Path, timed_out: bool, stderr: str) -> dict:
    if timed_out:
        return {"status": "TIMEOUT", "exit": returncode, "detail": f">{stderr[-200:]}"}
    ref = outdir / "reference.json"
    if returncode != 0 or not ref.is_file():
        detail = (stderr or "").strip().splitlines()
        return {"status": "TOOL_ERROR", "exit": returncode,
                "detail": detail[-1][:300] if detail else "no reference.json"}
    try:
        d = json.loads(ref.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"status": "TOOL_ERROR", "exit": returncode, "detail": f"bad json: {exc}"}
    res = d.get("result") or {}
    cpu = d.get("cpu") or {}
    out = d.get("output") or ""
    if res.get("limitExceeded"):
        status = "LIMIT"
    elif res.get("success") and res.get("stopped"):
        status = "OK"
    elif res.get("errorMessage"):
        status = "ERROR"
    else:
        status = "UNKNOWN"
    return {
        "status": status,
        "exit": returncode,
        "instructions": res.get("instructions"),
        "stopped": res.get("stopped"),
        "k": res.get("k"),
        "error": res.get("errorMessage"),
        "output_tail": out[-160:].replace("\r", ""),
    }


def run_one(exe: Path, repo: Path, dub: Path, outdir: Path, limit: int, timeout: float) -> dict:
    outdir.parent.mkdir(parents=True, exist_ok=True)
    timed_out = False
    proc = None
    try:
        proc = subprocess.run(
            [str(exe), str(repo), str(dub), str(outdir), str(limit)],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
        return {"status": "TIMEOUT", "exit": None, "detail": "timeout"}
    return classify(proc.returncode, outdir, timed_out, proc.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    ap.add_argument("--exe", type=Path, default=DEFAULT_EXE)
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=20_000_000)
    ap.add_argument("--timeout", type=float, default=240.0)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args(argv)

    repo = args.repo.resolve()
    root = (args.root or (repo / "examples")).resolve()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = (args.out or (Path(r"C:\Users\sysadm\AppData\Local\Temp\opencode\cs-batch") / stamp)).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not args.exe.is_file():
        print(f"CSharpBridge not found: {args.exe}", file=sys.stderr)
        return 2
    dubs = sorted(root.rglob("*.dub"))
    print(f"repo={repo}\nroot={root}\nout={out}\njobs={len(dubs)} workers={args.workers}", flush=True)

    jobs = out / "jobs"
    results: list[dict] = []
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {}
        for i, dub in enumerate(dubs, 1):
            rel = dub.relative_to(root)
            name = f"{i:03d}_" + str(rel.with_suffix("")).replace("\\", "__").replace("/", "__")
            futures[pool.submit(run_one, args.exe, repo, dub, jobs / name, args.limit, args.timeout)] = (i, rel, dub)
        for fut in as_completed(futures):
            i, rel, dub = futures[fut]
            rec = fut.result()
            rec.update({"index": i, "rel": str(rel).replace("\\", "/"), "dub": str(dub)})
            results.append(rec)
            print(f"[{len(results):3d}/{len(dubs)}] {rec['status']:10s} {rec['rel']}"
                  f"  instr={rec.get('instructions')}", flush=True)

    results.sort(key=lambda r: r["index"])
    elapsed = time.monotonic() - started
    summary = {
        "generated": stamp,
        "repo": str(repo),
        "root": str(root),
        "instructionLimit": args.limit,
        "timeoutSeconds": args.timeout,
        "workers": args.workers,
        "elapsedSeconds": round(elapsed, 1),
        "counts": dict(Counter(r["status"] for r in results)),
        "results": results,
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                      encoding="utf-8")

    by_dir: dict[str, Counter] = defaultdict(Counter)
    for r in results:
        by_dir[r["rel"].split("/")[0] if "/" in r["rel"] else "."][r["status"]] += 1
    lines = ["# C#-прогон всех .dub", "",
             f"- jobs: **{len(results)}**, workers: {args.workers}, limit: {args.limit}, "
             f"timeout: {args.timeout:.0f}s, elapsed: {elapsed:.0f}s",
             f"- counts: " + ", ".join(f"{k}={v}" for k, v in sorted(summary["counts"].items())),
             "", "## По каталогам", "", "| dir | " + " | ".join(sorted(summary["counts"])) + " |",
             "|---|" + "---|" * len(summary["counts"])]
    for d, c in sorted(by_dir.items()):
        lines.append(f"| {d} | " + " | ".join(str(c.get(s, 0)) for s in sorted(summary["counts"])) + " |")
    lines += ["", "## Не OK", "", "| status | job | instructions | detail |", "|---|---|---:|---|"]
    for r in results:
        if r["status"] == "OK":
            continue
        detail = r.get("error") or r.get("detail") or ""
        lines.append(f"| {r['status']} | `{r['rel']}` | {r.get('instructions')} | {str(detail)[:140]} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n=== counts ===")
    for k, v in sorted(summary["counts"].items()):
        print(f"  {k}: {v}")
    print(f"summary: {out / 'summary.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
