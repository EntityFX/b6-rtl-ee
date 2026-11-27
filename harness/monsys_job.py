"""Prepare a MONSYS job drum, following C# JobProgramLoader.WriteScriptToDrum.

This only converts job cards to media words; the guest must execute MONSYS and
its translator. It installs no hosted services, runs no instructions and does
not claim a hardware boot. Unsupported Unicode is refused rather than dropped.
"""
from __future__ import annotations

import re

DRUM_WORDS = 32 * 1024
MASK48 = (1 << 48) - 1
_ASCII_SPECIAL = {0x5c: 0x1d, 0x5e: 0x5c, 0x60: 0,
                  0x7b: 0x0e, 0x7c: 0x5e, 0x7d: 0x0f,
                  0x7e: 0x1f, 0x7f: 0}
_CYRILLIC = dict(zip("АБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ",
                     b"AbBgdEvzijKlMHOpPCTYfXc~{}\x05yx|`q"))
_CYRILLIC.update({"Ё": 69, "Є": 69, "І": 73, "Ї": 73})
_SPECIAL = {"―": 0x25, "‘": 0x20, "’": 0x33, "′": 0x32,
            "‾": 0x5c, "∧": 0x27, "∨": 0x36, "≠": 0x30,
            "≡": 0x35, "⊃": 0x34, "↑": 0x26, "⏨": 0x27}


def koi7(text: str) -> bytes:
    """Encode the C# mapping; reject instead of silently losing characters."""
    result = bytearray()
    for char in text:
        code = ord(char)
        if code < 128:
            value = _ASCII_SPECIAL.get(code, code)
            if 97 <= code <= 122:
                value = code - 32
        else:
            value = _CYRILLIC.get(char.upper(), _SPECIAL.get(char, 0))
        if not value:
            raise ValueError(f"unsupported KOI-7 character U+{code:04X}")
        result.append(value)
    return bytes(result)


def encode_cosy_line(text: str) -> bytes:
    """Encode one card with C# space packing and six-byte alignment."""
    data = koi7(text)
    padded = data + b" " * max(0, 83 - len(data)) + b"\n"
    output = bytearray()
    i = 0
    while i < len(padded):
        if padded[i] != 0x20:
            output.append(padded[i])
            i += 1
            continue
        end = i + 1
        while end < len(padded) and padded[end] == 0x20:
            end += 1
        count = end - i
        if count > 127:
            raise ValueError("COSY space run exceeds one-byte representation")
        output.append(0x80 + count)
        i = end
    remainder = len(output) % 6
    if remainder:
        output.extend(b" " * (5 - remainder) + b"\n")
    return bytes(output)


def stage_job(lines, *, capacity=DRUM_WORDS) -> list[int]:
    """Build drum-1 words, including C#'s appended ``*end file`` card.

    Does not change a drum or its source. Caller can attach the returned words
    to a guest device through an explicit profile after independent validation.
    """
    if type(capacity) is not int or capacity < 0:
        raise ValueError("capacity must be a non-negative integer")
    words = []
    for line in (*lines, "*end file"):
        if not isinstance(line, str):
            raise TypeError("job cards must be strings")
        line = line.rstrip("\r\n")
        if line.startswith("`"):
            octal = line[1:].strip()
            if not re.fullmatch(r"[0-7]{1,16}", octal):
                raise ValueError("raw card must contain 1–16 octal digits")
            words.append(int(octal, 8) & MASK48)
        else:
            data = encode_cosy_line(line)
            words.extend(int.from_bytes(data[i:i + 6], "big")
                         for i in range(0, len(data), 6))
        if len(words) > capacity:
            raise ValueError("job exceeds drum capacity")
    return words
