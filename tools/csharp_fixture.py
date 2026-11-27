#!/usr/bin/env python3
"""Validate and load C# load-time fixtures into candidate chip storage.

Import is not execution and does not manufacture missing physical control bits.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sys

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from candidate_models import FoldedRU5Memory
from register_map import RegisterBank
from vcore import VRegister


def checked_file(root, description):
    path = (root / description["file"]).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Fixture file escapes its directory")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != description["sha256"]:
        raise ValueError(f"SHA256 mismatch: {path.name}")
    if description["format"] != "word48-be6" or len(data) != description["words"] * 6:
        raise ValueError(f"Invalid word48-be6 image: {path.name}")
    return data


@dataclass
class ImportedFixture:
    manifest: dict
    registers: RegisterBank
    memory: FoldedRU5Memory
    media: dict
    # Upper two bits of candidate storage are placeholders, NOT valid BESM controls.
    physical_control_bits_present: bool = False

    def summary(self):
        k = self.registers.register("K").value
        return {
            "status": "loaded-not-executed",
            "load_kind": self.manifest["loadKind"],
            "k_octal": f"{k:o}",
            "initial_word_octal": f"{self.memory.read_raw(k):016o}",
            "ram_packages": len(self.memory.chips),
            "ram_data_lanes": self.memory.geometry.lanes,
            "media_count": len(self.media),
            "media_sha256_verified": True,
            "physical_control_bits_present": self.physical_control_bits_present,
            "hardware_os_boot_proven": False,
        }


def load_fixture(path, lanes=16):
    path = Path(path).resolve()
    root = path.parent
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    if manifest["schema"] != "besm6-csharp-fixture-v1":
        raise ValueError("Unsupported fixture schema")
    if manifest["physicalControlBits"] != "absent-in-functional-memory-do-not-invent":
        raise ValueError("Unrecognised physical control-bit policy")
    if manifest["execution"] != "not-executed" or manifest["hardwareOsBootProven"]:
        raise ValueError("Expected a load-time, unexecuted fixture")
    if manifest["loadKind"] not in ("raw-program", "assembler-program", "hosted-monsys-bootstrap"):
        raise ValueError("Unknown loader route")
    payload = checked_file(root, manifest["memory"])
    if manifest["memory"]["words"] != 32768:
        raise ValueError("Only the 32K functional fixture is supported")
    source_job = (root / "input.dub").read_bytes()
    if hashlib.sha256(source_job).hexdigest() != manifest["source"]["jobSha256"]:
        raise ValueError("Job hash mismatch")
    media = {}
    for description in manifest["media"]:
        key = description["kind"], description["unit"]
        if key in media:
            raise ValueError("Duplicate media unit")
        media[key] = checked_file(root, description)

    cpu = manifest["cpu"]
    fields = {"A": (cpu["a"], 48), "Y": (cpu["y"], 48), "K": (cpu["k"], 15),
              "R": (cpu["r"], 6), "C": (cpu["c"], 15)}
    if len(cpu["m"]) != 16 or cpu["m"][0] != 0:
        raise ValueError("Invalid M register bank")
    fields.update({f"M{i}": (value, 15) for i, value in enumerate(cpu["m"])})
    for name, (value, bits) in fields.items():
        if type(value) is not int or not 0 <= value < (1 << bits):
            raise ValueError(f"Invalid {name}")
    if type(cpu["applyC"]) is not bool or type(cpu["rightHalf"]) is not bool:
        raise ValueError("Half and ApplyC must be booleans")
    registers = RegisterBank(VRegister)
    registers.clock({(name, 0): value for name, (value, _) in fields.items()})
    registers.clock({("ApplyC", 0): int(cpu["applyC"]), ("H", 0): int(cpu["rightHalf"])})
    memory = FoldedRU5Memory(lanes)
    for address in range(32768):
        word = int.from_bytes(payload[address * 6:address * 6 + 6], "big")
        memory.write_raw(address, word)
    # Test the COMPLETE image against original bytes, not just a checksum of inputs.
    restored = b"".join(memory.read_raw(address).to_bytes(6, "big") for address in range(32768))
    if restored != payload:
        raise AssertionError("Chip storage readback differs from the C# export")
    return ImportedFixture(manifest, registers, memory, media)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--lanes", type=int, default=16)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    report = load_fixture(args.fixture, args.lanes).summary()
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
