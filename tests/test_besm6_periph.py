"""Checks for the self-contained console UART and timer peripherals.

Two layers are tested:

* source structure: ``besm6_uart`` is a fixed 8N1 framing engine with a
  parameterizable divider and explicit status/CSR ports; ``besm6_timer`` is a
  parameterized (default 64-bit) free-running counter with a compare register,
  a sticky IRQ and a CSR-style clear.  Neither block uses host calls, DPI,
  simulation system tasks or CPU instances;
* a directed Icarus testbench (``sv/tb/tb_besm6_periph.sv``) that loops bytes
  through a serial line model, injects frames into the receiver, checks the
  stop bit and clear_i, and exercises timer compare/IRQ plus the natural
  counter wrap with a narrow timer instance.

The modules are intentionally not listed in ``besm6_rtl.f`` yet, so the test
compiles them explicitly.  No existing RTL or test file is modified.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"


def find_iverilog():
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


def compile_run(iverilog, vvp, sources, top, out_path):
    cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
           "-o", str(out_path), *map(str, sources)]
    compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=300)
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out_path)], cwd=ROOT,
                         capture_output=True, text=True, timeout=300)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout + run.stderr


class TestPeriphSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.uart = (RTL / "besm6_uart.sv").read_text(encoding="utf-8")
        cls.timer = (RTL / "besm6_timer.sv").read_text(encoding="utf-8")
        cls.tb = (TB / "tb_besm6_periph.sv").read_text(encoding="utf-8")

    def test_uart_module_and_required_ports(self):
        self.assertIn("module besm6_uart #(", self.uart)
        self.assertIn("parameter int DIV_W = 16", self.uart)
        for port in ("clk", "rst", "clear_i", "baud_div_i", "tx_start_i",
                     "tx_data_i", "tx_o", "tx_ready_o", "tx_busy_o", "rx_i",
                     "rx_data_o", "rx_valid_o", "rx_busy_o",
                     "rx_frame_error_o", "status_o"):
            self.assertRegex(self.uart, rf"\b{port}\b",
                             f"missing UART port {port}")
        self.assertIn("input  logic [DIV_W-1:0] baud_div_i", self.uart)
        self.assertIn("input  logic [7:0]       tx_data_i", self.uart)
        self.assertIn("output logic [7:0]       rx_data_o", self.uart)

    def test_uart_is_fixed_8n1_with_parameterized_divider(self):
        # One start bit, eight LSB-first data bits and one stop bit.
        self.assertIn("one low start bit", self.uart)
        self.assertIn("eight data bits (LSB first)", self.uart)
        self.assertIn("one high stop bit", self.uart)
        self.assertIn("baud_div_i clock cycles", self.uart)
        # Divider zero is clamped and a half period reaches the bit centre.
        self.assertIn("assign div_eff  = (baud_div_i == {DIV_W{1'b0}})", self.uart)
        self.assertIn("assign div_half = (div_eff >", self.uart)
        # Transmit shift is LSB first.
        self.assertIn("tx_shift_q <= {1'b0, tx_shift_q[7:1]};", self.uart)
        self.assertIn("assign tx_o = (tx_state_q == TX_START) ? 1'b0 :",
                      self.uart)
        # Receive shift is LSB first and the input is synchronized.
        self.assertIn("rx_shift_q <= {rx_sync_q, rx_shift_q[7:1]};", self.uart)
        self.assertIn("rx_meta_q <= rx_i;", self.uart)
        self.assertIn("rx_sync_q <= rx_meta_q;", self.uart)
        # rx_valid is a one-cycle pulse and the stop check is explicit.
        self.assertIn("rx_valid_o <= 1'b0;", self.uart)
        self.assertIn("rx_valid_o       <= 1'b1;", self.uart)
        self.assertIn("rx_frame_error_o <= !rx_sync_q;", self.uart)
        self.assertIn("assign status_o = {rx_frame_error_o, rx_busy_o, rx_valid_o,",
                      self.uart)

    def test_uart_clear_preserves_csr_divider(self):
        self.assertIn("end else if (clear_i) begin", self.uart)
        # baud_div_i is an input owned by the CSR wrapper; clear only resets
        # datapath state.
        clear_region = self.uart.split("end else if (clear_i) begin", 1)[1]
        clear_region = clear_region.split("end else begin", 1)[0]
        self.assertNotIn("baud_div_i <=", clear_region)

    def test_timer_module_and_required_ports(self):
        self.assertIn("module besm6_timer #(", self.timer)
        self.assertIn("parameter int COUNT_W = 64", self.timer)
        for port in ("clk", "rst", "clear_i", "enable_i", "compare_we_i",
                     "compare_i", "compare_o", "count_o", "match_o",
                     "irq_ack_i", "irq_o"):
            self.assertRegex(self.timer, rf"\b{port}\b",
                             f"missing timer port {port}")
        self.assertIn("input  logic [COUNT_W-1:0] compare_i", self.timer)
        self.assertIn("output logic [COUNT_W-1:0] count_o", self.timer)
        self.assertIn("output logic [COUNT_W-1:0] compare_o", self.timer)

    def test_timer_counter_compare_and_irq_policy(self):
        # Free-running increment and the natural vector wrap.
        self.assertIn("count_q <= count_q + COUNT_ONE;", self.timer)
        self.assertIn("// Free-running: the natural vector addition performs the wrap.",
                      self.timer)
        # Compare register is a separate CSR with write and readback.
        self.assertIn("if (compare_we_i)", self.timer)
        self.assertIn("compare_q <= compare_i;", self.timer)
        self.assertIn("compare_q <= {COUNT_W{1'b1}};", self.timer)
        self.assertIn("assign compare_o = compare_q;", self.timer)
        # Match level and sticky IRQ set once per pass through the compare.
        self.assertIn("assign match_i   = (count_q == compare_q);", self.timer)
        self.assertIn("else if (enable_i && match_i && !match_d_q)", self.timer)
        self.assertIn("if (irq_ack_i)", self.timer)
        # clear_i resets count and IRQ but not compare_q.
        clear_region = self.timer.split("end else if (clear_i) begin", 1)[1]
        clear_region = clear_region.split("end else begin", 1)[0]
        self.assertIn("count_q   <= {COUNT_W{1'b0}};", clear_region)
        self.assertIn("irq_q     <= 1'b0;", clear_region)
        self.assertNotIn("compare_q <=", clear_region)

    def test_no_host_calls_or_cpu_instances(self):
        for name, text in (("uart", self.uart), ("timer", self.timer)):
            self.assertIsNone(
                re.search(r"\$[A-Za-z_]", text),
                f"{name} RTL contains a system task/function call")
            for forbidden in ("DPI", "dpi_", "clock_gettime", "gettimeofday",
                              "$time", "initial begin", "always #"):
                self.assertNotIn(forbidden, text,
                                 f"{name} RTL contains {forbidden}")
            for instance in ("besm6_core", "besm6_machine", "besm6_xc_wrapper",
                             "besm6_extracode"):
                self.assertNotIn(instance, text,
                                 f"{name} instantiates {instance}")

    def test_testbench_covers_the_acceptance_scenarios(self):
        for text in ("loopback", "serial line model", "inject", "start bit",
                     "stop bit", "frame error", "clear_i", "compare", "match",
                     "irq", "ack", "wrap", "TB_BESM6_PERIPH PASS"):
            self.assertIn(text.lower(), self.tb.lower(),
                          f"testbench does not mention {text}")
        self.assertIn("besm6_uart #(", self.tb)
        self.assertIn("u_uart", self.tb)
        self.assertIn("u_timer64", self.tb)
        self.assertIn("u_timer8", self.tb)
        self.assertIn("uart_capture_tx", self.tb)
        self.assertIn("uart_inject", self.tb)


class TestPeriphIcarus(unittest.TestCase):
    def test_directed_periph_tb(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_periph_"))
        sources = [
            RTL / "besm6_uart.sv",
            RTL / "besm6_timer.sv",
            TB / "tb_besm6_periph.sv",
        ]
        output = compile_run(iverilog, vvp, sources, "tb_besm6_periph",
                             tmp / "tb_besm6_periph.vvp")
        self.assertIn("TB_BESM6_PERIPH PASS", output)
        self.assertNotIn("TB_BESM6_PERIPH FAIL", output)
        self.assertNotIn("PERIPH_FAIL", output)


if __name__ == "__main__":
    unittest.main()
