#!/usr/bin/env python3
"""Read-only verification of external tape images against manifest.json."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(manifest, directory):
    directory = Path(directory).resolve()
    results = []
    for item in manifest["tapes"]:
        name = item["name"]
        if (not isinstance(name, str) or "/" in name or "\\" in name or
                Path(name).name != name or name in ("", ".", "..")):
            raise ValueError("invalid tape name")
        path = directory / name
        if not path.exists():
            results.append({"name": name, "status": "missing"})
            continue
        if not path.is_file() or not path.resolve().is_relative_to(directory):
            raise ValueError(f"invalid tape path: {name}")
        data = path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        status = "ok" if len(data) == item["bytes"] and actual == item["sha256"] else "mismatch"
        results.append({"name": name, "status": status, "bytes": len(data), "sha256": actual})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory containing tape images")
    parser.add_argument("--manifest", type=Path, default=ROOT / "tapes" / "manifest.json")
    args = parser.parse_args()
    records = verify(json.loads(args.manifest.read_text(encoding="utf-8-sig")), args.directory)
    print(json.dumps({"tapes": records}, ensure_ascii=False, indent=2))
    return 0 if records and all(r["status"] == "ok" for r in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
