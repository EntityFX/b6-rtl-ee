#!/usr/bin/env python3
"""Phase 0 host-side **sequential** multi-job runner for BESM-6 ``.dub`` jobs.

This is a batch script, not a dispatcher and not multiprogramming.  Every job
runs alone in a fresh child process and a fresh work directory; the next job
starts only after the previous process has exited (or was killed by the host
timeout).  There is no shared memory, no PCB, no context switch, no scheduler
and no simultaneous execution.

What one invocation does
------------------------
1. Resolves jobs from explicit paths, a directory, or a manifest.
2. For each job, in the order given:
   * creates ``<out>/jobs/NNN-name/``;
   * renders ``--sim-command`` (placeholders below) and runs it with a hard
     per-job host timeout;
   * captures stdout/stderr to log files and parses the counters the simulator
     prints (retired / cycles / CPI);
   * if the simulator wrote ``summary.json`` or ``result.json`` below the work
     directory (for example ``tools/dub_regression.py`` does), merges that
     evidence into the result.
3. Writes ``results.json`` and ``summary.md`` below ``--out``.

The default command runs the existing hosted RTL comparison tool
``tools/dub_regression.py`` for exactly one job.  Use ``--sim-command`` to
target the C# CLI, a Verilator/hybrid executable, or any other one-job command.

Placeholders
------------
``{python}`` ``{root}`` ``{reference}`` ``{csharp_cli}``
``{dub}`` ``{job}`` ``{dub_rel}`` ``{name}`` ``{index}`` ``{workdir}``
``{out}`` ``{timeout}`` ``{instr_limit}`` ``{max_cycles}``

The template is split with ``shlex`` *before* substitution, so placeholders
that expand to paths with spaces remain a single argument.  A JSON array of
tokens is also accepted.

Examples
--------
Dry run over two jobs (writes results but executes nothing)::

    python -X utf8 tools/run_jobs.py --out "$env:TEMP\\jobs-dry" --dry-run ^
        examples/assem.dub examples/b/hello.dub

Default hosted RTL path, one job per fresh process::

    python -X utf8 tools/run_jobs.py --out "$env:TEMP\\jobs-rtl" ^
        --jobs examples/assem.dub --jobs examples/b/hello.dub ^
        --timeout 7200

C# reference CLI instead of the RTL comparison::

    python -X utf8 tools/run_jobs.py --out "$env:TEMP\\jobs-cs" ^
        examples/assem.dub --sim-cwd "$env:BESM6_REFERENCE" ^
        --sim-command "dotnet \"{csharp_cli}\" run {dub} --speed max ^
        --limit {instr_limit} --no-wall-clock --stats --machine-state"

See ``docs/multijob-runner.md`` for the exact simulator invocations, the
results schema, and the explicit non-claims.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob as _glob
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "besm6-multijob-runner-v1"

STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_TIMEOUT = "TIMEOUT"
STATUS_ERROR = "ERROR"
STATUS_DRY_RUN = "DRY_RUN"

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_TIMEOUT = 3

DEFAULT_TIMEOUT = 7200.0
DEFAULT_INSTR_LIMIT = 20_000_000
DEFAULT_MAX_CYCLES = 40_000_000

DEFAULT_SIM_COMMAND = (
    '"{python}" -X utf8 "{root}/tools/dub_regression.py" '
    '--out-root "{workdir}" --run-id run --pattern "{dub_rel}" '
    '--csharp-repo "{reference}" '
    '--instr-limit {instr_limit} --maxc {max_cycles} '
    '--sim-timeout {timeout}'
)

PLACEHOLDERS = {
    "python", "root", "reference", "csharp_cli",
    "dub", "job", "dub_rel", "name", "index", "workdir", "out",
    "timeout", "instr_limit", "max_cycles",
}

_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class RunnerError(RuntimeError):
    """Usage/input/setup error before or around a job."""


class RenderError(RunnerError):
    """The simulator command template is invalid."""


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except (OSError, ValueError):
        return str(path)


def slugify(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("._-")
    return (slug or "job")[:60]


def _format_number(value: float | int) -> str:
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".")
    return str(value)


def _parse_env(items: list[str]) -> dict[str, str]:
    env = os.environ.copy()
    for item in items:
        if "=" not in item:
            raise RunnerError(f"--env expects KEY=VALUE, got {item!r}")
        key, value = item.split("=", 1)
        if not key:
            raise RunnerError(f"--env has an empty key: {item!r}")
        env[key] = value
    return env


def _resolve_reference(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("BESM6_REFERENCE")
    if env:
        return Path(env).expanduser().resolve()
    return (ROOT.parent / "besm6.net").resolve()


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def _manifest_entries(path: Path) -> list[tuple[Path, str | None]]:
    if not path.is_file():
        raise RunnerError(f"manifest not found: {path}")
    text = path.read_text(encoding="utf-8")
    entries: list[tuple[Path, str | None]] = []
    suffix = path.suffix.lower()
    if suffix == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RunnerError(f"invalid JSON manifest {path}: {exc}") from exc
        if isinstance(data, dict):
            data = data.get("jobs")
        if not isinstance(data, list):
            raise RunnerError(
                f"JSON manifest {path} must be a list or an object with a "
                f"'jobs' list")
        for index, item in enumerate(data, start=1):
            if isinstance(item, str):
                entries.append((path.parent / item, None))
            elif isinstance(item, dict):
                raw = item.get("dub") or item.get("path")
                if not isinstance(raw, str) or not raw.strip():
                    raise RunnerError(
                        f"manifest entry {index} has no 'dub'/'path' string")
                name = item.get("name")
                if name is not None and not isinstance(name, str):
                    raise RunnerError(
                        f"manifest entry {index} has a non-string 'name'")
                entries.append((path.parent / raw, name))
            else:
                raise RunnerError(
                    f"manifest entry {index} must be a string or object")
        return entries

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # A simple "path<TAB>name" extension is useful for readable manifests.
        if "\t" in line:
            raw_path, name = line.split("\t", 1)
            entries.append((path.parent / raw_path.strip(), name.strip() or None))
        else:
            entries.append((path.parent / line, None))
    return entries


def _expand_source(
    source: Path, *, base: Path | None = None
) -> list[tuple[Path, str | None]]:
    """Expand one path/glob/directory into (path, optional name) pairs."""
    base = base if base is not None else Path.cwd()
    if not source.is_absolute():
        source = base / source
    raw = str(source)
    has_glob = any(char in raw for char in "*?[")
    if has_glob:
        matches = sorted(Path(item) for item in _glob.glob(raw, recursive=True))
        matches = [item for item in matches if item.is_file()]
        if not matches:
            raise RunnerError(f"glob matched no files: {source}")
        return [(item, None) for item in matches]
    if source.is_dir():
        matches = sorted(item for item in source.rglob("*.dub") if item.is_file())
        if not matches:
            raise RunnerError(f"directory contains no .dub files: {source}")
        return [(item, None) for item in matches]
    if source.is_file():
        return [(source, None)]
    raise RunnerError(f"job path not found: {source}")


def collect_jobs(
    positional: list[str],
    job_args: list[str],
    manifests: list[str],
    directories: list[str],
) -> tuple[list[tuple[Path, str | None]], list[str]]:
    """Return ordered unique jobs and non-fatal warnings."""
    collected: list[tuple[Path, str | None]] = []
    warnings: list[str] = []

    for raw in [*positional, *job_args]:
        collected.extend(_expand_source(Path(raw)))

    for raw in manifests:
        manifest = Path(raw).expanduser()
        if not manifest.is_absolute():
            manifest = Path.cwd() / manifest
        for job_path, name in _manifest_entries(manifest.resolve()):
            if not job_path.is_file():
                raise RunnerError(f"manifest job not found: {job_path}")
            collected.append((job_path, name))

    for raw in directories:
        collected.extend(_expand_source(Path(raw)))

    unique: list[tuple[Path, str | None]] = []
    seen: set[Path] = set()
    for job_path, name in collected:
        resolved = job_path.expanduser().resolve()
        if not resolved.is_file():
            raise RunnerError(f"job not found: {job_path}")
        if resolved.suffix.lower() != ".dub":
            raise RunnerError(f"not a .dub job: {resolved}")
        if resolved in seen:
            warnings.append(f"duplicate job ignored: {display_path(resolved)}")
            continue
        seen.add(resolved)
        unique.append((resolved, name))
    if not unique:
        raise RunnerError(
            "no .dub jobs given; pass paths, --jobs, --manifest, or "
            "--directory")
    return unique, warnings


def _split_template(template: str) -> list[str]:
    text = template.strip()
    if not text:
        raise RenderError("--sim-command is empty")
    if text.startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise RenderError(f"--sim-command JSON array is invalid: {exc}") from exc
        if not isinstance(data, list) or not all(
                isinstance(item, str) for item in data):
            raise RenderError("--sim-command JSON must be an array of strings")
        return data
    try:
        # posix=True is deliberate: it removes grouping quotes.  Placeholder
        # values are substituted *after* splitting, so a Windows path that
        # comes from {dub}/{workdir}/... is never treated as an escape.  A
        # literal Windows backslash in the template itself should be written
        # with forward slashes or as a JSON token array.
        return shlex.split(text, posix=True)
    except ValueError as exc:
        raise RenderError(f"cannot parse --sim-command: {exc}") from exc


def validate_template(template: str) -> None:
    """Reject unknown placeholders and malformed quoting before any job runs."""
    for token in _split_template(template):
        for key in _PLACEHOLDER_RE.findall(token):
            if key not in PLACEHOLDERS:
                raise RenderError(
                    f"unknown placeholder {{{key}}}; known placeholders: "
                    + ", ".join(sorted(PLACEHOLDERS)))


def render_command(template: str, values: dict[str, str]) -> list[str]:
    tokens = _split_template(template)

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in PLACEHOLDERS:
            raise RenderError(
                f"unknown placeholder {{{key}}}; known placeholders: "
                + ", ".join(sorted(PLACEHOLDERS)))
        return values.get(key, values.get("dub", ""))

    rendered: list[str] = []
    for token in tokens:
        if "{" in token:
            token = _PLACEHOLDER_RE.sub(replace, token)
        rendered.append(token)
    if not rendered or not rendered[0]:
        raise RenderError("--sim-command produced an empty command")
    return rendered


def build_values(job: Path, name: str, index: int, workdir: Path,
                 out_dir: Path, args: argparse.Namespace,
                 reference: Path) -> dict[str, str]:
    if _is_relative_to(job, ROOT):
        dub_rel = job.relative_to(ROOT).as_posix()
    else:
        dub_rel = str(job)
    csharp_cli = reference / "src" / "Besm6.Cli" / "bin" / "Release" / "net8.0" / "besm6.dll"
    timeout = _format_number(args.timeout)
    return {
        "python": sys.executable,
        "root": str(ROOT),
        "reference": str(reference),
        "csharp_cli": str(csharp_cli),
        "dub": str(job),
        "job": str(job),
        "dub_rel": dub_rel,
        "name": name,
        "index": str(index),
        "workdir": str(workdir),
        "out": str(out_dir),
        "timeout": timeout,
        "instr_limit": str(args.instr_limit),
        "max_cycles": str(args.max_cycles),
    }


def _first_int(patterns: list[str], text: str) -> int | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            try:
                return int(match.group(1).replace("_", "").replace(",", ""))
            except ValueError:
                continue
    return None


def _first_float(patterns: list[str], text: str) -> float | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            try:
                return float(match.group(1).replace(",", "."))
            except ValueError:
                continue
    return None


def parse_metrics(text: str) -> dict[str, float | int | None]:
    """Parse the counters simulators commonly print.

    Specific evidence wins over general text: ``RETIRE_OK``/``retired=`` before
    C# CLI prose, and ``cycles=`` before a JSON ``modelCycles`` field.
    """
    retired = _first_int([
        r"\bretired\s*[=:]\s*([0-9][0-9_,]*)",
        r"\bRETIRE_OK\b[^\n]*?\binstructions\s*=\s*([0-9][0-9_,]*)",
        r"Matching\s+STOP\s+before\s+limit:\s*([0-9][0-9_,]*)\s+retire",
        r'"completedInstructions"\s*:\s*([0-9][0-9_,]*)',
        r"\bafter\s+([0-9][0-9_,]*)\s+instructions\b",
        r"\binstructions\s*[=:]\s*([0-9][0-9_,]*)",
    ], text)
    cycles = _first_int([
        r"\bcycles\s*[=:]\s*([0-9][0-9_,]*)",
        r'"modelCycles"\s*:\s*([0-9][0-9_,]*)',
        r"\bmodelCycles\s*[=:]\s*([0-9][0-9_,]*)",
    ], text)
    reported_cpi = _first_float([
        r"\bCPI\s*[=:]\s*([0-9]+(?:[.,][0-9]+)?)",
    ], text)
    cpi = reported_cpi
    if cpi is None and retired and cycles:
        cpi = round(cycles / retired, 3)
    return {
        "retired": retired,
        "cycles": cycles,
        "cpi": cpi,
    }


def parse_checks(text: str) -> dict[str, bool | None]:
    checks: dict[str, bool | None] = {}
    if "RETIRE_OK" in text:
        checks["retire"] = True
    if "MEMORY_OK" in text:
        checks["memory"] = True
    if "OUTPUT_OK" in text:
        checks["output"] = True
    if "OUTPUT_UNCHECKED" in text:
        checks["output"] = None
    negative = (
        (r"\bRETIRE_MISMATCH\b", "retire"),
        (r"\bMEMORY_MISMATCH\b", "memory"),
        (r"\bOUTPUT_MISMATCH\b", "output"),
        (r"\bMONSYS_DIVERGE\b", "trace"),
        (r"^\s*MACHINE_TB FAIL\b", "machine"),
        (r"^\s*DHRYSTONE_BLOCKER\b", "halt"),
        (r"^\s*DHRYSTONE_TIMEOUT\b", "halt"),
    )
    for pattern, key in negative:
        if re.search(pattern, text, re.MULTILINE):
            checks[key] = False
    return checks


def _failure_marker(text: str) -> str | None:
    patterns = (
        r"^\s*MACHINE_TB FAIL\b.*$",
        r"^\s*DHRYSTONE_BLOCKER\b.*$",
        r"^\s*DHRYSTONE_TIMEOUT\b.*$",
        r"^\s*MONSYS_DIVERGE\b.*$",
        r"^\s*OUTPUT_MISMATCH\b.*$",
        r"^\s*RETIRE_MISMATCH\b.*$",
        r"^\s*MEMORY_MISMATCH\b.*$",
        r"^\s*(?:TOOL_ERROR|BLOCKED|UNSUPPORTED)\b.*$",
        r"^\s*Traceback \(most recent call last\):",
        r"^\s*Error:\s+.*$",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.MULTILINE)
        if match:
            return match.group(0).strip()[:300]
    return None


def _load_json(path: Path) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def load_evidence(workdir: Path) -> dict | None:
    """Read the first per-job record from a simulator summary/result JSON."""
    paths: list[Path] = []
    paths.extend(sorted(workdir.rglob("summary.json")))
    paths.extend(sorted(workdir.rglob("result.json")))
    for path in paths:
        data = _load_json(path)
        if data is None:
            continue
        record = None
        if isinstance(data, dict):
            jobs = data.get("jobs")
            if isinstance(jobs, list) and jobs and isinstance(jobs[0], dict):
                record = jobs[0]
            elif "status" in data:
                record = data
        if record is None:
            continue
        checks = record.get("checks")
        if not isinstance(checks, dict):
            checks = {}
        return {
            "path": str(path),
            "status": record.get("status"),
            "reason": record.get("reason"),
            "retired": record.get("retired"),
            "cycles": record.get("cycles"),
            "checks": checks,
        }
    return None


def _kill_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=10, check=False)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
    try:
        process.kill()
    except OSError:
        pass


def run_process(
    command: list[str], *, cwd: Path, timeout: float, env: dict[str, str]
) -> tuple[int | None, str, str, float, bool]:
    kwargs: dict = {
        "cwd": str(cwd),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    started = time.monotonic()
    process = subprocess.Popen(command, **kwargs)
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(process)
        try:
            stdout, stderr = process.communicate(timeout=10)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            stdout, stderr = "", ""
    elapsed = round(time.monotonic() - started, 3)
    return process.returncode, stdout or "", stderr or "", elapsed, timed_out


def classify(
    exit_code: int | None,
    timed_out: bool,
    elapsed: float,
    stdout: str,
    stderr: str,
    evidence: dict | None,
    checks: dict,
) -> tuple[str, str]:
    if timed_out:
        return STATUS_TIMEOUT, f"host timeout after {elapsed:.1f}s"
    evidence_status = None
    if evidence is not None and evidence.get("status"):
        evidence_status = str(evidence["status"]).upper()
    if exit_code != 0:
        marker = _failure_marker(stdout + "\n" + stderr)
        if marker:
            return STATUS_FAIL, f"simulator exit {exit_code}: {marker}"
        return STATUS_FAIL, f"simulator exit {exit_code}"
    if evidence_status and evidence_status != STATUS_PASS:
        reason = evidence.get("reason") if evidence else None
        detail = f": {reason}" if reason else ""
        return STATUS_FAIL, f"simulator status {evidence_status}{detail}"
    for key, value in checks.items():
        if value is False:
            return STATUS_FAIL, f"simulator check {key}=false"
    marker = _failure_marker(stdout + "\n" + stderr)
    if marker:
        return STATUS_FAIL, marker
    if evidence_status == STATUS_PASS:
        return STATUS_PASS, "simulator reported PASS"
    return STATUS_PASS, "simulator exited 0"


def _write_log(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", errors="replace", newline="")


def run_one(
    job: Path,
    name: str,
    index: int,
    *,
    out_dir: Path,
    args: argparse.Namespace,
    reference: Path,
    env: dict[str, str],
    sim_cwd: Path,
) -> dict:
    workdir = out_dir / "jobs" / f"{index:03d}-{slugify(name)}"
    started_at = utc_now()
    record: dict = {
        "index": index,
        "name": name,
        "dub": display_path(job),
        "dubAbsolute": str(job),
        "workDir": str(workdir),
        "status": STATUS_ERROR,
        "reason": None,
        "exitCode": None,
        "timedOut": False,
        "wallSeconds": 0.0,
        "retired": None,
        "cycles": None,
        "cpi": None,
        "checks": {},
        "simStatus": None,
        "evidence": None,
        "command": [],
        "commandLine": None,
        "stdoutLog": None,
        "stderrLog": None,
        "stdoutBytes": 0,
        "stderrBytes": 0,
        "stdoutTail": "",
        "stderrTail": "",
        "startedAt": started_at,
        "finishedAt": None,
    }
    try:
        values = build_values(job, name, index, workdir, out_dir, args,
                              reference)
        if args.sim_command is None and not _is_relative_to(job, ROOT):
            raise RunnerError(
                "the default simulator command only discovers jobs under "
                f"{ROOT}; pass --sim-command for an external .dub")
        template = args.sim_command if args.sim_command is not None else DEFAULT_SIM_COMMAND
        command = render_command(template, values)
        record["command"] = command
        record["commandLine"] = subprocess.list2cmdline(command)
    except (RenderError, RunnerError) as exc:
        record["status"] = STATUS_ERROR
        record["reason"] = str(exc)
        record["finishedAt"] = utc_now()
        return record

    if args.dry_run:
        record["status"] = STATUS_DRY_RUN
        record["reason"] = "dry run: command not executed"
        record["finishedAt"] = utc_now()
        return record

    try:
        workdir.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        record["status"] = STATUS_ERROR
        record["reason"] = f"cannot create work directory {workdir}: {exc}"
        record["finishedAt"] = utc_now()
        return record

    stdout_path = workdir / "stdout.log"
    stderr_path = workdir / "stderr.log"
    record["stdoutLog"] = str(stdout_path)
    record["stderrLog"] = str(stderr_path)
    (workdir / "command.txt").write_text(
        "$ " + record["commandLine"] + "\n", encoding="utf-8", newline="")

    try:
        exit_code, stdout, stderr, elapsed, timed_out = run_process(
            command, cwd=sim_cwd, timeout=args.timeout, env=env)
    except (OSError, ValueError) as exc:
        record["status"] = STATUS_ERROR
        record["reason"] = f"could not start simulator: {exc}"
        _write_log(stdout_path, "")
        _write_log(stderr_path, "")
        record["finishedAt"] = utc_now()
        return record

    _write_log(stdout_path, stdout)
    _write_log(stderr_path, stderr)
    record["stdoutBytes"] = len(stdout.encode("utf-8", "replace"))
    record["stderrBytes"] = len(stderr.encode("utf-8", "replace"))
    record["stdoutTail"] = stdout[-2000:]
    record["stderrTail"] = stderr[-2000:]
    record["exitCode"] = exit_code
    record["timedOut"] = timed_out
    record["wallSeconds"] = elapsed

    metrics = parse_metrics(stdout + "\n" + stderr)
    checks = parse_checks(stdout + "\n" + stderr)
    evidence = load_evidence(workdir)
    if evidence is not None:
        record["simStatus"] = evidence.get("status")
        record["evidence"] = evidence.get("path")
        if evidence.get("retired") is not None:
            metrics["retired"] = evidence["retired"]
        if evidence.get("cycles") is not None:
            metrics["cycles"] = evidence["cycles"]
        for key, value in (evidence.get("checks") or {}).items():
            if value is not None:
                checks[str(key)] = bool(value)
        if metrics["retired"] and metrics["cycles"]:
            metrics["cpi"] = round(
                float(metrics["cycles"]) / float(metrics["retired"]), 3)
    record["retired"] = metrics["retired"]
    record["cycles"] = metrics["cycles"]
    record["cpi"] = metrics["cpi"]
    record["checks"] = checks
    status, reason = classify(
        exit_code, timed_out, elapsed, stdout, stderr, evidence, checks)
    record["status"] = status
    record["reason"] = reason
    record["finishedAt"] = utc_now()

    (workdir / "job-run.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8", newline="")
    return record


def _counts(records: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        status = str(record.get("status", STATUS_ERROR))
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def _totals(records: list[dict]) -> dict:
    def total(key: str) -> int | float | None:
        values = [record.get(key) for record in records
                  if isinstance(record.get(key), (int, float))]
        return round(sum(values), 3) if values else None

    return {
        "wallSeconds": total("wallSeconds"),
        "retired": total("retired"),
        "cycles": total("cycles"),
        "jobsWithCounters": sum(
            1 for record in records
            if record.get("retired") is not None or record.get("cycles") is not None),
    }


def _fmt(value: object, *, missing: str = "n/a") -> str:
    if value is None:
        return missing
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".")
    return str(value)


def markdown_summary(results: dict) -> str:
    records = results["jobs"]
    lines = [
        "# Phase 0 sequential multi-job run",
        "",
        "> **Sequential batch execution, not multiprogramming.** Jobs run one at",
        "> a time in fresh child processes and fresh work directories. There is no",
        "> shared memory, no PCB, no context switch, no scheduler, no native OS",
        "> and no simultaneous execution.",
        "",
        f"- Generated: `{results['generatedAt']}`",
        f"- Mode: `{results['mode']}` (concurrency `{results['concurrency']}`)",
        f"- Dry run: `{str(results['dryRun']).lower()}`",
        f"- Output directory: `{results['outDir']}`",
        f"- Python: `{results['config']['python']}`",
        f"- Reference repository: `{results['config']['reference']}`",
        f"- Simulator working directory: `{results['config']['simCwd']}`",
        f"- Per-job host timeout: `{_fmt(results['config']['timeout'])} s`",
        f"- Instruction limit (default template): `{results['config']['instrLimit']}`",
        f"- Cycle limit (default template): `{results['config']['maxCycles']}`",
        "",
        "| # | job | status | exit | wall s | retired | cycles | CPI | reason |",
        "|---:|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for record in records:
        reason = str(record.get("reason") or "").replace("|", "\\|")
        lines.append(
            f"| {record['index']} | `{record['dub']}` | **{record['status']}** | "
            f"{_fmt(record.get('exitCode'))} | {_fmt(record.get('wallSeconds'))} | "
            f"{_fmt(record.get('retired'))} | {_fmt(record.get('cycles'))} | "
            f"{_fmt(record.get('cpi'))} | {reason} |")
    totals = results["totals"]
    lines += [
        "",
        f"Counts: " + ", ".join(
            f"`{name}={count}`" for name, count in results["counts"].items()),
        "",
        f"Totals: wall `{_fmt(totals['wallSeconds'])} s`, "
        f"retired `{_fmt(totals['retired'])}`, "
        f"cycles `{_fmt(totals['cycles'])}` "
        f"({totals['jobsWithCounters']} job(s) with counters).",
        "",
        "## Artifacts",
        "",
        f"- Machine-readable results: `{Path(results['outDir']) / 'results.json'}`",
        f"- This summary: `{Path(results['outDir']) / 'summary.md'}`",
    ]
    for record in records:
        if record.get("stdoutLog"):
            lines.append(
                f"- Job {record['index']} stdout: `{record['stdoutLog']}`")
        if record.get("stderrLog"):
            lines.append(
                f"- Job {record['index']} stderr: `{record['stderrLog']}`")
    lines += [
        "",
        "## What this proves and does not prove",
        "",
        "- Proves: the host can enqueue several `.dub` paths, run each in a",
        "  fresh process with a hard timeout, capture per-job logs and counters,",
        "  and write a deterministic machine-readable report.",
        "- Does not prove: simultaneous execution, scheduling fairness,",
        "  context switching, memory protection, a native OS boot, or any RTL",
        "  dispatcher. Phase 1+ is a different, RTL-side project.",
        "",
        "## Not claimed",
        "",
        "- No multiprogramming, no OS, no PCB, no timer preemption, no I/O overlap.",
        "- No native MONSYS OS boot; the default path is the hosted RTL fixture.",
        "- No synthesis, timing, fmax, area or hardware result.",
        "- A simulator `PASS` is only what that simulator reported; the runner",
        "  does not independently re-compare state, memory or output.",
        "",
    ]
    return "\n".join(lines)


def write_results(out_dir: Path, results: dict) -> None:
    (out_dir / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8", newline="")
    (out_dir / "summary.md").write_text(
        markdown_summary(results), encoding="utf-8", newline="")


def _prepare_out_dir(path: Path) -> Path:
    path = path.expanduser().resolve()
    if path.exists():
        if not path.is_dir():
            raise RunnerError(f"--out is not a directory: {path}")
        if any(path.iterdir()):
            raise RunnerError(
                f"refusing to reuse existing non-empty output directory: {path}")
    else:
        path.mkdir(parents=True, exist_ok=True)
    return path


def _exit_code(records: list[dict]) -> int:
    statuses = {record.get("status") for record in records}
    if STATUS_TIMEOUT in statuses:
        return EXIT_TIMEOUT
    if statuses <= {STATUS_PASS, STATUS_DRY_RUN}:
        return EXIT_PASS
    return EXIT_FAIL


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Phase 0 host-side SEQUENTIAL multi-job runner. Jobs are executed "
            "one after another in fresh processes; this is not multiprogramming "
            "and --jobs is a job input, not a worker count."),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Input modes: positional paths/globs, --jobs (repeatable), "
            "--manifest (text or JSON), --directory (recursive *.dub).\n"
            "Statuses: PASS, FAIL, TIMEOUT (host), ERROR, DRY_RUN.\n"
            "Exit codes: 0 all PASS/DRY_RUN, 1 FAIL/ERROR, 3 host TIMEOUT, "
            "2 usage/input error."))
    parser.add_argument("paths", nargs="*", metavar="JOB",
                        help="one or more .dub files, directories, or globs")
    parser.add_argument("--jobs", "--job", dest="job_args", action="append",
                        default=[], metavar="DUB",
                        help="add one .dub job (repeatable); NOT a worker count")
    parser.add_argument("--manifest", action="append", default=[],
                        metavar="FILE",
                        help="text/JSON manifest of jobs (repeatable)")
    parser.add_argument("--directory", "--dir", dest="directories",
                        action="append", default=[], metavar="DIR",
                        help="recursively add *.dub below DIR (repeatable)")
    parser.add_argument("--out", type=Path, default=None,
                        help="new output directory (default: fresh temp dir)")
    parser.add_argument("--dry-run", action="store_true",
                        help="resolve and render commands, execute nothing")
    parser.add_argument("--list", action="store_true",
                        help="list resolved jobs and exit (no output directory)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help=f"per-job host timeout in seconds "
                             f"(default: {DEFAULT_TIMEOUT:g})")
    parser.add_argument("--sim-command", default=None, metavar="TEMPLATE",
                        help="one-job simulator command template; default: "
                             "hosted RTL tools/dub_regression.py for one job")
    parser.add_argument("--instr-limit", type=int, default=DEFAULT_INSTR_LIMIT,
                        help=f"reference instruction limit for the default "
                             f"template (default: {DEFAULT_INSTR_LIMIT})")
    parser.add_argument("--max-cycles", type=int, default=DEFAULT_MAX_CYCLES,
                        help=f"RTL cycle limit for the default template "
                             f"(default: {DEFAULT_MAX_CYCLES})")
    parser.add_argument("--reference", default=None, metavar="DIR",
                        help="C# reference repository (default: "
                             "$BESM6_REFERENCE or ../besm6.net)")
    parser.add_argument("--sim-cwd", type=Path, default=None, metavar="DIR",
                        help="working directory for the simulator command "
                             "(default: project root; use the C# repository "
                             "root when targeting its CLI)")
    parser.add_argument("--env", action="append", default=[], metavar="K=V",
                        help="extra environment variable for the simulator "
                             "(repeatable)")
    parser.add_argument("--fail-fast", action="store_true",
                        help="stop the queue after the first non-PASS job")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.instr_limit <= 0:
        parser.error("--instr-limit must be positive")
    if args.max_cycles <= 0:
        parser.error("--max-cycles must be positive")

    template = args.sim_command if args.sim_command is not None else DEFAULT_SIM_COMMAND
    try:
        validate_template(template)
    except RenderError as exc:
        print(f"run_jobs: {exc}", file=sys.stderr)
        return EXIT_USAGE

    try:
        jobs, warnings = collect_jobs(
            args.paths, args.job_args, args.manifest, args.directories)
    except RunnerError as exc:
        print(f"run_jobs: {exc}", file=sys.stderr)
        return EXIT_USAGE

    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)

    if args.list:
        for index, (job, name) in enumerate(jobs, start=1):
            label = name or job.stem
            print(f"{index:03d}\t{display_path(job)}\t{label}")
        print(f"{len(jobs)} job(s); sequential, one at a time", file=sys.stderr)
        return EXIT_PASS

    if args.sim_command is None:
        outside = [job for job, _ in jobs if not _is_relative_to(job, ROOT)]
        if outside:
            print(
                "run_jobs: the default simulator command only discovers jobs "
                f"under {ROOT}; pass --sim-command for: "
                + ", ".join(str(path) for path in outside),
                file=sys.stderr)
            return EXIT_USAGE

    try:
        if args.out is None:
            out_dir = Path(tempfile.mkdtemp(prefix="besm6-run-jobs-"))
        else:
            out_dir = _prepare_out_dir(args.out)
        env = _parse_env(args.env)
        reference = _resolve_reference(args.reference)
        sim_cwd = (Path(args.sim_cwd).expanduser().resolve()
                   if args.sim_cwd is not None else ROOT)
        if not sim_cwd.is_dir():
            raise RunnerError(f"--sim-cwd is not a directory: {sim_cwd}")
    except RunnerError as exc:
        print(f"run_jobs: {exc}", file=sys.stderr)
        return EXIT_USAGE

    print("Phase 0 sequential multi-job runner (NOT multiprogramming)")
    print(f"output: {out_dir}")
    print(f"jobs: {len(jobs)}; execution: one at a time, fresh process per job")
    if args.dry_run:
        print("dry run: no simulator will be executed")
    print()

    records: list[dict] = []
    for index, (job, manifest_name) in enumerate(jobs, start=1):
        name = manifest_name or job.stem
        record = run_one(
            job, name, index, out_dir=out_dir, args=args,
            reference=reference, env=env, sim_cwd=sim_cwd)
        records.append(record)
        print(f"[{index}/{len(jobs)}] {record['dub']}: "
              f"{record['status']} ({_fmt(record.get('wallSeconds'))} s)")
        if record.get("reason"):
            print(f"    {record['reason']}")
        if args.fail_fast and record["status"] not in (
                STATUS_PASS, STATUS_DRY_RUN):
            print("fail-fast: stopping the queue", file=sys.stderr)
            break

    results = {
        "schema": SCHEMA,
        "phase": 0,
        "mode": "sequential",
        "concurrency": 1,
        "isMultiprogramming": False,
        "note": (
            "Host-side sequential batch. One job at a time, fresh process and "
            "fresh work directory per job. No shared memory, no PCB, no "
            "scheduler, no context switch, no native OS."),
        "generatedAt": utc_now(),
        "projectRoot": str(ROOT),
        "outDir": str(out_dir),
        "dryRun": bool(args.dry_run),
        "config": {
            "python": sys.executable,
            "reference": str(reference),
            "simCwd": str(sim_cwd),
            "timeout": args.timeout,
            "instrLimit": args.instr_limit,
            "maxCycles": args.max_cycles,
            "simCommand": (
                args.sim_command if args.sim_command is not None
                else DEFAULT_SIM_COMMAND),
            "simCommandIsDefault": args.sim_command is None,
            "failFast": bool(args.fail_fast),
            "envOverrides": args.env,
        },
        "counts": _counts(records),
        "totals": _totals(records),
        "jobs": records,
    }
    try:
        write_results(out_dir, results)
    except OSError as exc:
        print(f"run_jobs: cannot write results: {exc}", file=sys.stderr)
        return EXIT_USAGE

    print()
    print("counts: " + ", ".join(
        f"{name}={count}" for name, count in results["counts"].items()))
    print(f"results: {out_dir / 'results.json'}")
    print(f"summary: {out_dir / 'summary.md'}")
    return _exit_code(records)


if __name__ == "__main__":
    raise SystemExit(main())
