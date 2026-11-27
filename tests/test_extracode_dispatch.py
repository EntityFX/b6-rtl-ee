import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from extracode_dispatch import (  # noqa: E402
    ALLOWED_KINDS, ALLOWED_SUPPORT, DISPATCH_TABLE, HALT, HARDWARE, HOSTED, UNSUPPORTED,
    CallbackRegistrationError, DispatchResult, ExtracodeDispatch,
    InvalidExtracodeArgument, MissingExtracodeArgument, UnsupportedExtracode,
    canonical_name,
)
from supervisor_block import extracode_vector  # noqa: E402

EXPECTED_NAMES = (
    "*50", "*51", "*52", "*53", "*54", "*55", "*56", "*57", "*60", "*61",
    "*62", "*63", "*64", "*65", "*66", "*67", "*70", "*71", "*72", "*73",
    "*74", "*75", "*76", "*200", "*210",
)


class _Cell:
    def __init__(self, value=0):
        self.value = value

    def clock(self, value):
        self.value = value


class _Address:
    def __init__(self):
        self.m = [0] * 16

    def get_m(self, index):
        return self.m[index]

    def set_m(self, index, value):
        self.m[index] = value


class _Memory:
    def __init__(self):
        self.words = {}

    def read_math(self, address):
        return self.words.get(address & 0x7FFF, 0)

    def write_math(self, address, value):
        self.words[address & 0x7FFF] = value


class _FakeMachine:
    def __init__(self):
        self.a = _Cell()
        self.address = _Address()
        self.memory = _Memory()
        self.halted = False
        self.extracode = None


class _ForbiddenExtracode:
    """A stand-in that must never be called by the hardware dispatcher."""

    def __init__(self):
        self.called = False

    def __call__(self, *args, **kwargs):
        self.called = True
        raise AssertionError("hosted extracode was called")


class TableTests(unittest.TestCase):
    def test_exact_table_names(self):
        self.assertEqual(tuple(DISPATCH_TABLE), EXPECTED_NAMES)
        self.assertEqual(len(DISPATCH_TABLE), 25)

    def test_every_row_has_kind_vector_and_effects(self):
        for name, entry in DISPATCH_TABLE.items():
            with self.subTest(name=name):
                self.assertEqual(entry.name, name)
                self.assertIn(entry.kind, ALLOWED_KINDS)
                self.assertIn(entry.support, ALLOWED_SUPPORT)
                self.assertEqual(entry.vector, extracode_vector(entry.opcode))
                if entry.opcode <= 0o77:
                    self.assertEqual(entry.vector, 0x140 + entry.opcode)
                self.assertTrue(entry.side_effects)
                self.assertTrue(entry.source)
                self.assertEqual(
                    entry.required_arguments,
                    tuple(spec.key for spec in entry.arguments
                          if spec.required))
                if name == "*74":
                    self.assertEqual(entry.kind, HALT)
                    self.assertEqual(entry.required_arguments, ())
                elif name in ("*73", "*200", "*210"):
                    self.assertEqual(entry.required_arguments, ())
                else:
                    self.assertTrue(entry.required_arguments)
                for spec in entry.arguments:
                    self.assertGreater(spec.bits, 0)
                    self.assertTrue(spec.source)
                    self.assertTrue(spec.description)

    def test_vectors_are_unique_and_in_opcode_order(self):
        vectors = [entry.vector for entry in DISPATCH_TABLE.values()]
        # Known supervisor-vector aliases in current model: *60/*200 -> 0x170, *61/*210 -> 0x171.
        known_aliases = {0x170, 0x171}
        aliased = [v for v in vectors if v in known_aliases]
        non_aliased = [v for v in vectors if v not in known_aliases]
        self.assertEqual(len(non_aliased), len(set(non_aliased)))
        self.assertEqual(sorted(aliased), [0x170, 0x170, 0x171, 0x171])
        self.assertEqual(
            [entry.opcode for entry in DISPATCH_TABLE.values()],
            sorted(entry.opcode for entry in DISPATCH_TABLE.values()))

    def test_canonical_names(self):
        for name in EXPECTED_NAMES:
            self.assertEqual(canonical_name(name), name)
            self.assertEqual(canonical_name(int(name[1:], 8)), name)
            self.assertEqual(canonical_name(name[1:]), name)

    def test_report_table_counts_and_boundaries(self):
        dispatch = ExtracodeDispatch()
        report = dispatch.report()
        json.dumps(report)  # the report must be serialisable

        self.assertEqual(set(report["table"]), set(EXPECTED_NAMES))
        counts = report["counts"]
        self.assertEqual(counts["total"], 25)
        self.assertEqual(sum(counts["kinds"].values()), 25)
        self.assertEqual(counts["kinds"][HALT], 1)
        self.assertEqual(counts["kinds"][HARDWARE],
                         sum(1 for entry in DISPATCH_TABLE.values()
                             if entry.kind == HARDWARE))
        self.assertEqual(counts["kinds"][HOSTED],
                         sum(1 for entry in DISPATCH_TABLE.values()
                             if entry.kind == HOSTED))
        self.assertIn("unsupported", counts["kinds"])
        self.assertEqual(counts["registered_callbacks"], 0)
        self.assertTrue(report["assumptions"])
        self.assertTrue(report["unmodelled"])
        self.assertTrue(report["provenance"])

        for name, row in report["table"].items():
            self.assertEqual(row["name"], name)
            self.assertIn(row["kind"], ALLOWED_KINDS)
            self.assertEqual(row["vector"], extracode_vector(row["opcode"]))
            self.assertIn("required_arguments", row)
            self.assertIn("side_effects", row)
            self.assertIsNone(row["callback"])

    def test_report_reflects_registered_callback(self):
        dispatch = ExtracodeDispatch()

        def callback(entry, arguments, machine):
            return None

        dispatch.register("*70", callback)
        report = dispatch.report()
        self.assertEqual(report["counts"]["registered_callbacks"], 1)
        self.assertEqual(report["counts"]["callback_names"], ["*70"])
        self.assertTrue(report["table"]["*70"]["callback"].endswith("callback"))
        self.assertIsNone(report["table"]["*50"]["callback"])


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.dispatch = ExtracodeDispatch()
        self.machine = _FakeMachine()

    def test_unknown_names_are_explicitly_unsupported(self):
        for name in ("*57", "*77", "*00", "*71", "not-an-extracode"):
            with self.subTest(name=name):
                with self.assertRaises(UnsupportedExtracode) as caught:
                    self.dispatch.dispatch(name, {}, self.machine)
                self.assertEqual(caught.exception.name, canonical_name(name)
                                 if name.startswith("*") else name)

    def test_no_callback_is_unsupported_for_every_non_halt_name(self):
        forbidden = _ForbiddenExtracode()
        self.machine.extracode = forbidden
        for name in EXPECTED_NAMES:
            if name == "*74":
                continue
            with self.subTest(name=name):
                with self.assertRaises(UnsupportedExtracode) as caught:
                    self.dispatch.dispatch(name, {}, self.machine)
                self.assertEqual(caught.exception.name, name)
                self.assertIn(caught.exception.kind,
                              (HARDWARE, HOSTED, "unsupported"))
        self.assertFalse(forbidden.called)
        self.assertFalse(self.machine.halted)
        self.assertEqual(self.dispatch.registered_callbacks, ())

    def test_missing_callback_changes_no_machine_state(self):
        self.machine.a.clock(0o123456)
        self.machine.address.set_m(14, 0o500)
        self.machine.memory.write_math(0o500, 0o777)
        for name in ("*50", "*61", "*64", "*70", "*75"):
            with self.subTest(name=name):
                with self.assertRaises(UnsupportedExtracode):
                    self.dispatch.dispatch(name, {}, self.machine)
                self.assertEqual(self.machine.a.value, 0o123456)
                self.assertEqual(self.machine.address.get_m(14), 0o500)
                self.assertEqual(self.machine.memory.read_math(0o500), 0o777)
                self.assertFalse(self.machine.halted)

    def test_hosted_entry_needs_an_explicit_callback(self):
        with self.assertRaises(UnsupportedExtracode):
            self.dispatch.dispatch("*50", {"eff": 0, "a": 1}, self.machine)

        seen = []

        def callback(entry, arguments, machine):
            seen.append((entry.name, dict(arguments), machine))
            return 0o42

        self.dispatch.register("*50", callback)
        result = self.dispatch.dispatch("*50", {"eff": 0, "a": 1},
                                        self.machine)
        self.assertTrue(result.completed)
        self.assertEqual(result.value, 0o42)
        self.assertEqual(seen[0][0], "*50")
        self.assertEqual(seen[0][1], {"eff": 0, "a": 1})

    def test_halt_is_a_result_not_a_host_exception(self):
        result = self.dispatch.dispatch("*74", {}, self.machine)
        self.assertIsInstance(result, DispatchResult)
        self.assertEqual(result.name, "*74")
        self.assertEqual(result.kind, HALT)
        self.assertEqual(result.status, "halt")
        self.assertTrue(result.halted)
        self.assertTrue(result.is_halt)
        self.assertFalse(result.completed)
        self.assertIsNone(result.callback)
        self.assertIsNone(result.value)
        self.assertTrue(self.machine.halted)
        self.assertEqual(self.dispatch.registered_callbacks, ())

    def test_halt_without_machine_still_returns_signal(self):
        result = self.dispatch.dispatch("*74", None, None)
        self.assertTrue(result.halted)
        self.assertEqual(result.status, "halt")

    def test_halt_callback_registration_is_rejected(self):
        with self.assertRaises(CallbackRegistrationError):
            self.dispatch.register("*74", lambda *args: None)

    def test_callback_receives_entry_arguments_and_machine(self):
        seen = {}
        sentinel = object()

        def callback(entry, arguments, machine):
            seen["entry"] = entry
            seen["arguments"] = dict(arguments)
            seen["machine"] = machine
            return sentinel

        self.dispatch.register("*75", callback)
        result = self.dispatch.dispatch(
            "*75", {"eff": 0o500, "a": 0o123456, "extra": "kept"},
            self.machine)
        self.assertEqual(seen["entry"].name, "*75")
        self.assertEqual(seen["arguments"]["eff"], 0o500)
        self.assertEqual(seen["arguments"]["a"], 0o123456)
        self.assertEqual(seen["arguments"]["extra"], "kept")
        self.assertIs(seen["machine"], self.machine)
        self.assertIs(result.value, sentinel)
        self.assertEqual(result.status, "completed")
        self.assertFalse(result.halted)
        self.assertTrue(result.callback.endswith("callback"))

    def test_callback_can_use_machine_fallback(self):
        self.machine.address.set_m(14, 0o600)
        self.machine.a.clock(0o777777)
        seen = []

        def callback(entry, arguments, machine):
            seen.append(dict(arguments))

        self.dispatch.register("*75", callback)
        self.dispatch.dispatch("*75", None, self.machine)
        self.dispatch.dispatch("*75", {}, self.machine)
        self.assertEqual(seen[0]["eff"], 0o600)
        self.assertEqual(seen[0]["a"], 0o777777)
        self.assertEqual(seen[1]["eff"], 0o600)
        self.assertEqual(seen[1]["a"], 0o777777)

    def test_argument_aliases_are_normalised(self):
        seen = []

        def callback(entry, arguments, machine):
            seen.append(dict(arguments))

        self.dispatch.register("*75", callback)
        self.dispatch.dispatch(
            "*75", {"effective_address": 0o501, "accumulator": 0o123},
            self.machine)
        self.assertEqual(seen[0]["eff"], 0o501)
        self.assertEqual(seen[0]["a"], 0o123)
        self.assertNotIn("effective_address", seen[0])
        self.assertNotIn("accumulator", seen[0])

    def test_conflicting_aliases_are_invalid(self):
        self.dispatch.register("*75", lambda *args: None)
        with self.assertRaises(InvalidExtracodeArgument):
            self.dispatch.dispatch(
                "*75", {"eff": 1, "m14": 2, "a": 3}, self.machine)

    def test_control_word_is_raw_not_zero_operand(self):
        control = 0x123456789ABC
        self.machine.memory.write_math(0, control)
        self.machine.address.set_m(14, 0)
        seen = []

        def callback(entry, arguments, machine):
            seen.append(dict(arguments))
            return 0

        self.dispatch.register("*67", callback)
        self.dispatch.dispatch("*67", None, self.machine)
        self.assertEqual(seen[0]["control_word"], control)

    def test_e70_control_word_from_a_and_from_memory(self):
        control = 0x0F0E0D0C0B0A
        seen = []

        def callback(entry, arguments, machine):
            seen.append(dict(arguments))
            return 0

        self.dispatch.register("*70", callback)
        self.machine.a.clock(control)
        self.machine.address.set_m(14, 0)
        self.dispatch.dispatch("*70", None, self.machine)
        self.assertEqual(seen[0]["control_word"], control)

        self.machine.address.set_m(14, 0o400)
        self.machine.memory.write_math(0o400, control)
        self.dispatch.dispatch("*70", None, self.machine)
        self.assertEqual(seen[1]["control_word"], control)

    def test_missing_and_invalid_arguments_are_explicit(self):
        self.dispatch.register("*50", lambda *args: None)
        with self.assertRaises(MissingExtracodeArgument) as caught:
            self.dispatch.dispatch("*50", {"eff": 1}, None)
        self.assertEqual(caught.exception.name, "*50")
        self.assertEqual(caught.exception.argument, "a")

        for args in ({"eff": 0x8000, "a": 1},
                     {"eff": 1, "a": -1},
                     {"eff": 1, "a": True}):
            with self.subTest(args=args):
                with self.assertRaises(InvalidExtracodeArgument):
                    self.dispatch.dispatch("*50", args, self.machine)

    def test_callback_exception_is_not_swallowed(self):
        def callback(entry, arguments, machine):
            raise RuntimeError("device failed")

        self.dispatch.register("*61", callback)
        with self.assertRaises(RuntimeError):
            self.dispatch.dispatch("*61", {"eff": 1, "a": 0}, self.machine)

    def test_callback_returning_none_is_an_explicit_completion(self):
        calls = []

        def callback(entry, arguments, machine):
            calls.append(entry.name)

        self.dispatch.register("*75", callback)
        result = self.dispatch.dispatch("*75", {"eff": 1, "a": 2},
                                        self.machine)
        self.assertTrue(result.completed)
        self.assertIsNone(result.value)
        self.assertEqual(calls, ["*75"])

    def test_duplicate_replace_and_unregister(self):
        first = lambda *args: 1  # noqa: E731
        second = lambda *args: 2  # noqa: E731
        self.dispatch.register("*70", first)
        with self.assertRaises(CallbackRegistrationError):
            self.dispatch.register("*70", second)
        self.dispatch.register("*70", second, replace=True)
        self.assertIs(self.dispatch.callbacks["*70"], second)
        self.assertIs(self.dispatch.unregister("*70"), second)
        with self.assertRaises(CallbackRegistrationError):
            self.dispatch.unregister("*70")

    def test_unknown_registration_is_rejected(self):
        with self.assertRaises(UnsupportedExtracode):
            self.dispatch.register("*99", lambda *args: None)

    def test_every_non_halt_entry_dispatches_with_a_callback(self):
        values = {"eff": 0o123, "a": 0o456, "control_word": 0o777}
        for name, entry in DISPATCH_TABLE.items():
            if entry.kind in (HALT, UNSUPPORTED):
                continue
            with self.subTest(name=name):
                seen = []

                def callback(entry, arguments, machine, seen=seen):
                    seen.append((entry.name, dict(arguments)))
                    return entry.name

                self.dispatch.register(name, callback, replace=True)
                args = {key: values[key] for key in entry.required_arguments}
                result = self.dispatch.dispatch(name, args, self.machine)
                self.assertEqual(result.name, name)
                self.assertEqual(result.kind, entry.kind)
                self.assertEqual(result.status, "completed")
                self.assertEqual(seen, [(name, args)])


if __name__ == "__main__":
    unittest.main()
