import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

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


def test_verify_wheel_checks_frozen_artifact_and_registered_code(tmp_path, capsys):
    wheel = tmp_path / "evaluator.whl"
    registration_path = tmp_path / "registration.json"
    code = b"raise RuntimeError('wheel inspection must not execute code')"
    metadata = "Metadata-Version: 2.4\nName: benchmark-anything\nVersion: 1.0\n"
    registration = {
        "schema_version": "oracle-comparison-registration/v2",
        "package_version": "1.0",
        "baseline_sha256": "a" * 64,
        "challenger_sha256": "b" * 64,
        "packet_sha256": "c" * 64,
        "criteria": {
            "minimum_valid_pairs": 1,
            "minimum_invalid_pairs": 1,
            "minimum_fixed": 1,
            "maximum_regressions": 0,
            "maximum_false_accepts": 0,
            "maximum_false_rejects": 0,
        },
        "evaluator_code_sha256": digest({"__init__.py": sha256(code).hexdigest()}),
    }
    atomic_json(registration_path, registration)

    def build(code_bytes: bytes, wheel_metadata: str = metadata) -> str:
        with ZipFile(wheel, "w") as archive:
            archive.writestr("benchmark_anything-1.0.dist-info/METADATA", wheel_metadata)
            archive.writestr("benchmark_anything/__init__.py", code_bytes)
        return sha256(wheel.read_bytes()).hexdigest()

    def verify(wheel_hash: str, registration_hash: str) -> int:
        return main(
            [
                "oracle-verify-wheel",
                str(wheel),
                "--wheel-sha256",
                wheel_hash,
                "--registration",
                str(registration_path),
                "--registration-sha256",
                registration_hash,
            ]
        )

    frozen_hash = digest(registration)
    wheel_hash = build(code)
    assert verify(wheel_hash, frozen_hash) == 0
    assert json.loads(capsys.readouterr().out) == {
        "schema_version": "oracle-wheel-verification/v1",
        "registration_schema_version": registration["schema_version"],
        "registration_sha256": frozen_hash,
        "wheel_sha256": wheel_hash,
        "package_version": "1.0",
        "evaluator_code_sha256": registration["evaluator_code_sha256"],
    }

    replacement_hash = build(b"pass")
    for target_hash, registration_hash, message in [
        (replacement_hash, "0" * 64, "registration digest differs"),
        (wheel_hash, frozen_hash, "wheel digest differs"),
        (replacement_hash, frozen_hash, "wheel evaluator code differs"),
    ]:
        assert verify(target_hash, registration_hash) == 2
        captured = capsys.readouterr()
        assert message in captured.err
        assert captured.out == ""

    wrong_version = build(code, metadata.replace("Version: 1.0", "Version: 2.0"))
    assert verify(wrong_version, frozen_hash) == 2
    assert "wheel package version differs" in capsys.readouterr().err

    registration["schema_version"] = "oracle-comparison-registration/v1"
    del registration["evaluator_code_sha256"]
    atomic_json(registration_path, registration)
    assert verify(build(code), digest(registration)) == 0
    assert json.loads(capsys.readouterr().out)["evaluator_code_sha256"] is None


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


def test_registration_is_frozen_and_cannot_be_reused_for_another_pair(comparison, monkeypatch):
    from benchmark_anything import oracle_comparison as module

    baseline, challenger, plan, first, second, *_ = comparison

    def reject_grading(*args, **kwargs):
        pytest.fail("registration or validation must not grade submissions")

    monkeypatch.setattr(module, "audit_blind_panel", reject_grading)
    registration = module.register_oracle_comparison(
        baseline, challenger, plan, module.OracleComparisonCriteria()
    )
    original_digest = digest(registration)
    changed = registration.model_copy(deep=True)
    changed.criteria.maximum_regressions = 1
    with pytest.raises(ValueError, match="digest differs"):
        module.compare_oracles(
            baseline,
            challenger,
            plan,
            first,
            second,
            registration=changed,
            registration_sha256=original_digest,
        )
    with pytest.raises(ValueError, match="suite pair"):
        module.compare_oracles(
            baseline,
            baseline,
            plan,
            first,
            second,
            registration=registration,
            registration_sha256=original_digest,
        )
    with pytest.raises(ValueError, match="both a registration"):
        module.compare_oracles(baseline, challenger, plan, first, second, registration=registration)

    monkeypatch.setattr(module, "_evaluator_code_sha256", lambda: "0" * 64)
    with pytest.raises(ValueError, match="evaluator code differs"):
        module.compare_oracles(
            baseline,
            challenger,
            plan,
            first,
            second,
            registration=registration,
            registration_sha256=original_digest,
        )


def test_legacy_registration_preserves_its_original_serialized_digest(comparison):
    from benchmark_anything.oracle_comparison import (
        REGISTRATION_ADAPTER,
        OracleComparisonCriteria,
        register_oracle_comparison,
    )

    baseline, challenger, plan, first, second, *_ = comparison
    registered = register_oracle_comparison(baseline, challenger, plan, OracleComparisonCriteria())
    legacy = registered.model_dump(mode="json", exclude={"evaluator_code_sha256"})
    legacy["schema_version"] = "oracle-comparison-registration/v1"
    validated = REGISTRATION_ADAPTER.validate_python(legacy)
    assert digest(legacy) == digest(validated)
    report = compare_oracles(
        baseline,
        challenger,
        plan,
        first,
        second,
        registration=validated,
        registration_sha256=digest(legacy),
    )
    assert report["gate"]["registration_schema_version"] == "oracle-comparison-registration/v1"
    assert report["gate"]["evaluator_code_sha256"] is None


def test_registered_gate_distinguishes_rejection_inconclusive_and_acceptance(comparison):
    from benchmark_anything.blind_review import BlindAdjudication, ReviewLabel
    from benchmark_anything.oracle_comparison import (
        OracleComparisonCriteria,
        register_oracle_comparison,
    )

    baseline, challenger, plan, first, second, *_ = comparison

    def evaluate(criteria, adjudication=None):
        registration = register_oracle_comparison(baseline, challenger, plan, criteria)
        return compare_oracles(
            baseline,
            challenger,
            plan,
            first,
            second,
            adjudication,
            registration=registration,
            registration_sha256=digest(registration),
        )["gate"]

    rejected = evaluate(OracleComparisonCriteria())
    assert rejected["decision"] == "REJECT"
    assert rejected["checks"]["maximum_regressions"]["observed"] == 1
    permissive = OracleComparisonCriteria(maximum_regressions=1, maximum_false_rejects=1)
    preliminary = evaluate(permissive)
    assert preliminary["decision"] == "INCONCLUSIVE"
    assert preliminary["checks"]["resolved_labels"]["observed"] == 1
    missing = next(ref for ref, label in second.labels.items() if label.label == "abstain")
    adjudication = BlindAdjudication(
        schema_version="blind-review-adjudication/v1",
        packet_sha256=first.packet_sha256,
        ballot_sha256=[digest(first), digest(second)],
        adjudicator="independent-fixture-adjudicator",
        labels={missing: ReviewLabel(label="invalid", rationale="Synthetic resolution.")},
    )
    accepted = evaluate(permissive, adjudication)
    assert accepted["decision"] == "ACCEPT"
    assert accepted["checks"]["minimum_fixed"]["observed"] == 2


def test_cli_registered_comparison_emits_rejection_and_nonzero_exit(comparison, tmp_path, capsys):
    _, _, plan, first, second, baseline_path, challenger_path, _ = comparison
    for name, value in (("plan", plan), ("first", first), ("second", second), ("criteria", {})):
        atomic_json(tmp_path / f"{name}.json", value)
    args = [str(baseline_path), str(challenger_path), "--plan", str(tmp_path / "plan.json")]
    assert (
        main(["register-oracle-comparison", *args, "--criteria", str(tmp_path / "criteria.json")])
        == 0
    )
    result = capsys.readouterr()
    registration = json.loads(result.out)
    assert registration["schema_version"] == "oracle-comparison-registration/v2"
    assert result.err.strip() == f"Registration SHA-256 {digest(registration)}"
    atomic_json(tmp_path / "registration.json", registration)
    assert (
        main(
            [
                "compare-oracles",
                *args,
                "--labels",
                str(tmp_path / "first.json"),
                str(tmp_path / "second.json"),
                "--registration",
                str(tmp_path / "registration.json"),
                "--registration-sha256",
                digest(registration),
            ]
        )
        == 1
    )
    gate = json.loads(capsys.readouterr().out)["gate"]
    assert gate["decision"] == "REJECT"
    assert gate["evaluator_code_sha256"] == registration["evaluator_code_sha256"]


def test_registered_gate_never_accepts_a_critical_false_accept(comparison):
    from benchmark_anything.oracle_comparison import (
        OracleComparisonCriteria,
        register_oracle_comparison,
    )

    baseline, _, plan, first, second, *_ = comparison
    plan = plan.model_copy(deep=True)
    next(proposal for proposal in plan.proposals if proposal.id == "incomplete").critical = True
    packet = make_review_packet(*baseline, plan)
    first, second = (
        ballot.model_copy(update={"packet_sha256": packet["packet_sha256"]})
        for ballot in (first, second)
    )
    criteria = OracleComparisonCriteria(minimum_fixed=0, maximum_false_accepts=1)
    registration = register_oracle_comparison(baseline, baseline, plan, criteria)
    report = compare_oracles(
        baseline,
        baseline,
        plan,
        first,
        second,
        registration=registration,
        registration_sha256=digest(registration),
    )
    assert report["gate"]["checks"]["maximum_false_accepts"]["status"] == "ACCEPT"
    assert report["gate"]["checks"]["critical_false_accepts"]["status"] == "REJECT"
    assert report["gate"]["decision"] == "REJECT"


def _external_fixture(comparison):
    from benchmark_anything.external_oracle import ExternalOracleVerdicts

    baseline, _, plan, _, _, *_ = comparison
    packet = make_review_packet(*baseline, plan)
    statuses = {
        "reference": "pass",
        "incomplete": "fail",
        "alternative": "error",
        "disputed": "pass",
    }
    by_changes = {digest(row.changes): statuses[row.id] for row in plan.proposals}
    return ExternalOracleVerdicts(
        schema_version="external-oracle-verdicts/v1",
        packet_sha256=packet["packet_sha256"],
        evaluator="fixture-external",
        evaluator_version="1.0",
        configuration_sha256=digest("fixture-configuration"),
        outcomes={
            ref: by_changes[digest(row["changes"])] for ref, row in packet["candidates"].items()
        },
    )


def test_external_oracle_excludes_errors_and_abstentions_on_both_sides(comparison):
    from benchmark_anything.external_oracle import compare_external_oracle

    baseline, _, plan, first, second, *_ = comparison
    verdicts = _external_fixture(comparison)
    report = compare_external_oracle(*baseline, plan, first, second, verdicts)
    assert report["scored_pairs"] == 2
    assert report["external_errors"] == 1
    assert report["native_on_scored_pairs"] == {
        "true_accept": 1,
        "true_reject": 0,
        "false_accept": 1,
        "false_reject": 0,
    }
    assert report["external_on_scored_pairs"]["true_reject"] == 1
    assert report["transitions"] == {
        "both_correct": 1,
        "same_error": 0,
        "fixed": 1,
        "regression": 0,
        "abstain": 1,
        "external_error": 1,
    }
    assert report["external_evaluator"]["verdicts_sha256"] == digest(verdicts)
    rows = {row["id"]: row for row in report["outcomes"]}
    assert rows["alternative"]["external"] == {"status": "error", "comparison": None}
    assert rows["disputed"]["external"] == {"status": "pass", "comparison": None}


def test_external_import_rejects_stale_and_partial_without_scoring(comparison, monkeypatch):
    from benchmark_anything import external_oracle

    baseline, _, plan, first, second, *_ = comparison
    verdicts = _external_fixture(comparison)

    def refuse_scoring(*args, **kwargs):
        pytest.fail("a rejected import reached the grader")

    monkeypatch.setattr(external_oracle, "audit_blind_panel", refuse_scoring)
    with pytest.raises(ValueError, match="different packet"):
        external_oracle.compare_external_oracle(
            *baseline,
            plan,
            first,
            second,
            verdicts.model_copy(update={"packet_sha256": "0" * 64}),
        )
    verdicts.outcomes.pop(next(iter(verdicts.outcomes)))
    with pytest.raises(ValueError, match="every packet candidate"):
        external_oracle.compare_external_oracle(*baseline, plan, first, second, verdicts)


def test_compare_external_oracle_cli(comparison, tmp_path, capsys):
    _baseline, _, plan, first, second, baseline_path, *_ = comparison
    verdicts = _external_fixture(comparison)
    for name, model in (
        ("plan", plan),
        ("first", first),
        ("second", second),
        ("verdicts", verdicts),
    ):
        atomic_json(tmp_path / f"{name}.json", model)
    assert (
        main(
            [
                "compare-external-oracle",
                str(baseline_path),
                "--plan",
                str(tmp_path / "plan.json"),
                "--labels",
                str(tmp_path / "first.json"),
                str(tmp_path / "second.json"),
                "--verdicts",
                str(tmp_path / "verdicts.json"),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["packet_sha256"] == first.packet_sha256
