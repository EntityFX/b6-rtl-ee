#!/usr/bin/env python3
"""Run every BESM-6 ``.dub`` example through the C# reference and the RTL harness.

What this tool does
-------------------
For each discovered job it creates a *fresh* directory below ``--out-root`` and:

1. exports the load-time C# fixture and executes the C# reference with
   ``tools/CSharpBridge`` (built ``.exe`` when present, otherwise
   ``dotnet run --project tools/CSharpBridge``);
2. converts the fixture to RTL images with ``tools/export_rtl_fixture.py`` and
   rewrites drum images to absolute drum-bank addresses (``+DRUM1`` expects
   ``@008000`` because ``$readmemh`` uses absolute array indices);
3. maps the fixture's media mounts to the simulator plusargs:
   disk unit 24 -> ``+DISK`` (+ ``+TAPE_ID``/``+DISK_RW``); other disk units
   (for example the B tape on unit 31) -> ``+VOLUME1/2`` (+ ``_ID``/``_RW``);
   drums 0/1/14/16/17 -> ``+DRUM*``;
   known runtime tapes requested by the job but absent from the load-time
   fixture (for example ``bemsh.739``) -> the next free ``+VOLUME<n>``
   catalog slot (+ ``_ID``/``_RW``/``_PRESENT``) from the local ``tapes/``
   directory.  A missing runtime image is a ``TOOL_ERROR``; when all catalog
   slots are already used by fixture media the job is ``UNSUPPORTED``;
4. compiles ``besm6_machine_tb`` once and runs every job with ``+EXPECT=3``,
   ``+BOOTK`` from the fixture, ``+MAXC``, ``+PRINT_DEFERRED=1``,
   ``+CHAROUT`` and ``+DUMPMEM``.  With ``--hybrid-exe PATH`` the compile is
   skipped and the prebuilt hybrid machine executable is run with the same
   plusargs and the same parser/comparisons;
5. compares STOP/blocker/timeout, K/H/A/Y/R/C, the 32K-word final memory and
   the decoded ``*64``/``*71`` output against the C# reference.

Statuses are deliberately strict:

``PASS``
    RTL reached STOP and K/H/A/Y/R/C, every final-memory word and the decoded
    output all equal the C# reference.  M1..M15 are reported but do not by
    themselves decide PASS (they are still listed as a warning on mismatch).
``BLOCKED``
    RTL reached a trap or a non-halting blocker, or it stopped but one of the
    required comparisons failed.
``UNSUPPORTED``
    RTL reported an unsupported CPU/wrapper opcode or the fixture needs a media
    mount the current simulation memory model cannot represent.
``TIMEOUT``
    RTL hit ``+MAXC`` (or the C# reference hit its instruction limit).
``TOOL_ERROR``
    Build/export/parse/invocation failure, including a missing input image.

This is a hosted functional fixture comparison.  It is not a native MONSYS OS
boot and says nothing about synthesis or timing.

Examples
--------
List the jobs without running them::

    python -X utf8 tools/dub_regression.py --list --out-root "%TEMP%\\dub-reg"

Run one short job with explicit limits::

    python -X utf8 tools/dub_regression.py ^
        --out-root "%TEMP%\\dub-reg" --only assem ^
        --instr-limit 2000000 --maxc 6000000

Run all jobs (long; allocate a fresh output root)::

    python -X utf8 tools/dub_regression.py --out-root D:\\besm6-regression

Run all jobs through a prebuilt hybrid Verilator executable (no Icarus
compile; same plusargs and comparisons)::

    python -X utf8 tools/dub_regression.py --out-root "%TEMP%\\dub-hybrid" ^
        --hybrid-exe "%TEMP%\\opencode\\vlmachine\\hybrid\\build\\Vbesm6_machine_tb.exe"
"""
from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import gost_decode  # noqa: E402  (legacy GOST-only helper)
import mixed_output_compare  # noqa: E402
import rtl_sim  # noqa: E402


STATUS_PASS = "PASS"
STATUS_BLOCKED = "BLOCKED"
STATUS_UNSUPPORTED = "UNSUPPORTED"
STATUS_TIMEOUT = "TIMEOUT"
STATUS_TOOL_ERROR = "TOOL_ERROR"

DRUM_PLUSARG = {0: "DRUM0", 1: "DRUM1", 14: "DRUM14",
                16: "DRUM16", 17: "DRUM17"}
DRUM_WORDS = 32768
DISK_UNIT = 24
DISK_WORDS = 288 * 1024       # one dense catalog volume in the RTL model
MAX_VOLUME_SLOTS = 3          # slot 0 is reserved for +DISK
MAX_EXTRA_DISK_VOLUMES = MAX_VOLUME_SLOTS - 1

# Known runtime tape images.  They are not part of the load-time fixture, but
# the guest mounts them through E57 ASSIGN by exact volume id, so the RTL needs
# the same catalog entry the C# TapeMountService resolves from ``tapes/``.
# All bundled runtime images are read-only compiler/library media.
KNOWN_TAPES: dict[str, dict] = {
    "monsys.9": {"volumeId": 0xB6FBB3E73009, "readOnly": True},
    "librar.12": {"volumeId": 0xB298B2872012, "readOnly": True},
    "librar.37": {"volumeId": 0xB298B2872037, "readOnly": True},
    "bemsh.739": {"volumeId": 0x929CF08636D9, "readOnly": True},
    "b.7": {"volumeId": 0x880000000007, "readOnly": True},
}

# Same channel -> tape mapping as Besm6.Runtime.Storage.TapeImage.
# ``*tape:<octal channel>/<name>[,zone]`` in a .dub job card.
RUNTIME_TAPE_BY_CHANNEL = {
    7: "b.7",           # 007 oct
    9: "monsys.9",      # 011 oct
    10: "librar.12",    # 012 oct
    31: "librar.37",    # 037 oct
    217: "bemsh.739",   # 0331 oct
}

# Jobs whose compiler wrapper requests a known tape without declaring a
# ``*tape`` card.  Patterns are matched against the project-relative path.
JOB_RUNTIME_TAPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("examples/bemsh.dub", ("bemsh.739",)),
    ("examples/b/*.dub", ("b.7",)),
)


def _tape_name_from_mount(name: str, channel: int | None = None) -> str | None:
    """Resolve a .dub tape name/channel to a bundled tape file name."""
    if channel is not None and channel in RUNTIME_TAPE_BY_CHANNEL:
        return RUNTIME_TAPE_BY_CHANNEL[channel]
    lowered = (name or "").strip().lower()
    if "monsys" in lowered or lowered == "9":
        return "monsys.9"
    if "librar" in lowered:
        return "librar.12" if "12" in lowered else "librar.37"
    if "bemsh" in lowered or "dispac" in lowered:
        return "bemsh.739"
    if lowered == "b" or lowered.startswith("b/"):
        return "b.7"
    return None


def runtime_tape_requirements(job: Path) -> list[str]:
    """Return known tapes a job mounts at runtime (not from its initial fixture).

    Sources are the job's own ``*bemsh`` / ``*tape`` / ``*library`` cards plus
    the small explicit job-name table above.  Unknown names are ignored here;
    the media planner still refuses an unresolved known requirement rather than
    inventing a mount.
    """
    names: list[str] = []

    def add(name: str | None) -> None:
        if name and name not in names:
            names.append(name)

    try:
        lines = job.read_text(
            encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise JobError(f"cannot read job script {job}: {exc}") from exc

    for raw in lines:
        text = raw.strip()
        if not text.startswith("*"):
            continue
        lowered = text.lower()
        if lowered.startswith("*bemsh") or lowered.startswith("*dispac"):
            add("bemsh.739")
        elif lowered.startswith("*tape"):
            argument = (text.split(":", 1)[1] if ":" in text
                        else text[5:]).strip()
            channel: int | None = None
            mount = argument
            if "/" in argument:
                channel_text, mount = argument.split("/", 1)
                try:
                    channel = int(channel_text.strip(), 8)
                except ValueError:
                    channel = None
            mount = mount.split(",", 1)[0].strip()
            add(_tape_name_from_mount(mount, channel))
        elif lowered.startswith("*librar") or lowered.startswith("*library"):
            argument = (text.split(":", 1)[1] if ":" in text
                        else text.split(None, 1)[-1]).strip()
            if argument in ("12", "012"):
                add("librar.12")
            elif argument in ("37", "037"):
                add("librar.37")

    try:
        relative = job.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        relative = job.as_posix()
    for pattern, tapes in JOB_RUNTIME_TAPES:
        if (fnmatch.fnmatch(relative, pattern)
                or fnmatch.fnmatch(job.name, pattern)):
            for tape in tapes:
                add(tape)
    return names


class JobError(RuntimeError):
    """A job-specific refusal (bad input, missing image, tool failure)."""


class UnsupportedError(JobError):
    """The fixture needs something the current RTL simulation cannot model."""


def iso_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def run_command(command: list[str], *, cwd: Path, timeout: float,
                log_path: Path) -> subprocess.CompletedProcess[str]:
    """Run a command, capture text output and always leave a log behind."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    try:
        result = subprocess.run(
            command, cwd=str(cwd), capture_output=True, text=True,
            timeout=timeout, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - started
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        log_path.write_text(
            f"$ {' '.join(command)}\n"
            f"[host timeout after {elapsed:.1f}s]\n"
            f"--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}\n",
            encoding="utf-8")
        raise JobError(
            f"host timeout after {elapsed:.1f}s: {log_path}") from exc
    elapsed = time.monotonic() - started
    log_path.write_text(
        f"$ {' '.join(command)}\n"
        f"[exit {result.returncode} in {elapsed:.1f}s]\n"
        f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}\n",
        encoding="utf-8")
    return result


def words_from_bin(path: Path) -> list[int]:
    data = path.read_bytes()
    if len(data) % 6:
        raise JobError(f"{path}: size is not a multiple of six bytes")
    return [int.from_bytes(data[i:i + 6], "big") for i in range(0, len(data), 6)]


def write_absolute_drum_hex(source: Path, destination: Path, unit: int) -> int:
    """Write a drum image at its absolute bank address (unit * 32768)."""
    words = words_from_bin(source)
    if len(words) > DRUM_WORDS:
        raise JobError(
            f"{source}: {len(words)} words exceeds a {DRUM_WORDS}-word drum")
    lines = [f"@{unit * DRUM_WORDS:06X}"]
    lines.extend(f"{word & ((1 << 48) - 1):012X}" for word in words)
    destination.write_text("\n".join(lines) + "\n", encoding="ascii")
    return len(words)


def write_disk_hex(source: Path, destination: Path) -> int:
    """Write a relative disk/volume image for ``+VOLUME<n>`` loading."""
    words = words_from_bin(source)
    if len(words) > DISK_WORDS:
        raise UnsupportedError(
            f"{source.name}: {len(words)} words exceeds the {DISK_WORDS}-word "
            f"dense catalog volume in besm6_media_mem_sim")
    lines = ["@000000"]
    lines.extend(f"{word & ((1 << 48) - 1):012X}" for word in words)
    destination.write_text("\n".join(lines) + "\n", encoding="ascii")
    return len(words)


def parse_rtl_hex(path: Path) -> list[int]:
    """Parse a $writememh dump, honouring optional @address directives."""
    words: list[int] = []
    for raw in path.read_text(encoding="ascii", errors="replace").splitlines():
        text = raw.strip()
        if not text or text.startswith("//") or text.startswith("#"):
            continue
        if text.startswith("@"):
            continue
        words.append(int(text, 16))
    return words


def parse_fields(line: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for item in line.split()[1:]:
        if "=" in item:
            key, value = item.split("=", 1)
            fields[key] = value
    return fields


def parse_sim_evidence(stdout: str) -> dict:
    """Extract the DHRYSTONE_* result lines emitted by +EXPECT=3."""
    evidence: dict = {
        "halt": None,
        "blocker": None,
        "timeout": None,
        "result": None,
        "haltLine": None,
        "blockerLine": None,
        "timeoutLine": None,
        "rawFail": None,
    }
    for line in stdout.splitlines():
        text = line.strip()
        if text.startswith("DHRYSTONE_HALT "):
            evidence["halt"] = parse_fields(text)
            evidence["haltLine"] = text
        elif text.startswith("DHRYSTONE_BLOCKER "):
            evidence["blocker"] = parse_fields(text)
            evidence["blockerLine"] = text
        elif text.startswith("DHRYSTONE_TIMEOUT "):
            evidence["timeout"] = parse_fields(text)
            evidence["timeoutLine"] = text
        elif text.startswith("DHRYSTONE_RESULT "):
            evidence["result"] = text.split(None, 1)[1]
        elif text.startswith("MACHINE_TB FAIL") or "FATAL" in text:
            evidence["rawFail"] = text
    return evidence


def state_from_rtl(fields: dict[str, str]) -> dict:
    return {
        "k": int(fields["K"], 8),
        "h": int(fields["H"], 10),
        "a": int(fields["A"], 16),
        "y": int(fields["Y"], 16),
        "r": int(fields["R"], 16),
        "c": int(fields["C"], 8),
        "mFlat": int(fields["MFLAT"], 16),
        "m14": int(fields["M14"], 8),
        "trap": int(fields.get("trap", "0"), 10),
        "unsupported": int(fields.get("unsupported", "0"), 10),
        "xcUnsupported": int(fields.get("xc_unsupported", "0"), 10),
    }


def state_from_csharp(reference: dict) -> dict:
    cpu = reference["cpu"]
    return {
        "k": int(cpu["k"]),
        "h": int(bool(cpu.get("rightHalf", False))),
        "a": int(cpu["a"]),
        "y": int(cpu["y"]),
        "r": int(cpu["r"]),
        "c": int(cpu["c"]),
        "applyC": int(bool(cpu.get("applyC", False))),
        "m": [int(value) for value in cpu.get("m", [])],
    }


def compare_state(rtl: dict, csharp: dict) -> tuple[dict, list[dict], list[dict]]:
    """Compare the required K/H/A/Y/R/C fields and report M1..M15 separately."""
    checks: dict[str, bool] = {}
    diffs: list[dict] = []
    for name in ("k", "h", "a", "y", "r", "c"):
        equal = rtl[name] == csharp[name]
        checks[name] = equal
        if not equal:
            diffs.append({"field": name.upper(),
                          "rtl": rtl[name], "csharp": csharp[name]})
    m_diffs: list[dict] = []
    for reg in range(16):
        if reg == 0:
            expected = 0
            actual = 0
        else:
            expected = int(csharp["m"][reg]) if reg < len(csharp["m"]) else 0
            actual = (rtl["mFlat"] >> ((reg - 1) * 15)) & 0x7FFF
        if actual != expected:
            m_diffs.append({"register": f"M{reg}",
                            "rtl": actual, "csharp": expected})
    return checks, diffs, m_diffs


def compare_memory(rtl_words: list[int], cs_words: list[int],
                   max_report: int) -> dict:
    count = min(len(rtl_words), len(cs_words))
    diffs = [{"address": index,
              "addressOctal": f"0{index:o}",
              "rtl": rtl_words[index],
              "csharp": cs_words[index]}
             for index in range(count)
             if rtl_words[index] != cs_words[index]]
    return {
        "rtlWords": len(rtl_words),
        "csharpWords": len(cs_words),
        "comparedWords": count,
        "sizeMatch": len(rtl_words) == len(cs_words),
        "mismatches": len(diffs) + abs(len(rtl_words) - len(cs_words)),
        "first": diffs[:max_report],
    }


def compare_output(rtl_text: str, csharp_text: str) -> dict:
    first = None
    limit = min(len(rtl_text), len(csharp_text))
    for index in range(limit):
        if rtl_text[index] != csharp_text[index]:
            first = {
                "index": index,
                "rtl": repr(rtl_text[max(0, index - 30):index + 30]),
                "csharp": repr(csharp_text[max(0, index - 30):index + 30]),
            }
            break
    if first is None and len(rtl_text) != len(csharp_text):
        first = {
            "index": limit,
            "rtl": repr(rtl_text[max(0, limit - 30):limit + 30]),
            "csharp": repr(csharp_text[max(0, limit - 30):limit + 30]),
            "kind": "length",
        }
    return {
        "rtlChars": len(rtl_text),
        "csharpChars": len(csharp_text),
        "match": rtl_text == csharp_text,
        "rtlReplacementChars": rtl_text.count("\ufffd"),
        "firstDiff": first,
    }


def discover_jobs(pattern: str, only: list[str], exclude: list[str]) -> list[Path]:
    matches = sorted(ROOT.glob(pattern))
    jobs = [path for path in matches
            if path.is_file() and path.suffix.lower() == ".dub"]

    def matches_filter(path: Path, patterns: list[str]) -> bool:
        relative = path.relative_to(ROOT).as_posix()
        lowered = relative.lower()
        return any(
            fnmatch.fnmatch(relative, item)
            or fnmatch.fnmatch(path.name, item)
            or fnmatch.fnmatch(path.stem, item)
            or item.lower() in lowered
            for item in patterns)

    if only:
        jobs = [path for path in jobs if matches_filter(path, only)]
    if exclude:
        jobs = [path for path in jobs if not matches_filter(path, exclude)]
    return jobs


def job_directory_name(job: Path) -> str:
    relative = job.relative_to(ROOT).with_suffix("")
    parts = relative.parts
    if parts and parts[0] == "examples":
        parts = parts[1:]
    return "__".join(parts) or job.stem


def find_csharp_prefix(mode: str, explicit: Path | None) -> list[str]:
    if explicit is not None:
        if not explicit.is_file():
            raise JobError(f"C# bridge executable not found: {explicit}")
        return [str(explicit)]
    if mode in ("auto", "exe"):
        candidates = [
            TOOLS / "CSharpBridge" / "bin" / "Release" / "net8.0" / "CSharpBridge.exe",
            TOOLS / "CSharpBridge" / "bin" / "Debug" / "net8.0" / "CSharpBridge.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return [str(candidate)]
        if mode == "exe":
            raise JobError("CSharpBridge.exe was requested but is not built")
    dotnet = shutil.which("dotnet")
    if dotnet is None:
        raise JobError(
            "neither a built CSharpBridge.exe nor dotnet was found; build "
            "tools/CSharpBridge or pass --csharp-exe")
    project = TOOLS / "CSharpBridge"
    return [dotnet, "run", "--project", str(project), "-c", "Release", "--"]


def resolve_csharp_repo(explicit: Path | None) -> Path:
    if explicit is not None:
        repo = explicit
    else:
        repo = ROOT.parent / "besm6.net"
    repo = repo.resolve()
    if not repo.is_dir():
        raise JobError(
            f"C# repository directory not found: {repo} "
            "(pass --csharp-repo; it must contain tapes/)")
    if not (repo / "tapes").is_dir():
        raise JobError(f"C# repository has no tapes directory: {repo}")
    return repo


def build_media_plan(rtl_dir: Path, fixture_rtl: dict,
                     csharp_dir: Path, csharp_manifest: dict, *,
                     job: Path | None = None,
                     runtime_tapes: list[str] | None = None,
                     tape_dir: Path | None = None
                     ) -> tuple[list[str], list[dict]]:
    """Translate fixture media mounts into machine-testbench plusargs.

    ``runtime_tapes`` names known images mounted by the guest through E57 but
    not present in the load-time fixture (BEMSH requests ``bemsh.739``).  They
    are loaded from ``tapes/`` into the next free catalog slot.  A tape id that
    is already present in the fixture plan is reused instead of duplicated.
    """
    plusargs: list[str] = []
    plan: list[dict] = []
    if runtime_tapes is None:
        runtime_tapes = runtime_tape_requirements(job) if job is not None else []
    if tape_dir is None:
        tape_dir = ROOT / "tapes"
    tape_dir = Path(tape_dir)

    source_by_key: dict[tuple[str, int], Path] = {}
    for item in csharp_manifest.get("media", []):
        key = (str(item["kind"]).lower(), int(item["unit"]))
        source_by_key[key] = csharp_dir / item["file"]

    disk_mounts: list[dict] = []
    drum_mounts: list[dict] = []
    for item in fixture_rtl.get("media", []):
        kind = str(item.get("kind", "")).lower()
        unit = int(item["unit"])
        hex_path = rtl_dir / item["file"]
        if not hex_path.is_file():
            raise JobError(
                f"required RTL media image is missing: {hex_path} "
                f"(volume id {int(item.get('volumeId', 0))})")
        if kind == "drum":
            drum_mounts.append(item)
        elif kind == "disk":
            disk_mounts.append(item)
        else:
            raise UnsupportedError(
                f"unsupported media kind {item.get('kind')!r} on unit {unit}")

    # Drums are addressed by a fixed bank.  The exported hex is relative to
    # zero, so rewrite it at unit*32768; $readmemh uses absolute indices.
    for item in drum_mounts:
        unit = int(item["unit"])
        if unit not in DRUM_PLUSARG:
            raise UnsupportedError(
                f"drum unit {unit} cannot be loaded by besm6_media_mem_sim "
                f"(supported: {sorted(DRUM_PLUSARG)})")
        source = source_by_key.get(("drum", unit))
        if source is None or not source.is_file():
            raise JobError(f"missing C# drum image for unit {unit}")
        words = write_absolute_drum_hex(
            source, rtl_dir / item["file"], unit)
        plusargs.append(f"+{DRUM_PLUSARG[unit]}={rtl_dir / item['file']}")
        plan.append({
            "kind": "Drum",
            "unit": unit,
            "volumeId": int(item.get("volumeId", 0)),
            "readOnly": bool(item.get("readOnly", False)),
            "plusarg": DRUM_PLUSARG[unit],
            "file": item["file"],
            "words": words,
        })

    if len(disk_mounts) > MAX_EXTRA_DISK_VOLUMES + 1:
        raise UnsupportedError(
            f"fixture has {len(disk_mounts)} disk mounts, but the simulator "
            f"offers +DISK plus {MAX_EXTRA_DISK_VOLUMES} +VOLUME slots")
    selected = [item for item in disk_mounts if int(item["unit"]) == DISK_UNIT]
    if len(selected) > 1:
        raise UnsupportedError(
            f"fixture mounts more than one disk on unit {DISK_UNIT}")
    if selected:
        item = selected[0]
        volume_id = int(item.get("volumeId", 0))
        writable = 0 if bool(item.get("readOnly", False)) else 1
        path = rtl_dir / item["file"]
        plusargs += [
            f"+DISK={path}",
            f"+TAPE_ID={volume_id:012X}",
            f"+DISK_RW={writable}",
        ]
        plan.append({
            "kind": "Disk",
            "unit": DISK_UNIT,
            "volumeId": volume_id,
            "readOnly": bool(item.get("readOnly", False)),
            "plusarg": "DISK",
            "file": item["file"],
        })

    extras = sorted(
        (item for item in disk_mounts if int(item["unit"]) != DISK_UNIT),
        key=lambda item: int(item["unit"]))
    if len(extras) > MAX_EXTRA_DISK_VOLUMES:
        raise UnsupportedError(
            f"fixture needs {len(extras)} extra disk volumes, but only "
            f"{MAX_EXTRA_DISK_VOLUMES} +VOLUME slots are free")
    for index, item in enumerate(extras, start=1):
        volume_id = int(item.get("volumeId", 0))
        writable = 0 if bool(item.get("readOnly", False)) else 1
        path = rtl_dir / item["file"]
        plusargs += [
            f"+VOLUME{index}={path}",
            f"+VOLUME{index}_ID={volume_id:012X}",
            f"+VOLUME{index}_RW={writable}",
            f"+VOLUME{index}_PRESENT=1",
        ]
        plan.append({
            "kind": "Disk",
            "unit": int(item["unit"]),
            "volumeId": volume_id,
            "readOnly": bool(item.get("readOnly", False)),
            "plusarg": f"VOLUME{index}",
            "file": item["file"],
            "slot": index,
        })

    # Runtime tapes are not load-time fixture media.  Supply each one through a
    # free +VOLUME slot with its real catalog id; when the same id is already
    # mounted from the fixture (for example b.7 on the B examples' Disk 31),
    # share that catalog entry rather than creating an ambiguous duplicate.
    used_ids = {entry["volumeId"] for entry in plan
                if entry["volumeId"] != 0 and entry.get("plusarg")}
    next_slot = 1 + len(extras)
    seen_runtime: set[str] = set()
    for name in runtime_tapes:
        if name in seen_runtime:
            continue
        seen_runtime.add(name)
        if (not name or Path(name).name != name or "/" in name
                or "\\" in name):
            raise JobError(f"invalid runtime tape name: {name!r}")
        info = KNOWN_TAPES.get(name)
        if info is None:
            raise JobError(
                f"runtime tape {name!r} has no known volume id in "
                f"KNOWN_TAPES; refusing to invent a mount")
        volume_id = int(info["volumeId"])
        read_only = bool(info["readOnly"])
        if volume_id in used_ids:
            plan.append({
                "kind": "RuntimeTape",
                "name": name,
                "volumeId": volume_id,
                "readOnly": read_only,
                "plusarg": None,
                "slot": None,
                "skipped": "volume id already mounted by fixture media",
            })
            continue
        source = tape_dir / name
        if not source.is_file():
            raise JobError(
                f"required runtime tape image is missing: {source} "
                f"(volume id {volume_id:012X})")
        if next_slot >= MAX_VOLUME_SLOTS:
            raise UnsupportedError(
                f"runtime tape {name} needs a catalog slot, but fixture media "
                f"already uses all {MAX_EXTRA_DISK_VOLUMES} extra +VOLUME "
                f"slots beside +DISK")
        hex_name = f"tape-{next_slot}-{name}.hex"
        words = write_disk_hex(source, rtl_dir / hex_name)
        writable = 0 if read_only else 1
        path = rtl_dir / hex_name
        plusargs += [
            f"+VOLUME{next_slot}={path}",
            f"+VOLUME{next_slot}_ID={volume_id:012X}",
            f"+VOLUME{next_slot}_RW={writable}",
            f"+VOLUME{next_slot}_PRESENT=1",
        ]
        plan.append({
            "kind": "RuntimeTape",
            "name": name,
            "volumeId": volume_id,
            "readOnly": read_only,
            "plusarg": f"VOLUME{next_slot}",
            "file": hex_name,
            "slot": next_slot,
            "words": words,
        })
        used_ids.add(volume_id)
        next_slot += 1

    # Two different unit numbers must not claim the same catalog id; the E57
    # scan would select the first match and silently mount the wrong image.
    ids = [entry["volumeId"] for entry in plan
           if entry["volumeId"] != 0 and entry.get("plusarg")]
    if len(ids) != len(set(ids)):
        raise UnsupportedError(
            "fixture media has duplicate non-zero volume ids")

    return plusargs, plan


def classify(evidence: dict, halted_ok: bool,
             checks: dict[str, bool | None]) -> tuple[str, str]:
    if evidence["halt"] is not None:
        fields = evidence["halt"]
        trap = int(fields.get("trap", "0"))
        unsupported = int(fields.get("unsupported", "0"))
        xc_unsupported = int(fields.get("xc_unsupported", "0"))
        if unsupported or xc_unsupported:
            return STATUS_UNSUPPORTED, "RTL halted with an unsupported opcode"
        if trap:
            return STATUS_BLOCKED, "RTL halted with trap=1"
        if not halted_ok:
            return STATUS_TOOL_ERROR, "RTL halt state could not be parsed"
        failed = [name for name, value in checks.items()
                  if value is False]
        if failed:
            return (STATUS_BLOCKED,
                    "STOP but comparison failed: " + ", ".join(failed))
        return STATUS_PASS, "STOP; state, memory and output match C#"
    if evidence["blocker"] is not None:
        fields = evidence["blocker"]
        if int(fields.get("unsupported", "0")) or \
                int(fields.get("xc_unsupported", "0")):
            return STATUS_UNSUPPORTED, "unsupported opcode at blocker"
        return STATUS_BLOCKED, "machine blocker (trap or stalled instruction)"
    if evidence["timeout"] is not None:
        fields = evidence["timeout"]
        if int(fields.get("unsupported", "0")) or \
                int(fields.get("xc_unsupported", "0")):
            return STATUS_UNSUPPORTED, "unsupported opcode at timeout"
        return STATUS_TIMEOUT, "RTL hit +MAXC"
    if evidence["rawFail"]:
        return STATUS_TOOL_ERROR, "simulator reported a fatal error"
    return STATUS_TOOL_ERROR, "no DHRYSTONE_* result line in simulator output"


def execute_job(job: Path, job_dir: Path, config: dict,
                csharp_prefix: list[str], repo: Path,
                vvp: Path | None, vvp_path: Path | None,
                hybrid_exe: Path | None = None) -> dict:
    record: dict = {
        "name": job_directory_name(job),
        "dub": job.relative_to(ROOT).as_posix(),
        "outDir": str(job_dir),
        "status": STATUS_TOOL_ERROR,
        "reason": None,
        "startedAt": iso_now(),
        "checks": {},
        "warnings": [],
        "commands": {},
        "timings": {},
        "media": [],
    }
    try:
        csharp_dir = job_dir / "csharp-fixture"
        rtl_dir = job_dir / "rtl-fixture"
        for path in (csharp_dir, rtl_dir):
            if path.exists():
                raise JobError(f"refusing to reuse existing directory: {path}")

        # 1. C# load-time fixture + hosted reference run.
        csharp_cmd = csharp_prefix + [
            str(repo), str(job), str(csharp_dir), str(config["instr_limit"])]
        record["commands"]["csharp"] = csharp_cmd
        t0 = time.monotonic()
        csharp_run = run_command(
            csharp_cmd, cwd=ROOT, timeout=config["csharp_timeout"],
            log_path=job_dir / "csharp-bridge.log")
        record["timings"]["csharp"] = round(time.monotonic() - t0, 3)
        if csharp_run.returncode != 0:
            raise JobError(
                f"CSharpBridge failed (exit {csharp_run.returncode}); see "
                f"{job_dir / 'csharp-bridge.log'}")
        fixture_path = csharp_dir / "fixture.json"
        reference_path = csharp_dir / "reference.json"
        if not fixture_path.is_file() or not reference_path.is_file():
            raise JobError(
                "CSharpBridge did not produce fixture.json/reference.json")
        csharp_manifest = json.loads(
            fixture_path.read_text(encoding="utf-8"))
        reference = json.loads(reference_path.read_text(encoding="utf-8"))
        record["csharp"] = {
            "loadKind": csharp_manifest.get("loadKind"),
            "requestedInstructionLimit": reference.get(
                "requestedInstructionLimit"),
            "stopped": reference.get("result", {}).get("stopped"),
            "limitExceeded": reference.get("result", {}).get("limitExceeded"),
            "errorMessage": reference.get("result", {}).get("errorMessage"),
            "instructions": reference.get("result", {}).get("instructions"),
        }
        if reference.get("result", {}).get("errorMessage") is not None:
            raise JobError(
                "C# reference run returned an error: "
                + str(reference["result"]["errorMessage"]))
        if reference.get("result", {}).get("limitExceeded"):
            record["status"] = STATUS_TIMEOUT
            record["reason"] = "C# reference hit its instruction limit"
            return record
        if not reference.get("result", {}).get("stopped"):
            record["status"] = STATUS_BLOCKED
            record["reason"] = "C# reference did not reach STOP"
            return record

        # 2. RTL images (memory + relative disk/volume images).
        export_cmd = [
            sys.executable, "-X", "utf8",
            str(TOOLS / "export_rtl_fixture.py"),
            "--fixture", str(csharp_dir), "--out", str(rtl_dir),
        ]
        record["commands"]["export"] = export_cmd
        t0 = time.monotonic()
        exported = run_command(
            export_cmd, cwd=ROOT, timeout=config["export_timeout"],
            log_path=job_dir / "export.log")
        record["timings"]["export"] = round(time.monotonic() - t0, 3)
        if exported.returncode != 0:
            raise JobError(
                f"export_rtl_fixture.py failed (exit {exported.returncode}); "
                f"see {job_dir / 'export.log'}")
        fixture_rtl = json.loads(
            (rtl_dir / "fixture-rtl.json").read_text(encoding="utf-8"))

        # 3. Media mounts -> simulator plusargs.
        media_plusargs, media_plan = build_media_plan(
            rtl_dir, fixture_rtl, csharp_dir, csharp_manifest,
            job=job, tape_dir=ROOT / "tapes")
        record["media"] = media_plan

        cpu = fixture_rtl["cpu"]
        if int(cpu.get("a", 0)) or int(cpu.get("y", 0)) or \
                int(cpu.get("r", 0)) or int(cpu.get("c", 0)) or \
                any(int(value) for value in cpu.get("m", [])):
            raise UnsupportedError(
                "fixture has a non-zero initial A/Y/R/C/M state, which "
                "besm6_machine_tb cannot preload")

        char_path = job_dir / "rtl-output.chr"
        dump_path = job_dir / "rtl-memory.hex"
        plusargs = [
            f"+MEM={rtl_dir / 'memory.hex'}",
            "+EXPECT=3",
            f"+BOOTK={int(cpu.get('k', 0))}",
            f"+MAXC={config['maxc']}",
            "+PRINT_DEFERRED=1",
            f"+CHAROUT={char_path}",
            f"+DUMPMEM={dump_path}",
        ]
        if int(cpu.get("h", 0)):
            plusargs.append("+BOOTH=1")
        plusargs.extend(media_plusargs)

        # 4. One compiled harness is reused for every job in the run.  With a
        # hybrid executable, skip Icarus entirely and run the same plusargs
        # against the prebuilt DPI machine.
        if hybrid_exe is not None:
            vvp_cmd = [str(hybrid_exe), *plusargs]
        else:
            vvp_cmd = [str(vvp), str(vvp_path), *plusargs]
        record["commands"]["rtl"] = vvp_cmd
        t0 = time.monotonic()
        sim = run_command(
            vvp_cmd, cwd=ROOT, timeout=config["sim_timeout"],
            log_path=job_dir / "rtl.log")
        record["timings"]["rtl"] = round(time.monotonic() - t0, 3)
        evidence = parse_sim_evidence(sim.stdout)
        record["rtl"] = {
            "runner": "hybrid" if hybrid_exe is not None else "icarus",
            "halt": evidence["haltLine"],
            "blocker": evidence["blockerLine"],
            "timeout": evidence["timeoutLine"],
            "result": evidence["result"],
            "vvpExit": sim.returncode,
        }

        # 5. Decode output and load final RTL state/memory when available.
        rtl_text = ""
        output_check = None
        mixed_report = None
        csharp_text = str(reference.get("output", ""))
        if char_path.is_file():
            data = char_path.read_bytes()
            mixed_report = mixed_output_compare.compare_stream_bytes(
                data, csharp_text)
            rtl_text = mixed_report["decoded"]["literalText"]
            (job_dir / "rtl-output.txt").write_text(
                rtl_text, encoding="utf-8", newline="")
            (job_dir / "mixed-output.json").write_text(
                json.dumps(mixed_report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8", newline="")
            output_check = "file"
        else:
            output_check = "missing"
        (job_dir / "csharp-output.txt").write_text(
            csharp_text, encoding="utf-8", newline="")

        rtl_state = None
        state_checks: dict[str, bool] | None = None
        state_diffs: list[dict] = []
        m_diffs: list[dict] = []
        if evidence["halt"] is not None:
            try:
                rtl_state = state_from_rtl(evidence["halt"])
                cs_state = state_from_csharp(reference)
                state_checks, state_diffs, m_diffs = compare_state(
                    rtl_state, cs_state)
                state_checks["_m"] = not m_diffs
                if m_diffs:
                    record["warnings"].append(
                        "M1..M15 differ from C#; see state.mDiffs")
                if int(reference["cpu"].get("applyC", False)):
                    record["warnings"].append(
                        "C# final ApplyC is set; the +EXPECT=3 halt line does "
                        "not print ApplyC, so it is not compared")
            except (KeyError, ValueError) as exc:
                raise JobError(f"could not parse RTL halt state: {exc}") from exc

        memory_report = None
        memory_ok: bool | None = None
        if dump_path.is_file():
            rtl_words = parse_rtl_hex(dump_path)
            cs_words = words_from_bin(csharp_dir / "reference-memory.bin")
            memory_report = compare_memory(
                rtl_words, cs_words, config["max_report"])
            memory_ok = memory_report["mismatches"] == 0
        elif evidence["halt"] is not None:
            memory_ok = False
            memory_report = {"error": "RTL memory dump is missing"}
            record["warnings"].append("STOP without +DUMPMEM output")

        if mixed_report is None:
            output_report = {
                "rtlChars": 0,
                "csharpChars": len(csharp_text),
                "match": False,
                "classification": "UNKNOWN",
                "firstDiff": None,
                "rtlReplacementChars": 0,
                "error": "RTL CHAROUT file is missing",
            }
            output_ok = False
        else:
            comparison = mixed_report["comparison"]
            output_report = {
                "rtlChars": len(rtl_text),
                "csharpChars": len(csharp_text),
                "match": comparison["classification"] == "EXACT",
                "classification": comparison["classification"],
                "reason": comparison.get("reason"),
                "differenceKind": comparison.get("differenceKind"),
                "firstDiff": comparison.get("firstDifference"),
                "rtlReplacementChars": len(
                    mixed_report["decoded"]["unknownBytes"]),
                "segments": mixed_report["segments"],
                "mixed": comparison,
            }
            output_ok = bool(output_report["match"])

        if output_report["rtlReplacementChars"]:
            record["warnings"].append(
                f"decoder rendered {output_report['rtlReplacementChars']} "
                "unknown byte(s)")

        required_state = bool(state_checks) and all(
            state_checks[name] for name in ("k", "h", "a", "y", "r", "c"))
        required: dict[str, bool | None] = {
            "stop": evidence["halt"] is not None,
            "state": required_state,
            "memory": memory_ok,
            "output": output_ok,
        }
        # M is informational: it is reported and warned about, not required.
        record["checks"] = {
            "stop": required["stop"],
            "state": required["state"],
            "memory": required["memory"],
            "output": required["output"],
            "m": None if state_checks is None else state_checks["_m"],
        }
        record["state"] = {
            "rtl": None if rtl_state is None else {
                "k": rtl_state["k"], "h": rtl_state["h"],
                "a": rtl_state["a"], "y": rtl_state["y"],
                "r": rtl_state["r"], "c": rtl_state["c"],
                "m14": rtl_state["m14"],
                "mFlat": f"{rtl_state['mFlat']:045X}",
            },
            "csharp": None if evidence["halt"] is None else {
                "k": int(reference["cpu"]["k"]),
                "h": int(bool(reference["cpu"].get("rightHalf", False))),
                "a": int(reference["cpu"]["a"]),
                "y": int(reference["cpu"]["y"]),
                "r": int(reference["cpu"]["r"]),
                "c": int(reference["cpu"]["c"]),
                "applyC": int(bool(reference["cpu"].get("applyC", False))),
            },
            "diffs": state_diffs,
            "mDiffs": m_diffs[:config["max_report"]],
        }
        record["memory"] = memory_report
        record["output"] = output_report
        record["retired"] = None
        record["cycles"] = None
        if evidence["halt"] is not None:
            fields = evidence["halt"]
            record["retired"] = int(fields.get("retired", "0"))
            record["cycles"] = int(fields.get("cycles", "0"))
        elif evidence["blocker"] is not None:
            fields = evidence["blocker"]
            record["retired"] = int(fields.get("retired", "0"))
            record["cycles"] = int(fields.get("cycles", "0"))
        elif evidence["timeout"] is not None:
            fields = evidence["timeout"]
            record["retired"] = int(fields.get("retired", "0"))
            record["cycles"] = int(fields.get("cycles", "0"))

        halted_ok = bool(state_checks)
        status, reason = classify(evidence, halted_ok, {
            "state": required["state"],
            "memory": required["memory"],
            "output": required["output"],
        })
        # A STOP with a missing memory dump is a comparison failure, not a
        # tool error: the harness ran but did not provide evidence.
        if evidence["halt"] is not None and not dump_path.is_file():
            status, reason = STATUS_BLOCKED, "STOP without memory evidence"
        record["status"] = status
        record["reason"] = reason
        if evidence["blocker"] is not None:
            fields = evidence["blocker"]
            record["blocker"] = {
                "cycles": int(fields.get("cycles", "0")),
                "retired": int(fields.get("retired", "0")),
                "k": int(fields.get("K", "0"), 8),
                "h": int(fields.get("H", "0"), 10),
                "opcode": int(fields.get("opcode", "0"), 8),
                "ea": int(fields.get("EA", "0"), 8),
                "blockHalf": fields.get("block_half"),
                "prevWord": fields.get("prev_word"),
                "trap": int(fields.get("trap", "0"), 10),
                "unsupported": int(fields.get("unsupported", "0"), 10),
                "xcUnsupported": int(
                    fields.get("xc_unsupported", "0"), 10),
                "stage": int(fields.get("stage", "0"), 10),
            }
            record["reason"] = (
                f"{record['reason']}: opcode={record['blocker']['opcode']:o} "
                f"EA=0{record['blocker']['ea']:o} "
                f"K=0{record['blocker']['k']:o}/H={record['blocker']['h']}")
        return record
    except UnsupportedError as exc:
        record["status"] = STATUS_UNSUPPORTED
        record["reason"] = str(exc)
        return record
    except JobError as exc:
        record["status"] = STATUS_TOOL_ERROR
        record["reason"] = str(exc)
        return record
    except Exception as exc:  # defensive: one bad job must not hide the rest
        record["status"] = STATUS_TOOL_ERROR
        record["reason"] = f"{type(exc).__name__}: {exc}"
        return record
    finally:
        record["finishedAt"] = iso_now()


def markdown_table(records: list[dict]) -> str:
    lines = [
        "| # | job | status | retired | cycles | state | mem diff | output | first blocker / reason |",
        "|---:|---|---|---:|---:|---|---:|---|---|",
    ]
    for index, record in enumerate(records, start=1):
        checks = record.get("checks", {})
        state = "ok" if checks.get("state") else "FAIL"
        memory = record.get("memory") or {}
        if memory.get("mismatches") is not None:
            mem = str(memory["mismatches"])
        else:
            mem = "n/a"
        output = record.get("output") or {}
        if output.get("match") is True:
            out = "ok"
        elif output.get("match") is False:
            out = f"FAIL({output.get('rtlChars')}/{output.get('csharpChars')})"
        else:
            out = "n/a"
        reason = str(record.get("reason") or "").replace("|", "\\|")
        lines.append(
            f"| {index} | {record.get('dub')} | **{record.get('status')}** | "
            f"{record.get('retired', 'n/a')} | {record.get('cycles', 'n/a')} | "
            f"{state} | {mem} | {out} | {reason} |")
    return "\n".join(lines) + "\n"


def print_table(records: list[dict]) -> None:
    print("job\tstatus\tretired\tcycles\tstate\tmem\tdout\treason")
    for record in records:
        checks = record.get("checks", {})
        memory = record.get("memory") or {}
        output = record.get("output") or {}
        reason = record.get("reason") or ""
        print("\t".join([
            record.get("dub", ""),
            str(record.get("status", "")),
            str(record.get("retired", "")),
            str(record.get("cycles", "")),
            "ok" if checks.get("state") else "FAIL",
            str(memory.get("mismatches", "n/a")),
            "ok" if output.get("match") else "FAIL",
            reason,
        ]))


def write_summary(run_dir: Path, config: dict, records: list[dict],
                  compile_info: dict | None, error: str | None) -> dict:
    counts: dict[str, int] = {}
    for record in records:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
    summary = {
        "schema": "besm6-dub-regression-v1",
        "generatedAt": iso_now(),
        "projectRoot": str(ROOT),
        "runDir": str(run_dir),
        "config": config,
        "compile": compile_info,
        "error": error,
        "counts": counts,
        "jobs": records,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    (run_dir / "summary.md").write_text(
        f"# .dub regression\n\nGenerated: {summary['generatedAt']}\n\n"
        f"Run directory: `{run_dir}`\n\n"
        + markdown_table(records)
        + ("\n" + error + "\n" if error else ""),
        encoding="utf-8")
    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run examples/**/*.dub through the C# hosted reference and the "
            "BESM-6 RTL machine harness, then compare final state, memory "
            "and decoded output.  New output directories are never reused."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Statuses: PASS only when RTL STOPs and K/H/A/Y/R/C, all final "
            "memory words and decoded output match C#.  BLOCKED = trap, "
            "stalled blocker, or STOP with a failed comparison.  "
            "UNSUPPORTED = unsupported opcode or media mount.  TIMEOUT = "
            "+MAXC or C# instruction limit.  TOOL_ERROR = build/export/"
            "parse/missing-input failure.\n\n"
            "This is a hosted functional fixture, not a native OS boot or "
            "synthesis/timing proof."))
    parser.add_argument("--out-root", type=Path, default=None,
                        help="root for a new run directory (required unless "
                             "--list is used; created if absent)")
    parser.add_argument("--run-id", default=None,
                        help="run directory name below --out-root "
                             "(default: run-<timestamp>-<pid>; must be new)")
    parser.add_argument("--pattern", default="examples/**/*.dub",
                        help="job glob relative to the project root "
                             "(default: examples/**/*.dub)")
    parser.add_argument("--only", action="append", default=[],
                        metavar="FILTER",
                        help="run only matching jobs (glob/filename/substring; "
                             "repeatable)")
    parser.add_argument("--exclude", action="append", default=[],
                        metavar="FILTER", help="exclude matching jobs")
    parser.add_argument("--list", action="store_true",
                        help="list discovered jobs and exit")
    parser.add_argument("--instr-limit", type=int, default=20_000_000,
                        help="C# reference instruction limit (default: 20000000)")
    parser.add_argument("--maxc", type=int, default=40_000_000,
                        help="RTL +MAXC cycle limit (default: 40000000)")
    parser.add_argument("--csharp-repo", type=Path, default=None,
                        help="besm6.net directory containing tapes/ "
                             "(default: ../besm6.net next to this project)")
    parser.add_argument("--csharp-mode", choices=("auto", "exe", "dotnet"),
                        default="auto",
                        help="use the built CSharpBridge.exe or dotnet run "
                             "(default: auto, prefer the built exe)")
    parser.add_argument("--csharp-exe", type=Path, default=None,
                        help="explicit CSharpBridge executable")
    parser.add_argument("--csharp-timeout", type=float, default=1800.0,
                        help="host timeout for one C# export/reference run "
                             "(seconds; default: 1800)")
    parser.add_argument("--export-timeout", type=float, default=300.0,
                        help="host timeout for export_rtl_fixture.py "
                             "(default: 300)")
    parser.add_argument("--sim-timeout", type=float, default=7200.0,
                        help="host timeout for one vvp run (default: 7200)")
    parser.add_argument("--compile-timeout", type=float, default=900.0,
                        help="host timeout for the one iverilog compile "
                             "(default: 900)")
    parser.add_argument("--iverilog-bin", default=None,
                        help="directory containing iverilog.exe and vvp.exe")
    parser.add_argument("--hybrid-exe", type=Path, default=None,
                        help="run this prebuilt hybrid Verilator executable "
                             "instead of compiling and running Icarus; the "
                             "plusargs, parser and comparisons are unchanged")
    parser.add_argument("--pipe-core", action="store_true",
                        help="compile the machine with -DBESM6_PIPE_CORE "
                             "(pipeline CPU; default: golden besm6_core)")
    parser.add_argument("--define", action="append", default=[], metavar="NAME",
                        help="extra Verilog define (repeatable), e.g. "
                             "--define BESM6_PIPE_CORE")
    parser.add_argument("--max-report", type=int, default=10,
                        help="maximum diffs kept per comparison (default: 10)")
    args = parser.parse_args(argv)

    if args.out_root is None and not args.list:
        parser.error("--out-root is required unless --list is used")
    pattern_path = Path(args.pattern)
    if pattern_path.is_absolute() or ".." in pattern_path.parts:
        parser.error("--pattern must be relative to the project root and "
                     "must not contain '..'")
    if args.instr_limit <= 0:
        parser.error("--instr-limit must be positive")
    if args.maxc <= 0:
        parser.error("--maxc must be positive")
    for name in ("csharp_timeout", "export_timeout", "sim_timeout",
                 "compile_timeout"):
        if getattr(args, name) <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if args.max_report <= 0:
        parser.error("--max-report must be positive")
    if args.run_id is not None:
        if not args.run_id.strip() or Path(args.run_id).name != args.run_id:
            parser.error("--run-id must be a single non-empty path component")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    jobs = discover_jobs(args.pattern, args.only, args.exclude)
    if args.list:
        for job in jobs:
            print(job.relative_to(ROOT).as_posix())
        print(f"{len(jobs)} job(s)", file=sys.stderr)
        return 0
    if not jobs:
        print("no .dub jobs matched the discovery filters", file=sys.stderr)
        return 2

    try:
        repo = resolve_csharp_repo(args.csharp_repo)
        csharp_prefix = find_csharp_prefix(
            args.csharp_mode, args.csharp_exe)
    except JobError as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        return 2

    hybrid_exe = args.hybrid_exe
    if hybrid_exe is not None:
        hybrid_exe = hybrid_exe.resolve()
        if not hybrid_exe.is_file():
            print(f"--hybrid-exe not found: {hybrid_exe}", file=sys.stderr)
            return 2
        iverilog = None
        vvp = None
    else:
        sim = rtl_sim.locate_simulator(args.iverilog_bin)
        if sim is None:
            print("setup failed: iverilog/vvp not found; install Icarus "
                  "Verilog, set IVERILOG_BIN, or pass --iverilog-bin",
                  file=sys.stderr)
            return 2
        iverilog, vvp = sim

    out_root = args.out_root.resolve()
    if out_root.exists() and not out_root.is_dir():
        print(f"--out-root is not a directory: {out_root}", file=sys.stderr)
        return 2
    out_root.mkdir(parents=True, exist_ok=True)
    run_id = args.run_id or (
        "run-" + _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        + f"-{os.getpid()}")
    run_dir = out_root / run_id
    if run_dir.exists():
        print(f"refusing to reuse existing run directory: {run_dir}",
              file=sys.stderr)
        return 2
    run_dir.mkdir()

    defines = list(args.define)
    if args.pipe_core and "BESM6_PIPE_CORE" not in defines:
        defines.append("BESM6_PIPE_CORE")
    if hybrid_exe is not None and defines:
        print("warning: --pipe-core/--define are Icarus build options; "
              "they are ignored with --hybrid-exe (rebuild the hybrid exe "
              "instead)", file=sys.stderr)

    config = {
        "pattern": args.pattern,
        "only": args.only,
        "exclude": args.exclude,
        "instrLimit": args.instr_limit,
        "maxc": args.maxc,
        "csharpRepo": str(repo),
        "csharpPrefix": csharp_prefix,
        "iverilog": str(iverilog) if iverilog is not None else None,
        "vvp": str(vvp) if vvp is not None else None,
        "hybridExe": str(hybrid_exe) if hybrid_exe is not None else None,
        "runner": "hybrid" if hybrid_exe is not None else "icarus",
        "defines": defines,
        "csharpTimeout": args.csharp_timeout,
        "exportTimeout": args.export_timeout,
        "simTimeout": args.sim_timeout,
        "compileTimeout": args.compile_timeout,
    }

    print(f"run directory: {run_dir}")
    print(f"jobs: {len(jobs)}")

    compile_info: dict = {"ok": False, "vvp": None}
    error = None
    records: list[dict] = []
    vvp_path: Path | None = None
    if hybrid_exe is not None:
        compile_info = {
            "ok": True, "skipped": True, "vvp": None,
            "exe": str(hybrid_exe), "runner": "hybrid",
            "reason": "using --hybrid-exe; no Icarus compile",
        }
    else:
        try:
            sources = rtl_sim.source_files("besm6_machine")
            vvp_path = run_dir / "besm6_machine_tb.vvp"
            compile_cmd = [
                str(iverilog), "-g2012", "-DBESM6_SIM_PRELOAD",
                *[f"-D{name}" for name in defines],
                "-s", "besm6_machine_tb", "-I", str(rtl_sim.RTL),
                "-o", str(vvp_path), *map(str, sources),
            ]
            compile_info["command"] = compile_cmd
            compiled = run_command(
                compile_cmd, cwd=ROOT, timeout=args.compile_timeout,
                log_path=run_dir / "compile.log")
            compile_info["exit"] = compiled.returncode
            if compiled.returncode != 0:
                raise JobError(
                    f"iverilog compile failed (exit {compiled.returncode}); "
                    f"see {run_dir / 'compile.log'}")
            compile_info["ok"] = True
            compile_info["vvp"] = str(vvp_path)
        except JobError as exc:
            error = str(exc)
            print(f"compile failed: {error}", file=sys.stderr)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            print(f"compile failed: {error}", file=sys.stderr)

    if error is None:
        for index, job in enumerate(jobs, start=1):
            job_dir = run_dir / job_directory_name(job)
            if job_dir.exists():
                record = {
                    "name": job_directory_name(job),
                    "dub": job.relative_to(ROOT).as_posix(),
                    "outDir": str(job_dir),
                    "status": STATUS_TOOL_ERROR,
                    "reason": "refusing to reuse an existing job directory",
                    "checks": {}, "warnings": [],
                }
            else:
                job_dir.mkdir()
                print(f"[{index}/{len(jobs)}] {job.relative_to(ROOT)}")
                record = execute_job(
                    job, job_dir, {
                        "instr_limit": args.instr_limit,
                        "maxc": args.maxc,
                        "csharp_timeout": args.csharp_timeout,
                        "export_timeout": args.export_timeout,
                        "sim_timeout": args.sim_timeout,
                        "max_report": args.max_report,
                    }, csharp_prefix, repo, vvp, vvp_path, hybrid_exe)
            records.append(record)
            (job_dir / "result.json").write_text(
                json.dumps(record, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            print(f"    {record['status']}: {record.get('reason', '')}")

    summary = write_summary(run_dir, config, records, compile_info, error)
    print()
    print_table(records)
    print()
    print("counts: " + ", ".join(
        f"{name}={count}" for name, count in sorted(summary["counts"].items())))
    print(f"summary: {run_dir / 'summary.json'}")
    print(f"markdown: {run_dir / 'summary.md'}")
    if error is not None:
        return 2
    return 0 if summary["counts"].get(STATUS_PASS, 0) == len(records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
