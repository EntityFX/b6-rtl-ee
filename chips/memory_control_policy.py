"""Single source-backed 50-bit control policy (W1).

Implements ``Besm6.Architecture.Memory.MemoryWord50`` from
``../besm6.net/src/Besm6.Architecture/Memory/MemoryWord50.cs:7-45``:

* bit 49 controls the left half, bit 48 the right half;
* ``Form(data, invert_left, invert_right)`` derives the two bits from half
  parity; false/false is a command word, true/true a number, mixed values are
  intentionally bad operand control;
* an instruction half is valid when its payload parity plus its control bit is
  even for the left half and odd for the right half;
* an operand is valid when the parity of the whole 50-bit raw word is odd.

This module contains no timing, chip passport or guest semantics.  It never
derives control bits from a 48-bit functional dump unless the caller declares
the inversion policy explicitly.
"""
from __future__ import annotations

MASK48 = (1 << 48) - 1
MASK50 = (1 << 50) - 1
HALF_MASK = (1 << 24) - 1
LEFT_CONTROL = 1 << 49
RIGHT_CONTROL = 1 << 48
PROFILE = "w1-memory-control-policy"


class MemoryControlFault(ValueError):
    """A raw50 word failed the source-backed command/operand check."""

    def __init__(self, raw, kind):
        self.raw = raw
        self.kind = kind
        super().__init__(f"invalid {kind} control in raw50 word {raw:#x}")


class Word50Policy:
    @staticmethod
    def validate_data(data):
        if type(data) is not int or not 0 <= data <= MASK48:
            raise ValueError("48-bit payload must be in 0..0xFFFFFFFFFFFF")
        return data

    @staticmethod
    def validate_raw(raw):
        if type(raw) is not int or not 0 <= raw <= MASK50:
            raise ValueError("raw50 must be in 0..0x3FFFFFFFFFFFF")
        return raw

    @staticmethod
    def form(data, invert_left, invert_right):
        data = Word50Policy.validate_data(data)
        if type(invert_left) is not bool or type(invert_right) is not bool:
            raise TypeError("invert_left and invert_right must be bool")
        left = (data >> 24).bit_count() & 1
        right = 1 ^ ((data & HALF_MASK).bit_count() & 1)
        if invert_left:
            left ^= 1
        if invert_right:
            right ^= 1
        return data | (left << 49) | (right << 48)

    @staticmethod
    def left_control_bit(raw):
        return bool(Word50Policy.validate_raw(raw) & LEFT_CONTROL)

    @staticmethod
    def right_control_bit(raw):
        return bool(Word50Policy.validate_raw(raw) & RIGHT_CONTROL)

    @staticmethod
    def valid_instruction(raw, right):
        Word50Policy.validate_raw(raw)
        if type(right) is not bool:
            raise TypeError("right must be bool")
        if right:
            return ((raw & HALF_MASK).bit_count()
                    + (1 if raw & RIGHT_CONTROL else 0)) & 1 == 1
        return (((raw & MASK48) >> 24).bit_count()
                + (1 if raw & LEFT_CONTROL else 0)) & 1 == 0

    @staticmethod
    def valid_operand(raw):
        return Word50Policy.validate_raw(raw).bit_count() & 1 == 1

    @staticmethod
    def describe(raw):
        Word50Policy.validate_raw(raw)
        return {
            "raw": raw,
            "data": raw & MASK48,
            "left_control": bool(raw & LEFT_CONTROL),
            "right_control": bool(raw & RIGHT_CONTROL),
            "valid_instruction_left": Word50Policy.valid_instruction(raw, False),
            "valid_instruction_right": Word50Policy.valid_instruction(raw, True),
            "valid_operand": Word50Policy.valid_operand(raw),
        }
