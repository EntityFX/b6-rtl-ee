"""One machine front door for .dub jobs on the current functional core.

This is a functional machine with explicit hosted Dubna services, not the
chip-level prototype and not a booted guest OS. Loading a job file is separated
from preparing words for the CPU and from execution: none of those states is
allowed to masquerade as another in reports.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "chips"))
sys.path.insert(0, str(HERE))

import dubna as D  # noqa: E402


@dataclass
class LoadedJob:
    path: Path
    job: D.DubJob
    source_sha256: str
    words: list[int] = field(default_factory=list)
    load_kind: str | None = None
    error: str | None = None

    @property
    def accepted(self) -> bool:
        return self.job is not None

    @property
    def prepared(self) -> bool:
        return self.error is None and bool(self.words)


class Besm6Machine:
    """Machine-scoped job intake; each run gets fresh CPU/memory/IO state."""

    def __init__(self):
        self.jobs: dict[Path, LoadedJob] = {}
        self.last_result: D.DubRunResult | None = None

    def accept(self, path: str | Path) -> LoadedJob:
        path = Path(path).resolve()
        if path in self.jobs:
            return self.jobs[path]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        job = D.parse_dub(path)
        loaded = LoadedJob(path, job, digest)
        try:
            loaded.words, loaded.load_kind = D.load_job_words(job, path)
        except Exception as error:
            loaded.error = f"{type(error).__name__}: {error}"
        self.jobs[path] = loaded
        return loaded

    def accept_all(self, paths) -> list[LoadedJob]:
        files = []
        for root in paths:
            root = Path(root)
            if root.is_file() and root.suffix.lower() == ".dub":
                files.append(root)
            elif root.is_dir():
                files.extend(root.rglob("*.dub"))
        return [self.accept(path) for path in sorted(set(files))]

    def run(self, job: LoadedJob, max_halves: int = 200_000) -> D.DubRunResult:
        if not job.prepared:
            raise ValueError(f"Job is not prepared: {job.path.name}: {job.error}")
        result = D.run_dub(job.path, max_halves=max_halves)
        if not result.halted:
            raise TimeoutError(f"Job reached half-word limit: {job.path.name}")
        self.last_result = result
        return result

    def inventory(self):
        accepted = sum(1 for job in self.jobs.values() if job.accepted)
        prepared = sum(1 for job in self.jobs.values() if job.prepared)
        return {
            "accepted": accepted,
            "prepared": prepared,
            "not_prepared": accepted - prepared,
            "load_kinds": self._count(job.load_kind or "not-prepared" for job in self.jobs.values()),
            "errors": self._count(job.error.split(":", 1)[0] for job in self.jobs.values() if job.error),
        }

    @staticmethod
    def _count(values):
        result = {}
        for value in values:
            result[value] = result.get(value, 0) + 1
        return dict(sorted(result.items()))
