"""Contract tests for runtime-tape plusarg mapping in ``tools/dub_regression.py``.

BEMSH mounts ``tapes/bemsh.739`` from the guest through E57, after the C#
fixture has already captured Disk 24 (MONSYS) and Drum 1.  The RTL therefore
needs an extra ``+VOLUME<n>`` catalog entry with the real tape id.  These tests
never invoke the C# bridge or RTL; they lock down the job-name/tape table and
the catalog-slot allocation rules.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import dub_regression  # noqa: E402


def write_volume_bin(path: Path, words: int = 2) -> None:
    path.write_bytes(b"".join(
        (0x100000000000 + index).to_bytes(6, "big")
        for index in range(words)))


def write_hex_stub(path: Path) -> None:
    path.write_text("@000000\n000000000001\n", encoding="ascii")


def disk(unit: int, volume_id: int, file: str, *,
         read_only: bool = True) -> dict:
    return {"kind": "Disk", "unit": unit, "volumeId": volume_id,
            "readOnly": read_only, "file": file}


class RuntimeTapeRequirementTests(unittest.TestCase):
    def test_bemsh_job_requires_read_only_bemsh_tape(self):
        names = dub_regression.runtime_tape_requirements(
            ROOT / "examples/bemsh.dub")
        self.assertEqual(names, ["bemsh.739"])
        info = dub_regression.KNOWN_TAPES["bemsh.739"]
        self.assertEqual(info["volumeId"], 0x929CF08636D9)
        self.assertTrue(info["readOnly"])

    def test_b_compiler_job_maps_channel_7_to_b_tape(self):
        names = dub_regression.runtime_tape_requirements(
            ROOT / "examples/b/hello.dub")
        self.assertEqual(names, ["b.7"])
        self.assertEqual(
            dub_regression.KNOWN_TAPES["b.7"]["volumeId"], 0x880000000007)

    def test_library_cards_map_to_librar_tapes(self):
        cards = {
            "*tape:12/librar.12,40": "librar.12",
            "*tape:37/librar,40": "librar.37",
            "*library:12": "librar.12",
            "*library:37": "librar.37",
        }
        with tempfile.TemporaryDirectory(prefix="dub_tapes_") as tmp:
            for index, (card, expected) in enumerate(cards.items()):
                job = Path(tmp) / f"job{index}.dub"
                job.write_text(f"*name test\n{card}\n*execute\n",
                               encoding="utf-8")
                self.assertEqual(
                    dub_regression.runtime_tape_requirements(job),
                    [expected], card)

    def test_unknown_job_has_no_runtime_tape(self):
        self.assertEqual(
            dub_regression.runtime_tape_requirements(
                ROOT / "examples/pascal.dub"), [])


class RuntimeTapeSlotTests(unittest.TestCase):
    def make_plan(self, tmp: Path, media: list[dict], tapes: list[str], *,
                  tape_files: tuple[str, ...] = ("bemsh.739",)):
        rtl_dir = tmp / "rtl"
        csharp_dir = tmp / "csharp"
        tape_dir = tmp / "tapes"
        for directory in (rtl_dir, csharp_dir, tape_dir):
            directory.mkdir()
        for item in media:
            write_hex_stub(rtl_dir / item["file"])
        for name in tape_files:
            write_volume_bin(tape_dir / name)
        fixture = {"media": media}
        return dub_regression.build_media_plan(
            rtl_dir, fixture, csharp_dir, {"media": []},
            runtime_tapes=tapes, tape_dir=tape_dir), rtl_dir

    def test_bemsh_uses_first_free_volume_slot_with_real_id(self):
        media = [disk(24, 0xB6FBB3E73009, "disk-24.hex")]
        with tempfile.TemporaryDirectory(prefix="dub_tapes_") as tmp:
            tmp = Path(tmp)
            (plusargs, plan), rtl_dir = self.make_plan(
                tmp, media, ["bemsh.739"])
            expected = rtl_dir / "tape-1-bemsh.739.hex"
            self.assertIn(f"+VOLUME1={expected}", plusargs)
            self.assertIn("+VOLUME1_ID=929CF08636D9", plusargs)
            self.assertIn("+VOLUME1_RW=0", plusargs)
            self.assertIn("+VOLUME1_PRESENT=1", plusargs)
            self.assertEqual(expected.read_text(encoding="ascii").splitlines()[0],
                             "@000000")
            runtime = [entry for entry in plan
                       if entry["kind"] == "RuntimeTape"]
            self.assertEqual(runtime[0]["slot"], 1)
            self.assertEqual(runtime[0]["volumeId"], 0x929CF08636D9)
            self.assertTrue(runtime[0]["readOnly"])

    def test_runtime_tape_skips_slot_already_held_by_fixture(self):
        media = [
            disk(24, 0xB6FBB3E73009, "disk-24.hex"),
            disk(31, 0x880000000007, "disk-31.hex"),
        ]
        with tempfile.TemporaryDirectory(prefix="dub_tapes_") as tmp:
            (plusargs, plan), _ = self.make_plan(
                Path(tmp), media, ["b.7"], tape_files=("b.7",))
        self.assertIn("+VOLUME1_ID=880000000007", plusargs)
        self.assertFalse(any(arg.startswith("+VOLUME2=") for arg in plusargs))
        skipped = [entry for entry in plan
                   if entry["kind"] == "RuntimeTape"]
        self.assertEqual(skipped[0]["slot"], None)
        self.assertIn("already mounted", skipped[0]["skipped"])

    def test_missing_runtime_tape_is_tool_error(self):
        media = [disk(24, 0xB6FBB3E73009, "disk-24.hex")]
        with tempfile.TemporaryDirectory(prefix="dub_tapes_") as tmp:
            with self.assertRaisesRegex(dub_regression.JobError,
                                        r"runtime tape image is missing"):
                self.make_plan(Path(tmp), media, ["bemsh.739"],
                               tape_files=())

    def test_slot_overflow_is_explicit(self):
        media = [
            disk(24, 0xB6FBB3E73009, "disk-24.hex"),
            disk(30, 0x000000000030, "disk-30.hex"),
            disk(31, 0x000000000031, "disk-31.hex"),
        ]
        with tempfile.TemporaryDirectory(prefix="dub_tapes_") as tmp:
            with self.assertRaisesRegex(dub_regression.UnsupportedError,
                                        r"all 2 extra \+VOLUME slots"):
                self.make_plan(Path(tmp), media, ["bemsh.739"])


if __name__ == "__main__":
    unittest.main()
