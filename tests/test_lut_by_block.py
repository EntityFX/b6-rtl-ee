"""Deterministic checks for tools/lut_by_block.py."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from tools import lut_by_block


def _cell(t: str) -> dict:
    return {"type": t, "port_directions": {}, "connections": {}}


class LutByBlockTests(unittest.TestCase):
    def _write(self, tmp: Path, design: dict) -> Path:
        p = tmp / "net.json"
        p.write_text(json.dumps(design), encoding="utf-8")
        return p

    def test_hierarchical_aggregation(self) -> None:
        design = {
            "modules": {
                "top": {"attributes": {"top": 1}, "cells": {
                    "u_a": _cell("a"),
                    "u_b": _cell("b"),
                    "lut": _cell("LUT4"),
                }},
                "a": {"cells": {
                    "l1": _cell("LUT4"), "l2": _cell("LUT3"),
                    "d": _cell("DFFCE"),
                }},
                "b": {"cells": {"l1": _cell("LUT2"), "m": _cell("SP")}},
                "LUT4": {"cells": {}},  # library model must not recurse
            }
        }
        with tempfile.TemporaryDirectory(prefix="lut_by_block_") as td:
            tmp = Path(td)
            path = self._write(tmp, design)
            out = StringIO()
            with redirect_stdout(out):
                rc = lut_by_block.main([str(path), "--top", "top"])
            self.assertEqual(rc, 0)
            text = out.getvalue()
            # top: 1 LUT4; a: 1 LUT4 + 1 LUT3 + 1 DFF; b: 1 LUT2 + 1 SP.
            self.assertIn("| other/glue | 4 | 2 | 1 | 1 | 3 |", text)
            self.assertNotIn("library", text.lower())

    def test_flattened_is_reported_as_total(self) -> None:
        design = {"modules": {
            "top": {"attributes": {"top": 1}, "cells": {
                "a": _cell("LUT4"), "b": _cell("LUT3"),
            }},
        }}
        with tempfile.TemporaryDirectory(prefix="lut_by_block_") as td:
            path = self._write(Path(td), design)
            out = StringIO()
            with redirect_stdout(out):
                rc = lut_by_block.main([str(path), "--top", "top"])
            self.assertEqual(rc, 0)
            self.assertIn("flattened netlist", out.getvalue())
            self.assertIn("| **flat total** | 2 | 1 |", out.getvalue())


if __name__ == "__main__":
    unittest.main()
