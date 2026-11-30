"""Execute and resume versioned evaluation runs."""

from __future__ import annotations

import platform
import time
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path

from . import __version__
from .adapters import Adapter
from .bundles import PrivateBundle, PublicBundle, atomic_json, matching_cases, read_json
from .contracts import Attempt, BenchmarkCase, Review, Run, Split, digest
from .evaluator import audit
from .ledger import EvidenceLedger, Observation, grade
from .locking import exclusive_sidecar


def run(
    public: PublicBundle,
    private: PrivateBundle,
    adapter: Adapter,
    *,
    split: Split = "development",
    checkpoint: Path | None = None,
    evidence: Path | None = None,
    replicate: str = "primary",
) -> Run:
    cases = [case for case in matching_cases(public, private) if case.task.split == split]
    if not cases:
        raise ValueError(f"no tasks in {split} split")
    reviews: dict[str, list[Review]] = defaultdict(list)
    for review in private.reviews:
        reviews[review.task_id].append(review)
    for case in cases:
        if not audit(case)["passed"]:
            raise ValueError(f"{case.task.id}: evaluator controls failed")
        if split == "protected":
            task_reviews = reviews[case.task.id]
            if not task_reviews:
                raise ValueError(f"{case.task.id}: independent review required for protected run")
            if any(
                not all(
                    (
                        review.clarity,
                        review.realism,
                        review.solvability,
                        review.alignment,
                        review.witness_verified,
                    )
                )
                for review in task_reviews
            ):
                raise ValueError(f"{case.task.id}: unresolved negative review blocks protected run")

    current = Run(
        suite_id=public.suite.id,
        suite_version=public.suite.version,
        suite_digest=digest(public),
        split=split,
        seed=public.suite.seed,
        adapter_id=adapter.id,
        replicate=replicate,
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

    indexed = {case.task.id: case for case in cases}

    def execute(ledger: EvidenceLedger | None) -> Run:
        migrated = False
        if checkpoint and checkpoint.exists():
            prior = Run.model_validate(read_json(checkpoint))
            if not prior.budgets and prior.suite_digest == current.suite_digest:
                prior.budgets = current.budgets
                migrated = True
            if prior.model_dump(exclude={"results"}) != current.model_dump(exclude={"results"}):
                raise ValueError("checkpoint protocol does not match this run")
            for result in prior.results:
                case = indexed.get(result.task_id)
                if case is None or (case.task.family, case.task.domain) != (
                    result.family,
                    result.domain,
                ):
                    raise ValueError("checkpoint contains unknown or inconsistent tasks")
                if ledger:
                    observation = ledger.get(result.task_id)
                    if observation is None or grade(case, observation) != result:
                        raise ValueError(f"{result.task_id}: checkpoint and evidence disagree")
            current.results.extend(prior.results)
        if ledger and ledger.task_ids() - indexed.keys():
            raise ValueError("evidence ledger contains tasks outside this run")
        completed = {result.task_id for result in current.results}
        for case in cases:
            task_id = case.task.id
            if task_id in completed:
                continue
            observation = ledger.get(task_id) if ledger else None
            if observation is None:
                observation = _observe(adapter, case)
                if ledger:
                    ledger.record(task_id, observation)
            current.results.append(grade(case, observation))
            if checkpoint:
                atomic_json(checkpoint, current)
        if checkpoint and migrated and len(completed) == len(cases):
            atomic_json(checkpoint, current)
        return current

    resources = [path.resolve() for path in (evidence, checkpoint) if path is not None]
    if len(resources) != len(set(resources)):
        raise ValueError("checkpoint and evidence require separate paths")
    if len(resources) == 2 and any(Path(str(path) + ".lock") in resources for path in resources):
        raise ValueError("checkpoint and evidence overlap a lock file")
    with ExitStack() as stack:
        for path in sorted(resources):
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            stack.enter_context(exclusive_sidecar(Path(str(path) + ".lock")))
        ledger = stack.enter_context(EvidenceLedger.open(evidence, current)) if evidence else None
        return execute(ledger)


def _observe(adapter: Adapter, case: BenchmarkCase) -> Observation:
    task = case.task
    start = time.monotonic()
    try:
        attempt = adapter.propose(task.model_copy(deep=True))
        if not isinstance(attempt, Attempt):
            raise TypeError("adapter returned an invalid response")
        attempt = Attempt.model_validate(attempt.model_dump())
    except Exception as error:  # noqa: BLE001 -- adapter boundary
        attempt = Attempt(status="infrastructure_error", detail=type(error).__name__)
    elapsed = time.monotonic() - start
    return Observation(task_digest=digest(task), seconds=elapsed, attempt=attempt)
