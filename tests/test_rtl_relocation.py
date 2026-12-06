"""Tests for the read-only RTL relocation integrity checker."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

from tools.check_rtl_relocation import audit, main


class RtlRelocationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.before = self.root / "before"
        self.after = self.root / "after"
        for root in (self.before, self.after):
            (root / "sv" / "rtl").mkdir(parents=True)

    @staticmethod
    def write(root: Path, relative: str, content: bytes):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def run_check(self, *extra: str) -> tuple[int, dict]:
        out = StringIO()
        with redirect_stdout(out):
            code = main(["--baseline", str(self.before), "--candidate",
                         str(self.after), "--json", *extra])
        return code, json.loads(out.getvalue())

    def test_move_and_tb_system_are_byte_identical(self):
        content = b"module besm6_machine; endmodule\n"
        self.write(self.before, "sv/rtl/besm6_machine.sv", content)
        self.write(self.after, "sv/tb/system/besm6_machine.sv", content)
        code, result = self.run_check()
        self.assertEqual(code, 0)
        self.assertEqual(result["summary"]["moved"], 1)
        self.assertEqual(result["files"][0]["status"], "identical")

    def test_include_changes_are_opt_in_not_equivalence(self):
        self.write(self.before, "sv/rtl/a.sv", b'`include "pkg.sv"\nmodule a; endmodule\n')
        self.write(self.after, "sv/rtl/cpu/a.sv", b'`include "../common/pkg.sv"\nmodule a; endmodule\n')
        code, result = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(result["files"][0]["status"], "include-path-only")
        code, _ = self.run_check("--allow-include-path-changes")
        self.assertEqual(code, 0)

    def test_logic_and_include_basename_changes_fail(self):
        self.write(self.before, "sv/rtl/a.sv", b'`include "a.sv"\nassign x = 0;\n')
        self.write(self.after, "sv/rtl/a.sv", b'`include "b.sv"\nassign x = 1;\n')
        code, result = self.run_check("--allow-include-path-changes")
        self.assertEqual(code, 1)
        self.assertEqual(result["summary"]["changed"], 1)

    def test_added_missing_and_duplicate_are_not_silent(self):
        self.write(self.before, "sv/rtl/missing.sv", b"a")
        self.write(self.before, "sv/rtl/dup.sv", b"b")
        self.write(self.after, "sv/rtl/added.sv", b"c")
        self.write(self.after, "sv/rtl/dup.sv", b"b")
        self.write(self.after, "sv/rtl/cpu/dup.sv", b"b")
        code, result = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(result["missing"], ["missing.sv"])
        self.assertEqual(result["added"], ["added.sv"])
        self.assertEqual(len(result["duplicate_candidate"]["dup.sv"]), 2)

    def test_compatibility_facade_is_not_a_duplicate(self):
        content = b"module besm6_a; endmodule\n"
        self.write(self.before, "sv/rtl/besm6_a.sv", content)
        self.write(self.after, "sv/rtl/input/besm6_a.sv", content)
        self.write(
            self.after, "sv/rtl/besm6_a.sv",
            b'// Compatibility entry point; the implementation lives in input/.\n'
            b'`include "input/besm6_a.sv"\n',
        )
        code, result = self.run_check()
        self.assertEqual(code, 0)
        self.assertEqual(result["summary"]["moved"], 1)

    def test_missing_facade_target_is_not_ignored(self):
        self.write(self.before, "sv/rtl/besm6_a.sv", b"module besm6_a; endmodule\n")
        self.write(
            self.after, "sv/rtl/besm6_a.sv",
            b'// Compatibility entry point; the implementation lives in input/.\n'
            b'`include "input/besm6_a.sv"\n',
        )
        code, result = self.run_check()
        self.assertEqual(code, 1)
        self.assertEqual(result["summary"]["changed"], 1)

    def test_missing_root_is_error(self):
        with self.assertRaises(ValueError):
            audit(self.before, self.root / "absent")


if __name__ == "__main__":
    unittest.main()
