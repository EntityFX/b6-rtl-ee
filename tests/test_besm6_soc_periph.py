"""Integration checks for the UART/timer/peripheral-bridge SoC top.

Two layers are tested:

* source structure: ``besm6_soc_periph_top`` instantiates ``besm6_soc_top``,
  ``besm6_periph_bridge``, the real ``besm6_uart`` and the real
  ``besm6_timer``.  It exposes one system-bus master port to the bridge slave,
  attaches the bridge UART/timer request windows to the real blocks, and wires
  the real timer IRQ through the bridge aggregate into SoC IRQ source 0;
* a directed Icarus testbench (``sv/tb/tb_besm6_soc_periph.sv``) that performs
  CSR read/write over the exposed system bus, transmits and receives a UART
  byte, and takes a timer compare interrupt through the bridge into the CPU at
  vector 0x141.

No existing RTL, test or documentation file is modified or committed.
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

TOP = RTL / "besm6_soc_periph_top.sv"
TB_TOP = TB / "tb_besm6_soc_periph.sv"

SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_control.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_extracode.sv",
    RTL / "besm6_core.sv",
    RTL / "besm6_cpu_top.sv",
    RTL / "besm6_boot_rom.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_irq_ctrl.sv",
    RTL / "besm6_supervisor.sv",
    RTL / "besm6_mmu.sv",
    RTL / "besm6_soc_top.sv",
    RTL / "besm6_periph_bridge.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_timer.sv",
    TOP,
]


def find_iverilog() -> tuple[Path, Path] | None:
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


class SocPeriphSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not TOP.is_file():
            raise AssertionError(f"missing {TOP}")
        if not TB_TOP.is_file():
            raise AssertionError(f"missing {TB_TOP}")
        cls.top = TOP.read_text(encoding="utf-8")
        cls.top += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "soc").glob("*.svh"))
        )
        cls.tb = TB_TOP.read_text(encoding="utf-8")

    def test_instantiates_required_blocks(self):
        self.assertIn("module besm6_soc_periph_top (", self.top)
        self.assertIn("besm6_soc_top u_soc", self.top)
        self.assertIn("besm6_periph_bridge u_bridge", self.top)
        self.assertIn("besm6_uart u_uart", self.top)
        self.assertIn("besm6_timer #(.COUNT_W(48)) u_timer", self.top)
        # A comment may reference the full top; only an instance is forbidden.
        self.assertNotIn("besm6_soc_full_top u_", self.top)
        self.assertNotIn("besm6_soc_full_top #", self.top)

    def test_system_bus_master_port(self):
        for port in ("sys_req_i", "sys_write_i", "sys_addr_i", "sys_wdata_i",
                     "sys_be_i", "sys_size_i", "sys_ready_o", "sys_rdata_o",
                     "sys_error_o"):
            self.assertRegex(self.top, rf"\b{port}\b",
                             f"missing system-bus port {port}")
        self.assertIn("input  logic [23:0] sys_addr_i", self.top)
        self.assertIn("input  logic [47:0] sys_wdata_i", self.top)
        self.assertIn("input  logic [5:0]  sys_be_i", self.top)
        self.assertIn("input  logic [1:0]  sys_size_i", self.top)

    def test_bridge_slave_connection(self):
        for connection in (
            ".req_i(sys_req_i)",
            ".write_i(sys_write_i)",
            ".addr_i(sys_addr_i)",
            ".wdata_i(sys_wdata_i)",
            ".be_i(sys_be_i)",
            ".size_i(sys_size_i)",
            ".ready_o(sys_ready_o)",
            ".rdata_o(sys_rdata_o)",
            ".error_o(sys_error_o)",
        ):
            self.assertIn(connection, self.top)

    def test_real_peripheral_request_ports(self):
        for connection in (
            ".uart_req_o(uart_req)",
            ".uart_write_o(uart_wr)",
            ".uart_addr_o(uart_addr)",
            ".uart_wdata_o(uart_wdata)",
            ".uart_done_i(uart_done)",
            ".uart_rdata_i(uart_rdata)",
            ".timer_req_o(timer_req)",
            ".timer_write_o(timer_wr)",
            ".timer_addr_o(timer_addr)",
            ".timer_wdata_o(timer_wdata)",
            ".timer_done_i(timer_done)",
            ".timer_rdata_i(timer_rdata)",
        ):
            self.assertIn(connection, self.top)
        self.assertIn("assign uart_tx_o = uart_tx;", self.top)
        self.assertIn(".rx_i(uart_rx_i)", self.top)

    def test_irq_path_timer_through_bridge_to_cpu(self):
        # Real timer IRQ is bridge source 0.
        self.assertIn(".irq_src_i({7'd0, timer_irq})", self.top)
        # Bridge aggregate is SoC source 0 and supplies the vector base.
        self.assertIn(".irq_src_i({7'd0, bridge_irq})", self.top)
        self.assertIn(".irq_vector_base_i(bridge_irq_vector)", self.top)
        self.assertIn(".irq_mask_i(irq_mask_i)", self.top)
        for port in ("irq_ack_o", "irq_pending_o", "irq_index_o",
                     "irq_valid_o", "irq_vector_o", "irq_supervisor_o",
                     "irq_return_k_o", "irq_return_h_o"):
            self.assertRegex(self.top, rf"\b{port}\b",
                             f"missing IRQ boundary port {port}")
        # The CPU handler status is exported.
        for port in ("cpu_k_o", "cpu_h_o", "cpu_trap_o", "cpu_unsupported_o"):
            self.assertRegex(self.top, rf"\b{port}\b",
                             f"missing CPU status port {port}")

    def test_csr_and_request_window_map_is_documented(self):
        for text in ("0xFF0100", "0xFF0B00", "0xFF0C00",
                     "0x00  baud divider", "0x08  compare",
                     "0x10  control", "0x18  status",
                     "guest MMIO", "future work"):
            self.assertIn(text, self.top, f"missing map/documentation: {text}")

    def test_no_host_calls_or_simulation_tasks_in_rtl(self):
        self.assertIsNone(re.search(r"\$[A-Za-z_]", self.top),
                          "RTL contains a system task/function call")
        for forbidden in ("DPI", "dpi_", "initial begin", "always #",
                          "$readmemh"):
            self.assertNotIn(forbidden, self.top,
                             f"RTL contains {forbidden}")

    def test_testbench_covers_acceptance(self):
        for text in ("system-bus", "timer", "uart", "irq", "loopback",
                     "0x141", "compare", "status",
                     "TB_BESM6_SOC_PERIPH PASS"):
            self.assertIn(text.lower(), self.tb.lower(),
                          f"testbench does not mention {text}")


class SocPeriphIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_directed_periph_top_tb(self):
        iverilog, vvp = self._require_sim()
        tmp = Path(tempfile.mkdtemp(prefix="besm6_soc_periph_"))
        out = tmp / "tb_besm6_soc_periph.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_soc_periph",
               "-I", str(RTL), "-o", str(out), *map(str, SOURCES), str(TB_TOP)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                  text=True, timeout=300)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=300)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        output = run.stdout + run.stderr
        self.assertIn("TB_BESM6_SOC_PERIPH PASS", output, output)
        self.assertNotIn("TB_BESM6_SOC_PERIPH FAIL", output, output)
        self.assertNotIn("PERIPH_TOP_FAIL", output, output)
        self.assertNotIn("TIMEOUT", output, output)


if __name__ == "__main__":
    unittest.main()
