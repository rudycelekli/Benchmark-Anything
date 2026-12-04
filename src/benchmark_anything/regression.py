"""Run fixed evaluator regression checks with no adapter dispatch."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from . import __version__
from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, Contract, Digest, Slug, Text, digest
from .evaluator import judge

ExpectedVerdict = Literal["pass", "fail", "invalid_submission"]


class RegressionCheck(Contract):
    id: Slug
    task_id: Slug
    expected: ExpectedVerdict
    changes: dict[str, str | None]


class _RegressionChecks(Contract):
    checks: Annotated[list[RegressionCheck], Field(min_length=1, max_length=10_000)]

    @model_validator(mode="after")
    def unique_checks(self) -> _RegressionChecks:
        if len({row.id for row in self.checks}) != len(self.checks):
            raise ValueError("regression check IDs must be unique")
        if len({(row.task_id, digest(row.changes)) for row in self.checks}) != len(self.checks):
            raise ValueError("regression proposals must be unique per task")
        return self


class RegressionPlan(_RegressionChecks):
    schema_version: Literal["evaluator-regression-plan/v1"]


class RegressionManifest(_RegressionChecks):
    schema_version: Literal["evaluator-regression/v1"]
    suite_sha256: Digest


class RegressionOutcome(Contract):
    id: Slug
    task_id: Slug
    proposal_sha256: Digest
    expected: ExpectedVerdict
    actual: ExpectedVerdict
    matched: bool


class RegressionReport(Contract):
    schema_version: Literal["evaluator-regression-report/v1"]
    package_version: Text
    suite_sha256: Digest
    manifest_sha256: Digest
    checked: Annotated[int, Field(ge=1, le=10_000)]
    matched: Annotated[int, Field(ge=0, le=10_000)]
    mismatches: Annotated[list[Slug], Field(max_length=10_000)]
    passed: bool
    outcomes: Annotated[list[RegressionOutcome], Field(min_length=1, max_length=10_000)]

    @model_validator(mode="after")
    def verify_outcomes(self) -> RegressionReport:
        if len({row.id for row in self.outcomes}) != len(self.outcomes):
            raise ValueError("regression report contains duplicate check IDs")
        if any(row.matched != (row.expected == row.actual) for row in self.outcomes):
            raise ValueError("regression outcome match disagrees with its verdict")
        mismatches = sorted(row.id for row in self.outcomes if not row.matched)
        if (
            self.checked != len(self.outcomes)
            or self.matched != self.checked - len(mismatches)
            or sorted(self.mismatches) != mismatches
            or self.passed != (not mismatches)
        ):
            raise ValueError("regression report summary disagrees with its outcomes")
        return self


def compare_regression_reports(
    baseline: RegressionReport,
    reproduction: RegressionReport,
    *,
    manifest: RegressionManifest | None = None,
) -> dict:
    """Check verdict parity and optionally verify coverage against the original manifest."""
    baseline = RegressionReport.model_validate(baseline.model_dump(mode="python"))
    reproduction = RegressionReport.model_validate(reproduction.model_dump(mode="python"))
    if (baseline.suite_sha256, baseline.manifest_sha256) != (
        reproduction.suite_sha256,
        reproduction.manifest_sha256,
    ):
        raise ValueError("regression reports belong to different suites or manifests")
    left = {row.id: row for row in baseline.outcomes}
    right = {row.id: row for row in reproduction.outcomes}
    if left.keys() != right.keys():
        raise ValueError("regression reports cover different checks")
    if manifest is not None:
        manifest = RegressionManifest.model_validate(manifest.model_dump(mode="python"))
        if (manifest.suite_sha256, digest(manifest)) != (
            baseline.suite_sha256,
            baseline.manifest_sha256,
        ):
            raise ValueError(
                "regression reports do not match the supplied manifest or suite digest"
            )
        if left.keys() != {check.id for check in manifest.checks}:
            raise ValueError("regression reports do not cover every check in the supplied manifest")
        for check in manifest.checks:
            outcome = left[check.id]
            if (outcome.task_id, outcome.proposal_sha256, outcome.expected) != (
                check.task_id,
                digest(check.changes),
                check.expected,
            ):
                raise ValueError("regression report inputs disagree with the supplied manifest")
    differences = []
    for identifier in sorted(left):
        a, b = left[identifier], right[identifier]
        if (a.task_id, a.proposal_sha256, a.expected) != (b.task_id, b.proposal_sha256, b.expected):
            raise ValueError("regression reports disagree on the frozen check inputs")
        if a.actual != b.actual:
            differences.append({"id": identifier, "baseline": a.actual, "reproduction": b.actual})
    return {
        "schema_version": "evaluator-regression-comparison/v1",
        "suite_sha256": baseline.suite_sha256,
        "manifest_sha256": baseline.manifest_sha256,
        "baseline_report_sha256": digest(baseline),
        "reproduction_report_sha256": digest(reproduction),
        "baseline_package_version": baseline.package_version,
        "reproduction_package_version": reproduction.package_version,
        "baseline_expectations_matched": baseline.matched,
        "reproduction_expectations_matched": reproduction.matched,
        "checked": len(left),
        "same_verdicts": len(left) - len(differences),
        "reproduced": not differences,
        "differences": differences,
        **({"manifest_verified": True} if manifest is not None else {}),
    }


def compare_regression_manifests(
    baseline: RegressionManifest, candidate: RegressionManifest
) -> dict:
    """Describe a frozen check revision without loading a workspace or running the evaluator."""
    baseline = RegressionManifest.model_validate(baseline.model_dump(mode="python"))
    candidate = RegressionManifest.model_validate(candidate.model_dump(mode="python"))

    def inventory(manifest: RegressionManifest) -> dict:
        return {
            check.id: {
                "task_id": check.task_id,
                "expected": check.expected,
                "proposal_sha256": digest(check.changes),
            }
            for check in manifest.checks
        }

    left, right = inventory(baseline), inventory(candidate)
    added = [{"id": key, **right[key]} for key in sorted(right.keys() - left.keys())]
    removed = [{"id": key, **left[key]} for key in sorted(left.keys() - right.keys())]
    modified = []
    shared = left.keys() & right.keys()
    for key in sorted(shared):
        fields = {
            field: {"before": value, "after": right[key][field]}
            for field, value in left[key].items()
            if value != right[key][field]
        }
        if fields:
            modified.append({"id": key, "fields": fields})
    suite_changed = baseline.suite_sha256 != candidate.suite_sha256
    return {
        "schema_version": "evaluator-regression-manifest-comparison/v1",
        "baseline_manifest_sha256": digest(baseline),
        "candidate_manifest_sha256": digest(candidate),
        "baseline_suite_sha256": baseline.suite_sha256,
        "candidate_suite_sha256": candidate.suite_sha256,
        "suite_changed": suite_changed,
        "same_checks": len(shared) - len(modified),
        "unchanged": not (suite_changed or added or removed or modified),
        "added": added,
        "removed": removed,
        "modified": modified,
    }


def freeze_regression(
    public: PublicBundle, private: PrivateBundle, plan: RegressionPlan
) -> tuple[RegressionManifest | None, dict]:
    """Bind author-supplied expectations and report mismatches before promotion."""
    plan = RegressionPlan.model_validate(plan.model_dump(mode="python"))
    manifest = RegressionManifest(
        schema_version="evaluator-regression/v1",
        suite_sha256=digest(public),
        checks=plan.checks,
    )
    report = check_regressions(public, private, manifest)
    return (manifest if report["passed"] else None), report


def check_regressions(
    public: PublicBundle, private: PrivateBundle, manifest: RegressionManifest
) -> dict:
    """Compare actual verdicts with exactly the statuses preregistered in a manifest."""
    manifest = RegressionManifest.model_validate(manifest.model_dump(mode="python"))
    if manifest.suite_sha256 != digest(public):
        raise ValueError("regression manifest belongs to a different suite")
    cases = {case.task.id: case for case in matching_cases(public, private)}
    if {row.task_id for row in manifest.checks} - cases.keys():
        raise ValueError("regression manifest contains a task outside the suite")
    rows = []
    for check in sorted(manifest.checks, key=lambda row: row.id):
        case = cases[check.task_id]
        verdict, _ = judge(
            case.task, case.private.oracle, Attempt(status="submitted", changes=check.changes)
        )
        rows.append(
            {
                "id": check.id,
                "task_id": check.task_id,
                "proposal_sha256": digest(check.changes),
                "expected": check.expected,
                "actual": verdict,
                "matched": verdict == check.expected,
            }
        )
    mismatches = [row["id"] for row in rows if not row["matched"]]
    return {
        "schema_version": "evaluator-regression-report/v1",
        "package_version": __version__,
        "suite_sha256": manifest.suite_sha256,
        "manifest_sha256": digest(manifest),
        "checked": len(rows),
        "matched": len(rows) - len(mismatches),
        "mismatches": mismatches,
        "passed": not mismatches,
        "outcomes": rows,
    }
