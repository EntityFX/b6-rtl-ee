"""Source contract, pure-Python golden model and Icarus test for besm6_mmu_rp.

``besm6_mmu_rp`` is the *real* BESM-6 memory mapper: the РП page registers and
the РЗ protection register, not the generic R/W/X paged MMU.  The rules come
from ``docs/Memory_Mapping.md`` and ``docs/Peripherals.md`` (instruction 002).

The golden model below is an independent second implementation of the same
document: it unpacks РП/РЗ and reproduces the fetch/data asymmetry, the БлП /
БлЗ overrides, the ТО-8 exemption and the bit-16 tag.  It is unit-tested
against the document's worked examples and is also used to generate random
``write_reg``/``xcheck`` calls for the Icarus testbench (``mmu_rp_vectors.svh``).

Simulation is skipped when Icarus is absent.
"""
from __future__ import annotations

import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot

RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

MMU = RTL / "besm6_mmu_rp.sv"
TB_TOP = TB / "besm6_mmu_rp_tb.sv"
DOC = ROOT / "docs" / "mmu-rp.md"

FK_NONE = 0
FK_INSN_PROT = 1
FK_OPRND_PROT = 2


# ---------------------------------------------------------------------------
# Pure-Python golden model
# ---------------------------------------------------------------------------
def pack_rp(p0: int, p1: int, p2: int, p3: int) -> int:
    """Pack four 10-bit page numbers the way ``рег 020+i`` expects.

    Low five bits of descriptor j sit at accumulator bits 5j+1..5j+5 (0-based
    reg bits 5j..5j+4); its bits 6..10 scatter at reg bits 28+j, 32+j, 36+j,
    40+j, 44+j.  The high-bit positions depend on j only, never on the group.
    """
    value = 0
    for j, page in enumerate((p0, p1, p2, p3)):
        value |= (page & 0x1F) << (5 * j)
        for bit in range(5, 10):
            value |= ((page >> bit) & 1) << (28 + (bit - 5) * 4 + j)
    return value & ((1 << 48) - 1)


def pack_rz(bits: int) -> int:
    """Place an 8-bit protection byte at accumulator bits 21..28."""
    return (bits & 0xFF) << 20


def unpack_rp(data: int) -> list[int]:
    pages = []
    for j in range(4):
        page = (data >> (5 * j)) & 0x1F
        for bit in range(5, 10):
            page |= ((data >> (28 + (bit - 5) * 4 + j)) & 1) << bit
        pages.append(page & 0x3FF)
    return pages


class GoldenMmuRp:
    """Golden BESM-6 РП/РЗ MMU, mirroring the semantics in Memory_Mapping.md."""

    def __init__(self, paddr_w: int = 17) -> None:
        if paddr_w < 11:
            raise ValueError("paddr_w must be at least 11")
        self.paddr_w = paddr_w
        self.ppn_w = paddr_w - 10
        self.tlb = [0] * 32       # 10-bit physical page numbers
        self.rz = [0] * 32        # one closed-to-data bit per virtual page

    def write_reg(self, sel: int, data: int) -> None:
        if 0o20 <= sel <= 0o27:
            group = sel - 0o20
            self.tlb[4 * group : 4 * group + 4] = unpack_rp(data)
        elif 0o30 <= sel <= 0o33:
            group = sel - 0o30
            for k in range(8):
                self.rz[8 * group + k] = (data >> (20 + k)) & 1
        # Any other selector is not a decoded РП/РЗ register.

    def translate(
        self,
        va: int,
        is_fetch: bool,
        is_write: bool,
        supervisor: bool,
        mmap_disable: bool,
        prot_disable: bool,
        phys_in: bool = False,
    ) -> dict[str, int]:
        va &= 0x7FFF
        vpn = (va >> 10) & 0x1F
        offset = va & 0x3FF

        data_mapped = (not mmap_disable) and (not phys_in)
        mapped = ((not supervisor) and (not phys_in)) if is_fetch else data_mapped

        ppn_full = self.tlb[vpn]
        ppn = ppn_full & ((1 << self.ppn_w) - 1)
        paddr_phys = 0 if mapped else 1
        paddr = ((ppn << 10) | offset) if mapped else va

        fault = 0
        kind = FK_NONE
        if is_fetch:
            # Supervisor fetch is physical and unchecked; user fetch faults iff
            # the effective (physical-width-masked) РП entry is zero.
            if (not supervisor) and (not phys_in) and ppn == 0:
                fault = 1
                kind = FK_INSN_PROT
                paddr = 0
        else:
            # РЗ protects data unless БлЗ, and applies to the supervisor too.
            exempt = supervisor and mmap_disable and (va < 0o10)
            if (not prot_disable) and (not exempt) and self.rz[vpn]:
                fault = 1
                kind = FK_OPRND_PROT
                paddr = 0

        return {
            "paddr": paddr & ((1 << self.paddr_w) - 1),
            "paddr_phys": paddr_phys,
            "fault": fault,
            "fault_kind": kind,
            "fault_page": vpn,
        }


def gen_vectors(seed: int = 20241208) -> str:
    """Generate random ``write_reg``/``xcheck`` calls for the 17-bit DUT."""
    rng = random.Random(seed)
    model = GoldenMmuRp(17)
    body: list[str] = []
    for scenario in range(3):
        pages = [rng.randrange(1 << 10) for _ in range(32)]
        for group in range(8):
            data = pack_rp(*pages[4 * group : 4 * group + 4])
            sel = 0o20 + group
            body.append(f"      write_reg(6'o{sel:o}, 48'h{data:012x});")
            model.write_reg(sel, data)

        rz_bits = [rng.randrange(2) for _ in range(32)]
        for group in range(4):
            byte = sum(rz_bits[8 * group + k] << k for k in range(8))
            data = pack_rz(byte)
            sel = 0o30 + group
            body.append(f"      write_reg(6'o{sel:o}, 48'h{data:012x});")
            model.write_reg(sel, data)

        for n in range(60):
            va = rng.randrange(1 << 15)
            is_fetch = rng.randrange(2)
            is_write = 0 if is_fetch else rng.randrange(2)
            supervisor = rng.randrange(2)
            mmap_disable = rng.randrange(2)
            prot_disable = rng.randrange(2)
            phys_in = 1 if rng.randrange(8) == 0 else 0
            r = model.translate(
                va, bool(is_fetch), bool(is_write), bool(supervisor),
                bool(mmap_disable), bool(prot_disable), bool(phys_in),
            )
            body.append(
                f'      xcheck("vec{scenario}_{n}", 15\'h{va:04x}, '
                f"1'b{is_fetch}, 1'b{is_write}, 1'b{supervisor}, "
                f"1'b{mmap_disable}, 1'b{prot_disable}, 1'b{phys_in}, "
                f"1'b{r['fault']}, 2'd{r['fault_kind']}, "
                f"17'h{r['paddr']:05x}, 1'b{r['paddr_phys']});"
            )

    lines = [
        "// Auto-generated by tests/test_besm6_mmu_rp.py from GoldenMmuRp.",
        "task automatic run_golden_vectors;",
        "  begin",
        *body,
        "  end",
        "endtask",
    ]
    return "\n".join(lines) + "\n"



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
        Path("C:/tools/b6-toolchain/iverilog-portable/app/bin"),
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


# ---------------------------------------------------------------------------
# Source contract
# ---------------------------------------------------------------------------
class MmuRpSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(MMU.is_file(), f"missing {MMU}")
        self.assertTrue(TB_TOP.is_file(), f"missing {TB_TOP}")
        self.source = MMU.read_text(encoding="utf-8")

    def test_module_and_parameter(self):
        self.assertRegex(self.source, r"module\s+besm6_mmu_rp\b")
        self.assertIn("parameter int PADDR_W = 17", self.source)

    def test_interface(self):
        for port in (
            "clk", "rst", "clear",
            "reg_we", "reg_sel", "reg_data",
            "vaddr", "is_fetch", "is_write", "supervisor",
            "mmap_disable", "prot_disable", "phys_in",
            "paddr", "paddr_phys", "fault", "fault_kind", "fault_page",
        ):
            self.assertIn(port, self.source)

    def test_write_only_programming_port(self):
        # РП and РЗ are write-only on the real machine: no read data output.
        self.assertNotIn("reg_rdata", self.source)
        self.assertNotIn("reg_data_o", self.source)

    def test_real_packing_not_generic_pte(self):
        # РП uses the scattered accumulator layout, РЗ uses bits 21..28.
        self.assertIn("PPN_STORE_W = 10", self.source)
        self.assertIn("reg_data[28 + j]", self.source)
        self.assertIn("reg_data[44 + j]", self.source)
        self.assertIn("reg_data[20 +: 8]", self.source)

    def test_fault_kinds(self):
        self.assertIn("FK_INSN_PROT", self.source)
        self.assertIn("FK_OPRND_PROT", self.source)

    def test_no_simulation_tasks_in_rtl(self):
        for token in ("$readmemh", "$value$plusargs", "$display", "$fopen"):
            self.assertNotIn(token, self.source)

    def test_doc_exists(self):
        self.assertTrue(DOC.is_file(), f"missing {DOC}")
        text = DOC.read_text(encoding="utf-8")
        for token in ("IF1", "EX1", "002", "ГРП", "БРЗ", "БРС", "БлП", "БлЗ"):
            self.assertIn(token, text)


# ---------------------------------------------------------------------------
# Golden model unit tests (run even without Icarus)
# ---------------------------------------------------------------------------
class MmuRpGoldenTests(unittest.TestCase):
    def test_pack_rp_worked_example(self):
        # "Map virtual page 1 to physical page 3": the document's accumulator
        # value is 0140 octal (3 in descriptor 1's low five bits).
        self.assertEqual(pack_rp(0, 3, 0, 0), 0o140)

    def test_pack_rp_scatter_positions(self):
        self.assertEqual(pack_rp(0x001, 0, 0, 0), 1 << 0)
        self.assertEqual(pack_rp(0x020, 0, 0, 0), 1 << 28)
        self.assertEqual(pack_rp(0, 0x020, 0, 0), 1 << 29)
        self.assertEqual(pack_rp(0, 0, 0x020, 0), 1 << 30)
        self.assertEqual(pack_rp(0, 0, 0, 0x020), 1 << 31)
        self.assertEqual(pack_rp(0, 0, 0, 0x200), 1 << 47)
        self.assertEqual(pack_rp(0x3FF, 0, 0, 0),
                         0x1F | (1 << 28) | (1 << 32) |
                         (1 << 36) | (1 << 40) | (1 << 44))

    def test_pack_rz_worked_example(self):
        # Close virtual page 1: accumulator bit 22, value 010000000 octal.
        self.assertEqual(pack_rz(0b0000_0010), 0o10000000)
        self.assertEqual(pack_rz(0xFF), 0xFF << 20)

    def test_map_page1_to_page3(self):
        m = GoldenMmuRp(17)
        m.write_reg(0o20, pack_rp(0, 3, 0, 0))
        fetch = m.translate(0o2000, True, False, False, False, False)
        self.assertEqual(fetch["fault"], 0)
        self.assertEqual(fetch["paddr"], 3 * 1024)
        self.assertEqual(fetch["paddr_phys"], 0)
        read = m.translate(0o2022, False, False, False, False, False)
        self.assertEqual(read["paddr"], 3 * 1024 + 0o22)
        # Supervisor fetch ignores the mapping.
        sup = m.translate(0o2000, True, False, True, False, False)
        self.assertEqual(sup["paddr"], 0o2000)
        self.assertEqual(sup["paddr_phys"], 1)

    def test_close_page1_reports_page1(self):
        m = GoldenMmuRp(17)
        m.write_reg(0o20, pack_rp(0, 3, 0, 0))
        m.write_reg(0o30, pack_rz(0b0000_0010))
        r = m.translate(0o2000, False, False, False, False, False)
        self.assertEqual(r["fault"], 1)
        self.assertEqual(r["fault_kind"], FK_OPRND_PROT)
        self.assertEqual(r["fault_page"], 1)
        # Fetch is unaffected by РЗ.
        f = m.translate(0o2000, True, False, False, False, False)
        self.assertEqual(f["fault"], 0)
        self.assertEqual(f["paddr"], 3 * 1024)
        # БлЗ opens it.
        b = m.translate(0o2000, False, False, False, False, True)
        self.assertEqual(b["fault"], 0)

    def test_open_all(self):
        m = GoldenMmuRp(17)
        m.write_reg(0o20, pack_rp(0, 3, 0, 0))
        for group in range(4):
            m.write_reg(0o30 + group, 0)
        self.assertEqual(m.translate(0o2000, False, False, False,
                                     False, False)["fault"], 0)

    def test_user_fetch_zero_entry(self):
        m = GoldenMmuRp(17)
        r = m.translate(0x0400, True, False, False, False, False)
        self.assertEqual(r["fault_kind"], FK_INSN_PROT)
        self.assertEqual(r["fault_page"], 1)
        # Data to the same zero entry is fine and aliases physical page 0.
        d = m.translate(0x0400, False, True, False, False, False)
        self.assertEqual(d["fault"], 0)
        self.assertEqual(d["paddr"], 0)

    def test_supervisor_data_still_checks_rz(self):
        m = GoldenMmuRp(17)
        m.write_reg(0o20, pack_rp(0, 3, 0, 0))
        m.write_reg(0o30, pack_rz(0b0000_0010))
        r = m.translate(0x0400, False, False, True, False, False)
        self.assertEqual(r["fault_kind"], FK_OPRND_PROT)
        r = m.translate(0x0400, False, False, True, False, True)
        self.assertEqual(r["fault"], 0)

    def test_blp_and_to8_exemption(self):
        m = GoldenMmuRp(17)
        m.write_reg(0o20, pack_rp(0, 3, 0, 0))
        # БлП makes data physical in either mode.
        for sup in (False, True):
            r = m.translate(0x0400, False, False, sup, True, False)
            self.assertEqual(r["paddr"], 0x0400)
            self.assertEqual(r["paddr_phys"], 1)
        # Close physical page 0; supervisor + БлП + addr < 010 is exempt.
        m.write_reg(0o30, pack_rz(0b0000_0001))
        self.assertEqual(
            m.translate(0x0005, False, False, True, True, False)["fault"], 0)
        self.assertEqual(
            m.translate(0x0010, False, False, True, True, False)["fault"], 1)
        # The exemption needs supervisor mode.
        self.assertEqual(
            m.translate(0x0005, False, False, False, True, False)["fault"], 1)

    def test_bit16_tag_bypasses_mapping(self):
        m = GoldenMmuRp(17)
        m.write_reg(0o20, pack_rp(0, 3, 0, 0))
        r = m.translate(0x0400, False, False, False, False, False, phys_in=True)
        self.assertEqual(r["paddr"], 0x0400)
        self.assertEqual(r["paddr_phys"], 1)

    def test_masked_zero_descriptor(self):
        # With PADDR_W=17 only 7 PPN bits exist; 0x080 masks to zero and is the
        # non-executable sentinel, while data aliases physical page 0.
        m = GoldenMmuRp(17)
        m.write_reg(0o20, pack_rp(0x080, 0, 0, 0))
        f = m.translate(0x0000, True, False, False, False, False)
        self.assertEqual(f["fault_kind"], FK_INSN_PROT)
        d = m.translate(0x0005, False, False, False, False, False)
        self.assertEqual(d["fault"], 0)
        self.assertEqual(d["paddr"], 0x0005)
        # With PADDR_W=20 all 10 bits are effective, so page 0x080 is valid.
        w = GoldenMmuRp(20)
        w.write_reg(0o20, pack_rp(0x080, 0, 0, 0))
        self.assertEqual(
            w.translate(0x0000, True, False, False, False, False)["fault"], 0)
        self.assertEqual(
            w.translate(0x0000, False, False, False, False, False)["paddr"],
            0x080 * 0x400)

    def test_high_ppn_bit10(self):
        m = GoldenMmuRp(20)
        # Group 3 covers pages 12..15; p1 = page 13.
        m.write_reg(0o23, pack_rp(0, 0x2A5, 0x3FF, 0))
        r = m.translate(13 * 0x400, False, False, False, False, False)
        self.assertEqual(r["paddr"], 0x2A5 * 0x400)
        r = m.translate(14 * 0x400 + 0x155, False, False, False, False, False)
        self.assertEqual(r["paddr"], 0x3FF * 0x400 + 0x155)

    def test_15_bit_truncation(self):
        m = GoldenMmuRp(17)
        m.write_reg(0o27, pack_rp(0, 0, 0, 0x7F))
        self.assertEqual(
            m.translate(0x7FFF, False, False, False, False, False)["paddr"],
            0x1FFFF)
        # Unmapped supervisor fetch stays in the low 32 K.
        self.assertEqual(
            m.translate(0x7FFF, True, False, True, False, False)["paddr"],
            0x7FFF)


# ---------------------------------------------------------------------------
# Icarus
# ---------------------------------------------------------------------------
class MmuRpIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def _compile(self, out: Path, extra: list[str] | None = None):
        iverilog, _ = self.sim
        cmd = [
            str(iverilog), "-g2012", "-s", "tb_besm6_mmu_rp",
            "-I", str(RTL), "-o", str(out),
            *(extra or []),
            str(MMU), str(TB_TOP),
        ]
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)

    def test_directed_without_vectors(self):
        self._require_sim()
        tmp = Path(tempfile.mkdtemp(prefix="besm6_mmu_rp_"))
        out = tmp / "tb.vvp"
        compiled = self._compile(out)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        run = subprocess.run([str(self.sim[1]), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=180)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_MMU_RP PASS", run.stdout, run.stdout)
        self.assertNotIn("FAIL", run.stdout, run.stdout)
        self.assertIn("CFG 17 PASS", run.stdout, run.stdout)
        self.assertIn("CFG 20 PASS", run.stdout, run.stdout)

    def test_golden_model_vectors(self):
        self._require_sim()
        tmp = Path(tempfile.mkdtemp(prefix="besm6_mmu_rp_vec_"))
        (tmp / "mmu_rp_vectors.svh").write_text(gen_vectors(), encoding="utf-8")
        out = tmp / "tb.vvp"
        compiled = self._compile(
            out, ["-DMMU_RP_VECTORS", "-I", str(tmp)])
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)
        run = subprocess.run([str(self.sim[1]), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=180)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_MMU_RP PASS", run.stdout, run.stdout)
        self.assertNotIn("FAIL", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
