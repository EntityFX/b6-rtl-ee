"""One unified SoC top combining all four proven slices.

The new DUT is ``besm6_soc_complete_top``.  It contains the MMU address path
(fetch/data page tables plus registered fault response), the cold-boot ROM
copy sequencer, the hosted print/math/media wrapper, the IRQ controller and
supervisor, and the UART/timer/peripheral bridge with an exposed ``sys_*``
24-bit CSR master.

Source checks always run.  The directed Icarus testbench runs four scenarios:

* cold boot copies all 21 bootstrap words and the first SRAM fetch is
  ``1A7FFB038602`` with the overlay off;
* ``hello.mem`` through the hosted wrapper emits ``2D 42 FE`` and halts;
* the MMU maps page 0 identity and remaps data pages for a load/store;
* a real-timer compare programmed over ``sys_*`` produces exactly one CPU IRQ
  acknowledge at vector ``0x141``.

No existing RTL, test, documentation or fixture file is modified.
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
FIXTURES = TB / "fixtures"

TOP = RTL / "besm6_soc_complete_top.sv"
TB_TOP = TB / "tb_besm6_soc_complete.sv"
HELLO = FIXTURES / "hello.mem"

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
    RTL / "besm6_mmu_paged.sv",
    RTL / "besm6_math.sv",
    RTL / "besm6_print.sv",
    RTL / "besm6_media.sv",
    RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
    RTL / "besm6_periph_bridge.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_timer.sv",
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


class CompleteSocSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not TOP.is_file():
            raise AssertionError(f"missing {TOP}")
        if not TB_TOP.is_file():
            raise AssertionError(f"missing {TB_TOP}")
        cls.top = TOP.read_text(encoding="utf-8")
        # Large generate/always sections are split into include fragments; the
        # source contract covers the owner plus every soc/ fragment.
        cls.top += "\n" + "\n".join(
            path.read_text(encoding="utf-8")
            for path in sorted((RTL / "soc").glob("*.svh"))
        )
        cls.tb = TB_TOP.read_text(encoding="utf-8")

    def test_all_four_subsystems_are_instantiated(self):
        # The SoC top is additively parameterized for the 32K/64K/128K memory
        # profiles, so the declaration may carry a #( ... ) parameter list.
        self.assertRegex(self.top,
                         r"module\s+besm6_soc_complete_top\s*(#\s*\(|\()")
        for block in (
            "besm6_cpu_top u_cpu",
            "besm6_bus u_bus",
            "besm6_mem_controller #(.ADDR_W(PHYS_ADDR_W)) u_mc",
            "besm6_mmu #(.PADDR_W(PHYS_ADDR_W)) u_mmu_fetch",
            "besm6_mmu #(.PADDR_W(PHYS_ADDR_W)) u_mmu_data",
            "besm6_boot_rom u_boot",
            "besm6_boot_copy u_copy",
            "besm6_xc_wrapper #(",
            "besm6_irq_ctrl u_irq",
            "besm6_supervisor u_sup",
            "besm6_periph_bridge u_bridge",
            "besm6_uart u_uart",
            "besm6_timer #(.COUNT_W(48)) u_timer",
        ):
            self.assertIn(block, self.top, f"missing {block}")
        self.assertIn(") u_xc (", self.top)
        # The slice tops are not nested; the unified top owns the wiring.
        for slice_top in ("besm6_soc_top u_", "besm6_soc_mmu_top u_",
                          "besm6_soc_boot_top u_", "besm6_soc_full_top u_",
                          "besm6_soc_periph_top u_"):
            self.assertNotIn(slice_top, self.top)

    def test_mmu_in_address_path_with_registered_fault_response(self):
        self.assertIn(".vaddr_i(cpu_fetch_addr)", self.top)
        self.assertIn(".access_i(AK_FETCH)", self.top)
        self.assertIn(".vaddr_i(cpu_mem_addr)", self.top)
        self.assertIn(".access_i(cpu_mem_write ? AK_WRITE : AK_READ)",
                      self.top)
        self.assertIn(".fetch_addr_i({9'd0, fetch_mmu_paddr})", self.top)
        self.assertIn(".data_addr_i({9'd0, data_mmu_paddr})", self.top)
        # Faulted requests are answered locally by the registered response.
        self.assertIn("fetch_fault_seen_q | bus_fetch_ready", self.top)
        self.assertIn("data_fault_seen_q | bus_data_ready", self.top)
        self.assertIn("fetch_fault_seen_q | bus_fetch_error", self.top)
        self.assertIn("data_fault_seen_q | bus_data_error", self.top)
        self.assertIn("~fetch_fault_now", self.top)
        self.assertIn("~data_fault_now", self.top)
        self.assertIn("~fetch_fault_seen_q", self.top)
        self.assertIn("~data_fault_seen_q", self.top)
        self.assertIn("always_ff @(posedge clk or posedge rst)", self.top)

    def test_boot_sequence_and_service_ownership(self):
        self.assertIn("besm6_boot_rom u_boot_fetch_view", self.top)
        self.assertIn(".ov_addr_i(cpu_fetch_addr)", self.top)
        self.assertIn("boot_overlay_en_o && boot_fetch_ov_hit", self.top)
        self.assertIn("simultaneous fetch and operand requests", self.tb)
        self.assertIn("boot_active        = boot_enable_i && !boot_done_q",
                      self.top)
        self.assertIn("boot_overlay_en_o  = boot_enable_i ? ~boot_done_q : 1'b0",
                      self.top)
        self.assertIn("boot_done_o        = boot_enable_i ? boot_done_q : 1'b1",
                      self.top)
        self.assertIn("service_boot_mode_o = boot_active", self.top)
        for mux in ("service_req   = boot_active ? copy_service_req   : xc_mem_req",
                    "service_write = boot_active ? copy_service_write : xc_mem_write",
                    "service_addr  = boot_active ? copy_service_addr  : {9'd0, xc_mem_addr}",
                    "service_wdata = boot_active ? copy_service_wdata : xc_mem_wdata"):
            self.assertIn(mux, self.top)
        self.assertIn("ST_PULSE", self.top)
        self.assertIn("drain_q == 2'd3", self.top)
        # No external DMA/service port post-boot: wrapper owns service memory.
        self.assertNotIn("ext_service_req_i", self.top)
        self.assertIn("external DMA engine is future work", self.top)

    def test_irq_timer_bridge_chain(self):
        self.assertIn(".irq_src_i({7'd0, timer_irq})", self.top)
        self.assertIn(".irq_src_i({7'd0, bridge_irq})", self.top)
        self.assertIn(".irq_vector_base_i(bridge_irq_vector)", self.top)
        self.assertIn(".irq_mask_i(irq_mask_i)", self.top)
        self.assertIn(".irq_ack_i(irq_ack_o)", self.top)
        for port in ("irq_ack_o", "irq_pending_o", "irq_index_o",
                     "irq_valid_o", "irq_vector_o", "irq_supervisor_o",
                     "irq_return_k_o", "irq_return_h_o"):
            self.assertRegex(self.top, rf"\b{port}\b")
        for status in ("sup_profile_hosted_o", "sup_privileged_o",
                       "sup_saved_privileged_o", "sup_xc_vector_valid_o",
                       "sup_xc_vector_o", "sup_service_select_o",
                       "sup_xc_trap_o", "sup_fault_count_o",
                       "sup_fault_overflow_o", "sup_fault_last_code_o"):
            self.assertRegex(self.top, rf"\b{status}\b")

    def test_native_profile_controls_are_exposed_with_hosted_defaults(self):
        # The official complete top carries the profile/bitmap controls with
        # hosted/all-present defaults.  The observational supervisor and the
        # hosted wrapper must both receive the same policy inputs.
        self.assertIn("input  logic        sup_profile_hosted_i = 1'b1",
                      self.top)
        self.assertIn("input  logic [79:0] sup_service_present_i = "
                      "{80{1'b1}}", self.top)
        self.assertIn("input  logic        profile_hosted_i = 1'b1", self.top)
        self.assertIn("input  logic [79:0] service_present_i = {80{1'b1}}",
                      self.top)
        self.assertIn(".profile_hosted_i(sup_profile_hosted_i)", self.top)
        self.assertIn(".service_present_i(sup_service_present_i)", self.top)
        self.assertIn(".profile_hosted_i(profile_hosted_i)", self.top)
        self.assertIn(".service_present_i(service_present_i)", self.top)
        self.assertIn("input  logic        mmu_bypass_i = 1'b1", self.top)

    def test_system_bus_csr_master_and_future_guest_mmio(self):
        self.assertIn("input  logic [23:0] sys_addr_i", self.top)
        self.assertIn("input  logic [47:0] sys_wdata_i", self.top)
        self.assertIn(".req_i(sys_req_i)", self.top)
        self.assertIn(".addr_i(sys_addr_i)", self.top)
        self.assertIn(".ready_o(sys_ready_o)", self.top)
        self.assertIn("guest MMIO", self.top)
        self.assertIn("future work", self.top)
        self.assertIn("0xFF0100", self.top)
        self.assertIn("0xFF0C00", self.top)

    def test_hosted_wrapper_boundary(self):
        for connection in (
            ".req_i(xc_req)",
            ".opcode_i(xc_opcode)",
            ".ea_i(xc_ea)",
            ".m14_i(xc_m14)",
            ".a_i(xc_a)",
            ".r_i(xc_r)",
            ".done_o(xc_done)",
            ".a_o(xc_a_result)",
            ".r_o(xc_r_result)",
            ".halt_o(xc_halt)",
            ".trap_o(xc_trap)",
            ".unsupported_o(xc_unsupported)",
            ".xc_a_i(xc_a_result)",
            ".xc_r_i(xc_r_result)",
            ".xc_vector_i(xc_vector)",
        ):
            self.assertIn(connection, self.top)
        self.assertIn(".xc_supervisor_i(1'b0)", self.top)
        self.assertIn(".mem_req_o(xc_mem_req)", self.top)
        self.assertIn(".mem_ready_i(xc_mem_ready)", self.top)
        self.assertIn(".char_o(char_o)", self.top)
        self.assertIn(".print_deferred_i(print_deferred_i)", self.top)
        self.assertIn(".print_finish_now_i(print_finish_now_i)", self.top)
        self.assertIn(".media_mem_rd_req_o(media_mem_rd_req_o)", self.top)
        self.assertIn(".media_mem_wr_req_o(media_mem_wr_req_o)", self.top)

    def test_no_simulation_tasks_or_processes_in_rtl(self):
        for token in ("$display", "$write", "$readmemh", "$value$plusargs",
                      "$fopen", "$fwrite"):
            self.assertNotIn(token, self.top, f"RTL contains {token}")
        self.assertNotIn("initial begin", self.top)
        self.assertNotIn("always #", self.top)
        self.assertIsNone(re.search(r"\$[A-Za-z_]", self.top),
                          "RTL contains a system task/function")

    def test_testbench_covers_acceptance(self):
        for text in ("cold boot", "hello.mem", "2D 42 FE", "MMU",
                     "0x141", "timer", "sys_*", "service_boot_mode_o",
                     "TB_BESM6_SOC_COMPLETE PASS"):
            self.assertIn(text.lower(), self.tb.lower(),
                          f"testbench does not mention {text}")


class CompleteSocIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_soc_complete_"))
        cls.out = cls.tmp / "tb_besm6_soc_complete.vvp"
        cls.compile_rc = None
        cls.compile_log = "no simulator"
        if cls.sim is not None:
            iverilog, _ = cls.sim
            cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_soc_complete",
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

    def test_all_four_subsystems_in_one_top(self):
        self._require_sim()
        self.assertEqual(self.compile_rc, 0, self.compile_log)
        _, vvp = self.sim
        run = subprocess.run(
            [str(vvp), str(self.out), f"+MEM={HELLO}"],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        out = run.stdout + run.stderr
        for marker in (
            "COMPLETE_BOOT done=1 K=2010 H=0 writes=21 overlay=0",
            "COMPLETE_BOOT_FETCH addr=2010 data=1a7ffb038602 overlay=0",
            "COMPLETE_HELLO chars=3 2d 42 fe K=1001 H=1 retired=2",
            "COMPLETE_MMU A=112233445566 MEM[C00]=112233445566 active=1 fault=0",
            "COMPLETE_IRQ ack=1 vector=141 K=501 ret=1000 sup=1",
            "TB_BESM6_SOC_COMPLETE PASS",
        ):
            self.assertIn(marker, out, out)
        for bad in ("TB_BESM6_SOC_COMPLETE FAIL", "COMPLETE_FAIL",
                    "timeout"):
            self.assertNotIn(bad, out, out)


if __name__ == "__main__":
    unittest.main()
