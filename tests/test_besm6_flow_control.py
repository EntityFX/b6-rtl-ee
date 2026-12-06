"""Randomized valid/ready/backpressure scoreboard for the SoC bus and arbiter.

The new Icarus testbench ``sv/tb/tb_besm6_flow_control.sv`` drives
``besm6_bus`` and ``besm6_service_arbiter`` with deterministic-seed random
request streams and random slave ready delays.  It checks the transaction
model (no loss, no double completion, stable payload/owner, read data against
a shadow memory), the documented priority/starvation behavior, and prints
functional coverage bins.

``sv/tb/besm6_flow_sva.sv`` contains the concurrent-SVA version of the same
invariants, gated by ``BESM6_FLOW_SVA`` because Icarus 12 cannot parse
concurrent assertions.  The Icarus run executes the procedural equivalents
embedded in the testbench.

These tests are deliberately small: compile once, then run four seeds, a
reproducibility pair and one deliberate read-corruption negative control.  The
testbench clock is fixed (10 ns); only request timing, payloads and ready
delays are randomized, and the fault mode is off by default.
"""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from tests.test_besm6_service_fabric import find_iverilog


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

TB_SRC = TB / "tb_besm6_flow_control.sv"
SVA_SRC = TB / "besm6_flow_sva.sv"
SOURCES = [
    RTL / "besm6_bus.sv",
    RTL / "besm6_service_arbiter.sv",
    TB_SRC,
]

REQUIRED_BINS = {
    "bus": (
        "single", "multi", "stall", "backpressure", "read", "write",
        "simultaneous_rw", "refresh", "starvation",
    ),
    "arb": (
        "boot", "wrap", "ext", "single", "multi", "stall", "backpressure",
        "read", "write", "simultaneous_rw", "boot_exclusive", "starvation",
    ),
}


def parse_cov(output: str) -> dict[str, dict[str, int]]:
    bins: dict[str, dict[str, int]] = {}
    for line in output.splitlines():
        if not line.startswith("FLOW_COV "):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        block = parts[1]
        bins[block] = {name: int(value)
                       for name, value in re.findall(r"(\w+)=(\d+)", line)}
    return bins


class FlowControlSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        for path in (TB_SRC, SVA_SRC):
            if not path.is_file():
                raise AssertionError(f"missing {path}")
        cls.tb = TB_SRC.read_text(encoding="utf-8")
        cls.sva = SVA_SRC.read_text(encoding="utf-8")

    def test_testbench_has_deterministic_seed_and_diagnostics(self):
        for token in (
            "$value$plusargs(\"SEED=%d\", seed)",
            "FLOW_SEED seed=",
            "FLOW_FAULT mode=",
            "FLOW_FAIL seed=",
            "FLOW_COV bus ",
            "FLOW_COV arb ",
            "TB_BESM6_FLOW_CONTROL PASS",
            "TB_BESM6_FLOW_CONTROL FAIL",
            "always #5 clk = ~clk;",
        ):
            self.assertIn(token, self.tb, f"testbench missing {token}")
        # No simulator-native random source and no random clock period.
        self.assertNotIn("$random", self.tb)
        self.assertNotIn("$urandom", self.tb)
        self.assertNotIn("always #(", self.tb)
        self.assertIn("lfsr_stim", self.tb)
        self.assertIn("lfsr_mc", self.tb)
        self.assertIn("lfsr_s", self.tb)

    def test_testbench_checks_model_invariants(self):
        for phrase in (
            "mc_req dropped before mc_ready",
            "mc payload or src changed while waiting",
            "duplicate fetch completion",
            "duplicate data completion",
            "duplicate service completion",
            "read data differs from shadow",
            "s_req dropped before s_ready",
            "arb slave payload or owner changed while waiting",
            "duplicate arb boot completion",
            "arbiter grant is not one-hot",
            "boot exclusivity",
            "bus static priority",
            "arb static priority",
            "not promoted ahead of data",
            "issued != completed",
        ):
            self.assertIn(phrase, self.tb, f"testbench missing {phrase}")
        for block, names in REQUIRED_BINS.items():
            for name in names:
                self.assertIn(f"cov_{block}_{name}", self.tb,
                              f"testbench missing coverage counter "
                              f"cov_{block}_{name}")

    def test_sva_file_is_guarded_and_complete(self):
        self.assertIn("`ifdef BESM6_FLOW_SVA", self.sva)
        self.assertIn("assert property", self.sva)
        self.assertIn("cover property", self.sva)
        for prop in (
            "p_mc_req_hold",
            "p_mc_payload_stable",
            "p_no_double_completion",
            "p_s_req_hold",
            "p_s_payload_stable",
            "p_grant_onehot",
            "p_owner_follows_grant",
            "p_boot_exclusive_grant",
            "p_blocked_after_ready",
        ):
            self.assertIn(prop, self.sva, f"missing SVA property {prop}")
        self.assertIn("module besm6_bus_flow_sva", self.sva)
        self.assertIn("module besm6_service_arbiter_flow_sva", self.sva)


class FlowControlIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_flow_control_"))
        cls.out = cls.tmp / "tb_besm6_flow_control.vvp"
        cls.compile_rc = None
        cls.compile_log = "no simulator"
        if cls.sim is not None:
            iverilog, _ = cls.sim
            compiled = subprocess.run(
                [str(iverilog), "-g2012", "-s", "tb_besm6_flow_control",
                 "-I", str(RTL), "-o", str(cls.out), *map(str, SOURCES)],
                cwd=ROOT, capture_output=True, text=True, timeout=180,
            )
            cls.compile_rc = compiled.returncode
            cls.compile_log = compiled.stdout + compiled.stderr

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        self.assertEqual(self.compile_rc, 0, self.compile_log)
        return self.sim

    def _run(self, seed: int | None) -> str:
        _, vvp = self._require_sim()
        cmd = [str(vvp), str(self.out)]
        if seed is not None:
            cmd.append(f"+SEED={seed}")
        run = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                             timeout=120)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        return output

    @staticmethod
    def _semantic_lines(output: str) -> list[str]:
        return [line for line in output.splitlines()
                if line.startswith(("FLOW_SEED", "FLOW_COV",
                                    "TB_BESM6_FLOW_CONTROL"))]

    def test_elaboration(self):
        self._require_sim()

    def test_randomized_scoreboard_and_coverage(self):
        for seed in (None, 1, 7, 424242):
            with self.subTest(seed=seed):
                output = self._run(seed)
                self.assertIn("TB_BESM6_FLOW_CONTROL PASS", output, output)
                for bad in ("FLOW_FAIL", "TB_BESM6_FLOW_CONTROL FAIL",
                            "watchdog"):
                    self.assertNotIn(bad, output, output)

                start = re.search(r"FLOW_SEED seed=(\d+)", output)
                echo = re.search(r"FLOW_SEED_ECHO seed=(\d+)", output)
                self.assertIsNotNone(start, output)
                self.assertIsNotNone(echo, output)
                self.assertEqual(start.group(1), echo.group(1), output)
                if seed is not None:
                    self.assertEqual(int(start.group(1)), seed, output)

                bins = parse_cov(output)
                for block, names in REQUIRED_BINS.items():
                    self.assertIn(block, bins, output)
                    for name in names:
                        self.assertIn(name, bins[block], output)
                        self.assertGreater(
                            bins[block][name], 0,
                            f"coverage bin {block}.{name} not hit\n{output}")

                # No lost transaction accounting is also visible in the bins.
                self.assertGreater(bins["bus"].get("completions", 0), 0, output)
                self.assertGreater(bins["arb"].get("completions", 0), 0, output)

    def test_same_seed_is_reproducible(self):
        first = self._run(99)
        second = self._run(99)
        self.assertEqual(self._semantic_lines(first),
                         self._semantic_lines(second))

    def test_negative_control_detects_read_corruption(self):
        _, vvp = self._require_sim()
        run = subprocess.run(
            [str(vvp), str(self.out), "+SEED=1", "+FAULT=1"],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("FLOW_FAULT mode=1", output)
        self.assertIn("TB_BESM6_FLOW_CONTROL FAIL", output, output)
        self.assertIn("read data differs from shadow", output, output)
        self.assertNotIn("TB_BESM6_FLOW_CONTROL PASS", output, output)

    def test_sva_guard_is_inert_for_icarus(self):
        iverilog, _ = self._require_sim()
        plain = self.tmp / "sva_plain.v"
        enabled = self.tmp / "sva_enabled.v"
        for extra, out in (([], plain), (["-DBESM6_FLOW_SVA"], enabled)):
            run = subprocess.run(
                [str(iverilog), "-g2012", *extra, "-E", "-o", str(out),
                 str(SVA_SRC)],
                cwd=ROOT, capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        plain_text = plain.read_text(encoding="utf-8")
        enabled_text = enabled.read_text(encoding="utf-8")
        self.assertNotIn("module besm6_bus_flow_sva", plain_text)
        self.assertNotIn("module besm6_service_arbiter_flow_sva", plain_text)
        self.assertNotIn("assert property", plain_text)
        self.assertIn("module besm6_bus_flow_sva", enabled_text)
        self.assertIn("module besm6_service_arbiter_flow_sva", enabled_text)
        self.assertIn("assert property", enabled_text)
        self.assertGreaterEqual(enabled_text.count("assert property ("), 12)


if __name__ == "__main__":
    unittest.main()
