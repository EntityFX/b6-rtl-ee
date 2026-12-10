"""Core-level directed tests for the real BESM-6 RP/RZ MMU.

The testbench ``sv/tb/besm6_core_pipe_mmu_tb.sv`` instantiates
``besm6_core_pipe`` with a flat 128K physical memory and builds one small
program per ``+SCENARIO``.  Mode/PSW seeding is synchronous with a retiring
instruction so the architectural "the new mode applies to the next fetch"
rule is exercised exactly.

Covered:
  1 supervisor fetch ignores RP; 002 020 writes RP; reset PSW/RUU;
  2 user fetch maps virtual page 1 -> physical page 3;
  3 user fetch from a zero RP entry -> insn_prot vector to physical 0500,
    SPSW_NEXT_RK set, fault page not written;
  4 data access to an RZ-closed page -> oprnd_prot, ГРП bit 20 + page 1;
  5 БлП override (data physical, no mapping);
  6 БлЗ override (mapping on, protection off);
  7 002 0237 reads ГРП (wired bits visible);
  8 user-mode 002 -> illegal-instruction trap (ГРП bit 13);
  9 insn_prot -> handler repairs RP, IJ reg=3 returns to the next half in
    user mode (trap entry/return + back-up semantics);
 10 a store to an RZ-closed page faults before it writes;
 11 trap -> handler reads ГРП, repairs RP, returns via M[033] IRET;
 12 same but copies M[033]->M[032] and returns via ERET;
 13 уиа 2(0)/3(0) copyin/copyout PSW toggle;
 14 PSW write/read via уи/счи M[021] (ATI/ITA index 017);
 20 0o351 GRP poll -> AAX -> U1A on the wired drum2-FREE bit;
 21 0o4074 GRP-cause dispatch: ANX/ATI -> M14 -> UJ 04124(M14), timer
    bit 39 selects 0o4135, imitation bit 29 selects 0o4147;
 22/23 supervisor VTM/UTM reg=0 PSW read-modify-write (0o2003 mask);
 24 VTM applies ApplyC (C# ModifiedInstructionAddress, SIMH top-of-
    instruction addr+M[MOD]); a WTC-armed C moves M1 to 0o703;
 25 IJ reg=3 returns through M[033] whenever RUU is supervisor, even
    when the saved SupervisorMode tag is Mathematical (OS 0o1272);
 26 back-to-back VTM -> V1M on the same index register (OS 0o1271/0o1273
    M12 hazard: the branch must see the just-published M12);
 27 supervisor STI 00033 restores IRET, not M11 (OS 0o1463);
 28 OS 0o1363: WTC-armed ApplyC makes VTM 0(17) copy C into M17, and the
    following V1M 01376(17) branches to the 0o1376 context-save path.
 30 OS 0o1272 software IRET: MTJ 027 writes the guest SPSW and IJ reg=3
    restores PSW БлПр (0o2000) from it, unblocking external interrupts.
 31 OS 0o1460 context restore writes SPSW with STI 00027; IJ must restore
    from that same architectural M[027].
 32 IJ restores from M[SPSW] unconditionally (no "saved valid" flag).
 33 supervisor ITS reads the full 5-bit register file (M33, not M13).
 34 supervisor MTJ (high register file) + E70 vector: the ordinary
    extracode must take 0o570 and retire, not wait in EX_REQ.
 35 high-register MTJ -> ITA: the younger read must wait for the older
    M16..M31 write to commit (stale-read hazard).
 36 operand-protection return: a right-half data fault returns IRET = K+1
    with SPSW.RIGHT_INSTR = H (the faulting half), matching SIMH
    STOP_OPERAND_PROT (the fault is raised after the PC advance).

The directed scenarios are skipped cleanly when Icarus is not installed.
"""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

sys.path.insert(0, str(TOOLS))

import rtl_sim  # noqa: E402


SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_fetch_fifo.sv",
    RTL / "besm6_pipe_if.sv",
    RTL / "besm6_pipe_hazard.sv",
    RTL / "besm6_core_pipe.sv",
    RTL / "besm6_mmu_rp.sv",
    TB / "besm6_core_pipe_mmu_tb.sv",
]

LINE = re.compile(r"MMU_PIPE DONE (.*)")


def field(line: str, name: str) -> str:
    m = re.search(rf"\b{name}=(\S+)", line)
    if not m:
        raise AssertionError(f"missing {name} in: {line}")
    return m.group(1)


class MmuPipeSourceTests(unittest.TestCase):
    def test_core_instantiates_real_mmu_and_parameter(self) -> None:
        core = (RTL / "besm6_core_pipe.sv").read_text(encoding="utf-8")
        self.assertIn("MMU_RP_ENABLE", core)
        self.assertIn('include "soc/besm6_mmu_rp.sv"', core)
        mmu = (ROOT / "sv" / "rtl" / "cpu" /
               "besm6_core_pipe_mmu.svh").read_text(encoding="utf-8")
        self.assertIn("besm6_mmu_rp #(.PADDR_W(17)) u_mmu_fetch", mmu)
        self.assertIn("besm6_mmu_rp #(.PADDR_W(17)) u_mmu_data", mmu)
        self.assertIn("is_fetch(1'b1)", mmu)
        self.assertIn("is_write(mmu_data_is_write)", mmu)
        self.assertIn("mmap_disable(psw_arch[0])", mmu)
        self.assertIn("prot_disable(psw_arch[1])", mmu)
        self.assertIn("15'o500", mmu)

    def test_filelist_and_wrapper_expose_the_mmu(self) -> None:
        filelist = (RTL / "besm6_rtl.f").read_text(encoding="utf-8")
        self.assertIn("soc/besm6_mmu_rp.sv", filelist)
        wrapper = (RTL / "besm6_cpu_top_pipe.sv").read_text(encoding="utf-8")
        for name in ("mmu_psw_o", "mmu_ruu_o", "mmu_grp_o", "mmu_eret_o",
                     "mmu_spsw_o", "mmu_fault_o"):
            self.assertIn(name, wrapper)

    def test_trap_protocol_bits(self) -> None:
        mmu = (ROOT / "sv" / "rtl" / "cpu" /
               "besm6_core_pipe_mmu.svh").read_text(encoding="utf-8")
        self.assertIn("48'h0000_0000_0000_2000", mmu)   # GRP_INSN_PROT (1-based bit 14)
        self.assertIn("48'h0000_0000_0008_0000", mmu)   # GRP_OPRND_PROT (bit 20)
        self.assertIn("({43'd0, trap_page_sel} << 4)", mmu)  # page in bits 4-8
        self.assertIn("48'h0000_0000_0000_1000", mmu)   # GRP_ILL_INSN (bit 13)
        self.assertIn("trap_next_h_sel", mmu)           # resume half
        self.assertIn("4'b0000, psw_arch[10], 1'b1, trap_next_h_sel", mmu)  # БлПр/NEXT_RK
        self.assertIn("15'h0403", mmu)  # force БлП|БлЗ|БлПр (0o2003)


class MmuPipeDirectedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = rtl_sim.locate_simulator()

    def _compile(self, out: Path) -> None:
        iverilog, _ = self.sim
        cmd = [
            str(iverilog), "-g2012", "-s", "besm6_core_pipe_mmu_tb",
            "-I", str(RTL), "-o", str(out), *map(str, SOURCES),
        ]
        compiled = subprocess.run(
            cmd, cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

    def _run(self, vvp: Path, out: Path, scenario: int,
             extra: tuple[str, ...] = ()) -> str:
        run = subprocess.run(
            [str(vvp), str(out), f"+SCENARIO={scenario}", *extra],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        for line in run.stdout.splitlines():
            if line.startswith("MMU_PIPE DONE "):
                return line
        self.fail(f"missing MMU_PIPE DONE for scenario {scenario}:\n{run.stdout}")

    def test_directed_mmu_scenarios(self) -> None:
        if self.sim is None:
            self.skipTest("iverilog/vvp not found; install Icarus")
        _, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_mmu_pipe_") as tmp:
            out = Path(tmp) / "besm6_core_pipe_mmu_tb.vvp"
            self._compile(out)

            # 1: supervisor fetch is physical even with RP programmed.
            d = self._run(vvp, out, 1)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m2"), 16), 0o1111, d)
            self.assertEqual(int(field(d, "kind")), 0, d)
            self.assertEqual(int(field(d, "sup")), 1, d)
            # Architectural reset image: БлП|БлЗ|ПоП|ПоК|БлПр, RUU=РежЭ.
            self.assertEqual(int(field(d, "psw"), 16), 0x040F, d)
            self.assertEqual(int(field(d, "ruu"), 16), 0o4, d)

            # 2: user fetch maps virtual 0o2000 -> physical 0o6000.
            d = self._run(vvp, out, 2)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m2"), 16), 0o2222, d)
            self.assertEqual(int(field(d, "m9"), 16), 0, d)
            self.assertEqual(int(field(d, "kind")), 0, d)
            self.assertEqual(int(field(d, "sup")), 0, d)

            # 3: user fetch from a zero RP entry -> insn_prot -> 0500.
            d = self._run(vvp, out, 3)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m7"), 16), 0xDEAD & 0x7FFF, d)
            self.assertEqual(int(field(d, "m9"), 16), 0, d)
            self.assertEqual(int(field(d, "kind")), 1, d)
            self.assertEqual(int(field(d, "page")), 2, d)
            self.assertEqual(int(field(d, "eret"), 8), 0o4000, d)
            grp = int(field(d, "grp"), 16)
            self.assertTrue(grp & (1 << 13), d)          # GRP_INSN_PROT
            self.assertEqual((grp >> 4) & 0x1F, 0, d)    # no page for insn
            spsw = int(field(d, "spsw"), 16)
            self.assertEqual((spsw >> 9) & 1, 1, d)      # SPSW_NEXT_RK
            self.assertEqual((spsw >> 8) & 1, 1, d)      # resume half H=1

            # 4: data RZ fault, page 1, ГРП bit 20 + page bits 5-9.
            d = self._run(vvp, out, 4)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m7"), 16), 0xBEEF & 0x7FFF, d)
            self.assertEqual(int(field(d, "kind")), 2, d)
            self.assertEqual(int(field(d, "page")), 1, d)
            self.assertEqual(int(field(d, "eret"), 8), 0o2017, d)
            grp = int(field(d, "grp"), 16)
            self.assertTrue(grp & (1 << 19), d)          # GRP_OPRND_PROT
            self.assertEqual((grp >> 4) & 0x1F, 1, d)    # faulting page
            spsw = int(field(d, "spsw"), 16)
            self.assertEqual((spsw >> 9) & 1, 1, d)
            self.assertEqual((spsw >> 8) & 1, 1, d)      # faulting half H=1 (data: IRET=K+1, RIGHT=H)
            # forced БлП|БлЗ|БлПр
            self.assertEqual(int(field(d, "psw"), 16) & 0x0403, 0x0403, d)

            # 5: БлП|БлЗ -> data stays physical (0o2000 marker).
            d = self._run(vvp, out, 5)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0x1111, d)
            self.assertEqual(int(field(d, "kind")), 0, d)
            self.assertEqual(int(field(d, "psw"), 16), 0o3, d)

            # 6: БлЗ only -> mapping on, protection off (0o6000 marker).
            d = self._run(vvp, out, 6)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0x2222, d)
            self.assertEqual(int(field(d, "kind")), 0, d)
            self.assertEqual(int(field(d, "psw"), 16), 0o2, d)

            # 7: 002 0237 reads ГРП, wired bit visible.
            d = self._run(vvp, out, 7, ("+GRP_WIRED=2",))
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0x2, d)

            # 8: user-mode 002 -> illegal instruction (ГРП bit 12).
            d = self._run(vvp, out, 8)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m7"), 16), 0xCAFE & 0x7FFF, d)
            self.assertEqual(int(field(d, "kind")), 3, d)
            grp = int(field(d, "grp"), 16)
            self.assertTrue(grp & (1 << 12), d)          # GRP_ILL_INSN
            self.assertEqual(int(field(d, "sup")), 1, d)

            # 9: insn_prot -> handler repairs RP, IJ reg=3 returns to the
            # next half in user mode and the retried fetch succeeds.
            d = self._run(vvp, out, 9)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 1, d)
            self.assertEqual(int(field(d, "page")), 2, d)
            self.assertEqual(int(field(d, "m7"), 16), 0o1234, d)
            self.assertEqual(int(field(d, "sup")), 0, d)
            self.assertEqual(int(field(d, "ruu"), 16), 0, d)
            self.assertEqual(int(field(d, "psw"), 16), 0x040F, d)

            # 10: a store to an RZ-closed page faults before it can write.
            d = self._run(vvp, out, 10)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 2, d)
            self.assertEqual(int(field(d, "page")), 1, d)
            self.assertEqual(int(field(d, "m7"), 16), 0xBEEF & 0x7FFF, d)
            self.assertEqual(int(field(d, "mem6000"), 16), 0x2222, d)

            # 11: trap -> handler reads ГРП, repairs RP, returns via M[033]
            # (IRET).  12: same but copies M[033]->M[032] and returns via ERET.
            for scenario in (11, 12):
                d = self._run(vvp, out, scenario)
                self.assertEqual(int(field(d, "halted")), 1, d)
                self.assertEqual(int(field(d, "kind")), 1, d)
                self.assertEqual(int(field(d, "page")), 2, d)
                self.assertEqual(int(field(d, "m7"), 16), 0o1234, d)
                self.assertGreater(int(field(d, "grp"), 16) & (1 << 13), 0, d)
                self.assertEqual(int(field(d, "sup")), 0, d)
                self.assertEqual(int(field(d, "ruu"), 16), 0, d)
                self.assertEqual(int(field(d, "psw"), 16), 0x040F, d)

            # 13: уиа 2(0)/3(0) copyin/copyout PSW toggle.
            d = self._run(vvp, out, 13)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0x1111, d)
            self.assertEqual(int(field(d, "m1"), 16), 0x2222, d)
            self.assertEqual(int(field(d, "psw"), 16), 0x000F, d)

            # 14: PSW write/read through уи/счи M[021] (ATI/ITA 017).
            d = self._run(vvp, out, 14)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0x3, d)
            self.assertEqual(int(field(d, "m1"), 16), 0x1111, d)
            self.assertEqual(int(field(d, "psw"), 16), 0x0003, d)

            # 15: 033 write uses native completion, then continues at the
            # sequential next half; the guest vector 0o167 is not taken.
            d = self._run(vvp, out, 15)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m2"), 16), 0o1234, d)
            self.assertEqual(int(field(d, "m3"), 16), 0o5677, d)
            self.assertEqual(int(field(d, "svc_seen")), 1, d)
            self.assertEqual(int(field(d, "svc_op")), 27, d)   # 033
            self.assertEqual(int(field(d, "svc_ea"), 8), 0o2, d)
            self.assertEqual(int(field(d, "svc_a"), 16), 1, d)
            self.assertEqual(int(field(d, "svc_a_we")), 0, d)
            self.assertEqual(int(field(d, "a"), 16), 1, d)

            # 16: 033 read latches acc_out into A; the immediately following
            # ATX must see the new A.
            d = self._run(vvp, out, 16)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0x123456789ABC, d)
            self.assertEqual(int(field(d, "mem3001"), 16), 0x123456789ABC, d)
            self.assertEqual(int(field(d, "m3"), 16), 0o5677, d)
            self.assertEqual(int(field(d, "svc_seen")), 1, d)
            self.assertEqual(int(field(d, "svc_op")), 27, d)
            self.assertEqual(int(field(d, "svc_ea"), 8), 0o4003, d)
            self.assertEqual(int(field(d, "svc_a_we")), 1, d)

            # 17: 032 is OP_EXT and takes the same native read/A path.
            d = self._run(vvp, out, 17)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0x123456789ABC, d)
            self.assertEqual(int(field(d, "mem3001"), 16), 0x123456789ABC, d)
            self.assertEqual(int(field(d, "m3"), 16), 0o5677, d)
            self.assertEqual(int(field(d, "svc_seen")), 1, d)
            self.assertEqual(int(field(d, "svc_op")), 26, d)   # 032
            self.assertEqual(int(field(d, "svc_ea"), 8), 0o4003, d)
            self.assertEqual(int(field(d, "svc_a_we")), 1, d)

            # 18/19: 17-bit paddr.  User fetch and data both reach physical
            # page 64/127; no alias to the 15-bit low 32K.
            for scenario, page in ((18, 64), (19, 127)):
                d = self._run(vvp, out, scenario)
                phys = page * 1024
                self.assertEqual(int(field(d, "halted")), 1, d)
                self.assertEqual(int(field(d, "m2"), 16), 0o5677, d)
                self.assertEqual(int(field(d, "m7"), 16), 0o1234, d)
                self.assertEqual(int(field(d, "dhi"), 16), phys + 2, d)
                self.assertEqual(int(field(d, "fhi"), 16) >> 10, page, d)
                self.assertEqual(int(field(d, "psw"), 16), 0x2, d)
                self.assertEqual(int(field(d, "sup")), 0, d)

            # 20: OS Dubna 0o351 poll.  002 0237 (GRP read) -> AAX -> U1A
            # must take the branch on the wired drum2-FREE bit (44).  This
            # exercises the MMU002 A-writeback forwarding to the immediately
            # following AAX; without it A stays stale and U1A falls through.
            d = self._run(vvp, out, 20, ("+GRP_WIRED=100000000000",))
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m7"), 16), 0x600D, d)
            self.assertNotEqual(int(field(d, "m1"), 16), 0x0BAD, d)
            self.assertEqual(int(field(d, "a"), 16), 1 << 44, d)

            # 21: the 0o4074 GRP-cause dispatch.  ANX/ATI turn the highest
            # pending GRP bit into M14 and UJ 04124(M14) selects the path:
            #   GRP_TIMER (bit 39) -> M14=0o11 -> 04135 (console),
            #   imitation (bit 29) -> M14=0o23 -> 04147 (checksum/STOP).
            d = self._run(vvp, out, 21, ("+GRP_WIRED=8020000000",))
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m7"), 16), 0x600D, d)
            d = self._run(vvp, out, 21, ("+GRP_WIRED=20000000",))
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "m7"), 16), 0x0BAD, d)

            # 22/23: supervisor VTM/UTM reg=0 is the PSW read-modify-write
            # from SIMH case 0240/0250.  It updates only 0o2003 (БлПр is
            # bit 10 = 0x400), does not trap, and leaves bit 13 clear.
            d = self._run(vvp, out, 22)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "psw"), 16), 0x040F, d)
            self.assertEqual(int(field(d, "psw"), 16) & 0x2000, 0, d)

            d = self._run(vvp, out, 23)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "psw"), 16), 0x000F, d)
            self.assertEqual(int(field(d, "psw"), 16) & 0x2000, 0, d)

            # 24: VTM applies ApplyC.  The WTC-armed C=0o601 must move the
            # 0o102 address field to 0o703 (C# ModifiedInstructionAddress,
            # SIMH addr = ADDR(addr + M[MOD]) before case 0240).  This is the
            # OS Dubna 0o1363 form; the raw-field workaround was a symptom fix
            # for the 0o75142 path that the IJ/IRET-privilege fix now owns.
            d = self._run(vvp, out, 24)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "m1"), 16), 0o703, d)

            # 25: IJ reg=3 is IRET whenever RUU is supervisor.  The reset
            # RUU is РежЭ (supervisor) while the saved mode tag is
            # Mathematical, exactly like the OS Dubna 0o1272 return.
            d = self._run(vvp, out, 25)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "sup")), 1, d)
            self.assertEqual(int(field(d, "m1"), 16), 0o1234, d)
            self.assertNotEqual(int(field(d, "m7"), 16), 0x0BAD, d)

            # 26: VTM -> V1M on the same M register.  The branch must see the
            # newly published M12 (OS Dubna 0o1271 -> 0o1273).
            d = self._run(vvp, out, 26)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "m1"), 16), 0o1234, d)
            self.assertNotEqual(int(field(d, "m7"), 16), 0x0BAD, d)

            # 27: supervisor STI 00033 restores IRET, not M11.  The OS Dubna
            # context restore at 0o1463 uses the 32-entry supervisor form;
            # a four-bit dynamic target turns IRET into M11 and the following
            # IJ reg=3 returns to the stale monitor link (0o1000 loop).
            d = self._run(vvp, out, 27)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "sup")), 1, d)
            self.assertEqual(int(field(d, "m1"), 16), 0o1234, d)
            self.assertEqual(int(field(d, "m11"), 16), 0, d)
            self.assertNotEqual(int(field(d, "m7"), 16), 0x0BAD, d)

            # 28: the OS Dubna 0o1363 sequence.  WTC-armed ApplyC makes
            # VTM 0(17) copy C into M17; V1M 01376(17) then branches to the
            # 0o1376 context-save path instead of falling into 0o1364.
            d = self._run(vvp, out, 28)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "m1"), 16), 0o1234, d)
            self.assertNotEqual(int(field(d, "m7"), 16), 0x0BAD, d)

            # 29: VTM 00060(15) writes octal M15 (register field 13).  This is
            # the 0o1316 pending-cause sentinel that selects the M15-indexed
            # cause slot at 0o1361.
            d = self._run(vvp, out, 29)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "mem3001"), 16), 0o60, d)

            # 30: OS Dubna 0o1272 software IRET.  PSW БлПр (0o2000) is
            # seeded set; MTJ 027 writes the software-visible SPSW (octal
            # 027 = decimal index 23) and IJ reg=3 returns through it.  The
            # return must clear БлПр from the guest-written SPSW, otherwise
            # the external interrupt level 0o501 can never be accepted.
            d = self._run(vvp, out, 30)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "sup")), 1, d)
            self.assertEqual(int(field(d, "m1"), 16), 0o1234, d)
            self.assertEqual(int(field(d, "psw"), 16) & 0x400, 0, d)

            # 31: the OS 0o1460 context restore writes SPSW with STI 00027,
            # not MTJ.  IJ must restore the PSW address controls from that same
            # architectural M[027].
            d = self._run(vvp, out, 31)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "sup")), 1, d)
            self.assertEqual(int(field(d, "m1"), 16), 0o1234, d)
            self.assertEqual(int(field(d, "psw"), 16) & 0x400, 0, d)
            self.assertEqual(int(field(d, "spsw"), 16) & 0x400, 0, d)

            # 32: SIMH case 0320 restores from M[SPSW] unconditionally.  No
            # guest SPSW write has happened, so IJ must use the reset M[SPSW]
            # (SIMH 0o2007, БлПр set) instead of skipping the restore.
            d = self._run(vvp, out, 32)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "sup")), 1, d)
            self.assertEqual(int(field(d, "m1"), 16), 0o1234, d)
            self.assertNotEqual(int(field(d, "psw"), 16) & 0x400, 0, d)

            # 33: supervisor ITS 00033 reads IRET (M33), not its four-bit
            # alias M13.  This is the read side of the OS Dubna context save
            # at 0o1207..0o1210; a truncated read pushes M13/M12/M7, so the
            # later 0o1456 STI restore returns through the stale 0o1000 link.
            d = self._run(vvp, out, 33)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "sup")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0o1234, d)

            # 34: OS Dubna 0o23603.  A supervisor MTJ that touches the
            # 32-entry register file (`MTJ 020(14)`, M16 = M14) followed by
            # E70.  With the reference guest-vector routing the E70 must
            # transfer to 0o140+070 = 0o570 and retire; with xc_vector_i low
            # it waits forever in EX_REQ for a service this harness only
            # provides for 032/033, so the control run must not halt.
            d = self._run(vvp, out, 34)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "vec_seen")), 1, d)
            self.assertEqual(int(field(d, "vec_addr"), 8), 0o570, d)
            self.assertEqual(int(field(d, "m7"), 16), 0o6005, d)

            d = self._run(vvp, out, 34, ("+EXT_VECTOR=0",))
            self.assertEqual(int(field(d, "halted")), 0, d)
            self.assertEqual(int(field(d, "vec_seen")), 0, d)

            # 35: a high-register MTJ write (M16 = M14) immediately followed
            # by ITA M[020] must observe the published value.  M16..M31 bypass
            # the four-bit forwarding network, so the hazard unit has to hold
            # ID while the older writer is still in flight; without the stall
            # the ITA reads the stale committed M16.
            d = self._run(vvp, out, 35)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 0, d)       # no trap
            self.assertEqual(int(field(d, "sup")), 1, d)
            self.assertEqual(int(field(d, "a"), 16), 0o1234, d)

            # 36: operand-protection return.  A right-half (H=1) data load
            # faults with БлЗ clear, exactly like the OS Dubna 0o76530
            # protection self-test.  A data fault is raised after the SIMH PC
            # advance, so STOP_OPERAND_PROT leaves IRET = K + 1 (0o2017) and
            # SPSW_RIGHT_INSTR = H = 1.  A raw IJ reg=3 resumes at 0o2017 R
            # (the marker), and the dispatcher reconstructs the word skip
            # itself from (IRET, SPSW.RIGHT).
            d = self._run(vvp, out, 36)
            self.assertEqual(int(field(d, "halted")), 1, d)
            self.assertEqual(int(field(d, "kind")), 2, d)       # oprnd_prot
            self.assertEqual(int(field(d, "m7"), 16), 0x7777, d)
            self.assertEqual(int(field(d, "eret"), 8), 0o2017, d)  # K + 1
            # SPSW bit 8 (RIGHT_INSTR) records the faulting half H = 1.
            self.assertEqual(int(field(d, "spsw"), 16) & 0x100, 0x100, d)
            grp = int(field(d, "grp"), 16)
            self.assertTrue(grp & (1 << 19), d)                 # GRP_OPRND_PROT
            self.assertEqual((grp >> 4) & 0x1F, 1, d)           # faulting page


if __name__ == "__main__":
    unittest.main()
