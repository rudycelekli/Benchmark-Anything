"""Compose frozen suites from authored workspaces and append reviewer records."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from .bundles import export, load_workspace, matching_cases
from .contracts import BenchmarkCase, PublicTask, Review, Split, Suite, digest


def compose(
    sources: Iterable[Path],
    destination: Path,
    suite: Suite,
    assignments: dict[str, Split] | None = None,
) -> str:
    cases: list[BenchmarkCase] = []
    reviews: list[Review] = []
    for source in sources:
        public, private = load_workspace(source)
        cases.extend(matching_cases(public, private))
        reviews.extend(private.reviews)
    if not cases:
        raise ValueError("compose requires at least one task")
    task_ids = {case.task.id for case in cases}
    if len(task_ids) != len(cases):
        raise ValueError("source workspaces contain duplicate task IDs")
    if assignments is not None:
        if task_ids != assignments.keys():
            raise ValueError("split assignments must cover every composed task exactly once")
        reassigned = []
        for case in cases:
            split = assignments[case.task.id]
            if case.task.split == "protected" and split != "protected":
                raise ValueError("a protected task cannot move to a shareable split")
            if split != "development" and case.private.source_group == "synthetic-pilot":
                raise ValueError("public synthetic pilot tasks must stay in development")
            task = PublicTask.model_validate({**case.task.model_dump(), "split": split})
            reassigned.append(BenchmarkCase(task=task, private=case.private))
        cases = reassigned
    # A split assignment changes task identity. Earlier reviews remain with the source workspaces.
    approved_digests = {case.task.id: digest(case.task) for case in cases}
    current_reviews = [
        review for review in reviews if approved_digests[review.task_id] == review.task_digest
    ]
    public, _ = export(destination, suite, cases, current_reviews)
    return digest(public)


def append_reviews(source: Path, destination: Path, reviews: list[Review]) -> str:
    """Create a new evaluator workspace at the same suite digest."""
    if not reviews:
        raise ValueError("provide at least one review")
    public, private = load_workspace(source)
    cases = matching_cases(public, private)
    updated, _ = export(destination, public.suite, cases, [*private.reviews, *reviews])
    return digest(updated)
