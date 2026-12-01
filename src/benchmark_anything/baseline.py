"""Run a portable evaluator baseline on the bundled synthetic pilot."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__
from .adapters import NoOp
from .authoring import generate
from .bundles import atomic_json, export
from .contracts import Attempt, PublicTask, digest
from .ledger import replay
from .reporting import summarize
from .runner import run


@dataclass(frozen=True)
class _ReferenceControl:
    changes: dict[str, dict[str, str | None]]
    id = "private-witness-control/v1"

    def propose(self, task: PublicTask) -> Attempt:
        return Attempt(status="submitted", changes=self.changes[task.id])


def _run_baseline(directory: Path) -> dict:
    suite, cases = generate(seed=42, per_family=20)
    public, private = export(directory / "workspace", suite, cases)
    reference = _ReferenceControl({case.task.id: case.private.witness.changes for case in cases})
    results = {}
    verified = True
    for label, adapter, expected in (
        ("noop", NoOp(), "fail"),
        ("reference_control", reference, "pass"),
    ):
        ledger = directory / f"{label}.sqlite"
        recorded = run(public, private, adapter, evidence=ledger)
        atomic_json(directory / f"{label}.json", recorded)
        receipt = replay(public, private, recorded, ledger)
        atomic_json(directory / f"{label}-replay.json", receipt)
        metrics = summarize(recorded)["metrics"]
        verified &= receipt["matched"] == metrics["outcomes"][expected] == len(cases)
        results[label] = {
            "adapter_id": adapter.id,
            **metrics,
            "replayed": receipt["matched"],
        }
    summary = {
        "schema_version": "offline-baseline/v1",
        "package_version": __version__,
        "suite_sha256": digest(public),
        "suite": suite.id,
        "split": "development",
        "seed": suite.seed,
        "families": suite.task_distribution,
        "tasks": len(cases),
        "results": results,
        "verified": verified,
    }
    atomic_json(directory / "baseline.json", summary)
    return summary


def run_baseline(output: Path | None = None) -> dict:
    """Generate fresh evidence in a new directory, or discard it after returning a summary."""
    if output is None:
        with TemporaryDirectory(prefix="benchmark-anything-baseline-") as work:
            return _run_baseline(Path(work))
    try:
        output.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        raise ValueError("baseline output already exists. Choose a new directory") from None
    return _run_baseline(output)
