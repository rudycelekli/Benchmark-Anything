"""Reproduce a known scoring gap on the public synthetic artifact example."""

import argparse
from importlib.metadata import version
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
    make_adjudication_packet,
    make_review_packet,
)
from benchmark_anything.bundles import export, read_json
from benchmark_anything.contracts import canonical, digest, strict_json
from benchmark_anything.external_oracle import ExternalOracleVerdicts, compare_external_oracle
from benchmark_anything.oracle_comparison import (
    OracleComparisonCriteria,
    compare_oracles,
    register_oracle_comparison,
)

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "artifact-delivery.json"


def _jsonschema_verdicts(packet: dict) -> ExternalOracleVerdicts:
    from jsonschema import Draft202012Validator

    schema = {
        "type": "object",
        "required": ["report.json", "handoff.md"],
        "additionalProperties": False,
        "properties": {
            "report.json": {
                "type": "object",
                "required": ["status", "sample_count"],
                "not": {"required": ["internal_id"]},
                "properties": {
                    "status": {"const": "ready"},
                    "sample_count": {"type": "integer", "minimum": 2, "maximum": 4},
                },
            },
            "handoff.md": {"type": "string", "pattern": r"Ready for review[.!?]?\s+\S"},
        },
    }
    validator = Draft202012Validator(schema)
    statuses = {}
    for ref, candidate in packet["candidates"].items():
        changes = dict(candidate["changes"])
        try:
            if isinstance(changes.get("report.json"), str):
                changes["report.json"] = strict_json(changes["report.json"])
            passes = validator.is_valid(changes)
        except (ValueError, RecursionError):
            passes = False
        statuses[ref] = "pass" if passes else "fail"
    return ExternalOracleVerdicts(
        schema_version="external-oracle-verdicts/v1",
        packet_sha256=packet["packet_sha256"],
        evaluator="jsonschema artifact fixture",
        evaluator_version=version("jsonschema"),
        configuration_sha256=digest({"dialect": "draft-2020-12", "schema": schema}),
        outcomes=statuses,
    )


def demo(*, mode: str = "single") -> dict:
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
        if mode in {"compare", "gate", "registration"}:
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
            if mode in {"gate", "registration"}:
                registration = register_oracle_comparison(
                    (public, private), challenger, plan, OracleComparisonCriteria()
                )
                if mode == "registration":
                    return registration.model_dump(mode="json")
        packet = make_review_packet(public, private, plan)
        if mode == "packet":
            return packet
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
        if mode == "ballot":
            return decisions.model_dump(mode="json")
        if mode != "single":
            disputed = next(
                ref
                for ref, entry in packet["candidates"].items()
                if entry["changes"] == proposals["phrase-only"]
            )
            other = decisions.model_copy(update={"reviewer": "second-fixture-reviewer"}, deep=True)
            other.labels[disputed].label = "valid"
            other.labels[disputed].rationale = "The phrase was treated as sufficient."
            if mode == "disputes":
                return make_adjudication_packet(public, private, plan, decisions, other)
            resolution = BlindAdjudication(
                schema_version="blind-review-adjudication/v1",
                packet_sha256=packet["packet_sha256"],
                ballot_sha256=[digest(decisions), digest(other)],
                adjudicator="fixture-adjudicator",
                labels={disputed: decisions.labels[disputed]},
            )
            if mode == "resolution":
                return resolution.model_dump(mode="json")
            if mode in {"compare", "gate"}:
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
                if mode == "gate":
                    assert paired["gate"]["decision"] == "REJECT"
                return paired
            if mode == "external":
                measured = compare_external_oracle(
                    public,
                    private,
                    plan,
                    decisions,
                    other,
                    _jsonschema_verdicts(packet),
                    resolution,
                )
                assert measured["transitions"]["fixed"] == 1
                assert measured["transitions"]["regression"] == 0
                assert measured["scored_pairs"] == 3
                return measured
            preliminary = audit_blind_panel(public, private, plan, decisions, other)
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
    mode.add_argument("--packet", action="store_true", help="export an unlabeled practice packet")
    mode.add_argument("--ballot", action="store_true", help="export a completed practice ballot")
    mode.add_argument(
        "--disputes", action="store_true", help="export a practice adjudication packet"
    )
    mode.add_argument(
        "--resolution", action="store_true", help="export a completed practice resolution"
    )
    mode.add_argument("--compare", action="store_true", help="compare two artifact scoring rules")
    mode.add_argument("--gate", action="store_true", help="exercise a registered promotion gate")
    mode.add_argument("--registration", action="store_true", help="export a practice registration")
    mode.add_argument(
        "--external", action="store_true", help="compare with the JSON Schema fixture"
    )
    args = parser.parse_args()
    selected = next((name for name, enabled in vars(args).items() if enabled), "single")
    print(canonical(demo(mode=selected)).decode())
