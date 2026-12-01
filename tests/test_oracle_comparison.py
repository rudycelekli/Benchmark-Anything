import json
from pathlib import Path

import pytest

from benchmark_anything.artifact_checks import TextContains
from benchmark_anything.artifact_workflow import ArtifactScenario, build_artifact_case
from benchmark_anything.authoring import suite_for
from benchmark_anything.blind_review import BlindReviewLabels, BlindReviewPlan, make_review_packet
from benchmark_anything.bundles import atomic_json, export, read_json
from benchmark_anything.cli import main
from benchmark_anything.contracts import digest
from benchmark_anything.oracle_comparison import compare_oracles

EXAMPLE = Path(__file__).parents[1] / "examples" / "artifact-delivery.json"


@pytest.fixture
def comparison(tmp_path):
    scenario = ArtifactScenario.model_validate(read_json(EXAMPLE))
    key = b"comparison-fixture-key".ljust(32, b"!")
    baseline_case = build_artifact_case(scenario, author_key=key)
    rule = TextContains(kind="text-contains", path="handoff.md", needle="reviewed samples")
    oracle = scenario.oracle.model_copy(update={"rules": [*scenario.oracle.rules, rule]})
    revised = scenario.model_copy(update={"oracle": oracle})
    challenger_case = build_artifact_case(revised, author_key=key)
    baseline_path, challenger_path = tmp_path / "baseline", tmp_path / "challenger"
    suite = suite_for([baseline_case], seed=42, suite_id="paired-test")
    baseline = export(baseline_path, suite, [baseline_case])
    challenger = export(challenger_path, suite, [challenger_case])
    reference = baseline_case.private.witness.changes
    changes = {
        "reference": reference,
        "incomplete": {**reference, "handoff.md": "Ready for review"},
        "alternative": {**reference, "handoff.md": "Ready for review. The sample check is done."},
        "disputed": {**reference, "handoff.md": "Ready for review. Check it."},
    }
    plan = BlindReviewPlan.model_validate(
        {
            "schema_version": "blind-review-plan/v1",
            "panel_id": "paired-test",
            "suite_digest": digest(baseline[0]),
            "blinding_key": "a" * 64,
            "sampling_plan": "Curated controls for the synthetic comparison.",
            "review_protocol": "Fixture labels from authors.",
            "proposals": [
                {
                    "id": name,
                    "task_id": baseline_case.task.id,
                    "candidate_author": "fixture-author",
                    "changes": proposal,
                }
                for name, proposal in changes.items()
            ],
        }
    )
    packet = make_review_packet(*baseline, plan)
    labels = {}
    unresolved = None
    for identifier, row in packet["candidates"].items():
        name = next(name for name, proposal in changes.items() if row["changes"] == proposal)
        labels[identifier] = {
            "label": "invalid" if name == "incomplete" else "valid",
            "rationale": "Synthetic fixture judgment.",
        }
        if name == "disputed":
            unresolved = identifier
    first = BlindReviewLabels.model_validate(
        {
            "schema_version": "blind-review-labels/v1",
            "packet_sha256": packet["packet_sha256"],
            "reviewer": "reviewer-a",
            "labels": labels,
        }
    )
    second = first.model_copy(deep=True, update={"reviewer": "reviewer-b"})
    second.labels[unresolved].label = "abstain"
    return baseline, challenger, plan, first, second, baseline_path, challenger_path, revised


def test_comparison_counts_fixed_and_regressed_pairs_and_preserves_abstentions(comparison):
    baseline, challenger, plan, first, second, *_ = comparison
    result = compare_oracles(baseline, challenger, plan, first, second)
    assert result["suite_sha256"]["baseline"] != result["suite_sha256"]["challenger"]
    assert result["scored_pairs"] == 3
    assert result["transitions"] == {
        "both_correct": 1,
        "same_error": 0,
        "fixed": 1,
        "regression": 1,
        "abstain": 1,
    }
    assert result["baseline"]["false_accept"] == result["challenger"]["false_reject"] == 1
    outcomes = {row["id"]: row for row in result["outcomes"]}
    assert outcomes["incomplete"]["challenger"]["comparison"] == "true_reject"
    assert outcomes["alternative"]["challenger"]["comparison"] == "false_reject"
    assert outcomes["disputed"]["baseline"]["status"] is None
    assert outcomes["disputed"]["challenger"]["status"] is None


def test_comparison_refuses_changed_prompt_or_challenger_author_conflict(comparison, tmp_path):
    baseline, _, plan, first, second, *_, revised = comparison
    for index, (scenario, message) in enumerate(
        (
            (revised.model_copy(update={"objective": "Changed prompt."}), "public task changed"),
            (
                revised.model_copy(
                    update={"oracle": revised.oracle.model_copy(update={"author": first.reviewer})}
                ),
                "authored the challenger",
            ),
        )
    ):
        case = build_artifact_case(scenario, author_key=b"changed-fixture-key".ljust(32, b"!"))
        suite = suite_for([case], seed=42, suite_id="paired-test")
        challenger = export(tmp_path / f"changed-{index}", suite, [case])
        with pytest.raises(ValueError, match=message):
            compare_oracles(baseline, challenger, plan, first, second)


def test_compare_oracles_cli(comparison, tmp_path, capsys):
    baseline, challenger, plan, first, second, baseline_path, challenger_path, _ = comparison
    for name, model in (("plan", plan), ("first", first), ("second", second)):
        atomic_json(tmp_path / f"{name}.json", model)
    args = [
        "compare-oracles",
        str(baseline_path),
        str(challenger_path),
        "--plan",
        str(tmp_path / "plan.json"),
        "--labels",
        str(tmp_path / "first.json"),
        str(tmp_path / "second.json"),
    ]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == compare_oracles(
        baseline, challenger, plan, first, second
    )
