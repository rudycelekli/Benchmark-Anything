"""Reproduce a known scoring gap on the public synthetic artifact example."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark_anything.artifact_checks import TextContains
from benchmark_anything.artifact_workflow import ArtifactScenario, build_artifact_case
from benchmark_anything.authoring import suite_for
from benchmark_anything.blind_review import (
    BlindAdjudication,
    BlindReviewLabels,
    BlindReviewPlan,
    audit_blind_panel,
    audit_blind_review,
    make_review_packet,
)
from benchmark_anything.bundles import export, read_json
from benchmark_anything.contracts import canonical, digest
from benchmark_anything.oracle_comparison import (
    OracleComparisonCriteria,
    compare_oracles,
    register_oracle_comparison,
)

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "artifact-delivery.json"


def demo(*, panel: bool = False, comparison: bool = False, registered: bool = False) -> dict:
    scenario = ArtifactScenario.model_validate(read_json(EXAMPLE))
    case = build_artifact_case(scenario, author_key=b"public-blind-review-demo-key-v1!")
    suite = suite_for([case], seed=0, suite_id="blind-review-demo")
    alternative = {
        "report.json": '{"status":"ready","sample_count":4}',
        "handoff.md": "Ready for review. The report summarizes the reviewed samples.",
    }
    proposals = {
        "full-handoff": alternative,
        "phrase-only": {**alternative, "handoff.md": "Ready for review"},
        "outside-range": {
            **alternative,
            "report.json": '{"status":"ready","sample_count":5}',
        },
    }
    fixture_labels = {
        digest(alternative): ("valid", "Includes the required phrase and a handoff."),
        digest(proposals["phrase-only"]): ("invalid", "The required brief handoff is missing."),
        digest(proposals["outside-range"]): ("invalid", "The count exceeds the allowed range."),
    }
    with TemporaryDirectory() as work:
        public, private = export(Path(work) / "workspace", suite, [case])
        plan = BlindReviewPlan.model_validate(
            {
                "schema_version": "blind-review-plan/v1",
                "panel_id": "artifact-review-example",
                "suite_digest": digest(public),
                "blinding_key": digest("public-review-fixture-key"),
                "sampling_plan": "Three authored examples. Descriptive fixture only.",
                "review_protocol": "Synthetic labels declared from the visible task objective.",
                "proposals": [
                    {
                        "id": identifier,
                        "task_id": case.task.id,
                        "candidate_author": "fixture-proposal-author",
                        "changes": changes,
                    }
                    for identifier, changes in proposals.items()
                ],
            }
        )
        registration = None
        if comparison or registered:
            extra_rule = TextContains(
                kind="text-contains", path="handoff.md", needle="records the reviewed samples"
            )
            oracle = scenario.oracle.model_copy(
                update={"rules": [*scenario.oracle.rules, extra_rule]}
            )
            revised = build_artifact_case(
                scenario.model_copy(update={"oracle": oracle}),
                author_key=b"public-blind-review-demo-key-v1!",
            )
            challenger = export(Path(work) / "challenger", suite, [revised])
            if registered:
                registration = register_oracle_comparison(
                    (public, private), challenger, plan, OracleComparisonCriteria()
                )
        packet = make_review_packet(public, private, plan)
        labels = {}
        for identifier, entry in packet["candidates"].items():
            label, rationale = fixture_labels[digest(entry["changes"])]
            labels[identifier] = {"label": label, "rationale": rationale}
        decisions = BlindReviewLabels.model_validate(
            {
                "schema_version": "blind-review-labels/v1",
                "packet_sha256": packet["packet_sha256"],
                "reviewer": "synthetic-review-labels",
                "labels": labels,
            }
        )
        if panel or comparison or registered:
            disputed = next(
                ref
                for ref, entry in packet["candidates"].items()
                if entry["changes"] == proposals["phrase-only"]
            )
            other = decisions.model_copy(update={"reviewer": "second-fixture-reviewer"}, deep=True)
            other.labels[disputed].label = "valid"
            other.labels[disputed].rationale = "The phrase was treated as sufficient."
            preliminary = audit_blind_panel(public, private, plan, decisions, other)
            resolution = BlindAdjudication(
                schema_version="blind-review-adjudication/v1",
                packet_sha256=packet["packet_sha256"],
                ballot_sha256=[digest(decisions), digest(other)],
                adjudicator="fixture-adjudicator",
                labels={disputed: decisions.labels[disputed]},
            )
            if comparison or registered:
                paired = compare_oracles(
                    (public, private),
                    challenger,
                    plan,
                    decisions,
                    other,
                    resolution,
                    registration=registration,
                    registration_sha256=digest(registration) if registration else None,
                )
                assert paired["transitions"] == {
                    "both_correct": 1,
                    "same_error": 0,
                    "fixed": 1,
                    "regression": 1,
                    "abstain": 0,
                }
                if registered:
                    assert paired["gate"]["decision"] == "REJECT"
                return paired
            report = audit_blind_panel(public, private, plan, decisions, other, resolution)
            assert preliminary["confusion"]["abstain"] == 1
            assert preliminary["confusion"]["false_accept"] == 0
            assert report["blinded_panel"]["agreement"] == preliminary["blinded_panel"]["agreement"]
            report["synthetic_preliminary_confusion"] = preliminary["confusion"]
        else:
            report = audit_blind_review(public, private, plan, decisions)
    assert report["confusion"] == {
        "true_accept": 1,
        "false_reject": 0,
        "false_accept": 1,
        "true_reject": 1,
        "abstain": 0,
    }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--panel", action="store_true", help="exercise two ballots and adjudication")
    mode.add_argument("--compare", action="store_true", help="compare two artifact scoring rules")
    mode.add_argument("--gate", action="store_true", help="exercise a registered promotion gate")
    args = parser.parse_args()
    print(canonical(demo(panel=args.panel, comparison=args.compare, registered=args.gate)).decode())
