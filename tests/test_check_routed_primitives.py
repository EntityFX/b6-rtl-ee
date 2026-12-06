"""Directed tests for tools/check_routed_primitives.py.

These are lightweight, read-only tests: they do not run nextpnr, Yosys or
gowin_pack.  They lock the checker's blocker semantics and its chunked scanner.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

import check_routed_primitives as chk  # noqa: E402


def _dummy_json(tmp_path: Path) -> Path:
    p = tmp_path / "routed.json"
    # The CLI rejects files < 1024 bytes as non-routed; pad with a netname.
    p.write_text(
        json.dumps({"modules": {"top": {"netnames": {"pad": {"bits": [0]}}}}})
        + "\n" + (" " * 2048),
        encoding="utf-8",
    )
    return p


def _clean_counts() -> Counter:
    c: Counter = Counter()
    c["LUT4"] = 60_434
    c["DFFCE"] = 17_751
    c["ALU"] = 11_233
    c["SP"] = 222
    c["BUFG"] = 1
    c["GSR"] = 1
    c["PINCFG"] = 1
    c["GOWIN_VCC"] = 1
    c["GOWIN_GND"] = 1
    return c


def test_scan_counts_types_and_subtype(tmp_path: Path) -> None:
    p = tmp_path / "scan.json"
    p.write_text(
        json.dumps({
            "modules": {"top": {"cells": {
                "a": {"type": "LUT4", "parameters": {"BSRAM_SUBTYPE": "X9"}},
                "b": {"type": "SP"},
                "c": {"type": "BUFG"},
            }}}
        }),
        encoding="utf-8",
    )
    counts, subtype, total = chk.scan_json(p)
    assert counts["LUT4"] == 1
    assert counts["SP"] == 1
    assert counts["BUFG"] == 1
    assert subtype == 1
    assert total == 3


def test_clean_buckets_pass(tmp_path: Path, monkeypatch, capsys) -> None:
    p = _dummy_json(tmp_path)
    counts = _clean_counts()
    monkeypatch.setattr(
        chk, "scan_json",
        lambda _p: (counts, 222, sum(counts.values())),
    )
    rc = chk.main([str(p), "--list-types", "0"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "verdict: PASS" in out


def test_blockers_exit_nonzero(tmp_path: Path, monkeypatch, capsys) -> None:
    p = _dummy_json(tmp_path)
    counts = _clean_counts()
    counts["CLKDIV2"] = 1
    counts["MULT12X12"] = 1
    counts["SPX9"] = 1
    counts["SP"] = 221
    del counts["GSR"]
    monkeypatch.setattr(
        chk, "scan_json",
        lambda _p: (counts, 221, sum(counts.values())),
    )
    rc = chk.main([str(p), "--list-types", "0"])
    out = capsys.readouterr().out
    assert rc == 1, out
    assert "verdict: FAIL" in out
    assert "CLKDIV2" in out
    assert "MULT12X12" in out
    assert "SPX9" in out
    assert "GSR" in out


def test_un_normalized_x9_can_be_demoted(tmp_path: Path, monkeypatch, capsys) -> None:
    p = _dummy_json(tmp_path)
    counts = _clean_counts()
    counts["SP"] = 221
    counts["SPX9"] = 1
    monkeypatch.setattr(
        chk, "scan_json",
        lambda _p: (counts, 222, sum(counts.values())),
    )
    rc = chk.main([str(p), "--list-types", "0", "--allow-un-normalized-x9"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "verdict: PASS" in out
    assert "WARN" in out


def test_missing_json_is_input_error(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.json"
    assert chk.main([str(missing), "--list-types", "0"]) == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
