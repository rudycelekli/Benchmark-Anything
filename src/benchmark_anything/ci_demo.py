"""Create a portable synthetic evaluator CI example from the wheel."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from .bundles import atomic_json, load_workspace, matching_cases
from .contracts import canonical, digest, strict_json
from .demo import run_demo
from .regression import RegressionPlan, freeze_regression

SUITE_SHA256 = "b46c88e24362dec91cdd57dd36fdc469ba6206d6349fb7e4fc1f4b2009c9006e"


def prepare_ci_fixture(directory: Path) -> dict:
    """Write an audited workspace and a plan with hand-authored expected fixture outcomes."""
    try:
        directory.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        raise ValueError("CI demo output already exists. Choose a new directory") from None
    workspace = directory / "workspace"
    run_demo(workspace)
    public, private = load_workspace(workspace)
    if digest(public) != SUITE_SHA256:
        raise ValueError("the bundled CI fixture changed. Review the suite and its pinned verdicts")
    (case,) = matching_cases(public, private)
    witness = case.private.witness.changes
    reference = witness["actions.json"]
    assert isinstance(reference, str)
    inspect, update = strict_json(reference)["actions"]

    def actions(*items):
        return {"actions.json": canonical({"actions": items}).decode()}

    expected = [
        ("expected-sequence", "pass", witness),
        ("equivalent-layout", "pass", {"actions.json": f"\n {reference}\r\n"}),
        ("reversed-action-order", "fail", actions(update, inspect)),
        ("duplicate-update", "fail", actions(inspect, update, update)),
        ("empty-submission", "fail", {}),
        ("invalid-action-document", "invalid_submission", {"actions.json": "{"}),
    ]
    plan = RegressionPlan.model_validate(
        {
            "schema_version": "evaluator-regression-plan/v1",
            "checks": [
                {"id": identifier, "task_id": case.task.id, "expected": verdict, "changes": changes}
                for identifier, verdict, changes in expected
            ],
        }
    )
    atomic_json(directory / "plan.json", plan)
    manifest, report = freeze_regression(public, private, plan)
    if manifest is not None:
        atomic_json(directory / "manifest.json", manifest)
    return report


def run_ci_demo(output: Path | None = None) -> dict:
    if output is None:
        with TemporaryDirectory(prefix="benchmark-ci-demo-") as temporary:
            return prepare_ci_fixture(Path(temporary) / "fixture")
    report = prepare_ci_fixture(output)
    atomic_json(output / "report.json", report)
    return report
