"""Checks for the SoC peripheral/MMIO bridge skeleton.

Two layers are tested:

* source structure: ``besm6_periph_bridge`` exposes the single-outstanding
  system-bus slave, the six CSR windows, explicit unmapped errors, byte/half
  enables and request/done ports to math, print, media, UART and timer.  It
  owns no CPU state, no host call, no DPI and no simulation system task;
* a directed Icarus testbench (``sv/tb/tb_besm6_periph_bridge.sv``) that
  exercises CSR read/write, address decode, unmapped errors, byte/half
  enables, the one-cycle ready pulse and one request/done transaction per
  peripheral select.

The bridge is intentionally not listed in ``besm6_rtl.f`` yet, so the test
compiles it explicitly.  No existing RTL or test file is modified.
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


class TestPeriphBridgeSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = (RTL / "besm6_periph_bridge.sv").read_text(encoding="utf-8")
        cls.bridge += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "soc").glob("besm6_periph_*.svh"))
        )
        cls.tb = (TB / "tb_besm6_periph_bridge.sv").read_text(encoding="utf-8")

    def test_module_and_system_bus_ports(self):
        self.assertRegex(self.bridge,
                         r"module\s+besm6_periph_bridge\s*(#\s*\(|\()")
        for port in ("clk", "rst", "req_i", "write_i", "addr_i", "wdata_i",
                     "be_i", "size_i", "ready_o", "rdata_o", "error_o"):
            self.assertRegex(self.bridge, rf"\b{port}\b",
                             f"missing system-bus port {port}")
        self.assertIn("input  logic [23:0] addr_i", self.bridge)
        self.assertIn("input  logic [47:0] wdata_i", self.bridge)
        self.assertIn("input  logic [5:0]  be_i", self.bridge)
        self.assertIn("input  logic [1:0]  size_i", self.bridge)
        self.assertIn("output logic [47:0] rdata_o", self.bridge)

    def test_csr_windows_and_peripheral_ports(self):
        for window in ("supervisor", "IRQ", "MMU", "timer", "UART", "debug"):
            self.assertIn(window, self.bridge,
                          f"missing {window} window documentation")
        for port in (
            "math_req_o", "math_write_o", "math_addr_o", "math_wdata_o",
            "math_done_i", "math_rdata_i",
            "print_req_o", "print_write_o", "print_addr_o", "print_wdata_o",
            "print_done_i", "print_rdata_i",
            "media_req_o", "media_write_o", "media_addr_o", "media_wdata_o",
            "media_done_i", "media_rdata_i",
            "uart_req_o", "uart_write_o", "uart_addr_o", "uart_wdata_o",
            "uart_done_i", "uart_rdata_i",
            "timer_req_o", "timer_write_o", "timer_addr_o", "timer_wdata_o",
            "timer_done_i", "timer_rdata_i",
            "periph_sel_o", "periph_busy_o",
        ):
            self.assertRegex(self.bridge, rf"\b{port}\b",
                             f"missing peripheral port {port}")

    def test_csr_register_set(self):
        for csr in ("SUP_CTRL", "SUP_SVC_LO", "SUP_SVC_HI",
                    "SUP_FAULT_IDX", "SUP_FAULT_DAT", "SUP_FAULT_STA",
                    "IRQ_MASK", "IRQ_PENDING", "IRQ_VEC_BASE", "IRQ_ACK",
                    "IRQ_STATUS", "MMU_INDEX", "MMU_ENTRY", "MMU_CTRL",
                    "MMU_ROM_BASE", "MMU_ROM_END", "TIM_COUNT", "TIM_COMPARE",
                    "TIM_CONTROL", "TIM_STATUS", "UART_BAUD", "UART_TX",
                    "UART_RX", "UART_STATUS", "UART_CONTROL",
                    "DBG_ID", "DBG_CTRL", "DBG_STATUS"):
            self.assertIn(csr, self.bridge, f"missing CSR {csr}")

    def test_address_decode_and_unmapped_error(self):
        self.assertIn("addr_i[23:12] == 12'hFF0", self.bridge)
        for marker in ("SEL_SUP", "SEL_IRQ", "SEL_MMU", "SEL_TIM",
                       "SEL_UART", "SEL_DBG", "SEL_MATH", "SEL_PRINT",
                       "SEL_MEDIA", "SEL_UPORT", "SEL_TPORT"):
            self.assertIn(marker, self.bridge,
                          f"missing explicit select {marker}")
        self.assertRegex(self.bridge, r"error_o\s*<=\s*1'b1")
        self.assertIn("!hit_c ? 4'd1 : 4'd2", self.bridge)

    def test_byte_and_half_enable_policy(self):
        self.assertIn("be == 6'b000111", self.bridge)
        self.assertIn("be == 6'b111000", self.bridge)
        self.assertIn("be == 6'b000001", self.bridge)
        self.assertIn("be == 6'b100000", self.bridge)
        self.assertIn("function automatic logic width_ok", self.bridge)
        self.assertIn("function automatic logic [47:0] lane_mask", self.bridge)

    def test_narrow_csr_byte_lane_contract(self):
        # P1-1: narrow CSRs must use field-specific merges and an explicit
        # out-of-field rejection, not a 48-bit merge silently truncated.
        self.assertIn("Narrow-CSR byte-lane contract", self.bridge)
        self.assertIn("csr_field_err_c", self.bridge)
        self.assertIn("be_i[1] ? wdata_i[15:8] : uart_baud_q[15:8]",
                      self.bridge)
        self.assertIn("be_i[3] ? wdata_i[31:24] : sup_service_q[79:72]",
                      self.bridge)
        self.assertIn("be_i[1] ? wdata_i[12:8] : mmu_page_q[mmu_index_q][12:8]",
                      self.bridge)
        # The three narrow fields must no longer feed a whole 48-bit merge
        # result directly into a narrow register.
        self.assertNotIn("uart_baud_q <= merge48", self.bridge)
        self.assertNotIn("merge48({16'b0, sup_service_q[79:48]}", self.bridge)
        self.assertNotIn("merge48({35'b0, mmu_page_q[mmu_index_q]}",
                         self.bridge)

    def test_single_outstanding_and_held_request_rule(self):
        self.assertIn("one outstanding transaction", self.bridge)
        self.assertIn("req_done_q", self.bridge)
        self.assertIn("if (!req_i)", self.bridge)

    def test_cpu_extracode_bus_documentation(self):
        # The MMIO path must be documented as a service/bridge path, not as a
        # fabricated 24-bit CPU load.
        flat = " ".join(self.bridge.split())
        self.assertIn("15-bit", flat)
        self.assertIn("extracode", flat.lower())
        self.assertIn("service dispatcher", flat)
        self.assertIn("cannot name a 24-bit MMIO", flat)
        self.assertIn("does NOT invent a 24-bit CPU load", flat)

    def test_no_host_calls_or_simulation_tasks(self):
        self.assertIsNone(re.search(r"\$[A-Za-z_]", self.bridge),
                          "RTL contains a system task/function call")
        for forbidden in ("DPI", "dpi_", "clock_gettime", "gettimeofday",
                          "initial begin", "always #", "$readmemh"):
            self.assertNotIn(forbidden, self.bridge,
                             f"RTL contains {forbidden}")
        # A module name may appear in the ABI documentation, but no CPU or
        # service block may actually be instanced here.
        for instance in ("besm6_core", "besm6_machine", "besm6_xc_wrapper",
                         "besm6_extracode"):
            self.assertNotRegex(self.bridge, rf"\b{instance}\s+\w+\s*\(",
                                f"RTL instantiates {instance}")

    def test_testbench_covers_acceptance(self):
        for text in ("supervisor", "service bitmap", "irq", "mmu", "timer",
                     "uart", "debug", "unmapped", "half", "byte",
                     "peripheral", "done", "periph_sel",
                     "TB_BESM6_PERIPH_BRIDGE PASS"):
            self.assertIn(text.lower(), self.tb.lower(),
                          f"testbench does not mention {text}")


class TestPeriphBridgeIcarus(unittest.TestCase):
    def test_directed_periph_bridge_tb(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_periph_bridge_"))
        sources = [
            RTL / "besm6_periph_bridge.sv",
            TB / "tb_besm6_periph_bridge.sv",
        ]
        output = compile_run(iverilog, vvp, sources, "tb_besm6_periph_bridge",
                             tmp / "tb_besm6_periph_bridge.vvp")
        self.assertIn("TB_BESM6_PERIPH_BRIDGE PASS", output)
        self.assertNotIn("TB_BESM6_PERIPH_BRIDGE FAIL", output)
        self.assertNotIn("BRIDGE_FAIL", output)


if __name__ == "__main__":
    unittest.main()
