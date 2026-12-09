#!/usr/bin/env python3
"""Local and GitHub Actions CI runner for the BESM-6 RTL tree.

Contract
--------
* ``--mode fast`` is the default: Python compile checks, a small pure-Python
  unit subset and a ``dub_regression.py --list`` discovery check.
* ``--mode full`` runs ``unittest discover`` only when the reports/fixtures
  required by the full suite and an Icarus simulator are present.  A clean
  checkout therefore fails full mode with an explicit prerequisite error
  instead of silently turning the two fixture-dependent tests into skips.
* Skipped tests are *never* PASS.  A run with ``skipped=N`` exits with
  ``EXIT_SKIPPED`` even though ``unittest`` itself returns 0.
* A host-side step timeout is *never* PASS.  It exits with ``EXIT_TIMEOUT``.
* Every run writes logs and ``manifest.json`` to a new ``--out-dir``.  An
  existing directory is refused, so reports from an earlier run are not
  overwritten.
* Optional directed media and short MONSYS/``*assem`` smokes write inside the
  same new run directory.  They are off by default because they need Icarus,
  the C# reference checkout and (for the bridge) a built CSharpBridge.dll.

Exit codes
----------
``0`` PASS, ``1`` FAIL, ``2`` prerequisite/usage/refused output directory,
``3`` SKIPPED (not a pass), ``4`` TIMEOUT (not a pass).

Examples (PowerShell / Windows)
-------------------------------
Fast default::

    python -X utf8 tools/ci_run.py --out-dir "$env:TEMP\besm6-ci-fast"

Full suite, only after copying/restoring ``reports/`` and fixtures::

    python -X utf8 tools/ci_run.py --mode full `
        --out-dir "$env:TEMP\besm6-ci-full"

Optional directed media and short smokes::

    python -X utf8 tools/ci_run.py `
        --out-dir "$env:TEMP\besm6-ci-smoke" `
        --media --monsys-smoke --assem-smoke `
        --reference "$env:BESM6_REFERENCE"

This is CI plumbing for the existing hosted verification; it does not claim
native OS boot, hardware readiness, synthesis or timing closure.
"""
from __future__ import annotations

import argparse
import datetime as _dt
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]

STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_SKIPPED = "SKIPPED"
STATUS_TIMEOUT = "TIMEOUT"
STATUS_PREREQUISITE = "PREREQUISITE"

EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_PREREQUISITE = 2
EXIT_SKIPPED = 3
EXIT_TIMEOUT = 4

# Fast mode deliberately avoids Icarus, reports/ and the C# reference.  These
# modules exercise pure Python helpers (including this runner's own contract).
FAST_TESTS = (
    "tests.test_ci_contract",
    "tests.test_docs_status",
    "tests.test_monsys_compare",
    "tests.test_dhrystone_output.GostDecoderTest",
    "tests.test_rtl_profiles",
)

# These are the report/fixture inputs that keep every full-suite test from
# skipping.  They are generated artifacts and are intentionally not committed.
FULL_REQUIRED_PATHS = (
    "reports/csharp-dhrystone-ref200-20261130",
    "reports/csharp-dhrystone-ref200-trace.jsonl",
    "reports/rtl-dhrystone-num1-debug2-20261130/full.chr",
    "reports/csharp-dhrystone-num1-full-20261130/reference.json",
)

BRIDGE_DLL = ROOT / "tools/CSharpBridge/bin/Release/net8.0/CSharpBridge.dll"


class OutputDirectoryError(RuntimeError):
    """The requested run directory already exists; refusing to overwrite."""


@dataclass(frozen=True)
class UnitSummary:
    status: str
    exit_code: int
    ran: int
    skipped: int
    failures: int
    errors: int


@dataclass(frozen=True)
class StepResult:
    name: str
    command: list[str]
    returncode: int | None
    status: str
    exit_code: int
    duration_seconds: float
    log: str
    unit_summary: UnitSummary | None = None


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except (OSError, ValueError):
        return str(path)


def _tool(directory: Path, name: str) -> Path | None:
    for suffix in ("", ".exe"):
        candidate = directory / (name + suffix)
        if candidate.is_file():
            return candidate
    return None


def find_iverilog_bin(explicit: str | Path | None = None) -> Path | None:
    """Find a directory containing both iverilog and vvp.

    The lookup matches the existing project tests: explicit argument,
    ``IVERILOG_BIN``, ``PATH``, the portable temp install and ``C:/iverilog``
    (using ``SystemDrive`` rather than a user-specific absolute path).
    """
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates.append(Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin")
    candidates.append(Path(os.environ.get("SystemDrive", "C:") + "/iverilog/bin"))
    for directory in candidates:
        if _tool(directory, "iverilog") and _tool(directory, "vvp"):
            return directory
    return None


def prepare_output_dir(path: str | Path) -> Path:
    """Create a brand-new output directory or raise ``OutputDirectoryError``."""
    resolved = Path(path).expanduser().resolve()
    if resolved.exists():
        raise OutputDirectoryError(
            f"refusing to reuse existing output directory: {resolved}")
    resolved.mkdir(parents=True, exist_ok=False)
    return resolved


def default_out_dir(mode: str) -> Path:
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return ROOT / "artifacts" / "ci" / f"{mode}-{stamp}-{os.getpid()}"


def _int_match(pattern: str, text: str) -> int:
    match = re.search(pattern, text, re.MULTILINE)
    return int(match.group(1)) if match else 0


def classify_unittest_output(output: str, returncode: int, *,
                             timed_out: bool = False) -> UnitSummary:
    """Map unittest output to an explicit PASS/FAIL/SKIPPED/TIMEOUT result.

    ``unittest`` exits 0 when tests are skipped, so a plain return-code check
    would incorrectly label environment/fixture gaps as success.  This helper
    is public so ``tests/test_ci_contract.py`` can lock that behaviour down.
    """
    ran = _int_match(r"^Ran (\d+) tests? in ", output)
    failures = _int_match(r"failures=(\d+)", output)
    errors = _int_match(r"errors=(\d+)", output)
    skipped_match = re.search(r"skipped=(\d+)", output)
    if skipped_match:
        skipped = int(skipped_match.group(1))
    else:
        skipped = len(re.findall(r"^.*\.\.\. skipped\b", output, re.MULTILINE))

    if timed_out:
        return UnitSummary(STATUS_TIMEOUT, EXIT_TIMEOUT, ran, skipped,
                           failures, errors)
    if returncode != 0:
        return UnitSummary(STATUS_FAIL, EXIT_FAIL, ran, skipped,
                           failures, errors)
    if skipped:
        return UnitSummary(STATUS_SKIPPED, EXIT_SKIPPED, ran, skipped,
                           failures, errors)
    if not re.search(r"^OK\b", output, re.MULTILINE) and ran == 0:
        return UnitSummary(STATUS_FAIL, EXIT_FAIL, ran, skipped,
                           failures, errors)
    if not re.search(r"^OK\b", output, re.MULTILINE):
        return UnitSummary(STATUS_FAIL, EXIT_FAIL, ran, skipped,
                           failures, errors)
    return UnitSummary(STATUS_PASS, EXIT_PASS, ran, skipped,
                       failures, errors)


def compile_command() -> list[str]:
    return [sys.executable, "-X", "utf8", "-m", "compileall", "-q",
            "tests", "tools"]


def unittest_command(mode: str) -> list[str]:
    if mode == "fast":
        return [sys.executable, "-X", "utf8", "-m", "unittest", "-v",
                *FAST_TESTS]
    if mode == "full":
        return [sys.executable, "-X", "utf8", "-m", "unittest", "discover",
                "-s", "tests", "-v"]
    raise ValueError(f"unknown unittest mode: {mode}")


def dub_list_command() -> list[str]:
    return [sys.executable, "-X", "utf8", "tools/dub_regression.py", "--list"]


def media_command() -> list[str]:
    return [sys.executable, "-X", "utf8", "-m", "unittest", "-v",
            "tests.test_besm6_media"]


def monsys_command(out_dir: Path, reference: Path | None, *,
                   count: int, max_cycles: int) -> list[str]:
    command = [
        sys.executable, "-X", "utf8", "tools/monsys_retire_compare.py",
        "--output", str(out_dir / "smoke" / "monsys"),
        "--count", str(count),
        "--max-cycles", str(max_cycles),
    ]
    if reference is not None:
        command += ["--reference", str(reference)]
    return command


def assem_command(out_dir: Path, reference: Path | None, *,
                  count: int, max_cycles: int) -> list[str]:
    command = [
        sys.executable, "-X", "utf8", "tools/monsys_retire_compare.py",
        "--output", str(out_dir / "smoke" / "assem"),
        "--job", "examples/assem.dub",
        "--count", str(count),
        "--max-cycles", str(max_cycles),
        "--allow-stop",
    ]
    if reference is not None:
        command += ["--reference", str(reference)]
    return command


def resolve_reference(explicit: str | Path | None) -> Path | None:
    """Resolve the C# reference checkout without a user-specific absolute path."""
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_value = os.environ.get("BESM6_REFERENCE")
    if env_value:
        return Path(env_value).expanduser().resolve()
    sibling = ROOT.parent / "besm6.net"
    if sibling.is_dir():
        return sibling.resolve()
    return None


def missing_prerequisites(mode: str, reports_root: str | Path = ROOT, *,
                          reference: str | Path | None = None,
                          iverilog_bin: str | Path | None = None) -> list[str]:
    """Return human-readable missing inputs for a mode or optional smoke."""
    missing: list[str] = []
    if mode == "full":
        root = Path(reports_root).expanduser().resolve()
        for relative in FULL_REQUIRED_PATHS:
            path = root / relative
            if not path.exists():
                missing.append(_display_path(path) + " (full-suite report/fixture)")
    if mode in ("full", "media", "monsys", "assem"):
        if find_iverilog_bin(iverilog_bin) is None:
            missing.append(
                "iverilog/vvp (set IVERILOG_BIN, pass --iverilog-bin, or install Icarus)")
    if mode in ("monsys", "assem"):
        if not BRIDGE_DLL.is_file():
            missing.append(
                _display_path(BRIDGE_DLL)
                + " (build with: dotnet build tools/CSharpBridge -c Release)")
        resolved_reference = resolve_reference(reference)
        if resolved_reference is None or not resolved_reference.is_dir():
            missing.append(
                "C# reference checkout (pass --reference or set BESM6_REFERENCE)")
    return missing


def run_step(name: str, command: list[str], out_dir: Path, *,
             timeout: float, env: dict[str, str], unittest_step: bool) -> StepResult:
    log_path = out_dir / "logs" / f"{name}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    timed_out = False
    returncode: int | None
    stdout = ""
    stderr = ""
    try:
        completed = subprocess.run(
            command, cwd=str(ROOT), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout)
        returncode = completed.returncode
        stdout = completed.stdout or ""
        stderr = completed.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        returncode = None
        raw_out = exc.stdout or ""
        raw_err = exc.stderr or ""
        if isinstance(raw_out, bytes):
            raw_out = raw_out.decode("utf-8", "replace")
        if isinstance(raw_err, bytes):
            raw_err = raw_err.decode("utf-8", "replace")
        stdout = raw_out
        stderr = raw_err
    except OSError as exc:
        returncode = None
        stderr = f"{type(exc).__name__}: {exc}"

    elapsed = time.monotonic() - started
    summary: UnitSummary | None = None
    if timed_out:
        status = STATUS_TIMEOUT
        exit_code = EXIT_TIMEOUT
    elif returncode is None:
        status = STATUS_FAIL
        exit_code = EXIT_FAIL
    elif unittest_step:
        summary = classify_unittest_output(
            stdout + "\n" + stderr, returncode, timed_out=False)
        status = summary.status
        exit_code = summary.exit_code
    elif returncode == 0:
        status = STATUS_PASS
        exit_code = EXIT_PASS
    else:
        status = STATUS_FAIL
        exit_code = EXIT_FAIL

    command_text = subprocess.list2cmdline(command)
    header = [
        f"$ {command_text}",
        f"[cwd {ROOT}]",
        f"[timeout {timeout:.0f}s; elapsed {elapsed:.2f}s]",
    ]
    if timed_out:
        header.append(f"[host timeout after {elapsed:.2f}s]")
    else:
        header.append(f"[exit {returncode}]")
    log_path.write_text(
        "\n".join(header)
        + f"\n--- stdout ---\n{stdout}"
        + f"\n--- stderr ---\n{stderr}"
        + ("\n" if not stderr.endswith("\n") else ""),
        encoding="utf-8", newline="\n")

    return StepResult(
        name=name,
        command=command,
        returncode=returncode,
        status=status,
        exit_code=exit_code,
        duration_seconds=round(elapsed, 3),
        log=_display_path(log_path),
        unit_summary=summary,
    )


def overall_status(steps: list[StepResult]) -> tuple[str, int]:
    statuses = [step.status for step in steps]
    if STATUS_TIMEOUT in statuses:
        return STATUS_TIMEOUT, EXIT_TIMEOUT
    if STATUS_FAIL in statuses:
        return STATUS_FAIL, EXIT_FAIL
    if STATUS_SKIPPED in statuses:
        return STATUS_SKIPPED, EXIT_SKIPPED
    return STATUS_PASS, EXIT_PASS


def write_manifest(out_dir: Path, *, mode: str, started: str,
                   finished: str, status: str, exit_code: int,
                   missing: list[str], steps: list[StepResult],
                   reference: Path | None) -> None:
    manifest = {
        "schema": 1,
        "mode": mode,
        "status": status,
        "exitCode": exit_code,
        "startedUtc": started,
        "finishedUtc": finished,
        "root": str(ROOT),
        "outDir": str(out_dir),
        "reference": str(reference) if reference is not None else None,
        "skipsArePass": False,
        "timeoutsArePass": False,
        "missingPrerequisites": missing,
        "steps": [
            {
                **{
                    key: value for key, value in asdict(step).items()
                    if key != "unit_summary"
                },
                "unitSummary": (asdict(step.unit_summary)
                                if step.unit_summary is not None else None),
            }
            for step in steps
        ],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8", newline="\n")

    lines = [
        f"CI status: {status}",
        f"mode: {mode}",
        f"exit code: {exit_code}",
        f"output: {out_dir}",
    ]
    if missing:
        lines.append("missing prerequisites:")
        lines.extend(f"  - {item}" for item in missing)
    if steps:
        lines.append("steps:")
        for step in steps:
            extra = ""
            if step.unit_summary is not None:
                extra = (f" ran={step.unit_summary.ran}"
                         f" skipped={step.unit_summary.skipped}"
                         f" failures={step.unit_summary.failures}"
                         f" errors={step.unit_summary.errors}")
            lines.append(
                f"  {step.status:<6} {step.name} "
                f"({step.duration_seconds:.2f}s){extra}")
            lines.append(f"         log: {step.log}")
    lines.append("skipped tests and step timeouts are never PASS")
    (out_dir / "summary.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run BESM-6 RTL CI checks with explicit no-skip/no-timeout PASS rules.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("Exit codes: 0 PASS, 1 FAIL, 2 prerequisite/usage, "
                "3 SKIPPED (not a pass), 4 TIMEOUT (not a pass)."))
    parser.add_argument("--mode", choices=("fast", "full"), default="fast",
                        help="fast compile+unit subset (default) or full "
                             "unittest discover (requires reports/fixtures)")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="new log/artifact directory; an existing path is "
                             "refused (default: artifacts/ci/<mode>-<utc>-<pid>)")
    parser.add_argument("--reports-root", type=Path, default=None,
                        help="directory containing reports/ and fixtures "
                             "(default: repository root or BESM6_REPORTS_ROOT)")
    parser.add_argument("--media", action="store_true",
                        help="also run the directed tests/test_besm6_media.py")
    parser.add_argument("--monsys-smoke", action="store_true",
                        help="also run a short boot-only MONSYS comparison")
    parser.add_argument("--assem-smoke", action="store_true",
                        help="also run a short examples/assem.dub MONSYS smoke")
    parser.add_argument("--smoke", action="store_true",
                        help="shorthand for --media --monsys-smoke --assem-smoke")
    parser.add_argument("--reference", type=Path, default=None,
                        help="C# reference checkout for MONSYS smokes "
                             "(default: BESM6_REFERENCE or ../besm6.net)")
    parser.add_argument("--iverilog-bin", type=Path, default=None,
                        help="directory containing iverilog.exe and vvp.exe")
    parser.add_argument("--step-timeout", type=float, default=1800.0,
                        help="per-step host timeout in seconds (default: 1800)")
    parser.add_argument("--monsys-count", type=int, default=2000,
                        help="retire boundary count for --monsys-smoke (default: 2000)")
    parser.add_argument("--monsys-max-cycles", type=int, default=20000,
                        help="RTL cycle limit for --monsys-smoke (default: 20000)")
    parser.add_argument("--assem-count", type=int, default=20000,
                        help="retire boundary count for --assem-smoke (default: 20000)")
    parser.add_argument("--assem-max-cycles", type=int, default=200000,
                        help="RTL cycle limit for --assem-smoke (default: 200000)")
    args = parser.parse_args(argv)
    if args.step_timeout <= 0:
        parser.error("--step-timeout must be positive")
    for name in ("monsys_count", "monsys_max_cycles", "assem_count",
                 "assem_max_cycles"):
        if getattr(args, name) <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    run_media = args.media or args.smoke
    run_monsys = args.monsys_smoke or args.smoke
    run_assem = args.assem_smoke or args.smoke
    reference = resolve_reference(args.reference)
    reports_root = args.reports_root
    if reports_root is None:
        env_root = os.environ.get("BESM6_REPORTS_ROOT")
        reports_root = Path(env_root) if env_root else ROOT

    try:
        out_dir = prepare_output_dir(args.out_dir or default_out_dir(args.mode))
    except OutputDirectoryError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PREREQUISITE

    started = utc_now()
    env = os.environ.copy()
    if args.iverilog_bin is not None:
        env["IVERILOG_BIN"] = str(args.iverilog_bin.resolve())

    missing: list[str] = []
    if args.mode == "full":
        missing.extend(missing_prerequisites(
            "full", reports_root, reference=reference,
            iverilog_bin=args.iverilog_bin))
    if run_media:
        missing.extend(missing_prerequisites(
            "media", reports_root, reference=reference,
            iverilog_bin=args.iverilog_bin))
    if run_monsys:
        missing.extend(missing_prerequisites(
            "monsys", reports_root, reference=reference,
            iverilog_bin=args.iverilog_bin))
    if run_assem:
        missing.extend(missing_prerequisites(
            "assem", reports_root, reference=reference,
            iverilog_bin=args.iverilog_bin))
    # Keep the list deterministic and readable.
    missing = list(dict.fromkeys(missing))

    if missing:
        status, exit_code = STATUS_PREREQUISITE, EXIT_PREREQUISITE
        write_manifest(out_dir, mode=args.mode, started=started,
                       finished=utc_now(), status=status, exit_code=exit_code,
                       missing=missing, steps=[], reference=reference)
        print(f"CI status: {status}", file=sys.stderr)
        for item in missing:
            print(f"missing prerequisite: {item}", file=sys.stderr)
        print(f"artifacts: {out_dir}", file=sys.stderr)
        return exit_code

    steps: list[StepResult] = []
    plan: list[tuple[str, list[str], bool]] = [
        ("python-compile", compile_command(), False),
        ("unittest-" + args.mode, unittest_command(args.mode), True),
        ("dub-list", dub_list_command(), False),
    ]
    if run_media:
        plan.append(("media-directed", media_command(), True))
    if run_monsys:
        plan.append((
            "monsys-smoke",
            monsys_command(out_dir, reference, count=args.monsys_count,
                           max_cycles=args.monsys_max_cycles),
            False,
        ))
    if run_assem:
        plan.append((
            "assem-smoke",
            assem_command(out_dir, reference, count=args.assem_count,
                          max_cycles=args.assem_max_cycles),
            False,
        ))

    for name, command, unittest_step in plan:
        result = run_step(name, command, out_dir, timeout=args.step_timeout,
                          env=env, unittest_step=unittest_step)
        steps.append(result)
        print(f"{result.status:<6} {result.name} "
              f"({result.duration_seconds:.2f}s) {result.log}")
        if result.exit_code != EXIT_PASS:
            # Propagate the first failure/skip/timeout immediately; later
            # long steps would only obscure the root cause.
            break

    status, exit_code = overall_status(steps)
    write_manifest(out_dir, mode=args.mode, started=started,
                   finished=utc_now(), status=status, exit_code=exit_code,
                   missing=missing, steps=steps, reference=reference)
    print(f"CI status: {status} (exit {exit_code})")
    print(f"artifacts: {out_dir}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
