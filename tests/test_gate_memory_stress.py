"""Independent scenario stress audit of the v2 logical memory slice.

The driver below builds its own deterministic vectors; it never calls
``cpu_internal_netlist.step_inputs``.  Every step is compared against a
separate oracle built on ``PageMap.translate()`` / ``PageMap.is_protected()``,
their NAND mux observations, and a ``FoldedRU5Memory(lanes=50)`` word mirror.
All 673 DFFs are checked after every edge, not just the visible word array.

Scope: logical page map/protection and an eight-word DFF array.  This is not
DRAM: there is no RAS/CAS, refresh, arbitration, delay or pinout model, no
32Kx50 system memory, no I/O and no guest execution.  No electrical or
hardware boot claim is made here.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import cpu_internal_netlist as CIN  # noqa: E402
from candidate_models import FoldedRU5Memory  # noqa: E402
from memory_block import PAGES, PageMap  # noqa: E402
from netlist import Logic  # noqa: E402

PAGE_WORDS = 1024
MASK15 = (1 << 15) - 1
MASK32 = (1 << PAGES) - 1
MASK50 = (1 << CIN.MEMORY_WORD_BITS) - 1
WORDS = CIN.MEMORY_WORDS
EXPECTED_DFF = 673


@dataclass(frozen=True)
class _Vector:
    """One fully specified external input vector for the memory slice."""

    address: int
    data: int
    rz: int
    write: bool
    load_addr: bool
    load_rz: bool
    clear: bool
    label: str = ""

    def __post_init__(self):
        if not 0 <= self.address <= MASK15:
            raise ValueError(f"address out of 15-bit range: {self.address}")
        if not 0 <= self.data <= MASK50:
            raise ValueError(f"data out of 50-bit range: {self.data}")
        if not 0 <= self.rz <= MASK32:
            raise ValueError(f"RZ mask out of 32-bit range: {self.rz}")

    def to_inputs(self, spec):
        inputs = {}
        for bit in range(15):
            inputs[f"io.a{bit}"] = (
                Logic.ONE if (self.address >> bit) & 1 else Logic.ZERO)
        for bit in range(CIN.MEMORY_WORD_BITS):
            inputs[f"io.d{bit}"] = (
                Logic.ONE if (self.data >> bit) & 1 else Logic.ZERO)
        for page in range(PAGES):
            inputs[f"io.rz{page}"] = (
                Logic.ONE if (self.rz >> page) & 1 else Logic.ZERO)
        inputs["io.write"] = Logic.ONE if self.write else Logic.ZERO
        inputs["io.load_addr"] = Logic.ONE if self.load_addr else Logic.ZERO
        inputs["io.load_rz"] = Logic.ONE if self.load_rz else Logic.ZERO
        inputs["io.clear"] = Logic.ONE if self.clear else Logic.ZERO
        if set(inputs) != set(spec.external_inputs):
            raise AssertionError("scenario vector does not drive every external input")
        return inputs


def _clear_vector(label):
    """Conflict-shaped edge: clear asserted together with write and loads."""
    return _Vector(
        address=MASK15, data=MASK50, rz=MASK32,
        write=True, load_addr=True, load_rz=True, clear=True, label=label,
    )


def _page_edge_vectors():
    """All 32 pages at offset 0 and offset 1023, with rotating RZ bits."""
    rng = random.Random(0x50414745)  # "PAGE"
    vectors = []
    for page in range(PAGES):
        for index, offset in enumerate((0, PAGE_WORDS - 1)):
            vectors.append(_Vector(
                address=page * PAGE_WORDS + offset,
                data=rng.getrandbits(CIN.MEMORY_WORD_BITS),
                rz=1 << ((page * 5 + index) % PAGES),
                write=(index == 0 or page % 2 == 0),
                load_addr=True,
                load_rz=True,
                clear=False,
                label=f"page-edge p{page} off{offset}",
            ))
    return vectors


def _boundary_vectors():
    """Mathematical page crossings, including 31 -> 0 at address 0x7FFF."""
    patterns = (
        0, MASK50, 0x555555555555 & MASK50, 0xAAAAAAAAAAAA & MASK50,
    )
    vectors = []
    for page in range(PAGES):
        for index, address in enumerate((
                page * PAGE_WORDS + PAGE_WORDS - 1,
                ((page + 1) % PAGES) * PAGE_WORDS,
        )):
            vectors.append(_Vector(
                address=address,
                data=patterns[(page + index) % len(patterns)],
                rz=(0 if index == 0 else MASK32 ^ (1 << page)),
                write=(page % 3 != 1),
                load_addr=(page % 4 != 3),
                load_rz=(page % 5 != 4),
                clear=False,
                label=f"boundary p{page}->{((page + 1) % PAGES)} addr{address}",
            ))
    return vectors


def _repeat_vectors():
    """Eight writes into each of the eight array words, with write=0 gaps."""
    rng = random.Random(0x52455045)  # "REPE"
    vectors = []
    for word in range(WORDS):
        page = (word * 3 + 1) % PAGES
        address = page * PAGE_WORDS + word  # low three bits select the word
        for repeat in range(8):
            data = (rng.getrandbits(CIN.MEMORY_WORD_BITS) if repeat % 2
                    else ((word + 1) * 0x010101010101) & MASK50)
            vectors.append(_Vector(
                address=address,
                data=data,
                rz=(1 << ((word + repeat) % PAGES)) if repeat % 2 else 0,
                write=(repeat not in (3, 6)),
                load_addr=True,
                load_rz=True,
                clear=False,
                label=f"repeat w{word} #{repeat}",
            ))
    return vectors


def _random_vectors(count=128):
    """Deterministic mixed traffic, including load holds and write holds."""
    rng = random.Random(0x52414E44)  # "RAND"
    vectors = []
    for index in range(count):
        vectors.append(_Vector(
            address=rng.randrange(1 << 15),
            data=rng.getrandbits(CIN.MEMORY_WORD_BITS),
            rz=rng.choice((0, MASK32, rng.getrandbits(PAGES),
                           1 << rng.randrange(PAGES))),
            write=(rng.randrange(4) != 0),
            load_addr=(rng.randrange(8) != 0),
            load_rz=(rng.randrange(8) != 0),
            clear=False,
            label=f"random {index}",
        ))
    return vectors


def build_stress_vectors():
    """323 vectors: 64 page edges + 64 boundaries + 64 repeats + 128 mixed
    traffic, separated by three explicit clear events."""
    vectors = []
    vectors.extend(_page_edge_vectors())
    vectors.append(_clear_vector("clear after page edges"))
    vectors.extend(_boundary_vectors())
    vectors.append(_clear_vector("clear after boundaries"))
    vectors.extend(_repeat_vectors())
    vectors.append(_clear_vector("clear after repeats"))
    vectors.extend(_random_vectors())
    return tuple(vectors)


class _ScenarioOracle:
    """Pre-edge page/protection observation and post-edge DFF prediction.

    ``PageMap`` owns the independent RP/RZ query path; its NAND mux outputs
    are observed on every edge.  ``FoldedRU5Memory(lanes=50)`` mirrors the
    eight DFF words.  Clear wins over every load, exactly like the slice's
    DFF capture contract; a clear also zeroes the storage mirror because the
    words themselves are DFFs in this slice.
    """

    def __init__(self, initial_pages, dff_names):
        self.pages = list(initial_pages)
        self.rz = 0
        self.addr = 0
        self.phys = 0
        self.prot = 0
        self.words = [0] * WORDS
        self.dout = 0
        self.names = frozenset(dff_names)
        self.page_map = PageMap()
        self.page_map.pages = self.pages
        self.page_map.protection = self.rz
        self.storage = FoldedRU5Memory(lanes=CIN.MEMORY_WORD_BITS)
        self.observations = 0

    @staticmethod
    def _bits(inputs, prefix, count):
        value = 0
        for bit in range(count):
            level = inputs[f"{prefix}{bit}"]
            if level is Logic.ONE:
                value |= 1 << bit
            elif level is not Logic.ZERO:
                raise AssertionError(f"non-binary {prefix}{bit}: {level!r}")
        return value

    def expected(self, inputs):
        address = self._bits(inputs, "io.a", 15)
        data = self._bits(inputs, "io.d", CIN.MEMORY_WORD_BITS)
        rz = self._bits(inputs, "io.rz", PAGES)
        write = inputs["io.write"] is Logic.ONE
        load_addr = inputs["io.load_addr"] is Logic.ONE
        load_rz = inputs["io.load_rz"] is Logic.ONE
        clear = inputs["io.clear"] is Logic.ONE

        # The gate slice's pre links see the OLD RP/RZ cells and the NEW
        # external address; the word mirror is read before the edge.
        self.page_map.pages = self.pages
        self.page_map.protection = self.rz
        physical = self.page_map.translate(address)
        protected = self.page_map.is_protected(address // PAGE_WORDS)
        nand_physical = self.page_map.evaluate_translate(address)
        nand_protected = self.page_map.evaluate_protected(address)
        self.observations += 2
        if nand_physical != physical or nand_protected != protected:
            raise AssertionError(
                f"NAND mapping disagrees at {address:#06x}: "
                f"{nand_physical}/{nand_protected} vs {physical}/{protected}")

        target = physical % WORDS  # 1024 is a multiple of 8
        read_value = self.words[target]

        if clear:
            self.pages = [0] * PAGES
            self.rz = 0
            self.addr = 0
            self.phys = 0
            self.prot = 0
            self.words = [0] * WORDS
            self.dout = 0
            for word in range(WORDS):
                self.storage.write_raw(word, 0)
        else:
            if load_addr:
                self.addr = address
            if load_rz:
                self.rz = rz
            self.phys = physical
            self.prot = int(protected)
            if write:
                self.words[target] = data
                self.storage.write_raw(target, data)
            self.dout = read_value

        expected = {}
        for page in range(PAGES):
            for bit in range(5):
                expected[f"rp{page}b{bit}"] = (self.pages[page] >> bit) & 1
            expected[f"rz{page}"] = (self.rz >> page) & 1
        for bit in range(15):
            expected[f"addr{bit}"] = (self.addr >> bit) & 1
            expected[f"phys{bit}"] = (self.phys >> bit) & 1
        expected["prot"] = self.prot
        for word in range(WORDS):
            for bit in range(CIN.MEMORY_WORD_BITS):
                expected[f"word{word}b{bit}"] = (self.words[word] >> bit) & 1
        for bit in range(CIN.MEMORY_WORD_BITS):
            expected[f"dout{bit}"] = (self.dout >> bit) & 1
        if frozenset(expected) != self.names:
            raise AssertionError("oracle does not cover every DFF name")
        return expected


class GateMemoryStressTests(unittest.TestCase):
    def _assert_full_state(self, spec, machine, expected, label):
        state = machine.state()
        self.assertEqual(len(state), len(spec.dff), label)
        for record, level in zip(spec.dff, state):
            name = record["name"]
            self.assertIn(level, (Logic.ZERO, Logic.ONE), f"{label}: {name}")
            self.assertEqual(int(level is Logic.ONE), expected[name],
                             f"{label}: {name}")

    def _run_prefix(self, vectors, spec, machine, oracle):
        for cycle, vector in enumerate(vectors):
            inputs = vector.to_inputs(spec)
            expected = oracle.expected(inputs)
            machine.step(inputs)
            self._assert_full_state(spec, machine, expected,
                                    f"prefix cycle {cycle} {vector.label}")

    def test_stress_all_673_dff_every_cycle(self):
        spec = CIN.build_memory_slice()
        self.assertEqual(spec.kind, "memory")
        self.assertEqual(len(spec.dff), EXPECTED_DFF)
        machine = CIN.GateMachineReference(spec)
        oracle = _ScenarioOracle(CIN.MEMORY_INITIAL_PAGES,
                                 [record["name"] for record in spec.dff])
        vectors = build_stress_vectors()
        self.assertGreaterEqual(len(vectors), 256)

        clears = 0
        no_write = 0
        pages = set()
        offsets = set()
        for cycle, vector in enumerate(vectors):
            inputs = vector.to_inputs(spec)
            expected = oracle.expected(inputs)
            machine.step(inputs)
            self._assert_full_state(spec, machine, expected,
                                    f"cycle {cycle} {vector.label}")
            clears += int(vector.clear)
            no_write += int(not vector.write)
            pages.add(vector.address // PAGE_WORDS)
            offsets.add(vector.address % PAGE_WORDS)

        self.assertEqual(clears, 3)
        self.assertGreater(no_write, 0)
        self.assertEqual(pages, set(range(PAGES)))
        self.assertTrue({0, PAGE_WORDS - 1} <= offsets)
        self.assertEqual(oracle.observations, 2 * len(vectors))
        for word in range(WORDS):
            self.assertEqual(oracle.storage.read_raw(word), oracle.words[word],
                             f"storage word {word}")

    def test_clear_conflict_dominates_write_and_loads(self):
        spec = CIN.build_memory_slice()
        machine = CIN.GateMachineReference(spec)
        oracle = _ScenarioOracle(CIN.MEMORY_INITIAL_PAGES,
                                 [record["name"] for record in spec.dff])
        self._run_prefix(build_stress_vectors()[:8], spec, machine, oracle)
        self.assertTrue(any(word != 0 for word in oracle.words))

        conflict = _clear_vector("clear plus write plus both loads")
        inputs = conflict.to_inputs(spec)
        expected = oracle.expected(inputs)
        machine.step(inputs)
        self.assertTrue(all(level is Logic.ZERO for level in machine.state()))
        self._assert_full_state(spec, machine, expected, "clear conflict")
        for word in range(WORDS):
            self.assertEqual(oracle.storage.read_raw(word), 0, f"word {word}")

    def test_write_deasserted_keeps_word_array(self):
        spec = CIN.build_memory_slice()
        machine = CIN.GateMachineReference(spec)
        oracle = _ScenarioOracle(CIN.MEMORY_INITIAL_PAGES,
                                 [record["name"] for record in spec.dff])
        self._run_prefix(build_stress_vectors()[:12], spec, machine, oracle)

        before_state = tuple(machine.state())
        before_words = list(oracle.words)
        before_storage = tuple(oracle.storage.read_raw(word)
                               for word in range(WORDS))
        hold = _Vector(
            address=MASK15, data=MASK50, rz=MASK32,
            write=False, load_addr=True, load_rz=True, clear=False,
            label="write=0 with changing address/data/rz",
        )
        inputs = hold.to_inputs(spec)
        expected = oracle.expected(inputs)
        machine.step(inputs)
        self.assertEqual(oracle.words, before_words)
        for record, previous, current in zip(
                spec.dff, before_state, machine.state()):
            if record["name"].startswith("word"):
                self.assertEqual(current, previous, record["name"])
                self.assertEqual(int(current is Logic.ONE),
                                 expected[record["name"]], record["name"])
        self.assertEqual(tuple(oracle.storage.read_raw(word)
                               for word in range(WORDS)), before_storage)

    def test_indeterminate_clear_is_not_silently_accepted(self):
        spec = CIN.build_memory_slice()
        machine = CIN.GateMachineReference(spec)
        oracle = _ScenarioOracle(CIN.MEMORY_INITIAL_PAGES,
                                 [record["name"] for record in spec.dff])
        self._run_prefix(build_stress_vectors()[:6], spec, machine, oracle)
        inputs = _Vector(
            address=MASK15, data=MASK50, rz=0,
            write=False, load_addr=True, load_rz=True, clear=False,
            label="X on clear",
        ).to_inputs(spec)
        inputs["io.clear"] = Logic.X
        machine.step(inputs)
        self.assertTrue(any(level is Logic.X for level in machine.state()),
                        "X on clear must propagate, not be treated as a valid edge")


if __name__ == "__main__":
    unittest.main()
