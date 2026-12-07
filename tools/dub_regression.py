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
``WITHIN_TOLERANCE``
    Only reachable with opt-in ``--fp-tolerance REL``: at STOP the CPU state
    is exact and every difference is a normalised BESM-6 floating-point memory
    word or a floating numeric output token within the relative tolerance.
    Zero/NUL, integer and other non-normalised words, non-numeric text and
    integer tokens must still match exactly.  The report lists the tolerated
    words/tokens and the maximum relative error.  This is a distinct status,
    never PASS, so a tolerated FP drift cannot be mistaken for bit-exactness;
    it still counts as success for the process exit code.
``BLOCKED``
    RTL reached a trap or a non-halting blocker, or it stopped but one of the
    required comparisons failed (including a difference outside the tolerance
    when ``--fp-tolerance`` is set).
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

Run the fast hybrid regression with two bounded workers::

    python -X utf8 tools/dub_regression.py --out-root "%TEMP%\\dub-hybrid" ^
        --hybrid-exe "%TEMP%\\opencode\\vlmachine\\hybrid\\build\\Vbesm6_machine_tb.exe" ^
        --jobs 2

Accept the known ``besm6_math`` ulp drift of a floating-point benchmark
(``WITHIN_TOLERANCE`` instead of ``BLOCKED``; bit-exact by default)::

    python -X utf8 tools/dub_regression.py --out-root "%TEMP%\\dub-hybrid" ^
        --hybrid-exe verilator\\hybrid\\dist\\Vbesm6_machine_tb.exe ^
        --only whetstone-baseline --fp-tolerance 1e-8

The C# bridge is built once before the workers start.  The bridge result is
cached under ``--cache-dir`` keyed by the job, the reference assemblies, the
tape images, the instruction limit and reference-affecting environment flags;
delete the cache directory to force fresh reference runs.  Diagnostics are
cheap by default: no VCD/FST, no per-instruction print and no periodic memory
dumps.  Pass ``--trace-on-fail`` to re-run a failing job once with a bounded
retired-instruction trace.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import gost_decode  # noqa: E402  (legacy GOST-only helper)
import fp_tolerance as fpt  # noqa: E402
import mixed_output_compare  # noqa: E402
import rtl_sim  # noqa: E402

try:  # optional: peak-RSS reporting only
    import psutil  # type: ignore
except Exception:  # pragma: no cover - absent on minimal hosts
    psutil = None

DEFAULT_CACHE_ROOT = Path(tempfile.gettempdir()) / "opencode" / "besm6-dub-cache"
CSHARP_CACHE_SCHEMA = "besm6-csharp-reference-cache-v1"


STATUS_PASS = "PASS"
STATUS_WITHIN_TOLERANCE = "WITHIN_TOLERANCE"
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

# Interactive games read host input and never halt, so an unfiltered batch run
# must not pick them up.  ``--only examples/games/2048.dub`` stays possible, but
# the C# reference rejects interactive input and the run is expected to fail.
DEFAULT_EXCLUDES: tuple[str, ...] = ("examples/games/*", "examples/whetstone-baseline.dub")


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


class _RssSampler(threading.Thread):
    """Sample a process's peak working set; never affects the command result.

    ``PeakWorkingSetSize`` is a lifetime high-water mark on Windows, so a single
    late sample is usually enough.  Sampling keeps it correct on hosts without
    that field (fall back to current RSS).
    """

    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.pid = pid
        self.stop = threading.Event()
        self.peak = 0

    def sample(self) -> None:
        if psutil is None:
            return
        try:
            proc = psutil.Process(self.pid)
            info = proc.memory_info()
            value = int(getattr(info, "peak_wset", 0) or 0)
            if value <= 0:
                value = int(info.rss)
            if value > self.peak:
                self.peak = value
        except Exception:
            pass

    def run(self) -> None:
        self.sample()
        while not self.stop.wait(0.1):
            self.sample()


def _kill_process_tree(pid: int) -> None:
    if psutil is not None:
        try:
            parent = psutil.Process(pid)
            for child in parent.children(recursive=True):
                try:
                    child.kill()
                except Exception:
                    pass
            parent.kill()
            return
        except Exception:
            pass
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                       capture_output=True, timeout=30, check=False)
    except Exception:
        pass


def run_command(command: list[str], *, cwd: Path, timeout: float,
                log_path: Path) -> subprocess.CompletedProcess[str]:
    """Run a command, capture text output and always leave a log behind.

    The returned object carries ``peak_rss_mb`` (or ``None`` when psutil is not
    available).  The command runs with pipes and no terminal, so a failing
    simulator cannot dump a full trace to the console by default.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    proc = subprocess.Popen(
        command, cwd=str(cwd), stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8",
        errors="replace")
    sampler = _RssSampler(proc.pid) if psutil is not None else None
    if sampler is not None:
        sampler.start()
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - started
        _kill_process_tree(proc.pid)
        try:
            stdout, stderr = proc.communicate(timeout=30)
        except Exception:
            stdout, stderr = "", ""
        if sampler is not None:
            sampler.stop.set()
            sampler.join(timeout=2)
        log_path.write_text(
            f"$ {' '.join(command)}\n"
            f"[host timeout after {elapsed:.1f}s]\n"
            f"--- stdout ---\n{stdout or ''}\n--- stderr ---\n{stderr or ''}\n",
            encoding="utf-8")
        raise JobError(
            f"host timeout after {elapsed:.1f}s: {log_path}") from exc
    finally:
        if sampler is not None and not sampler.stop.is_set():
            sampler.stop.set()
            sampler.join(timeout=2)
    elapsed = time.monotonic() - started
    peak_mb = round(sampler.peak / (1024 * 1024), 1) if sampler and sampler.peak else None
    log_path.write_text(
        f"$ {' '.join(command)}\n"
        f"[exit {proc.returncode} in {elapsed:.1f}s"
        f"{f', peakRSS={peak_mb}MB' if peak_mb is not None else ''}]\n"
        f"--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}\n",
        encoding="utf-8")
    result = subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)
    result.peak_rss_mb = peak_mb  # type: ignore[attr-defined]
    return result


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_digest(root: Path, suffixes: set[str] | None = None) -> str:
    """Hash a directory's file names and contents (sorted, path-relative)."""
    entries: list[str] = []
    skip_dirs = {"bin", "obj", ".git", "node_modules"}
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if suffixes is not None and path.suffix.lower() not in suffixes:
                continue
            try:
                relative_path = path.relative_to(root)
                if skip_dirs.intersection(relative_path.parts[:-1]):
                    continue
                relative = relative_path.as_posix()
            except ValueError:
                relative = path.as_posix()
            entries.append(f"{relative} {sha256_file(path)}")
    return hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()


def csharp_reference_identity(csharp_prefix: list[str], repo: Path,
                              origin: str = "") -> str:
    """Identify the reference implementation and its runtime.

    An executable we just built (or ``dotnet run``) is identified by the source
    trees, so an incremental rebuild that only changes PE timestamps does not
    invalidate the result cache.  An explicitly supplied or pre-existing
    executable is identified by the executable directory itself, because its
    provenance is unknown.
    """
    exe = Path(csharp_prefix[0])
    source_based = origin in ("built once before jobs", "dotnet run")
    parts: list[str] = []
    if exe.suffix.lower() == ".exe" and not source_based:
        parts.append("mode=exe")
        parts.append("exeDir=" + tree_digest(
            exe.parent, {".exe", ".dll", ".json"}))
        parts.append("exe=" + sha256_file(exe))
    else:
        parts.append("mode=source" if source_based else "mode=dotnet-run")
        parts.append("bridge=" + tree_digest(
            TOOLS / "CSharpBridge", {".cs", ".csproj", ".props", ".targets"}))
        parts.append("reference=" + tree_digest(
            repo / "src", {".cs", ".csproj", ".props", ".targets"}))
        root_files = [
            f"{path.name} {sha256_file(path)}"
            for path in sorted(repo.glob("*"))
            if path.is_file()
            and path.suffix.lower() in {".props", ".targets", ".json"}
        ]
        parts.append("referenceRoot=" + hashlib.sha256(
            "\n".join(root_files).encode("utf-8")).hexdigest())
    dotnet = shutil.which("dotnet")
    if dotnet:
        try:
            version = subprocess.run(
                [dotnet, "--version"], capture_output=True, text=True,
                timeout=30, encoding="utf-8", errors="replace", check=False)
            parts.append("dotnet=" + version.stdout.strip())
        except Exception:
            parts.append("dotnet=unknown")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


CSHARP_ENV_FLAGS = (
    "BESM6_EXECUTION_MODEL",
    "BESM6_MONBOOT_ONLY",
)


def csharp_reference_key(job: Path, instr_limit: int,
                         reference_identity: str,
                         tapes_identity: str,
                         keys: str | None = None) -> str:
    payload = {
        "schema": CSHARP_CACHE_SCHEMA,
        "jobSha256": sha256_file(job),
        "instrLimit": int(instr_limit),
        "reference": reference_identity,
        "tapes": tapes_identity,
        "keys": keys,
        "env": {name: os.environ.get(name) for name in CSHARP_ENV_FLAGS},
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


class CsharpCache:
    """Content-addressed store for a C# fixture + reference run.

    A hit restores the exact ``csharp-fixture`` directory, so the export,
    media planning and comparisons are unchanged.  Keys include the job file,
    the reference assemblies, the tape images, the instruction limit and the
    reference-affecting environment flags.
    """

    def __init__(self, root: Path | None, *, enabled: bool = True):
        self.root = root
        self.enabled = bool(enabled and root is not None)
        self._lock = threading.Lock()

    def load(self, key: str, destination: Path) -> bool:
        if not self.enabled or self.root is None:
            return False
        entry = self.root / key
        meta_path = entry / "cache-meta.json"
        if not meta_path.is_file() or destination.exists():
            return False
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if meta.get("schema") != CSHARP_CACHE_SCHEMA or not meta.get("complete"):
            return False
        for name in ("fixture.json", "reference.json",
                     "reference-memory.bin"):
            if not (entry / name).is_file():
                return False
        try:
            shutil.copytree(entry, destination)
        except OSError:
            shutil.rmtree(destination, ignore_errors=True)
            return False
        return True

    def store(self, key: str, source: Path, info: dict) -> None:
        if not self.enabled or self.root is None:
            return
        for name in ("fixture.json", "reference.json",
                     "reference-memory.bin"):
            if not (source / name).is_file():
                return
        self.root.mkdir(parents=True, exist_ok=True)
        entry = self.root / key
        with self._lock:
            if entry.exists():
                return
            tmp = Path(tempfile.mkdtemp(
                prefix=f".tmp-{key[:12]}-", dir=self.root))
            try:
                shutil.copytree(source, tmp, dirs_exist_ok=True)
                meta = dict(info)
                meta.update({
                    "schema": CSHARP_CACHE_SCHEMA,
                    "complete": True,
                    "key": key,
                    "storedAt": iso_now(),
                })
                (tmp / "cache-meta.json").write_text(
                    json.dumps(meta, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
                try:
                    os.replace(tmp, entry)
                except OSError:
                    shutil.rmtree(tmp, ignore_errors=True)
            except OSError:
                shutil.rmtree(tmp, ignore_errors=True)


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
                   max_report: int, *, fp_tolerance: float = 0.0) -> dict:
    """Compare final memory, optionally tolerating normalised FP word drift.

    With ``fp_tolerance == 0`` this is the original bit-exact comparison.  A
    positive tolerance accepts a differing word only when both words decode as
    normalised BESM-6 floating point and ``math.isclose`` holds; zero/NUL and
    non-normalised (integer/instruction/text/saturation) words stay exact.
    Tolerated words are reported separately and never counted as mismatches.
    """
    count = min(len(rtl_words), len(cs_words))
    diffs: list[dict] = []
    tolerated: list[dict] = []
    tolerated_count = 0
    max_relative_error = 0.0
    for index in range(count):
        if rtl_words[index] == cs_words[index]:
            continue
        outcome = None
        if fp_tolerance > 0.0:
            outcome = fpt.compare_words(
                rtl_words[index], cs_words[index], fp_tolerance)
        if outcome is not None and outcome["tolerated"]:
            tolerated_count += 1
            max_relative_error = max(
                max_relative_error, outcome["relativeError"] or 0.0)
            if len(tolerated) < max_report:
                tolerated.append({
                    "address": index,
                    "addressOctal": f"0{index:o}",
                    "rtl": rtl_words[index],
                    "csharp": cs_words[index],
                    "rtlFloat": outcome["rtlFloat"],
                    "csharpFloat": outcome["csharpFloat"],
                    "relativeError": outcome["relativeError"],
                })
            continue
        item = {"address": index,
                "addressOctal": f"0{index:o}",
                "rtl": rtl_words[index],
                "csharp": cs_words[index]}
        if outcome is not None:
            item["rtlClass"] = outcome["rtlClass"]
            item["csharpClass"] = outcome["csharpClass"]
            if outcome["relativeError"] is not None:
                item["relativeError"] = outcome["relativeError"]
        diffs.append(item)
    return {
        "rtlWords": len(rtl_words),
        "csharpWords": len(cs_words),
        "comparedWords": count,
        "sizeMatch": len(rtl_words) == len(cs_words),
        "mismatches": len(diffs) + abs(len(rtl_words) - len(cs_words)),
        "first": diffs[:max_report],
        "fpTolerance": fp_tolerance,
        "toleratedCount": tolerated_count,
        "tolerated": tolerated,
        "maxRelativeError": (max_relative_error
                             if tolerated_count else None),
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
    if not only:
        jobs = [path for path in jobs
                if not matches_filter(path, list(DEFAULT_EXCLUDES))]
    return jobs


def job_directory_name(job: Path) -> str:
    relative = job.relative_to(ROOT).with_suffix("")
    parts = relative.parts
    if parts and parts[0] == "examples":
        parts = parts[1:]
    return "__".join(parts) or job.stem


def _built_bridge_exe() -> Path | None:
    for candidate in (
            TOOLS / "CSharpBridge" / "bin" / "Release" / "net8.0" / "CSharpBridge.exe",
            TOOLS / "CSharpBridge" / "bin" / "Debug" / "net8.0" / "CSharpBridge.exe"):
        if candidate.is_file():
            return candidate
    return None


def build_csharp_bridge(repo: Path, timeout: float,
                        log_path: Path) -> Path | None:
    """Build the bridge once, before any parallel job starts."""
    dotnet = shutil.which("dotnet")
    if dotnet is None:
        return None
    command = [
        dotnet, "build", str(TOOLS / "CSharpBridge"), "-c", "Release",
        "--nologo", "-v", "minimal", f"--property:Besm6Root={repo}",
    ]
    try:
        result = run_command(
            command, cwd=ROOT, timeout=timeout, log_path=log_path)
    except JobError:
        return None
    if result.returncode != 0:
        return None
    return _built_bridge_exe()


def prepare_csharp_prefix(mode: str, explicit: Path | None, repo: Path,
                          build_timeout: float, log_path: Path,
                          build: bool = True) -> tuple[list[str], str]:
    """Choose the reference command, building the bridge once if requested."""
    if explicit is not None:
        if not explicit.is_file():
            raise JobError(f"C# bridge executable not found: {explicit}")
        return [str(explicit)], "explicit executable"
    existing = _built_bridge_exe() if mode in ("auto", "exe") else None
    if mode == "exe":
        if existing is None:
            raise JobError("CSharpBridge.exe was requested but is not built")
        return [str(existing)], "existing executable"
    if mode == "auto" and build:
        built = build_csharp_bridge(repo, build_timeout, log_path)
        if built is not None:
            return [str(built)], "built once before jobs"
        if existing is not None:
            print("warning: C# bridge build failed; using the existing "
                  "executable (see the run's csharp-build.log)",
                  file=sys.stderr)
    if existing is not None:
        return [str(existing)], "existing executable"
    dotnet = shutil.which("dotnet")
    if dotnet is None:
        raise JobError(
            "neither a built CSharpBridge.exe nor dotnet was found; build "
            "tools/CSharpBridge or pass --csharp-exe")
    project = TOOLS / "CSharpBridge"
    return [
        dotnet, "run", "--project", str(project), "-c", "Release",
        f"--property:Besm6Root={repo}", "--",
    ], "dotnet run"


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


def run_bounded_trace(*, job_dir: Path, rtl_dir: Path, cpu: dict,
                      media_plusargs: list[str], config: dict,
                      hybrid_exe: Path | None, vvp: Path | None,
                      vvp_path: Path | None, retired: int | None) -> dict:
    """Re-run a failing job with a bounded retired-instruction trace.

    Only the last ``trace_window`` retired instructions are printed, and the
    stride keeps the line count under ``trace_max_lines``.  The original
    ``+CHAROUT``/``+DUMPMEM`` evidence is not touched.
    """
    if retired is None or retired <= 0:
        return {"skipped": "no retired count"}
    window = int(config.get("trace_window") or 0)
    budget = int(config.get("trace_max_lines") or 0)
    if window <= 0 or budget <= 0:
        return {"skipped": "trace disabled"}
    start = max(1, retired - window + 1)
    span = max(1, retired - start + 1)
    stride = max(1, (span + budget - 1) // budget)
    plusargs = [
        f"+MEM={rtl_dir / 'memory.hex'}",
        "+EXPECT=3",
        f"+BOOTK={int(cpu.get('k', 0))}",
        f"+MAXC={config['maxc']}",
        "+TRACE=1",
        f"+TRACEFROM={start}",
        f"+TRACESTRIDE={stride}",
    ]
    if int(cpu.get("h", 0)):
        plusargs.append("+BOOTH=1")
    plusargs.extend(media_plusargs)
    if hybrid_exe is not None:
        command = [str(hybrid_exe), *plusargs]
    else:
        command = [str(vvp), str(vvp_path), *plusargs]
    log_path = job_dir / "rtl-trace.log"
    t0 = time.monotonic()
    try:
        run = run_command(
            command, cwd=ROOT, timeout=config["sim_timeout"],
            log_path=log_path)
    except JobError as exc:
        return {"error": str(exc), "file": str(log_path)}
    lines = sum(1 for line in run.stdout.splitlines()
                if line.startswith("TRACE "))
    return {
        "file": str(log_path),
        "command": command,
        "from": start,
        "stride": stride,
        "window": window,
        "retired": retired,
        "traceLines": lines,
        "exit": run.returncode,
        "seconds": round(time.monotonic() - t0, 3),
        "peakRssMB": getattr(run, "peak_rss_mb", None),
    }


def execute_job(job: Path, job_dir: Path, config: dict,
                csharp_prefix: list[str], repo: Path,
                vvp: Path | None, vvp_path: Path | None,
                hybrid_exe: Path | None = None,
                csharp_cache: CsharpCache | None = None) -> dict:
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
    fp_tolerance_value = float(config.get("fp_tolerance") or 0.0)
    tolerated_output_tokens = 0
    output_tolerance: dict | None = None
    try:
        csharp_dir = job_dir / "csharp-fixture"
        rtl_dir = job_dir / "rtl-fixture"
        for path in (csharp_dir, rtl_dir):
            if path.exists():
                raise JobError(f"refusing to reuse existing directory: {path}")

        # 1. C# load-time fixture + hosted reference run.  A content-addressed
        # cache is checked first; a miss runs the bridge and stores the exact
        # fixture directory for a later run with the same inputs.
        csharp_cmd = csharp_prefix + [
            str(repo), str(job), str(csharp_dir), str(config["instr_limit"])]
        if config.get("keys"):
            csharp_cmd += ["--keys", str(config["keys"])]
        record["commands"]["csharp"] = csharp_cmd
        csharp_key = None
        cache_hit = False
        if csharp_cache is not None:
            csharp_key = csharp_reference_key(
                job, int(config["instr_limit"]),
                config["csharp_reference_identity"],
                config["tapes_identity"],
                config.get("keys"))
            cache_hit = csharp_cache.load(csharp_key, csharp_dir)
        if cache_hit:
            record["timings"]["csharp"] = 0.0
            record["timings"]["csharpPeakRssMB"] = None
            record["timings"]["csharpCache"] = "hit"
        else:
            record["timings"]["csharpCache"] = "miss"
            t0 = time.monotonic()
            csharp_run = run_command(
                csharp_cmd, cwd=ROOT, timeout=config["csharp_timeout"],
                log_path=job_dir / "csharp-bridge.log")
            record["timings"]["csharp"] = round(time.monotonic() - t0, 3)
            record["timings"]["csharpPeakRssMB"] = getattr(
                csharp_run, "peak_rss_mb", None)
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
            "cache": "hit" if cache_hit else "miss",
            "cacheKey": csharp_key,
        }
        if reference.get("result", {}).get("errorMessage") is not None:
            raise JobError(
                "C# reference run returned an error: "
                + str(reference["result"]["errorMessage"]))
        if csharp_cache is not None and not cache_hit and csharp_key is not None:
            csharp_cache.store(csharp_key, csharp_dir, {
                "dub": job.relative_to(ROOT).as_posix(),
                "jobSha256": sha256_file(job),
                "instrLimit": int(config["instr_limit"]),
                "reference": config["csharp_reference_identity"],
                "tapes": config["tapes_identity"],
                "env": {name: os.environ.get(name)
                        for name in CSHARP_ENV_FLAGS},
            })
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
        record["timings"]["exportPeakRssMB"] = getattr(
            exported, "peak_rss_mb", None)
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
        if config.get("keys"):
            if hybrid_exe is None:
                raise UnsupportedError(
                    "--keys needs a keyboard hybrid build (--hybrid-exe); "
                    "the Icarus media model cannot inject terminal lines")
            plusargs.append("+KEYS=" + str(config["keys"]))
        plusargs.extend(config.get("extra_plusargs") or [])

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
        record["timings"]["rtlPeakRssMB"] = getattr(sim, "peak_rss_mb", None)
        evidence = parse_sim_evidence(sim.stdout)
        record["rtl"] = {
            "runner": "hybrid" if hybrid_exe is not None else "icarus",
            "halt": evidence["haltLine"],
            "blocker": evidence["blockerLine"],
            "timeout": evidence["timeoutLine"],
            "result": evidence["result"],
            "vvpExit": sim.returncode,
            "peakRssMB": getattr(sim, "peak_rss_mb", None),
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
                rtl_words, cs_words, config["max_report"],
                fp_tolerance=fp_tolerance_value)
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

        # Opt-in numeric tolerance for the decoded output.  Only a MISMATCH
        # with matching non-numeric text and close floating tokens is
        # tolerated; an ambiguous decode (UNKNOWN) or unknown bytes never are.
        if (fp_tolerance_value > 0.0 and not output_ok
                and output_report.get("classification") != "UNKNOWN"
                and not output_report["rtlReplacementChars"]):
            output_tolerance = fpt.compare_output_text(
                rtl_text, csharp_text, fp_tolerance_value,
                config["max_report"])
            output_report["tolerance"] = output_tolerance
            if output_tolerance["withinTolerance"]:
                output_ok = True
                tolerated_output_tokens = output_tolerance["toleratedCount"]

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
        tolerated_words = int((memory_report or {}).get("toleratedCount", 0))
        tolerance_errors = [
            value for value in (
                (memory_report or {}).get("maxRelativeError"),
                (output_tolerance or {}).get("maxRelativeError"))
            if value is not None
        ]
        tolerance_max = max(tolerance_errors) if tolerance_errors else None
        tolerated_total = tolerated_words + tolerated_output_tokens
        if status == STATUS_PASS and tolerated_total:
            status = STATUS_WITHIN_TOLERANCE
            reason = (
                f"STOP; state exact; {tolerated_words} memory word(s) and "
                f"{tolerated_output_tokens} output token(s) within relative "
                f"tolerance {fp_tolerance_value:g}")
            if tolerance_max is not None:
                reason += f" (max relative error {tolerance_max:.3g})"
        record["fpTolerance"] = {
            "relativeTolerance": fp_tolerance_value,
            "enabled": fp_tolerance_value > 0.0,
            "memoryWordsTolerated": tolerated_words,
            "outputTokensTolerated": tolerated_output_tokens,
            "maxRelativeError": tolerance_max,
            "withinTolerance": status == STATUS_WITHIN_TOLERANCE,
        }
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
        # Cheap by default: no trace unless the job failed and the caller
        # explicitly asked for a bounded diagnostic rerun.
        if (status not in (STATUS_PASS, STATUS_WITHIN_TOLERANCE)
                and config.get("trace_on_fail")
                and record["commands"].get("rtl") is not None):
            trace = run_bounded_trace(
                job_dir=job_dir, rtl_dir=rtl_dir, cpu=cpu,
                media_plusargs=media_plusargs, config=config,
                hybrid_exe=hybrid_exe, vvp=vvp, vvp_path=vvp_path,
                retired=record.get("retired"))
            record["trace"] = trace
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
        "| # | job | status | retired | cycles | rtl s | peak MB | state | mem diff | output | first blocker / reason |",
        "|---:|---|---|---:|---:|---:|---:|---|---:|---|---|",
    ]
    for index, record in enumerate(records, start=1):
        checks = record.get("checks", {})
        state = "ok" if checks.get("state") else "FAIL"
        memory = record.get("memory") or {}
        if memory.get("mismatches") is not None:
            mem = str(memory["mismatches"])
            tolerated_words = memory.get("toleratedCount", 0)
            if tolerated_words:
                mem += f" (+{tolerated_words} tol)"
        else:
            mem = "n/a"
        output = record.get("output") or {}
        if output.get("match") is True:
            out = "ok"
        elif output.get("match") is False:
            output_tolerance = output.get("tolerance") or {}
            if output_tolerance.get("withinTolerance"):
                out = f"tol({output_tolerance.get('toleratedCount', 0)})"
            else:
                out = f"FAIL({output.get('rtlChars')}/{output.get('csharpChars')})"
        else:
            out = "n/a"
        timings = record.get("timings") or {}
        rtl_s = timings.get("rtl", "n/a")
        peak = timings.get("rtlPeakRssMB")
        peak_text = "n/a" if peak is None else str(peak)
        reason = str(record.get("reason") or "").replace("|", "\\|")
        lines.append(
            f"| {index} | {record.get('dub')} | **{record.get('status')}** | "
            f"{record.get('retired', 'n/a')} | {record.get('cycles', 'n/a')} | "
            f"{rtl_s} | {peak_text} | "
            f"{state} | {mem} | {out} | {reason} |")
    return "\n".join(lines) + "\n"


def print_table(records: list[dict]) -> None:
    print("job\tstatus\tretired\tcycles\trtl_s\tpeak_mb\tstate\tmem\tdout\treason")
    for record in records:
        checks = record.get("checks", {})
        memory = record.get("memory") or {}
        output = record.get("output") or {}
        timings = record.get("timings") or {}
        peak = timings.get("rtlPeakRssMB")
        reason = record.get("reason") or ""
        mem_text = str(memory.get("mismatches", "n/a"))
        if memory.get("toleratedCount"):
            mem_text += f"(+{memory['toleratedCount']}tol)"
        output_tolerance = output.get("tolerance") or {}
        if output.get("match"):
            output_text = "ok"
        elif output_tolerance.get("withinTolerance"):
            output_text = f"tol({output_tolerance.get('toleratedCount', 0)})"
        else:
            output_text = "FAIL"
        print("\t".join([
            record.get("dub", ""),
            str(record.get("status", "")),
            str(record.get("retired", "")),
            str(record.get("cycles", "")),
            str(timings.get("rtl", "")),
            "" if peak is None else str(peak),
            "ok" if checks.get("state") else "FAIL",
            mem_text,
            output_text,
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
            "memory words and decoded output match C#.  WITHIN_TOLERANCE "
            "(opt-in --fp-tolerance) means the state is exact and every "
            "difference is a normalised floating-point memory word or "
            "floating numeric output token inside the tolerance.  BLOCKED = "
            "trap, stalled blocker, or STOP with a failed comparison.  "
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
    parser.add_argument("--keys", default=None, metavar="LINES",
                        help="scripted terminal input lines, comma-separated "
                             "(e.g. 'W,A,S,D,Q'); passed to CSharpBridge as "
                             "--keys and to a keyboard hybrid build as +KEYS=")
    parser.add_argument("--plusarg", action="append", default=[],
                        metavar="ARG",
                        help="extra simulator plusarg (repeatable), e.g. "
                             "--plusarg +HEADLESS=1")
    parser.add_argument("--pipe-core", action="store_true",
                        help="compile the machine with -DBESM6_PIPE_CORE "
                             "(pipeline CPU; default: golden besm6_core)")
    parser.add_argument("--define", action="append", default=[], metavar="NAME",
                        help="extra Verilog define (repeatable), e.g. "
                             "--define BESM6_PIPE_CORE")
    parser.add_argument("--max-report", type=int, default=10,
                        help="maximum diffs kept per comparison (default: 10)")
    parser.add_argument("--fp-tolerance", type=float, default=0.0,
                        metavar="REL",
                        help="opt-in relative tolerance for BESM-6 floating "
                             "point memory words and floating numeric output "
                             "tokens (default: 0 = bit-exact). Zero/NUL, "
                             "integer and other non-normalised memory words, "
                             "non-numeric text and integer tokens stay exact; "
                             "a tolerated job is reported WITHIN_TOLERANCE, "
                             "never PASS")
    parser.add_argument("--jobs", type=int, default=1, metavar="N",
                        help="run up to N independent jobs concurrently "
                             "(default: 1; use 2 for the hybrid runner on a "
                             "4-core host, A/B against 4 before trusting it)")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_ROOT,
                        help="content-addressed C# reference cache "
                             f"(default: {DEFAULT_CACHE_ROOT})")
    parser.add_argument("--no-cache", action="store_true",
                        help="disable the C# reference cache")
    parser.add_argument("--no-build-csharp", action="store_true",
                        help="do not run 'dotnet build' once before the jobs")
    parser.add_argument("--csharp-build-timeout", type=float, default=300.0,
                        help="host timeout for the one C# bridge build "
                             "(seconds; default: 300)")
    parser.add_argument("--trace-on-fail", action="store_true",
                        help="on a non-PASS job, re-run it once with a bounded "
                             "retired-instruction trace into rtl-trace.log "
                             "(default: off)")
    parser.add_argument("--trace-window", type=int, default=20_000,
                        help="retired instructions covered by the trace rerun "
                             "(default: 20000)")
    parser.add_argument("--trace-max-lines", type=int, default=4_000,
                        help="line budget for the trace rerun, implemented as "
                             "a stride (default: 4000)")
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
                 "compile_timeout", "csharp_build_timeout"):
        if getattr(args, name) <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if args.max_report <= 0:
        parser.error("--max-report must be positive")
    if not math.isfinite(args.fp_tolerance) or not (
            0.0 <= args.fp_tolerance < 1.0):
        parser.error("--fp-tolerance must be finite and in the range "
                     "[0, 1)")
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    if args.jobs > 16:
        parser.error("--jobs is bounded to 16; use a smaller value on a "
                     "4-core host")
    if args.trace_window <= 0 or args.trace_max_lines <= 0:
        parser.error("--trace-window and --trace-max-lines must be positive")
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

    # Build the reference once, before any parallel job starts.  The identity
    # of the built executable (or, in dotnet-run mode, the source trees) is the
    # reference-version part of the C# cache key.
    try:
        csharp_prefix, csharp_origin = prepare_csharp_prefix(
            args.csharp_mode, args.csharp_exe, repo,
            args.csharp_build_timeout,
            run_dir / "csharp-build.log",
            build=not args.no_build_csharp)
        csharp_identity = csharp_reference_identity(
            csharp_prefix, repo, csharp_origin)
        tapes_identity = tree_digest(repo / "tapes")
    except JobError as exc:
        print(f"setup failed: {exc}", file=sys.stderr)
        return 2
    cache_dir = args.cache_dir.resolve()
    csharp_cache = CsharpCache(cache_dir, enabled=not args.no_cache)
    print(f"C# reference: {' '.join(csharp_prefix)} ({csharp_origin})")
    print(f"C# identity:  {csharp_identity[:16]}")
    print(f"tapes:        {tapes_identity[:16]}")
    print("C# cache:     " + ("off" if args.no_cache else str(cache_dir)))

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
        "keys": args.keys,
        "extra_plusargs": list(args.plusarg),
        "csharpTimeout": args.csharp_timeout,
        "exportTimeout": args.export_timeout,
        "simTimeout": args.sim_timeout,
        "compileTimeout": args.compile_timeout,
        "csharpReferenceIdentity": csharp_identity,
        "tapesIdentity": tapes_identity,
        "cacheDir": None if args.no_cache else str(cache_dir),
        "csharpBuild": str(run_dir / "csharp-build.log"),
        "parallelism": args.jobs,
        "fpTolerance": args.fp_tolerance,
        "traceOnFail": bool(args.trace_on_fail),
        "traceWindow": args.trace_window,
        "traceMaxLines": args.trace_max_lines,
    }

    print(f"run directory: {run_dir}")
    print(f"jobs: {len(jobs)} (parallelism {args.jobs})")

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

    job_config = {
        "instr_limit": args.instr_limit,
        "maxc": args.maxc,
        "csharp_timeout": args.csharp_timeout,
        "export_timeout": args.export_timeout,
        "sim_timeout": args.sim_timeout,
        "max_report": args.max_report,
        "keys": args.keys,
        "extra_plusargs": list(args.plusarg),
        "fp_tolerance": args.fp_tolerance,
        "csharp_reference_identity": csharp_identity,
        "tapes_identity": tapes_identity,
        "trace_on_fail": args.trace_on_fail,
        "trace_window": args.trace_window,
        "trace_max_lines": args.trace_max_lines,
    }

    if error is None:
        print_lock = threading.Lock()
        total = len(jobs)

        def run_one(index: int, job: Path) -> tuple[int, dict]:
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
                with print_lock:
                    print(f"[{index}/{total}] start {job.relative_to(ROOT)}")
                record = execute_job(
                    job, job_dir, job_config, csharp_prefix, repo,
                    vvp, vvp_path, hybrid_exe, csharp_cache)
            (job_dir / "result.json").write_text(
                json.dumps(record, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            with print_lock:
                print(f"[{index}/{total}] {record['status']}: "
                      f"{record.get('reason', '')}")
            return index, record

        ordered: dict[int, dict] = {}
        if args.jobs == 1:
            for index, job in enumerate(jobs, start=1):
                job_index, record = run_one(index, job)
                ordered[job_index] = record
        else:
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                futures = {
                    pool.submit(run_one, index, job): index
                    for index, job in enumerate(jobs, start=1)
                }
                for future in as_completed(futures):
                    try:
                        job_index, record = future.result()
                    except Exception as exc:  # defensive: one job cannot hide
                        job_index = futures[future]
                        job = jobs[job_index - 1]
                        record = {
                            "name": job_directory_name(job),
                            "dub": job.relative_to(ROOT).as_posix(),
                            "outDir": str(run_dir / job_directory_name(job)),
                            "status": STATUS_TOOL_ERROR,
                            "reason": f"{type(exc).__name__}: {exc}",
                            "checks": {}, "warnings": [],
                        }
                    ordered[job_index] = record
        records = [ordered[index] for index in range(1, total + 1)
                   if index in ordered]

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
    accepted = {STATUS_PASS, STATUS_WITHIN_TOLERANCE}
    return 0 if all(record["status"] in accepted for record in records) else 1


if __name__ == "__main__":
    raise SystemExit(main())
