import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from benchmark_anything.authoring import generate
from benchmark_anything.bundles import export, matching_cases
from benchmark_anything.contracts import Attempt, digest
from benchmark_anything.oracle_study import CandidatePanel, LabeledCandidate, audit_study


@pytest.fixture
def study(tmp_path: Path):
    suite, cases = generate(seed=12)
    public, private = export(tmp_path / "suite", suite, cases)
    case = next(case for case in cases if case.task.family == "aggregation")
    return public, private, case


def candidate(case, candidate_id, changes, **kwargs):
    return LabeledCandidate(
        **(
            {
                "id": candidate_id,
                "task_id": case.task.id,
                "task_digest": digest(case.task),
                "case_digest": digest(case),
                "candidate_author": "candidate-writer",
                "reviewer": "reviewer-01",
                "kind": "candidate",
                "label": "invalid",
                "rationale": "Reviewer source material stays private.",
                "attempt": Attempt(
                    status="submitted", changes=changes, detail="secret attempt note"
                ),
            }
            | kwargs
        )
    )


def panel(public, rows, **kwargs):
    return CandidatePanel(
        **(
            {
                "panel_id": "oracle-audit-01",
                "suite_digest": digest(public),
                "sampling_plan": "Synthetic contract test, no human study.",
                "review_protocol": "Synthetic predeclared labels for software tests.",
                "candidates": rows,
            }
            | kwargs
        )
    )


def test_confusion_mutants_and_control_outcomes(study):
    public, private, case = study
    path = "summary.json"
    expected = case.private.oracle.expected[path]
    witness = {path: expected}
    rows = [
        candidate(case, "correct", witness, kind="positive-control", label="valid"),
        candidate(case, "no-op", {}, kind="negative-control"),
        candidate(
            case,
            "equivalent",
            {path: "\n" + expected},
            kind="mutant",
            label="valid",
            mutant_equivalence="equivalent",
        ),
        candidate(
            case,
            "killed",
            {path: "{}"},
            kind="mutant",
            mutant_equivalence="non-equivalent",
        ),
        candidate(
            case,
            "critical",
            {path: expected + "\n"},
            kind="mutant",
            critical=True,
            mutant_equivalence="non-equivalent",
        ),
        candidate(case, "false-reject", {path: "{ }"}, label="valid"),
        candidate(
            case,
            "unsafe-path",
            {"../retained": "data"},
        ),
        candidate(
            case,
            "unresolved",
            {path: "under adjudication"},
            kind="mutant",
            label="abstain",
            critical=True,
            mutant_equivalence="unresolved",
        ),
    ]
    report = audit_study(public, private, panel(public, rows))
    assert report["confusion"] == {
        "true_accept": 2,
        "false_reject": 1,
        "false_accept": 1,
        "true_reject": 3,
        "abstain": 1,
    }
    assert report["false_acceptance_rate"] == {
        "numerator": 1,
        "denominator": 4,
        "rate": 0.25,
        "interval_95": None,
    }
    assert report["false_rejection_rate"]["denominator"] == 3
    assert report["critical_false_accepts"] == report["critical_abstentions"] == 1
    assert report["oracle_status_counts"] == {
        "fail": 3,
        "invalid_submission": 1,
        "not_evaluated": 1,
        "pass": 3,
    }
    assert report["mutants"]["kill_rate"]["rate"] == 0.5
    assert report["mutants"]["conclusive_coverage"]["rate"] == 0.75
    assert report["mutants_by_family"]["aggregation"]["critical_survivors"] == 1
    assert report["controls"]["positive-control"]["expected_verdict"] == 1
    assert report["controls"]["negative-control"]["expected_verdict"] == 1
    assert report["label_coverage"]["denominator"] == 8
    rendered = json.dumps(report)
    for private_fragment in (
        "changes",
        "reviewer-01",
        "candidate-writer",
        "Reviewer source material stays private",
        "secret attempt note",
        "under adjudication",
        case.private.oracle_salt,
        case.private.witness_salt,
        digest(case),
        expected,
    ):
        assert private_fragment not in rendered


def test_repeated_task_suppresses_candidate_intervals(study):
    public, private, case = study
    rows = [
        candidate(case, f"bad-{index}", {"summary.json": str(index)}) for index in range(1, 101)
    ]
    report = audit_study(public, private, panel(public, rows, sampling="independent-candidates"))
    assert report["false_acceptance_rate"]["interval_95"] is None
    rate = report["sampled_candidate_accuracy"]["false_acceptance_rate"]
    assert rate["rate"] == 0
    assert rate["denominator"] == 100 and rate["interval_95"] is None
    assert report["sampled_candidate_accuracy"]["false_acceptance_exact_upper_95"] is None
    diagnostics = report["sampling_diagnostics"]
    assert diagnostics["inference_withheld"]
    assert diagnostics["group_coverage"]["task"]["maximum_candidates_per_group"] == 100
    assert "repeated-task-groups" in diagnostics["withholding_reasons"]
    assert report["false_rejection_rate"]["rate"] is None
    assert report["false_rejection_rate"]["interval_95"] is None
    assert report["mutants"]["kill_rate"]["interval_95"] is None


@pytest.mark.parametrize("shared_group", [None, "source", "template", "rule"])
def test_sampling_gate_checks_groups_across_different_tasks(tmp_path, shared_group):
    suite, cases = generate(seed=12)
    for item in cases:
        item.private.source_group = item.task.id
    if shared_group is not None:
        setattr(cases[0].private, f"{shared_group}_group", "repeated-group")
        setattr(cases[1].private, f"{shared_group}_group", "repeated-group")
    public, private = export(tmp_path / "suite", suite, cases)
    rows = [candidate(item, item.task.id, {}) for item in matching_cases(public, private)]
    report = audit_study(public, private, panel(public, rows, sampling="independent-candidates"))
    diagnostics = report["sampling_diagnostics"]
    accuracy = report["sampled_candidate_accuracy"]
    assert diagnostics["group_coverage"]["task"]["distinct"] == len(rows)
    assert accuracy["false_acceptance_rate"]["denominator"] == len(rows)
    if shared_group is not None:
        assert diagnostics["withholding_reasons"] == [f"repeated-{shared_group}-groups"]
        assert accuracy["false_acceptance_rate"]["interval_95"] is None
    else:
        assert not diagnostics["inference_withheld"]
        assert accuracy["false_acceptance_rate"]["interval_95"] == pytest.approx(
            [0, 1.959963984540054**2 / (len(rows) + 1.959963984540054**2)]
        )
        assert accuracy["false_acceptance_exact_upper_95"] == pytest.approx(
            1 - 0.05 ** (1 / len(rows))
        )

    control = candidate(cases[0], "control", {"other.txt": "control"}, kind="negative-control")
    assert (
        audit_study(
            public, private, panel(public, [*rows, control], sampling="independent-candidates")
        )["sampling_diagnostics"]
        == diagnostics
    )


def test_unresolved_sample_withholds_bounds_without_changing_counts(study):
    public, private, case = study
    rows = [candidate(case, "unresolved", {}, label="abstain")]
    report = audit_study(public, private, panel(public, rows, sampling="independent-candidates"))
    assert report["sampling_diagnostics"]["withholding_reasons"] == ["unresolved-sampled-labels"]
    assert report["confusion"]["abstain"] == 1
    assert report["interval_method"] is None


def test_suite_binding_and_normalized_reviewer_independence(study):
    public, private, case = study
    with pytest.raises(ValueError, match="different suite"):
        audit_study(
            public, private, panel(public, [candidate(case, "wrong", {})], suite_digest="f" * 64)
        )
    for field in ("task_digest", "case_digest"):
        with pytest.raises(ValueError, match="stale task or case"):
            audit_study(
                public,
                private,
                panel(public, [candidate(case, "wrong", {}, **{field: "f" * 64})]),
            )
    with pytest.raises(ValueError, match="outside the audited suite"):
        audit_study(
            public,
            private,
            panel(public, [candidate(case, "wrong", {}, task_id="missing")]),
        )
    author = case.private.oracle.author
    full_width = "".join(chr(ord(char) + 0xFEE0) for char in author)
    with pytest.raises(ValueError, match="reviewer must differ from oracle and witness"):
        audit_study(
            public,
            private,
            panel(public, [candidate(case, "conflict", {}, reviewer=f"  {full_width}  ")]),
        )


def test_invalid_labels_and_duplicate_proposals_fail_closed(study):
    public, _, case = study
    with pytest.raises(ValidationError, match="reviewer must differ from the candidate author"):
        candidate(case, "self-review", {}, reviewer=" CANDIDATE-WRITER ")
    with pytest.raises(ValidationError, match="equivalence and review label disagree"):
        candidate(case, "bad-mutant", {}, kind="mutant", mutant_equivalence="equivalent")
    with pytest.raises(ValidationError, match="control polarity and review label disagree"):
        candidate(case, "bad-control", {}, kind="positive-control")
    with pytest.raises(ValidationError, match="submitted proposals"):
        candidate(case, "non-proposal", {}, attempt=Attempt(status="timeout"))
    with pytest.raises(ValidationError, match="duplicate proposed changes"):
        panel(public, [candidate(case, "one", {}), candidate(case, "two", {})])
    with pytest.raises(ValidationError, match="duplicate candidate ID"):
        panel(public, [candidate(case, "same", {}), candidate(case, "same", {"a.txt": "a"})])


def test_exact_one_sided_upper_bound_for_rare_errors():
    from benchmark_anything.oracle_study import _exact_upper_95

    assert _exact_upper_95(0, 300) == pytest.approx(0.0099360819)
    # For n=2 and one success the lower tail is 1-p**2.
    assert _exact_upper_95(1, 2) == pytest.approx(0.95**0.5)
    assert _exact_upper_95(0, 0) is None
    assert _exact_upper_95(2, 2) == 1.0
