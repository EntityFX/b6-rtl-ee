"""Directed service-fabric tests: guest MMIO and service/DMA arbitration.

The DUT is the unified ``besm6_soc_complete_top`` plus a direct
``besm6_service_arbiter`` instance in the new testbench
``tb_besm6_service_fabric``.

Source checks always run.  The Icarus testbench covers:

* guest/supervisor *77 MMIO writes and reads of the timer compare and UART
  baud CSRs through the dispatcher, ``besm6_guest_mmio`` and
  ``besm6_periph_bridge``; the values are re-read through the external
  ``sys_*`` master;
* an unmapped guest MMIO address (``0xFF0F00``) traps;
* an external DMA write/read of SRAM while the hosted wrapper is idle, with
  exactly one completion for a held request;
* cold boot with an external DMA request held from reset: the boot copy keeps
  exclusive ownership (21 writes, no DMA completion), then the DMA request
  completes exactly once after boot;
* direct arbiter checks for wrapper priority over DMA, no duplicate
  completion, explicit owner reporting and the age-based starvation escape.

All subprocess calls have explicit timeouts and the tests skip cleanly when
Icarus is not installed.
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

TOP = RTL / "besm6_soc_complete_top.sv"
WRAPPER = RTL / "besm6_xc_wrapper.sv"
ARBITER = RTL / "besm6_service_arbiter.sv"
GUEST_MMIO = RTL / "besm6_guest_mmio.sv"
TB_TOP = TB / "tb_besm6_service_fabric.sv"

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
    RTL / "besm6_boot_copy.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_irq_ctrl.sv",
    RTL / "besm6_supervisor.sv",
    RTL / "besm6_mmu.sv",
    RTL / "besm6_math.sv",
    RTL / "besm6_print.sv",
    RTL / "besm6_media.sv",
    RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
    RTL / "besm6_periph_bridge.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_timer.sv",
    ARBITER,
    GUEST_MMIO,
    TOP,
    TB / "besm6_media_mem_sim.sv",
    TB_TOP,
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


class ServiceFabricSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        for path in (TOP, WRAPPER, ARBITER, GUEST_MMIO, TB_TOP):
            if not path.is_file():
                raise AssertionError(f"missing {path}")
        cls.top = TOP.read_text(encoding="utf-8")
        cls.top += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "soc").glob("*.svh"))
        )
        cls.wrapper = WRAPPER.read_text(encoding="utf-8")
        cls.wrapper += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "services").glob("besm6_xc_*.svh"))
        )
        cls.arbiter = ARBITER.read_text(encoding="utf-8")
        cls.mmio = GUEST_MMIO.read_text(encoding="utf-8")
        cls.tb = TB_TOP.read_text(encoding="utf-8")

    def test_wrapper_77_mmio_abi(self):
        self.assertIn("*77 guest/supervisor MMIO ABI", self.wrapper)
        for token in (
            "MMIO_SET_ADDR : latched_addr <= A[23:0]",
            "MMIO_WRITE    : bridge write latched_addr, data = A[47:0]",
            "MMIO_READ     : bridge read latched_addr, A[47:0] = rdata",
            "mmio_req_o",
            "mmio_write_o",
            "mmio_addr_o",
            "mmio_ready_i",
            "mmio_error_i",
        ):
            self.assertIn(token, self.wrapper, f"wrapper missing {token}")
        # The 24-bit address is latched from A, never invented by a CPU load.
        self.assertIn("mmio_addr_q <= a_q[23:0]", self.wrapper)
        # A bridge error is a trap, not a successful completion.
        self.assertIn("if (mmio_error_i)", self.wrapper)
        self.assertIn("d_trap_q  <= 1'b1", self.wrapper)

    def test_top_exposes_service_fabric(self):
        self.assertIn("besm6_service_arbiter u_service_arb", self.top)
        self.assertIn("besm6_guest_mmio u_guest_mmio", self.top)
        self.assertIn(".m_boot_req_i(copy_service_req)", self.top)
        self.assertIn(".m_wrap_req_i(xc_mem_req)", self.top)
        self.assertIn(".m_ext_req_i(ext_service_req)", self.top)
        self.assertIn(".guest_req_i(xc_mmio_req)", self.top)
        self.assertIn(".br_addr_o(bridge_addr)", self.top)
        for port in (
            "ext_service_req",
            "ext_service_write",
            "ext_service_addr",
            "ext_service_wdata",
            "ext_service_be",
            "ext_service_size",
            "ext_service_ready_o",
            "ext_service_rdata_o",
            "ext_service_error_o",
            "ext_service_owner_o",
            "ext_service_busy_o",
            "ext_service_grant_o",
        ):
            self.assertRegex(self.top, rf"\b{port}\b")
        # Guest MMIO still uses the historical sys_* external port names.
        for wiring in (
            ".req_i(sys_req_i)",
            ".addr_i(sys_addr_i)",
            ".ready_o(sys_ready_o)",
        ):
            self.assertIn(wiring, self.top)

    def test_service_arbiter_policy_and_protocol(self):
        for token in (
            "boot_active_i == 1",
            "Starvation escape",
            "STARVE_LIMIT",
            "ext_age_q >= STARVE_LIMIT",
            "never accepted twice",
            "no duplicate completion",
            "owner_o",
            "grant_o",
            "blocked_o",
            "m_boot_req_i",
            "m_wrap_req_i",
            "m_ext_req_i",
        ):
            self.assertIn(token, self.arbiter, f"arbiter missing {token}")
        self.assertIn("module besm6_service_arbiter", self.arbiter)
        self.assertIn("ARB_IDLE", self.arbiter)
        self.assertIn("ARB_ACTIVE", self.arbiter)

    def test_guest_mmio_bridge_arbiter(self):
        for token in (
            "module besm6_guest_mmio",
            "guest_req_i",
            "guest_ready_o",
            "guest_error_o",
            "br_req_o",
            "br_ready_i",
            "GUEST_STARVE_LIMIT",
            "one outstanding",
        ):
            self.assertIn(token, self.mmio, f"guest mmio missing {token}")

    def test_testbench_covers_acceptance(self):
        for text in (
            "guest MMIO",
            "timer",
            "UART",
            "unmapped",
            "external DMA",
            "cold boot",
            "starvation escape",
            "one completion",
            "TB_BESM6_SERVICE_FABRIC PASS",
        ):
            self.assertIn(text.lower(), self.tb.lower(),
                          f"testbench does not mention {text}")

    def test_no_simulation_tasks_in_rtl(self):
        for name, text in (
            ("top", self.top),
            ("wrapper", self.wrapper),
            ("arbiter", self.arbiter),
            ("guest_mmio", self.mmio),
        ):
            for token in ("$display", "$write", "$readmemh", "$value$plusargs",
                          "$fopen", "$fwrite"):
                self.assertNotIn(token, text, f"{name} contains {token}")
            self.assertNotIn("initial begin", text, f"{name} has initial begin")
            self.assertNotIn("always #", text, f"{name} has always #")
            self.assertIsNone(re.search(r"\$[A-Za-z_]", text),
                              f"{name} contains a system task/function")


class ServiceFabricIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_service_fabric_"))
        cls.out = cls.tmp / "tb_besm6_service_fabric.vvp"
        cls.compile_rc = None
        cls.compile_log = "no simulator"
        if cls.sim is not None:
            iverilog, _ = cls.sim
            cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_service_fabric",
                   "-I", str(RTL), "-o", str(cls.out),
                   *map(str, SOURCES)]
            compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                      text=True, timeout=300)
            cls.compile_rc = compiled.returncode
            cls.compile_log = compiled.stdout + compiled.stderr

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_elaboration(self):
        self._require_sim()
        self.assertEqual(self.compile_rc, 0, self.compile_log)

    def test_service_fabric_scenarios(self):
        self._require_sim()
        self.assertEqual(self.compile_rc, 0, self.compile_log)
        _, vvp = self.sim
        run = subprocess.run(
            [str(vvp), str(self.out)],
            cwd=ROOT, capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        out = run.stdout + run.stderr
        for marker in (
            "SERVICE_FABRIC_GUEST",
            "SERVICE_FABRIC_TRAP trap=1",
            "SERVICE_FABRIC_DMA",
            "SERVICE_FABRIC_BOOT",
            "TB_BESM6_SERVICE_FABRIC PASS",
        ):
            self.assertIn(marker, out, out)
        for bad in ("SERVICE_FABRIC_FAIL", "TB_BESM6_SERVICE_FABRIC FAIL",
                    "timeout"):
            self.assertNotIn(bad, out, out)


if __name__ == "__main__":
    unittest.main()
