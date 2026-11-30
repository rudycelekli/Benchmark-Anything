"""Execute and resume versioned evaluation runs."""

from __future__ import annotations

import platform
import time
from pathlib import Path

from filelock import FileLock

from . import __version__
from .adapters import Adapter
from .bundles import PrivateBundle, PublicBundle, atomic_json, matching_cases, read_json
from .contracts import Attempt, Result, Run, Split, digest
from .evaluator import audit, judge


def run(
    public: PublicBundle,
    private: PrivateBundle,
    adapter: Adapter,
    *,
    split: Split = "development",
    checkpoint: Path | None = None,
) -> Run:
    cases = [case for case in matching_cases(public, private) if case.task.split == split]
    if not cases:
        raise ValueError(f"no tasks in {split} split")
    for case in cases:
        if not audit(case)["passed"]:
            raise ValueError(f"{case.task.id}: evaluator controls failed")
        if split == "protected":
            authors = {
                author.strip().casefold()
                for author in (case.private.oracle.author, case.private.witness.author)
            }
            if not any(
                review.task_id == case.task.id
                and review.reviewer.strip().casefold() not in authors
                and all(
                    (
                        review.clarity,
                        review.realism,
                        review.solvability,
                        review.alignment,
                        review.witness_verified,
                    )
                )
                for review in private.reviews
            ):
                raise ValueError(f"{case.task.id}: independent review required for protected run")

    current = Run(
        suite_id=public.suite.id,
        suite_version=public.suite.version,
        suite_digest=digest(public),
        split=split,
        seed=public.suite.seed,
        adapter_id=adapter.id,
        package_version=__version__,
        environment={
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "oracle": public.suite.oracle_version,
        },
        results=[],
        budgets={case.task.id: case.task.limits for case in cases},
    )

    def execute() -> Run:
        migrated = False
        if checkpoint and checkpoint.exists():
            prior = Run.model_validate(read_json(checkpoint))
            if not prior.budgets and prior.suite_digest == current.suite_digest:
                prior.budgets = current.budgets
                migrated = True
            if prior.model_dump(exclude={"results"}) != current.model_dump(exclude={"results"}):
                raise ValueError("checkpoint protocol does not match this run")
            indexed = {case.task.id: case.task for case in cases}
            for result in prior.results:
                task = indexed.get(result.task_id)
                if task is None or (task.family, task.domain) != (result.family, result.domain):
                    raise ValueError("checkpoint contains unknown or inconsistent tasks")
            current.results.extend(prior.results)
        completed = {result.task_id for result in current.results}
        for case in cases:
            task = case.task
            if task.id in completed:
                continue
            start = time.monotonic()
            try:
                attempt = adapter.propose(task.model_copy(deep=True))
                if not isinstance(attempt, Attempt):
                    raise TypeError("adapter returned an invalid response")
            except Exception as error:  # noqa: BLE001 -- adapter boundary
                attempt = Attempt(status="infrastructure_error", detail=type(error).__name__)
            elapsed = time.monotonic() - start
            status, detail = judge(task, case.private.oracle, attempt)
            current.results.append(
                Result(
                    task_id=task.id,
                    family=task.family,
                    domain=task.domain,
                    status=status,
                    seconds=elapsed,
                    input_tokens=attempt.input_tokens,
                    output_tokens=attempt.output_tokens,
                    model=attempt.model,
                    detail=detail,
                    evidence_hash=digest([digest(task), digest(attempt), status]),
                )
            )
            if checkpoint:
                atomic_json(checkpoint, current)
        if checkpoint and migrated and len(completed) == len(cases):
            atomic_json(checkpoint, current)
        return current

    if checkpoint is None:
        return execute()
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(checkpoint) + ".lock", timeout=0):
        return execute()
