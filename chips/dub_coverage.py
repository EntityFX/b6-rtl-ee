"""Static coverage audit for ``.dub`` jobs at the B-logical boundary.

The audit reads job files and performs host-side preparation (the same
``parse_dub``/``load_job_words`` path the harness uses), but it never creates a
CPU, never loads or runs a machine, and never compares output with an oracle.
Consequently ``executed`` and ``verified`` are always false/zero here.  Those
claims belong to a machine run with an external reference and must not be
inferred from a successfully prepared file.

Status precedence (per file, mutually exclusive):

``failed``
    ``parse_dub`` raised; the file could not be read as a Dubna job.
``unsupported``
    Parsed, but preparation raised ``NotImplementedError`` (a feature the
    host-side loader does not implement).
``accepted``
    Parsed, but preparation raised ``ValueError`` (for example a source
    language or Fortran subset for which no local compiler exists).
``prepared``
    ``load_job_words`` produced at least one 48-bit word.

``executed`` and ``verified`` are valid status names in the summary but are
never assigned by this module.

Blockers are a separate diagnostic: a prepared file can still carry an
``unsupported-extracode`` blocker, because preparation does not validate that
every referenced extracode has a host service.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for _path in (ROOT / "tools", ROOT / "harness", HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import besm6tape as bt  # noqa: E402
import dubna as D  # noqa: E402
from decoder import decode  # noqa: E402

SCHEMA = "besm6-dub-coverage-v1"
DEFAULT_DIR = ROOT / "dubs"
STATUSES = ("accepted", "prepared", "executed", "verified",
            "unsupported", "failed")
BLOCKERS = ("missing-compiler", "missing-os", "unsupported-extracode",
            "unknown")

# Extracodes that have an implementation in ``dubna.DubnaIO.handle``.  This is
# a host-service inventory, not the block-machine decoder support matrix.
KNOWN_EXTRACODES = frozenset({
    "*20", "*21", "*50", "*63", "*64", "*65", "*67", "*70", "*71",
    "*72", "*73", "*74", "*75", "*76",
})
# Names that the BESM-6 short/long tables actually decode as extracodes.  An
# arbitrary data word can decode to a numeric ``*NNNN`` that is not an opcode;
# filtering against this set keeps data from masquerading as an extracode.
VALID_EXTRACODES = frozenset(
    name for name in (*bt.SHORT, *bt.LONG) if name.startswith("*")
)

UNSUPPORTED_LANGUAGES = frozenset({
    "algol", "pascal", "forex", "refal", "simula",
})
OS_DIRECTIVES = frozenset({"execute", "library", "call", "overlay"})

DEVICE_BY_EXTRACODE = {
    "*50": "math",
    "*64": "printer",
    "*70": "storage",
}

UNMODELLED = (
    {
        "scope": "execution",
        "reason": ("static scan and host-side preparation only; no CPU or "
                   "machine is constructed, so executed is always 0"),
    },
    {
        "scope": "verification",
        "reason": ("no golden output or C#/external oracle is consulted, so "
                   "verified is always 0 and is never inferred from prepared"),
    },
    {
        "scope": "guest-os",
        "reason": ("guest OS images and handlers are not inspected; "
                   "missing-os is a static directive/payload heuristic"),
    },
    {
        "scope": "extracodes",
        "reason": ("extracodes are collected from assembler text and from "
                   "decoded words up to the first stop/*74; unreachable or "
                   "data-dependent codes can be missed, and *50 subfunctions "
                   "or *70 units are not decoded"),
    },
    {
        "scope": "devices",
        "reason": ("required devices are inferred from control cards, *tape "
                   "mounts and extracode names; physical assignment is not "
                   "verified"),
    },
    {
        "scope": "directory",
        "reason": ("only the requested directory is scanned; copied C# "
                   "examples are included only when that directory is passed"),
    },
)


class ScanResult(list):
    """A list of rows that remembers which directory produced it."""

    def __init__(self, rows=(), directory=None):
        super().__init__(rows)
        self.directory = Path(directory) if directory is not None else None


def _relative(path):
    """Stable POSIX reference relative to sim/ when possible."""
    if path is None:
        return None
    path = Path(path)
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def _relative_to(path, root):
    """Stable POSIX reference of one file inside a scan root."""
    path = Path(path)
    try:
        return path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return path.name


def _code_key(code):
    try:
        return int(code[1:], 8), code
    except ValueError:
        return 1 << 30, code


def _line_codes(lines):
    """Extracode names written literally in assembler lines."""
    codes = set()
    for line in lines:
        for match in re.finditer(r"\*([0-7]{2,5})(?![0-7])", line):
            code = "*" + match.group(1)
            if code in VALID_EXTRACODES:
                codes.add(code)
    return codes


def _decoded_extracodes(words):
    """Extracodes in prepared words up to the first stop or *74."""
    found = set()
    for word in words:
        halted = False
        for half in ((word >> 24) & 0xFFFFFF, word & 0xFFFFFF):
            try:
                name = decode(half).name
            except Exception:
                continue
            if name in VALID_EXTRACODES:
                found.add(name)
            if name in ("stop", "*74"):
                halted = True
                break
        if halted:
            break
    return found


def _has_payload(job):
    return bool(job.raw_words or job.assem or
                any(line.strip() for line in job.source))


def _merged_mounts(job, sibling):
    mounts = {}
    for item in (job, sibling):
        if item is None:
            continue
        for unit, name in item.tape_mounts.items():
            mounts[int(unit)] = name
    return [{"unit": unit, "name": mounts[unit]} for unit in sorted(mounts)]


def _required_devices(job, sibling, extracodes):
    devices = set()
    for code in extracodes:
        device = DEVICE_BY_EXTRACODE.get(code)
        if device:
            devices.add(device)
    for item in (job, sibling):
        if item is None:
            continue
        if item.tape_mounts:
            devices.add("tape")
        for directive, _argument in item.cards:
            if directive == "tape":
                devices.add("tape")
            elif directive == "disc":
                devices.add("disk")
            elif directive == "file":
                devices.add("file")
    return sorted(devices)


def _status(prepared, error_type):
    if prepared:
        return "prepared"
    if error_type == "NotImplementedError":
        return "unsupported"
    if error_type == "ValueError":
        return "accepted"
    return "failed"


def _blocker(job, prepared, error_type, error_text, extracodes):
    if prepared:
        unknown_codes = set(extracodes) - KNOWN_EXTRACODES
        return "unsupported-extracode" if unknown_codes else None
    if error_type is None:
        return None

    directives = {directive for directive, _argument in job.cards}
    text = (error_text or "").lower()
    if directives & (UNSUPPORTED_LANGUAGES |
                     {"fortran", "ftn", "assem", "madlen", "bemsh"}):
        return "missing-compiler"
    if ("компилятор" in text or "compiler" in text or
            "fortran" in text or "assembler" in text):
        return "missing-compiler"
    if error_type == "NotImplementedError":
        if not _has_payload(job) and directives & OS_DIRECTIVES:
            return "missing-os"
        if "исполняемого текста" in text:
            return "missing-os"
        return "missing-compiler"
    return "unknown"


def _compiled_sibling(path, load_kind):
    if not load_kind or not load_kind.startswith("compiled-sibling:"):
        return None
    sibling_path = Path(path).with_name(load_kind.split(":", 1)[1])
    try:
        return D.parse_dub(sibling_path)
    except Exception:
        return None


def _inspect(path, root):
    path = Path(path)
    row = {
        "file": _relative_to(path, root),
        "name": path.stem,
        "size": path.stat().st_size,
        "parse_status": "failed",
        "parse_error": None,
        "prepare_error": None,
        "trans_main": None,
        "load_kind": None,
        "words": 0,
        "extracodes": [],
        "required_devices": [],
        "tape_mounts": [],
        "accepted": False,
        "prepared": False,
        "executed": False,
        "verified": False,
        "local_matrix_status": "failed",
        "blocker": "unknown",
    }

    try:
        job = D.parse_dub(path)
    except Exception as error:
        row["parse_error"] = f"{type(error).__name__}: {error}"
        return row

    row.update(
        parse_status="ok",
        name=job.name.strip() or path.stem,
        trans_main=job.trans_main,
        accepted=True,
    )

    words = []
    load_kind = None
    error_type = None
    error_text = None
    try:
        words, load_kind = D.load_job_words(job, path)
        row["prepared"] = True
    except Exception as error:
        error_type = type(error).__name__
        error_text = f"{error_type}: {error}"
        row["prepare_error"] = error_text

    sibling = _compiled_sibling(path, load_kind)
    extracodes = _line_codes(job.assem)
    if sibling is not None:
        extracodes |= _line_codes(sibling.assem)
    extracodes |= _decoded_extracodes(words)

    row.update(
        load_kind=load_kind,
        words=len(words),
        extracodes=sorted(extracodes, key=_code_key),
        tape_mounts=_merged_mounts(job, sibling),
        required_devices=_required_devices(job, sibling, extracodes),
        local_matrix_status=_status(row["prepared"], error_type),
        blocker=_blocker(job, row["prepared"], error_type, error_text,
                         extracodes),
    )
    return row


def scan(directory=DEFAULT_DIR):
    """Scan every ``.dub`` below *directory* without running a machine.

    A missing directory raises :class:`FileNotFoundError`; a non-directory
    raises :class:`NotADirectoryError`.  An empty directory is a valid report
    with zero files.  A file that fails to parse becomes a ``failed`` row
    instead of aborting the whole scan.
    """
    root = Path(directory)
    if not root.exists():
        raise FileNotFoundError(f"No such directory: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")

    resolved = root.resolve()
    paths = sorted(
        (path for path in resolved.rglob("*")
         if path.is_file() and path.suffix.lower() == ".dub"),
        key=lambda path: path.relative_to(resolved).as_posix(),
    )
    return ScanResult((_inspect(path, resolved) for path in paths), resolved)


def _rows_or_default(rows):
    if rows is None:
        return scan(DEFAULT_DIR)
    return rows


def summary(rows=None):
    """Funnel counts plus mutually exclusive local-matrix status counts.

    ``accepted`` counts files that parsed successfully and therefore includes
    ``prepared`` files.  ``prepared`` counts status ``prepared``.  ``executed``
    and ``verified`` remain zero for a static scan.
    """
    rows = _rows_or_default(rows)
    status_counts = Counter(row["local_matrix_status"] for row in rows)
    blocker_counts = Counter(row["blocker"] for row in rows)
    return {
        "files": len(rows),
        "accepted": sum(1 for row in rows if row["accepted"]),
        "prepared": status_counts.get("prepared", 0),
        "executed": sum(1 for row in rows if row["executed"]),
        "verified": sum(1 for row in rows if row["verified"]),
        "unsupported": status_counts.get("unsupported", 0),
        "failed": status_counts.get("failed", 0),
        "status_counts": {status: status_counts.get(status, 0)
                          for status in STATUSES},
        "blockers": {blocker: blocker_counts.get(blocker, 0)
                     for blocker in BLOCKERS},
        "blocker_none": blocker_counts.get(None, 0),
        "static_only": True,
        "unmodelled": [dict(item) for item in UNMODELLED],
    }


def report(rows=None):
    """Deterministic JSON-ready coverage report; no timestamp or run state."""
    rows = _rows_or_default(rows)
    ordered = sorted(rows, key=lambda row: row["file"])
    directory = getattr(rows, "directory", None)
    return {
        "schema": SCHEMA,
        "directory": _relative(directory),
        "summary": summary(rows),
        "files": ordered,
        "scope": ("static parse and host-side preparation only; no CPU, "
                  "machine run, golden output or verification"),
        "unmodelled": [dict(item) for item in UNMODELLED],
    }


def export(path, rows=None):
    """Write :func:`report` as deterministic JSON, refusing to overwrite."""
    target = Path(path)
    data = report(rows)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True)
        stream.write("\n")
    return target


class DubCoverage:
    """Stateful wrapper for one scan directory (scan -> summary/report/export)."""

    def __init__(self, directory=DEFAULT_DIR):
        self.directory = Path(directory)
        self.rows = None

    def scan(self, directory=None):
        if directory is not None:
            self.directory = Path(directory)
        self.rows = scan(self.directory)
        return self.rows

    def _rows(self):
        if self.rows is None:
            self.scan()
        return self.rows

    def summary(self):
        return summary(self._rows())

    def report(self):
        return report(self._rows())

    def export(self, path):
        return export(path, self._rows())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--json", type=Path, dest="json_path",
                        help="create-only JSON report path")
    args = parser.parse_args()

    rows = scan(args.directory)
    if args.json_path is not None:
        export(args.json_path, rows)
    print(json.dumps(report(rows), ensure_ascii=False, indent=2,
                     sort_keys=True))


if __name__ == "__main__":
    main()
