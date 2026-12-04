import json
from copy import deepcopy

import pytest

from benchmark_anything import regression
from benchmark_anything.bundles import atomic_json, load_workspace
from benchmark_anything.cli import main
from benchmark_anything.contracts import digest
from benchmark_anything.demo import run_demo
from benchmark_anything.regression import RegressionManifest


@pytest.fixture
def frozen(tmp_path):
    workspace = tmp_path / "workspace"
    assert run_demo(workspace)["verified"]
    public, private = load_workspace(workspace)
    (task,) = public.tasks
    (record,) = private.tasks
    manifest = RegressionManifest.model_validate(
        {
            "schema_version": "evaluator-regression/v1",
            "suite_sha256": digest(public),
            "checks": [
                {
                    "id": "accepted",
                    "task_id": task.id,
                    "expected": "pass",
                    "changes": record.witness.changes,
                },
                {"id": "failed", "task_id": task.id, "expected": "fail", "changes": {}},
                {
                    "id": "malformed",
                    "task_id": task.id,
                    "expected": "invalid_submission",
                    "changes": {"actions.json": "{"},
                },
            ],
        }
    )
    return workspace, public, private, manifest


def test_regression_ci_fails_on_verdict_drift_and_returns_all_outcomes(frozen, tmp_path, capsys):
    workspace, _, _, manifest = frozen
    path = tmp_path / "manifest.json"
    args = ["check-regression", str(workspace), "--manifest", str(path)]
    atomic_json(path, manifest)
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["matched"] == result["checked"] == 3
    assert result["manifest_sha256"] == digest(manifest)
    manifest.checks[-1].expected = "fail"
    atomic_json(path, manifest)
    assert main(args) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["mismatches"] == ["malformed"]
    assert result["checked"] == 3 and result["matched"] == 2
    assert result["outcomes"][-1]["actual"] == "invalid_submission"
    assert all("changes" not in row for row in result["outcomes"])


def test_compare_frozen_reports_distinguishes_reproduction_from_correctness(
    frozen, tmp_path, capsys
):
    _, public, private, manifest = frozen
    manifest.checks[-1].expected = "fail"
    report = regression.check_regressions(public, private, manifest)
    baseline = tmp_path / "baseline.json"
    reproduced = tmp_path / "reproduced.json"
    atomic_json(baseline, report)
    atomic_json(reproduced, {**report, "outcomes": list(reversed(report["outcomes"]))})
    args = ["compare-regression-reports", str(baseline), str(reproduced)]
    assert main(args) == 0
    comparison = json.loads(capsys.readouterr().out)
    assert comparison["reproduced"] and comparison["same_verdicts"] == 3
    assert comparison["reproduction_expectations_matched"] == 2

    updated = deepcopy(report)
    updated["outcomes"][-1].update(actual="fail", matched=True)
    updated.update(passed=True, matched=3, mismatches=[])
    atomic_json(reproduced, updated)
    assert main(args) == 1
    comparison = json.loads(capsys.readouterr().out)
    assert comparison["differences"] == [
        {"id": "malformed", "baseline": "invalid_submission", "reproduction": "fail"}
    ]
    assert comparison["same_verdicts"] == 2


@pytest.mark.parametrize("mutation", ["manifest", "proposal", "denominator", "coverage"])
def test_report_comparison_rejects_incompatible_or_inconsistent_inputs(frozen, tmp_path, mutation):
    _, public, private, manifest = frozen
    report = regression.check_regressions(public, private, manifest)
    changed = deepcopy(report)
    if mutation == "manifest":
        changed["manifest_sha256"] = "0" * 64
    elif mutation == "proposal":
        changed["outcomes"][-1]["proposal_sha256"] = "0" * 64
    elif mutation == "denominator":
        changed["matched"] -= 1
    else:
        changed["outcomes"].pop()
        changed.update(checked=2, matched=2)
    baseline = tmp_path / "baseline.json"
    reproduction = tmp_path / "reproduction.json"
    atomic_json(baseline, report)
    atomic_json(reproduction, changed)
    assert main(["compare-regression-reports", str(baseline), str(reproduction)]) == 2


def test_manifest_comparison_rejects_consistent_but_incomplete_or_changed_reports(
    frozen, tmp_path, capsys
):
    _, public, private, manifest = frozen
    report = regression.check_regressions(public, private, manifest)
    baseline, reproduction, manifest_file = (
        tmp_path / name for name in ("baseline.json", "reproduction.json", "frozen.json")
    )
    atomic_json(manifest_file, manifest)
    atomic_json(baseline, report)
    atomic_json(reproduction, report)
    args = ["compare-regression-reports", str(baseline), str(reproduction)]
    verified = [*args, "--manifest", str(manifest_file)]
    assert main(verified) == 0
    assert json.loads(capsys.readouterr().out)["manifest_verified"] is True

    incomplete = {**report, "outcomes": report["outcomes"][:-1], "checked": 2, "matched": 2}
    changed = deepcopy(report)
    changed["outcomes"][-1]["proposal_sha256"] = "0" * 64
    stale = {**report, "manifest_sha256": "0" * 64}
    for modified, error in [
        (incomplete, "do not cover every check"),
        (changed, "inputs disagree"),
        (stale, "do not match the supplied manifest"),
    ]:
        atomic_json(baseline, modified)
        atomic_json(reproduction, modified)
        assert main(args) == 0
        assert "manifest_verified" not in json.loads(capsys.readouterr().out)
        assert main(verified) == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        assert error in captured.err


def test_manifest_diff_reports_suite_and_check_changes_without_proposals(frozen, tmp_path, capsys):
    _, _, _, manifest = frozen
    old, new = (tmp_path / name for name in ("old.json", "new.json"))
    atomic_json(old, manifest)
    args = ["compare-regression-manifests", str(old), str(new), "--fail-on-change"]

    candidate = manifest.model_copy(deep=True)
    candidate.checks.reverse()
    atomic_json(new, candidate)
    assert main(args) == 0
    reordered = json.loads(capsys.readouterr().out)
    assert reordered["unchanged"] and reordered["same_checks"] == 3
    assert reordered["baseline_manifest_sha256"] != reordered["candidate_manifest_sha256"]

    candidate.suite_sha256 = "0" * 64
    atomic_json(new, candidate)
    assert main(args) == 1
    suite_only = json.loads(capsys.readouterr().out)
    assert suite_only["suite_changed"] and suite_only["same_checks"] == 3

    candidate.checks[0].id = "replacement"
    changed = candidate.checks[-1]
    changed.task_id = "another-task"
    changed.expected = "fail"
    changed.changes = {"actions.json": "private-proposal-content"}
    atomic_json(new, candidate)
    assert main(args) == 1
    output = capsys.readouterr().out
    assert "private-proposal-content" not in output
    result = json.loads(output)
    assert [check["id"] for check in result["added"]] == ["replacement"]
    assert [check["id"] for check in result["removed"]] == ["malformed"]
    assert result["modified"] == [
        {
            "id": "accepted",
            "fields": {
                "task_id": {"before": manifest.checks[0].task_id, "after": "another-task"},
                "expected": {"before": "pass", "after": "fail"},
                "proposal_sha256": {
                    "before": digest(manifest.checks[0].changes),
                    "after": digest(changed.changes),
                },
            },
        }
    ]
    assert result["same_checks"] == 1
    assert main(args[:-1]) == 0
    assert json.loads(capsys.readouterr().out) == result


@pytest.mark.parametrize("change", ["stale-suite", "unknown-task", "duplicate-proposal"])
def test_bad_manifests_are_rejected_before_scoring(frozen, monkeypatch, change):
    _, public, private, manifest = frozen
    if change == "stale-suite":
        manifest.suite_sha256 = "0" * 64
    elif change == "unknown-task":
        manifest.checks[-1].task_id = "unknown"
    else:
        manifest.checks[-1].changes = {}

    def unexpected_judge(*args, **kwargs):
        pytest.fail("invalid manifests must be rejected before scoring")

    monkeypatch.setattr(regression, "judge", unexpected_judge)
    with pytest.raises(ValueError):
        regression.check_regressions(public, private, manifest)


def test_freeze_writes_a_matching_manifest_and_refuses_to_overwrite(frozen, tmp_path, capsys):
    from benchmark_anything.bundles import read_json

    workspace, _, _, manifest = frozen
    plan = tmp_path / "plan.json"
    out = tmp_path / "evidence" / "manifest.json"
    atomic_json(
        plan,
        {
            "schema_version": "evaluator-regression-plan/v1",
            "checks": manifest.model_dump()["checks"],
        },
    )
    args = ["freeze-regression", str(workspace), "--plan", str(plan), "--out", str(out)]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["manifest_written"] is True
    assert result["manifest_sha256"] == digest(manifest)
    assert RegressionManifest.model_validate(read_json(out)) == manifest
    assert main(args) == 2
    assert "destination exists" in capsys.readouterr().err
    assert digest(read_json(out)) == digest(manifest)


def test_freeze_never_promotes_a_disagreed_expectation(frozen, tmp_path, capsys):
    workspace, public, private, manifest = frozen
    manifest.checks[0].expected = "fail"
    plan = regression.RegressionPlan(
        schema_version="evaluator-regression-plan/v1", checks=manifest.checks
    )
    refused, report = regression.freeze_regression(public, private, plan)
    assert refused is None and report["mismatches"] == ["accepted"]
    path = tmp_path / "plan.json"
    atomic_json(path, plan)
    out = tmp_path / "manifest.json"
    assert main(["freeze-regression", str(workspace), "--plan", str(path), "--out", str(out)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["manifest_written"] is False
    assert result["mismatches"] == ["accepted"]
    assert not out.exists()


def test_ci_demo_exports_reusable_fixture_and_does_not_overwrite(tmp_path, capsys):
    from benchmark_anything.bundles import read_json

    destination = tmp_path / "ci-demo"
    assert main(["ci-demo", "--out", str(destination)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["matched"] == report["checked"] == 6
    assert read_json(destination / "report.json") == report
    assert read_json(destination / "plan.json")["schema_version"] == "evaluator-regression-plan/v1"
    assert (
        main(
            [
                "check-regression",
                str(destination / "workspace"),
                "--manifest",
                str(destination / "manifest.json"),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == report
    assert main(["ci-demo", "--out", str(destination)]) == 2
    assert "already exists" in capsys.readouterr().err
    assert read_json(destination / "report.json") == report
