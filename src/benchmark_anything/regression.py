"""Run fixed evaluator regression checks with no adapter dispatch."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from . import __version__
from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, Contract, Digest, Slug, digest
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
