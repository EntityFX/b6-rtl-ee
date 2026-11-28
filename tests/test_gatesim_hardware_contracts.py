"""C#/Python parity for GateSim native contracts (no guest execution)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))

from memory_control_policy import Word50Policy  # noqa: E402
from memory_refresh import MemoryArbiter  # noqa: E402
from native_supervisor import (  # noqa: E402
    GUEST_ENTRY_STATUS_EXTRACTED, GUEST_ENTRY_STATUS_INSTALLED,
    GUEST_MAP_CONTROL_BITS_ABSENT, GUEST_MAP_SCHEMA,
    GuestDispatch, GuestVectorEntry,
)
from uvu_block import (  # noqa: E402
    CHANNEL3_FREE, CHANNEL4_FREE, DRUM1_FREE, DRUM2_FREE,
    WIRED_INTERRUPTS, decode_e70,
)


EXPECTED_CONTRACT_HASH = None  # filled by the first parity run, then pinned


def _bit(value):
    return "1" if value else "0"


def _decode(word):
    return decode_e70(word)


def _route(transfer):
    """Mirror HardwareIo.PlanE70 for the self-test control words."""
    if transfer.mapped_disk:
        return "refused:mapped_disk"
    if transfer.device == "drum":
        if transfer.unit >= 2:
            return "refused:drum_unit"
        ready = DRUM1_FREE if transfer.unit == 0 else DRUM2_FREE
        service = 2 if transfer.sect_io else 8
        planned = service + transfer.words
        return ":".join(["drum", str(transfer.unit), str(transfer.unit), "-1",
                         str(transfer.unit), str(transfer.mem_address),
                         str(transfer.words), str(planned), f"{ready:x}"])
    if not 24 <= transfer.unit < 40:
        return "refused:disk_unit"
    if transfer.control & (1 << 40):
        return "refused:seek"
    if (transfer.control & 0xFFF) >= 1024:
        return "refused:zone"
    engine = transfer.unit - 24
    channel = engine // 8
    ready = CHANNEL3_FREE if channel == 0 else CHANNEL4_FREE
    return ":".join(["disk", str(transfer.unit), str(engine), str(channel),
                     "-1", str(transfer.mem_address), "1024", "1032", f"{ready:x}"])


def _expected_lines():
    lines = []
    for data in (0, 1, 0x0123456789AB, 0xFFFFFFFFFFFF, 0x800000000001):
        for invert_left in (False, True):
            for invert_right in (False, True):
                raw = Word50Policy.form(data, invert_left, invert_right)
                described = Word50Policy.describe(raw)
                flags = "".join(_bit(described[name]) for name in (
                    "left_control", "right_control",
                    "valid_instruction_left", "valid_instruction_right",
                    "valid_operand"))
                lines.append(f"w50:{raw:x}:{flags}")

    controls = (
        0,
        (1 << 39) | (24 << 12),
        (1 << 47) | (1 << 39) | (17 << 12),
        (1 << 38) | (17 << 12),
        (1 << 40) | (24 << 12),
        (24 << 12) | 1024,
        40 << 12,
        (1 << 35) | (1 << 47) | (1 << 39),
    )
    for control in controls:
        transfer = _decode(control)
        fields = ":".join(str(item) for item in (
            _bit(transfer.is_read), _bit(transfer.phys_io), _bit(transfer.sect_io),
            _bit(transfer.raw_sect), transfer.unit, transfer.tract, transfer.sector,
            transfer.paragraph, transfer.mem_page, transfer.mem_address,
            transfer.words, transfer.device, _bit(transfer.mapped_disk),
            _bit(transfer.raw_valid), transfer.control & 0xFFF,
            _bit(transfer.control & (1 << 40)),
        ))
        lines.append(f"e70:{control:x}:{fields}:{_route(transfer)}")

    for name, refused, halt in (("*50", 1, 0), ("*57", 1, 0),
                                ("*64", 1, 0), ("*74", 0, 1)):
        lines.append(f"extracode:{name}:{refused}{halt}")

    external = 0
    external_mask = ((1 << 24) | (1 << 30)) & 0xFFFFFFFFFFFF
    prp = 0
    mask = 0

    def irq_line(step):
        lines.append(f"irq:{step}:{external:x}:{external_mask:x}:"
                     f"{(external & external_mask):x}")

    external |= (1 << 24) | (1 << 30)
    irq_line(1)
    external &= ((1 << 24) | WIRED_INTERRUPTS) & 0xFFFFFFFFFFFF
    irq_line(2)
    external |= DRUM1_FREE
    external &= WIRED_INTERRUPTS & 0xFFFFFFFFFFFF
    irq_line(3)
    external &= ~DRUM1_FREE & 0xFFFFFFFFFFFF
    mask = 3
    prp = prp & (((3) & 0xFFFFFF) | ((3 << 20) | (15 << 14)))
    external |= (1 << 14) << 24
    irq_line(4)
    external &= WIRED_INTERRUPTS & 0xFFFFFFFFFFFF
    irq_line(5)
    lines.append("irq:refusal:1")

    arbiter = MemoryArbiter()
    arbiter.enqueue_read(0)
    arbiter.enqueue_write(7)
    events = []
    for tick in range(12):
        grant = arbiter.tick()
        if grant is None:
            lines.append(f"dram:{tick}:-")
        else:
            location = "-" if grant.address is None else str(grant.address)
            index = "-" if grant.refresh_index is None else str(grant.refresh_index)
            lines.append(f"dram:{tick}:{grant.kind}:{grant.bank}:{grant.row}:"
                         f"{grant.start_tick}:{grant.done_tick}:{location}:{index}")
            events.extend(("ras", "cas"))
    lines.append(f"dram:events:{len(events)}:{','.join(events)}")

    words = (0x0123456789AB, 0x42)
    digest = hashlib.sha256(b"".join(word.to_bytes(6, "big") for word in words)).hexdigest()
    extracted = GuestVectorEntry(
        vector=0x140, opcode=None, entry=0x140, words=words, sha256=digest,
        return_ij=3, status=GUEST_ENTRY_STATUS_EXTRACTED,
        evidence="self-test data only", guest_words_installed=False,
    )
    installed = GuestVectorEntry(
        vector=0x140, opcode=None, entry=0x140, words=words, sha256=digest,
        return_ij=3, status=GUEST_ENTRY_STATUS_INSTALLED,
        evidence="self-test data only", guest_words_installed=True,
    )
    dispatch = GuestDispatch(vector=0x140, entry=installed)
    lines.append(f"guest:0x140:1:{dispatch.vector:x}:{dispatch.executor}:"
                 f"{_bit(dispatch.host_callback)}1")
    return lines


class TestGateSimHardwareContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")

    def test_expected_contract_vector_hash_is_stable(self):
        lines = _expected_lines()
        digest = hashlib.sha256(("\n".join(lines) + "\n").encode("utf-8")).hexdigest()
        self.assertEqual(len(lines), 52)
        self.assertEqual(digest,
                         "9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1")

    @unittest.skipIf(not shutil.which("dotnet"), "dotnet is not installed")
    def test_csharp_contract_hash_matches_python_oracle(self):
        project = ROOT / "tools" / "GateSimCSharp"
        result = subprocess.run(
            [self.dotnet, "run", "--project", str(project), "-c", "Release", "--",
             "--native-profile", "native", "--contracts-self-test"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        native = report["native"]
        self.assertEqual(native["guestExecution"], "refused")
        self.assertFalse(native["hardwareOsBootProven"])
        self.assertEqual(native["timingStatus"], "unknown")
        self.assertEqual(native["contracts"]["vectors"], 52)
        self.assertEqual(
            native["contracts"]["outputSha256"],
            "9b0e4e63980ff09f82962d522d894092330c579809b4a46c1dafe2bba5c3e8f1")

    @unittest.skipIf(not shutil.which("dotnet"), "dotnet is not installed")
    def test_native_profile_is_explicit_opt_in(self):
        project = ROOT / "tools" / "GateSimCSharp"
        result = subprocess.run(
            [self.dotnet, "run", "--project", str(project), "-c", "Release", "--",
             "--contracts-self-test"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--native-profile native", result.stderr)

    @unittest.skipIf(not shutil.which("dotnet"), "dotnet is not installed")
    def test_e57_and_e50_are_refused_in_csharp(self):
        project = ROOT / "tools" / "GateSimCSharp"
        for name in ("*57", "*50"):
            with self.subTest(name=name):
                result = subprocess.run(
                    [self.dotnet, "run", "--project", str(project), "-c", "Release", "--",
                     "--native-profile", "native", "--extracode", name],
                    cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                decision = json.loads(result.stdout)["native"]["hardwareIo"]["extracodes"][0]
                self.assertFalse(decision["accepted"])
                self.assertIn("hardware", decision["refused"])

    def test_guest_map_constants_stay_data_only(self):
        self.assertFalse(Word50Policy.valid_operand(0))  # even parity, not an operand
        self.assertEqual(GUEST_MAP_CONTROL_BITS_ABSENT,
                         "absent-in-functional-memory-do-not-invent")
        self.assertEqual(GUEST_MAP_SCHEMA, "besm6-monsys-guest-handler-map-v1")


if __name__ == "__main__":
    unittest.main()
