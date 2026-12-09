#!/usr/bin/env python3
"""Run the fast, Icarus-free CI test subset and print a machine-readable count.

The module list is imported from :mod:`tools.ci_run` so there is exactly one
definition of "fast".  The subset deliberately excludes the heavy opt-in
native/L1 jobs (``tests.test_besm6_os_boot``, the Verilator L1 harness, ...);
those need fixtures or long simulations and are never part of the background
loop.

Usage::

    python -X utf8 tools/ci_fast.py          # run and print counts
    python -X utf8 tools/ci_fast.py --list   # print the selected modules

Exit code is 0 only when every selected test passes.  Skipped tests are not
treated as PASS (same contract as ``tools/ci_run.py``).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import ci_run  # noqa: E402


def parse_counts(output: str) -> tuple[int, int, bool]:
    """Return ``(ran, skipped, ok)`` parsed from unittest output."""
    ran_match = re.search(r"^Ran (\d+) tests? in ", output, re.MULTILINE)
    ran = int(ran_match.group(1)) if ran_match else -1
    skipped_match = re.search(r"skipped=(\d+)", output)
    skipped = int(skipped_match.group(1)) if skipped_match else 0
    ok = re.search(r"^OK\b", output, re.MULTILINE) is not None
    return ran, skipped, ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true",
                        help="print the selected test modules and exit")
    args = parser.parse_args(argv)

    modules = list(ci_run.FAST_TESTS)
    if args.list:
        for module in modules:
            print(module)
        return 0

    command = [sys.executable, "-X", "utf8", "-m", "unittest", "-v", *modules]
    process = subprocess.run(
        command, cwd=str(ROOT), capture_output=True, text=True,
        encoding="utf-8", errors="replace")
    if process.stdout:
        sys.stdout.write(process.stdout)
    if process.stderr:
        sys.stderr.write(process.stderr)

    ran, skipped, ok = parse_counts(process.stdout + process.stderr)
    passed = ok and process.returncode == 0 and skipped == 0
    print()
    print(f"FAST_CI: {'PASS' if passed else 'FAIL'} "
          f"ran={ran} skipped={skipped} exit={process.returncode}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
