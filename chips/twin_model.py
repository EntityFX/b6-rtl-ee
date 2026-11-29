"""Validated chip-twin descriptions (S1).

A twin is provisional until a primary datasheet provides package pins and
timing. Unknown values stay None; they are never replaced by plausible numbers.
"""
from __future__ import annotations

from dataclasses import dataclass
import argparse
import json
from pathlib import Path

SCHEMA = "besm6-chip-spec-v1"
CONFIDENCE = {"provisional", "secondary", "verified"}
UNKNOWN_MARKERS = {None, "unknown", "unverified", "not-selected", "hypothesis"}

# Lookup aliases only: they resolve a part designation to an existing spec id.
# They never create a second package or a second set of sections.  КР1554ЛА3 is
# the current functional quad-NAND assumption; К155ЛА3 is the historical
# comparison with the same four-section functional capacity.
PART_ALIASES = {
    "K155LA3": "k155la3",
    "К155ЛА3": "k155la3",
    "KR1554LA3": "kr1554la3",
    "КР1554ЛА3": "kr1554la3",
}


@dataclass(frozen=True)
class ChipSpec:
    path: Path
    raw: dict

    @property
    def id(self) -> str:
        return self.raw["id"]

    @property
    def part(self) -> str:
        return self.raw["part"]

    @property
    def sections(self) -> int:
        return self.raw["sections"]

    @property
    def confidence(self) -> str:
        return self.raw["confidence"]

    @property
    def status(self) -> str:
        return self.raw["status"]

    @property
    def pins(self) -> list:
        return self.raw["pins"]

    @property
    def delays(self) -> dict:
        return self.raw["delays"]

    @property
    def can_generate_netlist(self) -> bool:
        """A package netlist needs verified pins and at least one known delay."""
        return bool(self.pins) and not any(path.startswith("delays") for path in self.unknowns())

    def unknowns(self) -> list[str]:
        result = []
        def walk(value, path):
            if isinstance(value, dict):
                for key, child in value.items():
                    walk(child, f"{path}.{key}" if path else key)
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    walk(child, f"{path}[{index}]")
            elif value is None or (isinstance(value, str) and value in UNKNOWN_MARKERS):
                result.append(path)
        walk(self.raw, "")
        return sorted(result)

    def summary(self) -> dict:
        return {
            "id": self.id, "part": self.part, "sections": self.sections,
            "confidence": self.confidence, "status": self.status,
            "pins_known": bool(self.pins),
            "unknowns": len(self.unknowns()),
            "can_generate_netlist": self.can_generate_netlist,
        }


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_spec(raw, path="<memory>"):
    _require(isinstance(raw, dict), f"{path}: spec must be an object")
    _require(raw.get("schema") == SCHEMA, f"{path}: invalid schema")
    for key in ("id", "part", "designation", "status"):
        _require(isinstance(raw.get(key), str) and raw[key].strip(),
                 f"{path}: missing/non-string {key}")
    package = raw.get("package")
    _require(isinstance(package, dict), f"{path}: package is required")
    _require(isinstance(package.get("pin_count"), (int, type(None))),
             f"{path}: pin_count must be integer or null")
    if package.get("pin_count") is not None:
        _require(package["pin_count"] > 0, f"{path}: pin_count must be positive")
    functions = raw.get("functions")
    _require(isinstance(functions, list) and functions, f"{path}: functions are required")
    sections = raw.get("sections")
    _require(type(sections) is int and sections > 0, f"{path}: sections must be positive")
    for index, function in enumerate(functions):
        _require(isinstance(function, dict) and function.get("name"),
                 f"{path}: function {index} needs a name")
        count = function.get("sections", 1)
        _require(type(count) is int and count > 0,
                 f"{path}: function {index} has invalid sections")
    _require(sum(function.get("sections", 1) for function in functions) <= sections,
             f"{path}: functions exceed package sections")
    pins = raw.get("pins")
    _require(isinstance(pins, list), f"{path}: pins must be a list")
    numbers = [pin.get("number") for pin in pins if isinstance(pin, dict) and pin.get("number") is not None]
    _require(len(numbers) == len(set(numbers)), f"{path}: duplicate pin numbers")
    for index, pin in enumerate(pins):
        _require(isinstance(pin, dict) and pin.get("name") and pin.get("number") is not None,
                 f"{path}: pin {index} needs name and number")
    sources = raw.get("sources")
    _require(isinstance(sources, list) and sources and all(isinstance(s, str) and s for s in sources),
             f"{path}: at least one source is required")
    confidence = raw.get("confidence")
    _require(confidence in CONFIDENCE, f"{path}: invalid confidence")
    if confidence == "verified":
        _require(package.get("pin_count"), f"{path}: verified spec needs pin_count")
        _require(pins, f"{path}: verified spec needs pins")
        _require("delays" in raw and isinstance(raw["delays"], dict),
                 f"{path}: verified spec needs delays")
        spec = ChipSpec(Path(path), raw)
        _require(not any(path.startswith("delays") for path in spec.unknowns()),
                 f"{path}: verified spec has unknown delays")
    return ChipSpec(Path(path), raw)


def load_spec(path):
    path = Path(path)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    return validate_spec(raw, str(path))


def load_specs(directory):
    specs = [load_spec(path) for path in sorted(Path(directory).glob("*.json"))]
    ids = [spec.id for spec in specs]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate chip spec id")
    return specs


def spec_for_part(specs, part):
    """Resolve a loaded spec mapping by ASCII or Cyrillic part designation.

    ``specs`` is the id-to-ChipSpec mapping returned by callers of
    :func:`load_specs`.  An unknown part is an error, not a silent fallback to
    a different package.
    """
    if not isinstance(part, str) or not part.strip():
        raise ValueError("part must be a non-empty string")
    key = PART_ALIASES.get(part.strip(), part.strip().lower())
    try:
        return specs[key]
    except (KeyError, TypeError):
        available = ", ".join(sorted(str(item) for item in specs)) if specs else "(none)"
        raise ValueError(
            f"Unknown chip part {part!r}; available specs: {available}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path(__file__).resolve().parents[1] / "chip_specs")
    args = parser.parse_args()
    specs = load_specs(args.dir)
    report = {"count": len(specs), "specs": [spec.summary() for spec in specs]}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
