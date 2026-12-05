"""Host-side tests for tools/make_tang60b_sd.py (no hardware)."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))

import dub_loader_image as dl  # noqa: E402
import make_tang60b_sd as mk  # noqa: E402

DUB = ROOT / "examples" / "assem.dub"


def expected_job() -> bytes:
    return dl.le_word_bytes(dl.dub_job_words(dl.read_dub_lines(DUB)))


def tiny_options(**overrides) -> mk.BuildOptions:
    opts = mk.BuildOptions(
        dub=DUB,
        no_media=True,
        base_sector=512,
        partition_lba=64,
        media_sectors=400,
    )
    for key, value in overrides.items():
        setattr(opts, key, value)
    return opts


class TinyImageTests(unittest.TestCase):
    def test_builds_tiny_image_and_lists_directory(self):
        result = mk.build_image(tiny_options())
        blob = result.blob
        self.assertEqual(len(blob), 912 * 512)
        self.assertEqual(blob[510:512], b"\x55\xAA")
        self.assertEqual(blob[450], 0x06)
        self.assertEqual(result.info["mediaBaseLba"], 512)
        self.assertEqual(result.info["job"]["words"], 40)
        self.assertEqual(result.info["rootEntries"],
                         ["ASSEM.DUB", "MANIFEST.TXT", "LAYOUT.TXT"])
        self.assertEqual(len(result.info["sha256"]), 64)

        # The job must also exist at drum 1 inside the raw media map.
        job = expected_job()
        off = 512 * 512 + mk.JOB_DRUM_WORD_BASE * 6
        self.assertEqual(blob[off:off + len(job)], job)

        listed = mk.list_image_from_bytes(blob)
        self.assertEqual(listed["rootEntries"],
                         ["ASSEM.DUB", "MANIFEST.TXT", "LAYOUT.TXT"])
        self.assertEqual(listed["fatBits"], 16)

    def test_prebuilt_job_image_is_packaged(self):
        job = expected_job()
        with tempfile.TemporaryDirectory(prefix="tang60b-job-") as tmp:
            job_path = Path(tmp) / "tiny.job"
            job_path.write_bytes(job)
            result = mk.build_image(tiny_options(dub=None, job=job_path))
            self.assertIn("TINY.JOB", result.info["rootEntries"])
            self.assertEqual(result.info["job"]["fatName"], "TINY.JOB")
            off = 512 * 512 + mk.JOB_DRUM_WORD_BASE * 6
            self.assertEqual(result.blob[off:off + len(job)], job)

    def test_examples_dir_recursive_and_manifest(self):
        opts = mk.BuildOptions(
            examples_dir=ROOT / "examples",
            no_media=True,
            base_sector=1024,
            partition_lba=64,
            partition_sectors=960,
            media_sectors=400,
        )
        result = mk.build_image(opts)
        self.assertEqual(result.info["dubCount"], 13)
        self.assertEqual(result.info["dubManifest"], "MANIFEST.TXT")
        self.assertIn("MANIFEST.TXT", result.info["rootEntries"])
        self.assertEqual(sum(1 for n in result.info["rootEntries"]
                             if n.endswith(".DUB")), 13)
        fat_names = {j["fatName"] for j in result.info["jobs"]}
        for name in ("ALGOL.DUB", "ASSEM.DUB", "DHRYB.DUB",
                     "DHRY10.DUB", "FORTRAN.DUB", "FTN.DUB"):
            self.assertIn(name, fat_names)
        # The manifest maps every 8.3 name back to a source path.
        manifest = next(f for f in result.info["files"]
                        if f["name"] == "MANIFEST.TXT")
        self.assertGreater(manifest["bytes"], 100)
        self.assertTrue(all(j["source"].endswith(".dub")
                            for j in result.info["jobs"]))

    def test_dry_run_writes_nothing_and_build_list_cli(self):
        with tempfile.TemporaryDirectory(prefix="tang60b-cli-") as tmp:
            out = Path(tmp) / "sd.img"
            common = [
                sys.executable, str(TOOLS / "make_tang60b_sd.py"),
                "--dub", str(DUB), "--no-media",
                "--base-sector", "512", "--partition-lba", "64",
                "--media-sectors", "400", "--out", str(out),
            ]
            dry = subprocess.run(common + ["--dry-run"], cwd=ROOT,
                                 capture_output=True, text=True)
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertFalse(out.exists(), "dry-run must not write the image")
            plan = json.loads(dry.stdout)
            self.assertTrue(plan["dryRun"])
            self.assertEqual(plan["rootEntries"],
                             ["ASSEM.DUB", "MANIFEST.TXT", "LAYOUT.TXT"])

            build = subprocess.run(common + ["--force"], cwd=ROOT,
                                   capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            self.assertTrue(out.is_file())
            manifest = out.with_name("sd.manifest.json")
            self.assertTrue(manifest.is_file())

            listing = subprocess.run(
                [sys.executable, str(TOOLS / "make_tang60b_sd.py"),
                 "--list", str(out)],
                cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(listing.returncode, 0,
                             listing.stdout + listing.stderr)
            names = json.loads(listing.stdout)["rootEntries"]
            self.assertEqual(names, ["ASSEM.DUB", "MANIFEST.TXT", "LAYOUT.TXT"])


if __name__ == "__main__":
    unittest.main()

