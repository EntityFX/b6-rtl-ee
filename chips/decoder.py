"""Instruction decoder and block-support matrix.

The decoder covers the short/long BESM-6 tables. Decoding is not execution;
block_supported says only what the current block machine can run.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
import besm6tape as bt  # noqa: E402

CONTROL = {"uza", "u1a", "uj", "vjm", "ij", "vzm", "v1m", "vlm", "wtc", "utc", "stop", "ntr"}
INDEX = {"vtm", "utm", "ati", "ita", "its", "sti", "mtj", "j+m"}
MEMORY = {"xta", "atx", "stx", "xts"}
ARITHMETIC = {
    "a+x", "a-x", "x-a", "amx", "a*x", "a/x", "avx",
    "aax", "aex", "arx", "aox", "apx", "aux", "acx", "anx",
    "e+x", "e-x", "e+n", "e-n", "asx", "asn", "rte", "yta",
}
PRIVILEGED = {"mod", "ext"}
# C# supervisor accepts all short extracodes 050..077 plus long 020/021.
# This is a vector-entry capability, not a claim that guest handlers exist.
NATIVE_EXTRACODES = frozenset(f"*{opcode:o}" for opcode in range(0o50, 0o100)) | {"*20", "*21"}
BLOCK_SUPPORTED = (
    MEMORY | INDEX | CONTROL | {"ntr"} |
    {"a+x", "a-x", "x-a", "amx", "aax", "aex", "aox",
     "a*x", "a/x", "e+x", "e-x", "e+n", "e-n", "avx", "asx", "asn", "xtr",
     "arx", "apx", "aux", "acx", "anx", "yta", "rte", "*36",
     "*61", "*63", "*64", "*65", "*67", "*72", "*74", "*75", "*76", "*50", "*51", "*52", "*53", "*54",
     "*55", "*56", "*70"}
)
EXTERNAL = {"*61", "*63", "*64", "*65", "*67", "*72", "*74", "*75", "*76", "*50", "*70"}


@dataclass(frozen=True)
class Instruction:
    half: int
    name: str
    addr: int
    reg: int
    is_long: bool
    kind: str

    @property
    def block_supported(self):
        return self.name in BLOCK_SUPPORTED

    @property
    def external(self):
        return self.name in EXTERNAL


def kind_of(name):
    if name.startswith("*"):
        return "extracode"
    if name in CONTROL:
        return "control"
    if name in INDEX:
        return "index"
    if name in MEMORY:
        return "memory"
    if name in PRIVILEGED:
        return "privileged"
    if name in ARITHMETIC:
        return "arithmetic"
    return "unknown"


def decode(half):
    if type(half) is not int or not 0 <= half <= 0xFFFFFF:
        raise ValueError("Half-word must fit 24 bits")
    name, addr, reg, is_long = bt.decode_half(half)
    return Instruction(half, name, addr, reg, bool(is_long), kind_of(name))


def all_opcodes():
    return tuple(bt.SHORT) + tuple(bt.LONG)


def _zero_half(name):
    if name in bt.SHORT:
        return (bt.SHORT.index(name) << 12) & 0xFFFFFF
    if name in bt.LONG:
        return ((bt.LONG.index(name) << 3) << 12) | (1 << 19)
    raise KeyError(name)


def decoded_table():
    return {name: decode(_zero_half(name)) for name in all_opcodes()}
