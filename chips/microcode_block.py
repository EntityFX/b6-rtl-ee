"""`cu.microcode`: логический микропоследователь и регистр UCOMMAND.

Source contract: TO-3 §3.2 и §§3.22/3.28 через `ArithmeticPipelineControl.cs`,
`ArithmeticUnitStages.cs`, `ArithmeticErrorControl.cs` и
`ArithmeticStageTransitionKind.cs`. Подтверждены сигналы RPK/PVR/SPOP/IZOP,
general clear, блокировка завершения и четыре перехода стадий АУ. C# прямо
отказывается реконструировать историческую микропрограмму и длительности;
поэтому микroadреса, таблица переходов и биты `UCOMMAND` здесь — явное
проектное допущение, а не паспортный двойник.

Блок владеет 48-битным `UCOMMAND` из единого реестра и внутренним счётчиком
стадий. Он не исполняет команды и не заменяет Python-исполнитель: машина
вызывает `observe()` на каждой интегрированной команде только для фиксации
управляющего слова. Нет задержек, pinout и электрических свойств.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from address_unit import IntCell  # noqa: E402
from frontend import PackageNetlist  # noqa: E402
from netlist import Circuit, Logic, and2, bus_value, mux2, not1, or2  # noqa: E402
from register_map import RegisterBank  # noqa: E402

MASK48 = (1 << 48) - 1
MASK24 = (1 << 24) - 1
OPCODE_COUNT = 80
STAGE_COUNT = 4
IDLE, PREPARED, ACTIVE, COMPLETE = range(STAGE_COUNT)
STAGE_NAMES = ("IDLE", "PREPARED", "ACTIVE", "COMPLETE")

# Порядок сигналов из TO-3 §3.2; бит 2 и дальше — проектная раскладка слова.
CONTROL_NAMES = ("rpk", "pvr", "spop", "izop", "retire", "hold", "clear")
CONTROL_SHIFT = 2
OPCODE_SHIFT = 9
STAGE_SHIFT = 17

# `decoder.kind_of`; "unknown" — явный fallback, не молчаливый пропуск.
KINDS = ("arithmetic", "memory", "index", "control",
         "extracode", "privileged", "unknown")


@dataclass(frozen=True)
class Microinstruction:
    """ROM-entrant; confidence explicitly separates signal facts from layout."""
    name: str
    stage: int
    strobe: str
    next_stage: int
    confidence: str = "assumption"
    source: str = "project microsequence; TO-3 signal order only; not reconstructed"


@dataclass(frozen=True)
class MicroStep:
    """One observed control-word issue; no time or hardware pulse is implied."""
    stage: int
    next_stage: int
    strobes: frozenset
    opcode_index: int
    kind: str
    control_word: int
    rom_name: str


def _not(c, wire):
    return not1(c, wire)


def build_microcode_circuit():
    """NAND network for stage code, issue strobes and next microaddress."""
    c = Circuit("besm6-cu-microcode")
    prepared = c.input("prepared")
    active = c.input("active")
    complete = c.input("complete")
    queued = c.input("queued")
    operand_ready = c.input("operand_ready")
    fault = c.input("fault")
    completion_held = c.input("completion_held")
    general_clear = c.input("general_clear")

    hold_effect = or2(c, fault, completion_held)
    not_hold = _not(c, hold_effect)
    not_clear = _not(c, general_clear)

    # Стадия — проектный код; general clear принудительно возвращает IDLE.
    stage0 = mux2(c, general_clear, or2(c, prepared, complete), c.zero)
    stage1 = mux2(c, general_clear, or2(c, active, complete), c.zero)
    c.output_bus("stage", (stage0, stage1))

    # RPK не выводится из факта Construction: его выдаёт только IDLE без blocking.
    idle = and2(c, not_hold, and2(c, _not(c, prepared),
                                  and2(c, _not(c, active), _not(c, complete))))
    rpk = and2(c, idle, not_clear)
    queued_ready = and2(c, queued, operand_ready)
    pvr = and2(c, rpk, queued_ready)
    spop = and2(c, not_clear,
                and2(c, not_hold, and2(c, prepared, _not(c, active))))
    izop = and2(c, not_clear, and2(c, active, _not(c, completion_held)))
    retire = and2(c, not_clear, and2(c, complete, not_hold))
    hold = or2(c, hold_effect, general_clear)
    c.output("rpk", rpk)
    c.output("pvr", pvr)
    c.output("spop", spop)
    c.output("izop", izop)
    c.output("retire", retire)
    c.output("hold", hold)
    c.output("clear", general_clear)

    # Приоритет next-адреса: clear > retire > pvr > spop > izop > stay.
    def choose(select, when_true, current):
        return mux2(c, select, current, when_true)

    next0, next1 = stage0, stage1
    next0, next1 = choose(izop, c.one, next0), choose(izop, c.one, next1)
    next0, next1 = choose(spop, c.zero, next0), choose(spop, c.one, next1)
    next0, next1 = choose(pvr, c.one, next0), choose(pvr, c.zero, next1)
    next0, next1 = choose(retire, c.zero, next0), choose(retire, c.zero, next1)
    next0, next1 = choose(general_clear, c.zero, next0), choose(general_clear, c.zero, next1)
    c.output_bus("next", (next0, next1))
    return c


class MicrocodeRom:
    """Проектная таблица из 4 стадий × 7 классов команд; тип ПЗУ не выбран."""

    def __init__(self):
        transitions = {
            IDLE: ("rpk", PREPARED),
            PREPARED: ("spop", ACTIVE),
            ACTIVE: ("izop", COMPLETE),
            COMPLETE: ("retire", IDLE),
        }
        self.entries = {}
        for stage in range(STAGE_COUNT):
            strobe, next_stage = transitions[stage]
            for kind in KINDS:
                self.entries[stage, kind] = Microinstruction(
                    name=f"{kind.upper()}_{STAGE_NAMES[stage]}",
                    stage=stage,
                    strobe=strobe,
                    next_stage=next_stage,
                )

    def select(self, stage, kind=None):
        if type(stage) is not int or not 0 <= stage < STAGE_COUNT:
            raise IndexError("Microaddress out of range")
        if kind not in KINDS:
            raise ValueError(f"Unknown instruction kind: {kind!r}")
        return self.entries[stage, kind]

    def report(self):
        return {
            "entries": len(self.entries),
            "stages": STAGE_NAMES,
            "kinds": KINDS,
            "confidence": "assumption",
            "storage": "project control store; ROM part, width and depth not selected",
            "packages": None,
        }


def encode_control_word(stage, next_stage, strobes, opcode_index):
    """Pack a 48-bit project control word; reserved bits stay zero."""
    if type(stage) is not int or not 0 <= stage < STAGE_COUNT:
        raise IndexError("Stage out of range")
    if type(next_stage) is not int or not 0 <= next_stage < STAGE_COUNT:
        raise IndexError("Next microaddress out of range")
    if type(opcode_index) is not int or not 0 <= opcode_index < OPCODE_COUNT:
        raise IndexError("Opcode index out of range")
    if not hasattr(strobes, "__iter__"):
        raise TypeError("strobes must be an iterable of signal names")
    unknown = set(strobes) - set(CONTROL_NAMES)
    if unknown:
        raise ValueError(f"Unknown control signals: {sorted(unknown)}")
    word = (next_stage & 3) | ((stage & 3) << STAGE_SHIFT)
    word |= (opcode_index & 0xFF) << OPCODE_SHIFT
    for index, name in enumerate(CONTROL_NAMES):
        if name in strobes:
            word |= 1 << (CONTROL_SHIFT + index)
    return word & MASK48


def decode_control_word(word):
    if type(word) is not int or not 0 <= word <= MASK48:
        raise ValueError("Control word must fit 48 bits")
    strobes = frozenset(name for index, name in enumerate(CONTROL_NAMES)
                        if word & (1 << (CONTROL_SHIFT + index)))
    return {
        "stage": (word >> STAGE_SHIFT) & 3,
        "next_stage": word & 3,
        "strobes": strobes,
        "opcode_index": (word >> OPCODE_SHIFT) & 0xFF,
        "reserved": word >> (STAGE_SHIFT + 2),
    }


class MicrocodeBlock:
    """Owns UCOMMAND and the project sequencer; never executes guest code."""

    def __init__(self, bank=None, rom=None):
        self.registers = bank or RegisterBank(IntCell)
        self._ucommand = self.registers.register("UCOMMAND")
        self.circuit = build_microcode_circuit()
        self.rom = rom if rom is not None else MicrocodeRom()
        if not hasattr(self.rom, "select") or not hasattr(self.rom, "report"):
            raise TypeError("ROM must provide select() and report()")
        self.packages = PackageNetlist(self.circuit)
        self.stage = IDLE
        self.opcode_index = 0
        self.kind = "unknown"
        self.reset()

    @staticmethod
    def _bit(outputs, name):
        level = outputs[name]
        if level not in (Logic.ZERO, Logic.ONE):
            raise ValueError(f"Output {name} is not deterministic: {level}")
        return 1 if level is Logic.ONE else 0

    def _inputs(self, queued, operand_ready, fault, completion_held, general_clear):
        if not isinstance(queued, bool) or not isinstance(operand_ready, bool):
            raise TypeError("queued and operand_ready must be bool")
        if not isinstance(fault, bool) or not isinstance(completion_held, bool):
            raise TypeError("fault and completion_held must be bool")
        if not isinstance(general_clear, bool):
            raise TypeError("general_clear must be bool")
        return {
            "prepared": int(self.stage == PREPARED),
            "active": int(self.stage == ACTIVE),
            "complete": int(self.stage == COMPLETE),
            "queued": int(queued),
            "operand_ready": int(operand_ready),
            "fault": int(fault),
            "completion_held": int(completion_held),
            "general_clear": int(general_clear),
        }

    def reset(self):
        self.stage = IDLE
        self.opcode_index = 0
        self.kind = "unknown"
        word = encode_control_word(IDLE, IDLE, frozenset(), 0)
        self._ucommand.clock(word)
        return word

    def issue(self, opcode_index, kind="unknown"):
        """Latch the decoded opcode and return to IDLE; no pulse is implied."""
        if type(opcode_index) is not int or not 0 <= opcode_index < OPCODE_COUNT:
            raise IndexError("Opcode index out of range")
        if kind not in KINDS:
            raise ValueError(f"Unknown instruction kind: {kind!r}")
        self.opcode_index = opcode_index
        self.kind = kind
        self.stage = IDLE
        return self.rom.select(self.stage, kind)

    def observe(self, opcode_index, kind="unknown"):
        """Machine hook: record a control word for one integrated instruction.

        `queued=False` keeps the sequencer in IDLE, so observation cannot grant
        a real PVR and cannot change guest-visible machine state.
        """
        self.issue(opcode_index, kind)
        return self.tick(queued=False, operand_ready=False)

    def tick(self, queued=False, operand_ready=False, fault=False,
             completion_held=False, general_clear=False):
        """Evaluate the NAND network, clock UCOMMAND and advance the stage."""
        inputs = self._inputs(queued, operand_ready, fault,
                              completion_held, general_clear)
        outputs = self.circuit.evaluate(inputs)
        strobes = frozenset(name for name in CONTROL_NAMES
                            if self._bit(outputs, name))
        stage = bus_value(outputs, "stage", 2)
        next_stage = bus_value(outputs, "next", 2)
        word = encode_control_word(stage, next_stage, strobes, self.opcode_index)
        self._ucommand.clock(word)
        self.stage = next_stage
        entry = self.rom.select(stage, self.kind)
        return MicroStep(stage=stage, next_stage=next_stage, strobes=strobes,
                         opcode_index=self.opcode_index, kind=self.kind,
                         control_word=word, rom_name=entry.name)

    def read_control_word(self):
        return self._ucommand.value

    def resources(self):
        gates = self.circuit.resources()
        packages = self.packages.report()
        return {
            "nand_gates": gates["nand_gates"],
            "max_logic_depth": gates["max_logic_depth"],
            "packages": packages["packages"],
            "part": packages["part"],
            "unused_nand_sections": packages["unused_sections"],
            "owners": sorted(self.registers.blocks["cu.microcode"]),
            "control_word": {
                "register": "UCOMMAND",
                "bits": 48,
                "layout": "assumption",
                "signals": "TO-3 §3.2 source-backed",
            },
            "microcode": self.rom.report(),
            "unmodelled": ["historical microprogram", "ROM part/timing",
                           "gate delays", "pinout", "electrical BOM"],
            "scope": "logical control-word sequencer; not a timing model",
        }

    def export_netlist(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(self.circuit.export(), indent=2) + "\n")
        return path

    def verify(self):
        """Cross-check 256 input vectors against independent boolean formulas."""
        checked = 0
        for prepared in (0, 1):
            for active in (0, 1):
                for complete in (0, 1):
                    for queued in (0, 1):
                        for operand_ready in (0, 1):
                            for fault in (0, 1):
                                for completion_held in (0, 1):
                                    for general_clear in (0, 1):
                                        inputs = {
                                            "prepared": prepared, "active": active,
                                            "complete": complete, "queued": queued,
                                            "operand_ready": operand_ready,
                                            "fault": fault,
                                            "completion_held": completion_held,
                                            "general_clear": general_clear,
                                        }
                                        out = self.circuit.evaluate(inputs)
                                        hold_effect = bool(fault or completion_held)
                                        stage = (0, 0) if general_clear else (
                                            int(bool(prepared or complete)),
                                            int(bool(active or complete)))
                                        rpk = (not hold_effect and not prepared
                                               and not active and not complete
                                               and not general_clear)
                                        pvr = bool(rpk and queued and operand_ready)
                                        spop = (not general_clear and not hold_effect
                                                and bool(prepared) and not active)
                                        izop = (not general_clear and bool(active)
                                                and not completion_held)
                                        retire = (not general_clear and bool(complete)
                                                  and not hold_effect)
                                        if general_clear:
                                            next_stage = (0, 0)
                                        elif retire:
                                            next_stage = (0, 0)
                                        elif pvr:
                                            next_stage = (1, 0)
                                        elif spop:
                                            next_stage = (0, 1)
                                        elif izop:
                                            next_stage = (1, 1)
                                        else:
                                            next_stage = stage
                                        expected = {
                                            "stage": stage,
                                            "next": next_stage,
                                            "rpk": int(rpk), "pvr": int(pvr),
                                            "spop": int(spop), "izop": int(izop),
                                            "retire": int(retire),
                                            "hold": int(hold_effect or general_clear),
                                            "clear": int(general_clear),
                                        }
                                        for name, value in expected.items():
                                            if name in ("stage", "next"):
                                                actual = tuple(self._bit(out, f"{name}{i}")
                                                               for i in range(2))
                                            else:
                                                actual = self._bit(out, name)
                                            if actual != value:
                                                raise AssertionError(
                                                    f"{name} mismatch for {inputs}: "
                                                    f"{actual} != {value}")
                                            checked += 1
        return {"checked": checked, "gates": len(self.circuit.gates)}


def main():
    block = MicrocodeBlock()
    report = {"resources": block.resources(), "verification": block.verify()}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
