"""Lightweight checks for the Tang P&R harness.

These tests intentionally do NOT run place-and-route.  They check that the
board scripts and the report parser exist with the expected device strings and
flags, and that the parser handles synthetic nextpnr reports (including missing
utilisation buckets and warning/error counts).
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
TANG60K_SCRIPT = ROOT / "fpga" / "tang60k" / "run_pnr.ps1"
TANG138K_SCRIPT = ROOT / "fpga" / "tang138k" / "run_pnr.ps1"
PARSER = ROOT / "tools" / "pnr_report.py"
SMOKE_RTL = ROOT / "fpga" / "common" / "pnr_smoke_counter.sv"
CST60 = ROOT / "fpga" / "tang60k" / "tang60k_dock.cst"
CST138 = ROOT / "fpga" / "tang138k" / "tang138k_dock.cst"


def _run_parser(tmp_path: Path, report: dict, log_text: str = "", *extra: str):
    report_path = tmp_path / "report.json"
    log_path = tmp_path / "pnr.log"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    log_path.write_text(log_text, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            str(PARSER),
            "--report",
            str(report_path),
            "--log",
            str(log_path),
            *extra,
        ],
        capture_output=True,
        text=True,
        check=False,
    )


def test_scripts_and_parser_exist():
    assert TANG60K_SCRIPT.is_file()
    assert TANG138K_SCRIPT.is_file()
    assert PARSER.is_file()
    assert SMOKE_RTL.is_file()
    assert CST60.is_file()
    assert CST138.is_file()


@pytest.mark.parametrize(
    "script,device,pack_device,cst_name",
    [
        (TANG60K_SCRIPT, "GW5AT-LV60PG484AC1/I0", "GW5AT-60B", "tang60k_dock.cst"),
        (
            TANG138K_SCRIPT,
            "GW5AST-LV138PG484AC1/I0",
            "GW5AST-138C",
            "tang138k_dock.cst",
        ),
    ],
)
def test_scripts_carry_exact_device_and_flags(
    script: Path, device: str, pack_device: str, cst_name: str
):
    text = script.read_text(encoding="utf-8")
    assert device in text
    assert pack_device in text
    assert cst_name in text
    # Required nextpnr / packing switches.
    for flag in (
        "--timing-allow-fail",
        "--write",
        "--report",
        "--log",
        "--placer-heap-beta",
        "--seed",
        "--threads",
        "gowin_pack",
    ):
        assert flag in text, f"{script.name} does not mention {flag}"
    # The smoke/full separation must be visible.
    assert "'Smoke', 'Full'" in text
    assert "besm6_tang" in text


def test_parser_synthetic_report(tmp_path: Path):
    report = {
        "fmax": {"clk_soc": {"achieved": 20.31, "constraint": 25.0}},
        "utilization": {
            "LUT4": {"used": 24967, "available": 59904},
            "DFF": {"used": 4484, "available": 59904},
            "BSRAM": {"used": 96, "available": 118},
            "ALU": {"used": 3504, "available": 44928},
            "IOB": {"used": 16, "available": 285},
            "MULTALU27X18": {"used": 12, "available": 298},
            "BUFG": {"used": 1, "available": 16},
            "PLLA": {"used": 0, "available": 3},
        },
    }
    log_text = "\n".join(
        [
            "Info: Using uarch 'gowin' for device 'GW5AST-LV138PG484AC1/I0'",
            "Warning: test warning",
            "ERROR: test error",
            "Info: Max frequency for clock 'clk_soc': 20.31 MHz (FAIL at 25.00 MHz)",
        ]
    )
    result = _run_parser(tmp_path, report, log_text, "--seed", "3", "--beta", "1.0")
    assert result.returncode == 0, result.stderr
    out = result.stdout

    # Required columns and values.
    for column in (
        "LUT4",
        "DFF",
        "BSRAM",
        "ALU",
        "IOB",
        "DSP",
        "BUFG",
        "PLL",
        "fmax (MHz)",
        "Target (MHz)",
        "WNS (ns)",
        "Warnings",
        "Errors",
    ):
        assert column in out
    assert "24,967 / 59,904 (41.7%)" in out
    assert "20.31" in out and "25.00" in out
    assert "-9.24" in out
    assert "GW5AST-LV138PG484AC1/I0" in out

    row = next(line for line in out.splitlines() if line.startswith("| GW5AST"))
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[1] == "3"
    assert cells[2] == "1.0"
    assert cells[-2:] == ["1", "1"]


def test_parser_missing_buckets_are_graceful(tmp_path: Path):
    report = {
        "fmax": {"clk": {"achieved": 12.5, "constraint": 25.0}},
        "utilization": {"LUT4": {"used": 100, "available": 59904}},
    }
    result = _run_parser(tmp_path, report)
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "100 / 59,904" in out
    # DFF/BSRAM/ALU/IOB/DSP/BUFG/PLL have no entries in this report.
    assert out.count("n/a") >= 7


def test_parser_rejects_missing_report(tmp_path: Path):
    missing = tmp_path / "missing.json"
    result = subprocess.run(
        [sys.executable, str(PARSER), "--report", str(missing)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "not found" in result.stderr.lower()


def test_smoke_rtl_covers_every_constrained_port():
    smoke = SMOKE_RTL.read_text(encoding="utf-8")
    for cst in (CST60, CST138):
        text = cst.read_text(encoding="utf-8", errors="replace")
        constrained = set(re.findall(r'^IO_LOC\s+"([^"]+)"', text, re.MULTILINE))
        assert constrained, f"no IO_LOC entries in {cst}"
        for name in constrained:
            base = name.split("[", 1)[0]
            assert re.search(rf"\b{re.escape(base)}\b", smoke), (
                f"smoke RTL does not expose CST port {name} from {cst.name}"
            )
