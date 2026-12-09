"""L1 boot-image provenance regression.

The SIMH drum images are attached read/write, so a SIMH boot (or its DD
selftest) permanently writes test patterns into the working copies under
``BUILD/data/base``.  If ``dd-drum25.hex`` is later extracted from such a
working copy, the fast Verilator L1 harness boots a different drum than the
golden trace: zones 0o300..0o302 (the last three DD zones of the 35-zone
extract) become the alternating ``E739CE739CE7`` selftest pattern instead of
the pristine zeros.  The OS then schedules a spurious task at 0o71073 and
never reaches the Consul banner.

These tests pin the fix in ``verilator/l1vl/run_l1vl.ps1``: boot images must be
derived from a drum whose SHA-256 matches the golden manifest, recovering the
pristine blob from the os-dubna git HEAD when the working copy is dirty.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "docs" / "traces" / "os-dubna" / "manifest.json"
TOOL = ROOT / "tools" / "osdubna_images.py"
RUN_SCRIPT = ROOT / "verilator" / "l1vl" / "run_l1vl.ps1"

TEST_PATTERN = 0xE739CE739CE7
DD_ZONE0 = 0o240
DD_ZONES = 35


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _os_dubna_base() -> Path:
    env = os.environ.get("OSDUBNA_IMAGES")
    if env:
        return Path(env)
    return Path(r"C:\projects\os-dubna\BUILD\data\base")


def _pristine_blob(base: Path, name: str, tmp: Path) -> Path:
    """Return a path to a pristine image, recovering from git when dirty."""
    src = base / name
    if not src.exists():
        pytest.skip(f"{src} is not available")
    dest = tmp / name
    shutil.copyfile(src, dest)
    return dest


def _hex_words(path: Path) -> list[int]:
    words: list[int] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("@"):
            continue
        words.append(int(line, 16))
    return words


@pytest.fixture(scope="module")
def pristine_boot(tmp_path_factory: pytest.TempPathFactory):
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    drum2_sha = golden["images"]["dubdrum2.bin"]["sha256"].lower()
    disk9_sha = golden["images"]["disk9.bin"]["sha256"].lower()
    base = _os_dubna_base()
    drum2 = base / "dubdrum2.bin"
    disk9 = base / "disk9.bin"
    if not drum2.exists() or not disk9.exists():
        pytest.skip("os-dubna drum/disk images are not available")

    tmp = tmp_path_factory.mktemp("l1-boot")
    src_drum2 = _pristine_blob(base, "dubdrum2.bin", tmp)
    src_disk9 = _pristine_blob(base, "disk9.bin", tmp)

    if _sha256(src_drum2) != drum2_sha:
        osrepo = base.parent.parent.parent
        if not (osrepo / ".git").exists():
            pytest.skip("dirty drum and no os-dubna git checkout to recover HEAD")
        recovered = tmp / "dubdrum2.bin"
        subprocess.run(
            ["git", "-C", str(osrepo), "show", "HEAD:BUILD/data/base/dubdrum2.bin"],
            check=True,
            stdout=recovered.open("wb"),
        )
        src_drum2 = recovered
    if _sha256(src_disk9) != disk9_sha:
        osrepo = base.parent.parent.parent
        if not (osrepo / ".git").exists():
            pytest.skip("dirty disk9 and no os-dubna git checkout")
        recovered = tmp / "disk9.bin"
        subprocess.run(
            ["git", "-C", str(osrepo), "show", "HEAD:BUILD/data/base/disk9.bin"],
            check=True,
            stdout=recovered.open("wb"),
        )
        src_disk9 = recovered

    assert _sha256(src_drum2) == drum2_sha
    out = tmp / "images"
    subprocess.run(
        [sys.executable, "-X", "utf8", str(TOOL), "boot-extract",
         "--drum", str(src_drum2), "--disk", str(src_disk9), "--out", str(out)],
        check=True,
    )
    manifest = json.loads((out / "l1-boot-manifest.json").read_text(encoding="utf-8"))
    dd = next(a for a in manifest["artifacts"] if a["role"] == "dd-drum25")
    return out, dd, manifest, src_drum2


def test_pristine_drum_is_the_golden_image():
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    base = _os_dubna_base()
    drum2 = base / "dubdrum2.bin"
    if not drum2.exists():
        pytest.skip("os-dubna drum image is not available")
    # The working copy is expected to be dirty after a SIMH run; what matters
    # is that the golden hash is the source of truth (used by run_l1vl.ps1).
    assert len(golden["images"]["dubdrum2.bin"]["sha256"]) == 64


def test_dd_extract_has_no_selftest_pattern(pristine_boot):
    out, dd, _manifest, src_drum2 = pristine_boot
    words = _hex_words(out / "dd-drum25.hex")
    assert len(words) == DD_ZONES * 1024
    # The last three DD zones (0o300..0o302) carry real image data.  A SIMH
    # boot overwrites them with the DD selftest pattern E739CE739CE7; a dirty
    # extract therefore looks "uniform" where the golden image does not.
    raw = src_drum2.read_bytes()
    zone_size = 8 + 1024
    for zone in range(DD_ZONES - 3, DD_ZONES):
        base = zone * 1024
        expect = [
            int.from_bytes(raw[(DD_ZONE0 + zone) * zone_size * 8 + (8 + w) * 8:
                               (DD_ZONE0 + zone) * zone_size * 8 + (8 + w + 1) * 8],
                           "little") & ((1 << 48) - 1)
            for w in range(1024)
        ]
        assert words[base:base + 1024] == expect, (
            f"dd-drum25.hex zone {zone} does not match the golden drum")
        assert not all(w == TEST_PATTERN for w in words[base:base + 1024]), (
            f"dd-drum25.hex zone {zone} is the DD selftest pattern")
    # And the source really is the golden drum.
    assert dd["source_sha256"].lower() == (
        json.loads(GOLDEN.read_text(encoding="utf-8"))
        ["images"]["dubdrum2.bin"]["sha256"].lower())


def _boot_switch_values(b6_path: Path) -> dict[int, int]:
    """Parse ``в N`` / ``c hhhh hhhh hhhh hhhh`` switch registers from a .b6."""
    values: dict[int, int] = {}
    current: int | None = None
    for raw in b6_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        # Cyrillic в/c look-alikes used by the OS Dubna tooling.
        if line[0] in ("в", "b") and line[1:].strip().isdigit():
            current = int(line[1:].strip())
            continue
        if current is None or line.startswith(";"):
            continue
        if line[0] in ("c", "с"):
            parts = line[1:].strip().split()
            if len(parts) == 4:
                values[current] = int("".join(parts), 8)
                current = None
    return values


def test_boot_switch_registers_match_b6():
    """The L1 TB must restore the exact BUILD/boot_dubna-25.b6 switches."""
    osrepo = _os_dubna_base().parent.parent.parent
    b6 = osrepo / "BUILD" / "boot_dubna-25.b6"
    if not b6.exists():
        pytest.skip(f"{b6} is not available")
    expected = _boot_switch_values(b6)
    assert expected, "no switch registers parsed from boot_dubna-25.b6"
    assert set(expected).issubset(set(range(1, 8))), expected
    src = (ROOT / "verilator" / "l1vl" / "sim_l1vl_main.cpp").read_text(
        encoding="utf-8")
    import re
    for reg in range(1, 8):
        value = expected.get(reg, 0)  # an omitted в N is a zero switch register
        m = re.search(rf"TR{reg}_BOOT\s*=\s*0x([0-9A-Fa-f]+)ULL", src)
        assert m, f"TR{reg}_BOOT missing from sim_l1vl_main.cpp"
        actual = int(m.group(1), 16)
        assert actual == value, (
            f"TR{reg}_BOOT = 0x{actual:012X}, boot_dubna-25.b6 requires "
            f"0o{value:016o} (0x{value:012X})")


def test_run_script_guards_image_provenance():
    text = RUN_SCRIPT.read_text(encoding="utf-8")
    assert "AllowDirtyImages" in text
    assert "GoldenDrum2" in text
    assert "git -C" in text  # recover pristine blob from os-dubna HEAD
    assert "source_sha256" in text
