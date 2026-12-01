import json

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
