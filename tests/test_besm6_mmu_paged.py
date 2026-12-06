"""Source contract and Icarus test for the standalone paged MMU.

The source checks always run.  Simulation is skipped when Icarus is absent.

``besm6_mmu_paged_tb`` instantiates the same self-checking sequence three times
with 32/64/128 physical pages (15/16/17-bit paddr), covering reset, direct
compatibility, PTE CSR, translation/remap, fault causes, referenced/modified,
protection, supervisor pages, RZ/RP import, ROM write protection and soft
clear.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

MMU = RTL / "besm6_mmu_paged.sv"
TB_TOP = TB / "besm6_mmu_paged_tb.sv"
FILELIST = ROOT / "synth" / "paging" / "besm6_paging.f"


def find_iverilog() -> tuple[Path, Path] | None:
    """Return (iverilog, vvp) from PATH, IVERILOG_BIN or a local copy."""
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


class MmuPagedSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(MMU.is_file(), f"missing {MMU}")
        self.assertTrue(TB_TOP.is_file(), f"missing {TB_TOP}")
        self.assertTrue(FILELIST.is_file(), f"missing {FILELIST}")
        self.source = MMU.read_text(encoding="utf-8")

    def test_parameters_and_module(self):
        self.assertRegex(self.source, r"module\s+besm6_mmu_paged\b")
        for token in (
            "parameter int PAGE_SIZE   = 1024",
            "parameter int VIRT_PAGES  = 32",
            "parameter int PHYS_PAGES  = 32",
            "parameter int PHYS_ADDR_W = 15",
        ):
            self.assertIn(token, self.source)

    def test_interface_and_compatibility_default(self):
        for port in (
            "vaddr_i", "fetch_i", "write_i", "supervisor_i",
            "assignment_blocked_i", "protection_blocked_i",
            "paddr_o", "fault_o", "fault_cause_o", "fault_addr_o",
            "pte_we_i", "pte_index_i", "pte_wdata_i", "pte_rdata_o",
            "rp_we_i", "rp_group_i", "rp_wdata_i",
            "rz_we_i", "rz_group_i", "rz_wdata_i",
        ):
            self.assertIn(port, self.source)
        self.assertIn("assignment_blocked_i = 1'b1", self.source)

    def test_fault_causes_and_pte_fields(self):
        for cause in (
            "FC_NOT_PRESENT", "FC_PROTECTION", "FC_SUPERVISOR",
            "FC_ROM_WRITE",
        ):
            self.assertIn(cause, self.source)
        for field in ("P_R", "P_W", "P_X", "P_SUP", "P_REF",
                      "P_MOD", "P_PRESENT"):
            self.assertIn(field, self.source)

    def test_filelist_lists_paged_mmu(self):
        filelist = FILELIST.read_text(encoding="utf-8")
        self.assertIn("besm6_mmu_paged.sv", filelist)

    def test_no_simulation_tasks_in_rtl(self):
        for token in ("$readmemh", "$value$plusargs", "$display", "$fopen"):
            self.assertNotIn(token, self.source)


class MmuPagedIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_directed_paged_vectors(self):
        iverilog, vvp = self._require_sim()
        tmp = Path(tempfile.mkdtemp(prefix="besm6_mmu_paged_"))
        out = tmp / "tb_besm6_mmu_paged.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_mmu_paged",
             "-I", str(RTL), "-o", str(out), str(MMU), str(TB_TOP)],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=180)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_MMU_PAGED PASS", run.stdout, run.stdout)
        self.assertNotIn("TB_BESM6_MMU_PAGED FAIL", run.stdout, run.stdout)
        self.assertNotIn("FAIL ", run.stdout, run.stdout)
        for pages in (32, 64, 128):
            self.assertIn(f"CFG {pages} PASS", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
