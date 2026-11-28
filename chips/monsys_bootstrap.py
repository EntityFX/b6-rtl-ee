"""C#-compatible MONSYS bootstrap for explicit hosted diagnostics only.

The 12 bootstrap words and table are source-backed by MonsysBootstrapper.Boot.
This prepares a fresh block machine and devices; the guest CPU executes the
bootstrap and the translator. BlockIo/MapDrumToDisk remain host services and
do not prove native I/O or a hardware OS boot.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "harness"))
from block_io import BlockIo, TAPE_MONSYS  # noqa: E402
from machine_core import BlockMachine  # noqa: E402
from monsys_job import DRUM_WORDS, stage_job  # noqa: E402
import dubna  # noqa: E402

BOOT_ENTRY = 0o2010
BOOT_WORDS = (
    0x1A7FFB038602, 0x0080FF000608, 0x0080F3000040, 0xFA5701090000,
    0x138608090000, 0x1F840C02200F, 0x0001CE0381CF, 0x00800F02000E,
    0xE0000200B601, 0x00000F008600, 0xE00000DA03BB, 0xFC0000090000,
)
TABLE_BASE = 0o3000
BOOT_TABLE = (
    183533445462124, 8, 141562122145921, 65536, 824633790471,
    69632, 824633790472, 69633, 824633790493,
)
MONSYS_UNIT = 24
DRUM_UNIT = 1


def prepare_hosted_bootstrap(job_path, monsys_path, *, expected_sha256,
                             hosted_diagnostic=False):
    """Create fresh machine, stage job, mount MONSYS and install bootstrap.

    No output is written to the source job or tape. Explicit opt-in is needed:
    this deliberately uses BlockIo rather than a guest/hardware I/O path.
    Unsupported tape cards and direct raw/assembler paths fail explicitly.
    """
    if hosted_diagnostic is not True:
        raise ValueError("explicit hosted_diagnostic=True is required")
    job_path, monsys_path = Path(job_path).resolve(), Path(monsys_path).resolve()
    data = job_path.read_bytes()
    job = dubna.parse_dub(job_path)
    lines = data.decode("utf-8-sig").splitlines()
    directives = [dubna.parse_control_card(line)[0] for line in lines
                  if line.startswith("*")]
    if "tape" in directives:
        raise ValueError("job tape cards are not supported by this diagnostic")
    if (job.raw_words or (job.execute is None and
            (job.assem or any(d in dubna.ASSEM_DIRECTIVES for d in directives)))):
        raise ValueError("job takes the C# raw/assembler path, not MONSYS bootstrap")
    words = stage_job(lines)
    tape = monsys_path.read_bytes()
    if not tape or len(tape) % (1024 * 6):
        raise ValueError("MONSYS tape must contain complete 1024-word zones")
    digest = hashlib.sha256(tape).hexdigest()
    if not isinstance(expected_sha256, str) or digest != expected_sha256.lower():
        raise ValueError("MONSYS tape SHA-256 mismatch")

    machine = BlockMachine()
    io = BlockIo(machine, tapes_dir=monsys_path.parent, job=job, hosted_e57=True)
    machine.extracode = io
    io.mount_disk(MONSYS_UNIT, monsys_path, monsys_path.parent,
                  volume_id=TAPE_MONSYS)
    io.load_drum(DRUM_UNIT, words + [0] * (DRUM_WORDS - len(words)))
    for base, payload in ((BOOT_ENTRY, BOOT_WORDS), (TABLE_BASE, BOOT_TABLE)):
        for offset, word in enumerate(payload):
            machine.memory.write_math(base + offset, word)
    machine.fetch.branch(BOOT_ENTRY)
    return machine, io, {
        "scope": "hosted-diagnostic-not-hardware-boot",
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "monsys_sha256": digest,
        "staged_words": len(words),
        "bootstrap": "csharp-monsys-boot-words-v1",
        "hardwareOsBootProven": False,
    }
