#!/usr/bin/env python3
"""Export a C# fixture (memory + media + CPU state) for the RTL harness.

The C# fixture is read-only input.  Outputs are plain hex images plus a small
JSON manifest; no guest code is executed and no hardware/OS claim is made.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil


MASK48 = (1 << 48) - 1


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def words_from_bin(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) % 6:
        raise ValueError(f"{path}: size is not a multiple of six bytes")
    return [int.from_bytes(data[i:i + 6], "big") & MASK48
            for i in range(0, len(data), 6)]


def write_hex(path: Path, words: list[int], base: int = 0) -> None:
    lines = [f"@{base:06X}"]
    lines.extend(f"{word & MASK48:012X}" for word in words)
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", required=True,
                        help="directory with fixture.json and *-memory.bin")
    parser.add_argument("--out", required=True, help="output directory")
    args = parser.parse_args()

    fixture_dir = Path(args.fixture)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((fixture_dir / "fixture.json").read_text(encoding="utf-8"))

    memory_name = manifest["memory"]["file"]
    memory_path = fixture_dir / memory_name
    memory = words_from_bin(memory_path)
    write_hex(out / "memory.hex", memory)
    expected_memory = manifest["memory"].get("sha256")
    actual_memory = sha256(memory_path)
    if expected_memory and expected_memory != actual_memory:
        raise ValueError(f"memory SHA mismatch: {expected_memory} != {actual_memory}")

    media_out = []
    for item in manifest.get("media", []):
        source = fixture_dir / item["file"]
        words = words_from_bin(source)
        name = f"{item['kind'].lower()}-{item['unit']}.hex"
        write_hex(out / name, words)
        actual = sha256(source)
        if item.get("sha256") and item["sha256"] != actual:
            raise ValueError(f"{source}: SHA mismatch")
        media_out.append({
            "kind": item["kind"],
            "unit": int(item["unit"]),
            "volumeId": int(item.get("volumeId", 0)),
            "readOnly": bool(item.get("readOnly", False)),
            "file": name,
            "words": len(words),
            "sha256": actual,
        })

    cpu = manifest.get("cpu", {})
    result = {
        "schema": "besm6-rtl-fixture-v1",
        "source_fixture": str(fixture_dir.resolve()),
        "memory": {
            "file": "memory.hex",
            "words": len(memory),
            "sha256": actual_memory,
        },
        "cpu": {
            "k": int(cpu.get("k", 0)),
            "h": int(bool(cpu.get("rightHalf", False))),
            "a": int(cpu.get("a", 0)),
            "y": int(cpu.get("y", 0)),
            "r": int(cpu.get("r", 0)),
            "c": int(cpu.get("c", 0)),
            "applyC": int(bool(cpu.get("applyC", False))),
            "m": [int(v) for v in cpu.get("m", [0] * 16)],
        },
        "media": media_out,
        "hardwareOsBootProven": False,
        "scope": "RTL fixture export only; execution not included",
    }
    (out / "fixture-rtl.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
