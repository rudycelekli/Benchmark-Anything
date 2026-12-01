"""Prepare a deterministic synthetic workflow and expected verdicts for CI."""

import argparse
from pathlib import Path

from benchmark_anything.bundles import atomic_json, load_workspace, matching_cases
from benchmark_anything.contracts import canonical, digest, strict_json
from benchmark_anything.demo import run_demo
from benchmark_anything.regression import RegressionManifest, RegressionPlan

SUITE_SHA256 = "b46c88e24362dec91cdd57dd36fdc469ba6206d6349fb7e4fc1f4b2009c9006e"


def prepare(directory: Path) -> None:
    directory.mkdir(mode=0o700, parents=True)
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
    manifest = RegressionManifest(
        schema_version="evaluator-regression/v1", suite_sha256=SUITE_SHA256, checks=plan.checks
    )
    atomic_json(directory / "plan.json", plan)
    atomic_json(directory / "manifest.json", manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    prepare(parser.parse_args().out)
