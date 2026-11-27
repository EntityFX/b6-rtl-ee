"""Structural comparison of three 52-bit ALU implementation options.

This is not a timing model and not a BOM. It compares explicit structural
assumptions for:
  * K1533IP3 slices + K1533IP4 carry lookahead;
  * K1531IP3 slices in a carry-select arrangement;
  * a K1500/ECL slice option.

All package counts and relative depths are *assumptions* until primary
datasheets provide tpd, setup/hold, pinout and fan-out. No nanosecond number is
invented here.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

WORD_BITS = 52
SLICE_BITS = 4
SLICES = (WORD_BITS + SLICE_BITS - 1) // SLICE_BITS  # 13


@dataclass(frozen=True)
class AluOption:
    id: str
    name: str
    family: str
    alu_part: str
    slices: int
    copies: int
    alu_packages: int
    carry_part: str | None
    carry_packages: int
    mux_packages: int
    level_shifters: str
    package_estimate: int | None
    relative_depth: int
    relative_depth_kind: str
    supply: str
    power_class: str
    timing_status: str = "unknown: primary tpd/setup/hold/pinout absent"
    confidence: str = "provisional"
    notes: str = ""

    def report(self):
        return asdict(self)


def _k1533_lookahead():
    # 13 four-bit ALU slices, four group-lookahead packages plus one
    # group-of-groups package. The exact IP4 cascade capability is unverified.
    carry = 5
    return AluOption(
        id="k1533_lookahead",
        name="K1533IP3 + K1533IP4 carry lookahead",
        family="K1533 / 74ALS",
        alu_part="КР1533ИП3",
        slices=SLICES,
        copies=1,
        alu_packages=SLICES,
        carry_part="КР1533ИП4",
        carry_packages=carry,
        mux_packages=0,
        level_shifters="none",
        package_estimate=SLICES + carry,
        relative_depth=3,
        relative_depth_kind="ALU slice + two lookahead levels (assumption)",
        supply="+5 V TTL",
        power_class="lower than 74S/74F; exact mA unknown",
        notes="Best first choice for a 10 MHz baseline if ALS timing closes; "
              "low power and available DIP/SO parts.")


def _k1531_carry_select():
    # Two 13-slice copies plus one 4x2:1 mux per 4-bit slice for the select
    # stage. K1531IP16/ИП4 can replace part of the discrete carry network.
    mux = SLICES
    return AluOption(
        id="k1531_carry_select",
        name="K1531IP3 carry-select",
        family="K1531 / 74F",
        alu_part="КР1531ИП3",
        slices=SLICES,
        copies=2,
        alu_packages=SLICES * 2,
        carry_part="КР1531ИП16 / КР1531ИП4",
        carry_packages=0,
        mux_packages=mux,
        level_shifters="none",
        package_estimate=SLICES * 2 + mux,
        relative_depth=14,
        relative_depth_kind="13-bit ripple + carry-select mux (assumption)",
        supply="+5 V TTL",
        power_class="high (74F-class); exact mA unknown",
        notes="20 MHz stretch candidate. Carry-select duplicates the ALU and "
              "needs a wider pipeline; IP16 can replace part of the carry tree.")


def _k1500_ecl():
    return AluOption(
        id="k1500_ecl",
        name="K1500/ECL 4-bit slice option",
        family="K1500 / ECL",
        alu_part="4-bit ECL ALU slice (exact type not selected)",
        slices=SLICES,
        copies=1,
        alu_packages=SLICES,
        carry_part="ECL carry network (type not selected)",
        carry_packages=0,
        mux_packages=0,
        level_shifters="required: TTL<->ECL, count unknown",
        package_estimate=None,
        relative_depth=3,
        relative_depth_kind="ECL slice + carry network (assumption)",
        supply="-5.2 V ECL plus +5 V TTL interfaces",
        power_class="high; exact mA unknown",
        notes="Fastest class, but level conversion, supply, termination and "
              "availability are separate projects. Not a first prototype.")


def options():
    return (_k1533_lookahead(), _k1531_carry_select(), _k1500_ecl())


def compare():
    items = [option.report() for option in options()]
    return {
        "word_bits": WORD_BITS,
        "slice_bits": SLICE_BITS,
        "slices_for_52_bits": SLICES,
        "options": items,
        "recommended": {
            "10_mhz_baseline": "k1533_lookahead",
            "20_mhz_stretch": "k1531_carry_select",
            "ecl_fallback": "k1500_ecl",
        },
        "timing_status": "unknown: structural comparison only, not a BOM or ns model",
        "confidence": "provisional",
        "assumptions": [
            "One 4-bit ALU slice covers four bits; 13 slices cover 52 bits.",
            "K1533 lookahead uses four group units plus one group-of-groups unit.",
            "K1531 carry-select duplicates 13 slices and uses 13 4x2:1 mux packages.",
            "ECL exact slice/carry/level-shifter types and counts are not selected.",
            "No package count includes bypass, pipeline registers, control or power.",
        ],
    }


def main():
    import json
    print(json.dumps(compare(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
