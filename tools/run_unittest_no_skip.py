#!/usr/bin/env python3
"""Run named unittest modules; skipped checks are not reported as success."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]


def result_exit_code(result: unittest.TestResult) -> int:
    if not result.wasSuccessful():
        return 1
    if result.testsRun == 0:
        return 2
    if result.skipped:
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modules", nargs="+", help="unittest modules or test names")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    suite = unittest.defaultTestLoader.loadTestsFromNames(args.modules)
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    code = result_exit_code(result)
    if code == 3:
        print("ERROR: skipped tests are not a profile PASS", file=sys.stderr)
    elif code == 2:
        print("ERROR: no tests ran", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
