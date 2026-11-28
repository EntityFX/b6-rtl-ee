"""Independent C# differential for the synthetic native *57/*70/device path.

The program image and media are synthetic test vectors. This tool never starts
MONSYS, never calls a hosted service for the guest and does not prove an OS
boot. It compares CPU registers, memory and media against the C# supervisor
oracle on explicitly aligned boundaries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "harness"))

import dubna as D  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from memory_control_policy import Word50Policy  # noqa: E402
from native_device_ports import NativeDevicePorts  # noqa: E402
from native_io_bridge import NativeIoBridge  # noqa: E402
from native_profile import NativeProfile  # noqa: E402
from supervisor_block import MATHEMATICAL  # noqa: E402
from uvu_block import CHANNEL3_FREE  # noqa: E402
from uvu_transfer import PAGE_MODE, READ_OPERATION  # noqa: E402

PRE_NAMES = [
    "*57", "uj", "ita", "ati", "ita", "ati", "xta", "mod", "*70", "uj",
    "xta", "ext", "xta", "ext", "xta", "ext",
]
POST_NAMES = ["ij", "ita", "ati", "ita", "ati", "ij"]


def ins(left, right=0):
    return Word50Policy.form(D.encode_word(left, right), False, False)


def num(value):
    return Word50Policy.form(value, True, True)


def scenario():
    media = [num(i + 23) for i in range(1032)]
    image = {
        0o2000: ins(D.encode_half("*57", 0o50)),
        0o557: ins(D.encode_half("uj", 0o1000)),
        0o570: ins(D.encode_half("uj", 0o1200)),
        0o501: ins(D.encode_half("ij", 0, 3)),
        0o1000: ins(D.encode_half("ita", 0o27), D.encode_half("ati", 0o11)),
        0o1001: ins(D.encode_half("ita", 0o32), D.encode_half("ati", 0o10)),
        0o1002: ins(D.encode_half("xta", 0o1403), D.encode_half("mod", 0o36)),
        0o1003: ins(D.encode_half("*70", 0o123)),
        0o1004: ins(D.encode_half("ita", 0o11), D.encode_half("ati", 0o27)),
        0o1005: ins(D.encode_half("ita", 0o10), D.encode_half("ati", 0o32)),
        0o1006: ins(D.encode_half("ij", 0, 2)),
        0o1200: ins(D.encode_half("xta", 0o1400), D.encode_half("ext", 0o3)),
        0o1201: ins(D.encode_half("xta", 0o1401), D.encode_half("ext", 0o23)),
        0o1202: ins(D.encode_half("xta", 0o1402), D.encode_half("ext", 0o23)),
        0o1203: ins(D.encode_half("ij", 0, 2)),
        0o1400: num(PAGE_MODE | READ_OPERATION | (2 << 12)),
        0o1401: num(0x401),
        0o1402: num(0x800),
        0o1403: num(CHANNEL3_FREE),
    }
    return {"image": {str(k): v for k, v in image.items()}, "media": media}


def python_trace(data):
    host_calls = []
    machine = BlockMachine(extracode=lambda *args: host_calls.append(args),
                           native_profile=NativeProfile)
    profile = machine.native_profile
    memory = profile.memory
    for address in range(32768):
        memory.write_raw(address, ins(0))
    for address, raw in {int(k): v for k, v in data["image"].items()}.items():
        memory.write_raw(address, raw)
    io = NativeIoBridge(memory.dma_read_word, memory.dma_write_word,
                        machine=machine, uvu_block=machine.uvu_block)
    profile.attach_io(io)
    profile.attach_device_ports(NativeDevicePorts(io))
    io.attach_disk(0, list(data["media"]))
    machine.supervisor_block.mode = MATHEMATICAL
    machine.supervisor_block.status = 0x00F
    machine.fetch.branch(0o2000)

    def snapshot(tag):
        block = machine.supervisor_block
        external = io.adapter.uvu_block.observe_register(0x1F).value
        mask = io.adapter.uvu_block._external_mask
        return {
            "tag": tag,
            "k": machine.fetch.k,
            "h": int(machine.fetch.half),
            "a": machine.a.value,
            "y": machine.y.value,
            "r": machine.mode,
            "c": machine.address.c,
            "applyC": bool(machine.address.apply_c),
            "m": [machine.address.get_m(i) for i in range(16)],
            "mode": block.mode,
            "status": block.status,
            "m23": machine.address.registers.register("M23").value,
            "m26": machine.address.registers.register("M26").value,
            "m27": machine.address.registers.register("M27").value,
            "ioExt": external,
            "ioMask": mask,
            "ioPending": external & mask,
            "ioDone": io.completed_transfers,
        }

    records = []
    pre = []
    for i in range(16):
        pre.append(machine.step().name)
        records.append(snapshot(f"pre:{i + 1}"))
    if pre != PRE_NAMES:
        raise RuntimeError(f"pre-entry trace mismatch: {pre}")
    if io.run() != 1032:
        raise RuntimeError("unexpected DMA beat count")
    records.append(snapshot("dma"))
    post = []
    for i in range(6):
        post.append(machine.step().name)
        records.append(snapshot(f"post:{i + 1}"))
    if post != POST_NAMES:
        raise RuntimeError(f"post-DMA trace mismatch: {post}")
    entry = machine.step().name
    if entry != "<external-entry>":
        raise RuntimeError(f"expected external entry, got {entry}")
    returned = machine.step().name
    if returned != "ij":
        raise RuntimeError(f"expected guest return, got {returned}")
    records.append(snapshot("irq"))
    return {
        "ok": True,
        "records": records,
        "memory": [memory.read_raw(i) for i in range(32768)],
        "media": list(io.adapter.engine.disks[0].words),
        "host_calls": host_calls,
    }


def digest(values):
    payload = "".join(f"{value:012x}" for value in values).encode("ascii")
    return hashlib.sha256(payload).hexdigest()


def compare(oracle, python):
    diffs = []
    records = oracle.get("records", [])
    local = python["records"]
    if len(records) < len(local):
        diffs.append(("records", len(records), len(local)))
    for expected, actual in zip(records, local):
        for field, value in expected.items():
            if field == "tag":
                continue
            if value != actual.get(field):
                diffs.append((expected["tag"], field, value, actual.get(field)))
    if oracle.get("memory") != python["memory"]:
        first = next((i for i, pair in enumerate(zip(oracle.get("memory") or [],
                                                     python["memory"])) if pair[0] != pair[1]), None)
        diffs.append(("memory", "first_difference", first))
    if oracle.get("media") != python["media"]:
        first = next((i for i, pair in enumerate(zip(oracle.get("media") or [],
                                                     python["media"])) if pair[0] != pair[1]), None)
        diffs.append(("media", "first_difference", first))
    if python["host_calls"]:
        diffs.append(("host_calls", len(python["host_calls"]), 0))
    return diffs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--besm6-root", type=Path,
                        default=SIM.parent / "besm6.net",
                        help="C# repository root (default: sibling besm6.net)")
    parser.add_argument("--output-dir", type=Path,
                        help="new directory for generated input/oracle files")
    args = parser.parse_args()
    root = args.besm6_root.resolve()
    project = SIM / "tools" / "NativeDeviceOracle" / "NativeDeviceOracle.csproj"
    if not (root / "src" / "Besm6.Runtime").is_dir():
        print(f"C# runtime not found at {root}", file=sys.stderr)
        return 2
    if args.output_dir is None:
        workdir = Path(tempfile.mkdtemp(prefix="native-device-diff-"))
    else:
        workdir = args.output_dir.resolve()
        if workdir.exists():
            print(f"output directory already exists: {workdir}", file=sys.stderr)
            return 2
        workdir.mkdir(parents=True)
    data = scenario()
    input_path = workdir / "input.json"
    oracle_path = workdir / "oracle.json"
    input_path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    env = os.environ.copy()
    env["Besm6Root"] = str(root)
    command = ["dotnet", "run", "--project", str(project), "-c", "Release",
               "--", str(input_path), str(oracle_path)]
    try:
        completed = subprocess.run(command, cwd=workdir, env=env,
                                   capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"C# oracle failed to start: {error}", file=sys.stderr)
        return 2
    if completed.returncode != 0 or not oracle_path.exists():
        print(completed.stdout[-4000:], file=sys.stderr)
        print(completed.stderr[-4000:], file=sys.stderr)
        return 1
    oracle = json.loads(oracle_path.read_text(encoding="utf-8"))
    if not oracle.get("ok"):
        print(oracle.get("error"), file=sys.stderr)
        return 1
    python = python_trace(data)
    diffs = compare(oracle, python)
    print("scenario: synthetic *57 -> *70 -> EXT/DMA -> IJ2/IJ3")
    print(f"boundaries: {len(python['records'])} aligned records, "
          f"{len(oracle['records']) - len(python['records'])} extra C# stop step excluded")
    print(f"memory words: {len(python['memory'])} sha256 {digest(python['memory'])}")
    print(f"media words: {len(python['media'])} sha256 {digest(python['media'])}")
    print(f"host service calls: {len(python['host_calls'])}")
    print(f"diffs: {len(diffs)}")
    for item in diffs[:10]:
        print("  ", item)
    print(f"artifacts: {workdir}")
    return 0 if not diffs else 1


if __name__ == "__main__":
    raise SystemExit(main())
