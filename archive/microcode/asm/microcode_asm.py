#!/usr/bin/env python3
"""Standalone assembler for the BESM-6 64-bit microinstruction ISA.

No third-party dependencies.  The canonical syntax and field layout live in
``archive/microcode/isa.md``; this file is intentionally self-contained so the
example and unit tests can use it without importing the RTL build.

CLI:
    python microcode_asm.py input.micro -o out.hex --symbols out.json
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[2]

# Field positions, LSB = 0.  Keep in sync with archive/microcode/isa.md and
# archive/microcode/rtl/besm6_microsequencer.sv.
OP_SHIFT = 60
COND_SHIFT = 57
NEXT_SHIFT = 45
DST_SHIFT = 41
SRC_A_SHIFT = 37
SRC_B_SHIFT = 33
IMM_SHIFT = 17
SERVICE_SHIFT = 10
FLAGS_SHIFT = 0

MAX_MICRO_PC = 0xFFF
MAX_WORDS = 0x1000

OPCODES = {
    "NOP": 0,
    "MOVE": 1,
    "ALU": 2,
    "MEM_RD": 3,
    "MEM_WR": 4,
    "SERVICE": 5,
    "WAIT": 6,
    "BRANCH": 7,
    "CALL": 8,
    "RET": 9,
    "HALT": 10,
    "TRAP": 11,
}

CONDITIONS = {
    "ALWAYS": 0,
    "ZERO": 1,
    "NZERO": 2,
    "CARRY": 3,
    "BUSY": 4,
    "DONE": 5,
    "ERROR": 6,
}

OPERAND_COUNTS = {
    "NOP": 0,
    "MOVE": 2,
    "ALU": 3,
    "MEM_RD": 3,
    "MEM_WR": 3,
    "SERVICE": 4,
    "WAIT": 1,
    "BRANCH": 2,
    "CALL": 2,
    "RET": 0,
    "HALT": 0,
    "TRAP": 0,
}

LABEL_RE = re.compile(r"^\s*([A-Za-z_.$][A-Za-z0-9_.$]*)\s*:\s*(.*)$")
REGISTER_RE = re.compile(r"^[rR]([0-9]+)$")
NUMBER_RE = re.compile(
    r"^[+-]?(?:0[xX][0-9a-fA-F]+|0[oO][0-7]+|[0-9]+)$"
)


class AsmError(Exception):
    """An assembly error with an optional source line."""

    def __init__(
        self,
        message: str,
        line: int | None = None,
        source: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.source = source

    def __str__(self) -> str:
        if self.line is not None:
            source = self.source or "<input>"
            return f"{source}:{self.line}: error: {self.message}"
        return self.message


@dataclass
class SourceLine:
    line_no: int
    label: str | None
    op: str | None
    operands: list[str]
    pc: int


@dataclass
class Assembly:
    words: list[int]
    symbols: dict[str, int]
    entry: str | None
    entry_pc: int
    source: str

    def symbol_map(self) -> dict[str, object]:
        return {
            "source": self.source,
            "entry": self.entry,
            "entry_pc": self.entry_pc,
            "words": len(self.words),
            "symbols": dict(self.symbols),
        }


def strip_comment(text: str) -> str:
    """Remove a # comment while keeping #123/#0x1f/#0o17 immediates.

    A '#' at the first non-space column is always a comment.  Otherwise a
    '#' immediately followed by a digit (or a signed digit) is an immediate;
    any other '#' starts a comment.
    """
    if text.lstrip().startswith("#"):
        return ""
    for index, char in enumerate(text):
        if char != "#":
            continue
        nxt = text[index + 1] if index + 1 < len(text) else ""
        nxt2 = text[index + 2] if index + 2 < len(text) else ""
        if nxt.isdigit():
            continue
        if nxt in "+-" and nxt2.isdigit():
            continue
        return text[:index]
    return text


def _parse_int(text: str, line: int, source: str, what: str) -> int:
    token = text[1:] if text.startswith("#") else text
    if not NUMBER_RE.fullmatch(token):
        raise AsmError(f"invalid {what} '{text}'", line, source)
    sign = -1 if token.startswith("-") else 1
    body = token[1:] if token[:1] in "+-" else token
    if body.lower().startswith("0x"):
        value = int(body, 16)
    elif body.lower().startswith("0o"):
        value = int(body, 8)
    else:
        value = int(body, 10)
    return sign * value


def _range(value: int, low: int, high: int, line: int, source: str,
           what: str) -> int:
    if not low <= value <= high:
        raise AsmError(
            f"{what} out of range {low}..{high}: {value}", line, source
        )
    return value


def _parse_register(text: str, line: int, source: str) -> int:
    match = REGISTER_RE.fullmatch(text)
    if not match:
        raise AsmError(
            f"expected register r0..r15, got '{text}'", line, source
        )
    value = int(match.group(1))
    return _range(value, 0, 15, line, source, "register")


def _parse_immediate(text: str, line: int, source: str) -> int:
    if not text.startswith("#"):
        raise AsmError(f"expected immediate '#...', got '{text}'", line, source)
    value = _parse_int(text, line, source, "immediate")
    return _range(value, 0, 0xFFFF, line, source, "immediate")


def _parse_condition(text: str, line: int, source: str) -> int:
    name = text.upper()
    if name not in CONDITIONS:
        raise AsmError(f"unknown condition '{text}'", line, source)
    return CONDITIONS[name]


def _tokenize(text: str) -> list[str]:
    return [token for token in re.split(r"[,\s]+", text.strip()) if token]


def _target(
    text: str,
    labels: dict[str, int],
    line: int,
    source: str,
) -> int:
    if text in labels:
        return labels[text]
    if NUMBER_RE.fullmatch(text) or text.startswith("#"):
        value = _parse_int(text, line, source, "target")
        return _range(value, 0, MAX_MICRO_PC, line, source, "target")
    raise AsmError(f"undefined label '{text}'", line, source)


def _encode(item: SourceLine, labels: dict[str, int], source: str) -> int:
    opcode = OPCODES[item.op]  # validated in the first pass
    cond = 0
    next_pc = (item.pc + 1) & MAX_MICRO_PC
    dst = 0
    src_a = 0
    src_b = 0
    imm = 0
    service = 0
    operands = item.operands
    line = item.line_no
    op = item.op

    if op == "MOVE":
        dst = _parse_register(operands[0], line, source)
        if operands[1].startswith("#"):
            imm = _parse_immediate(operands[1], line, source)
        else:
            src_a = _parse_register(operands[1], line, source)
    elif op == "ALU":
        dst = _parse_register(operands[0], line, source)
        src_a = _parse_register(operands[1], line, source)
        if operands[2].startswith("#"):
            imm = _parse_immediate(operands[2], line, source)
        else:
            src_b = _parse_register(operands[2], line, source)
    elif op == "MEM_RD":
        dst = _parse_register(operands[0], line, source)
        src_a = _parse_register(operands[1], line, source)
        if operands[2].startswith("#"):
            imm = _parse_immediate(operands[2], line, source)
        else:
            src_b = _parse_register(operands[2], line, source)
    elif op == "MEM_WR":
        src_a = _parse_register(operands[0], line, source)
        src_b = _parse_register(operands[1], line, source)
        if not operands[2].startswith("#"):
            raise AsmError(
                "MEM_WR offset must be an immediate in Phase 0",
                line,
                source,
            )
        imm = _parse_immediate(operands[2], line, source)
    elif op == "SERVICE":
        service = _parse_int(operands[0], line, source, "service")
        service = _range(service, 0, 127, line, source, "service")
        dst = _parse_register(operands[1], line, source)
        src_a = _parse_register(operands[2], line, source)
        src_b = _parse_register(operands[3], line, source)
    elif op == "WAIT":
        cond = _parse_condition(operands[0], line, source)
    elif op in ("BRANCH", "CALL"):
        cond = _parse_condition(operands[0], line, source)
        next_pc = _target(operands[1], labels, line, source)
    elif op in ("NOP", "RET", "HALT", "TRAP"):
        pass
    else:  # pragma: no cover - first pass rejects unknown mnemonics
        raise AsmError(f"unknown mnemonic '{op}'", line, source)

    return (
        (opcode << OP_SHIFT)
        | (cond << COND_SHIFT)
        | (next_pc << NEXT_SHIFT)
        | (dst << DST_SHIFT)
        | (src_a << SRC_A_SHIFT)
        | (src_b << SRC_B_SHIFT)
        | (imm << IMM_SHIFT)
        | (service << SERVICE_SHIFT)
        | (0 << FLAGS_SHIFT)
    )


def assemble_text(text: str, source: str = "<memory>") -> Assembly:
    """Assemble source text into words and symbols."""
    parsed: list[SourceLine] = []
    labels: dict[str, int] = {}
    entry_label: str | None = None
    entry_line: int | None = None
    pc = 0

    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = strip_comment(raw).strip()
        if not line:
            continue

        label: str | None = None
        match = LABEL_RE.match(line)
        if match:
            label = match.group(1)
            line = match.group(2).strip()
            if pc > MAX_MICRO_PC:
                raise AsmError(
                    f"label '{label}' is beyond the 12-bit micro-PC",
                    line_no,
                    source,
                )
            if label in labels:
                raise AsmError(
                    f"duplicate label '{label}'",
                    line_no,
                    source,
                )
            labels[label] = pc

        if not line:
            continue

        tokens = _tokenize(line)
        head = tokens[0]

        if head.startswith("."):
            if head == ".entry":
                if len(tokens) != 2:
                    raise AsmError(
                        ".entry expects exactly one label", line_no, source
                    )
                if entry_label is not None:
                    raise AsmError(
                        ".entry is already set at line "
                        f"{entry_line}",
                        line_no,
                        source,
                    )
                entry_label = tokens[1]
                entry_line = line_no
            elif head == ".org":
                if len(tokens) != 2:
                    raise AsmError(
                        ".org expects exactly one address", line_no, source
                    )
                value = _parse_int(tokens[1], line_no, source, ".org address")
                _range(value, 0, MAX_MICRO_PC, line_no, source, ".org address")
                if value < pc:
                    raise AsmError(
                        f".org cannot move backwards (current PC {pc})",
                        line_no,
                        source,
                    )
                pc = value
            else:
                raise AsmError(f"unknown directive '{head}'", line_no, source)
            continue

        op = head.upper()
        if op not in OPCODES:
            raise AsmError(f"unknown mnemonic '{head}'", line_no, source)

        operands = tokens[1:]
        expected = OPERAND_COUNTS[op]
        if len(operands) != expected:
            raise AsmError(
                f"{op} expects {expected} operand(s), got {len(operands)}",
                line_no,
                source,
            )
        if pc > MAX_MICRO_PC:
            raise AsmError(
                "program exceeds the 12-bit micro-PC (4096 words)",
                line_no,
                source,
            )

        parsed.append(SourceLine(line_no, label, op, operands, pc))
        pc += 1

    if entry_label is not None and entry_label not in labels:
        raise AsmError(
            f"undefined .entry label '{entry_label}'",
            entry_line,
            source,
        )

    image_words = (
        max(item.pc for item in parsed) + 1 if parsed else 0
    )
    words = [0] * image_words
    for item in parsed:
        words[item.pc] = _encode(item, labels, source)

    entry_pc = labels[entry_label] if entry_label is not None else 0
    return Assembly(words, labels, entry_label, entry_pc, source)


def assemble_file(path: str | Path) -> Assembly:
    source_path = Path(path)
    text = source_path.read_text(encoding="utf-8")
    return assemble_text(text, str(source_path))


def write_hex(assembly: Assembly, path: str | Path) -> None:
    lines = "".join(f"{word:016x}\n" for word in assembly.words)
    Path(path).write_text(lines, encoding="utf-8")


def write_symbols(assembly: Assembly, path: str | Path) -> None:
    payload = json.dumps(
        assembly.symbol_map(), ensure_ascii=False, indent=2, sort_keys=True
    )
    Path(path).write_text(payload + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Assemble BESM-6 64-bit microcode into $readmemh hex."
    )
    parser.add_argument("input", help="input .micro source")
    parser.add_argument(
        "-o",
        "--output",
        help="output .hex path (default: input with .hex suffix)",
    )
    parser.add_argument(
        "--symbols",
        help="optional JSON symbol map output path",
    )
    args = parser.parse_args(argv)

    try:
        assembly = assemble_file(args.input)
    except (AsmError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    output = (
        Path(args.output)
        if args.output
        else Path(args.input).with_suffix(".hex")
    )
    try:
        write_hex(assembly, output)
        if args.symbols:
            write_symbols(assembly, args.symbols)
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(f"{len(assembly.words)} words -> {output}")
    if args.symbols:
        print(f"symbols -> {args.symbols}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
