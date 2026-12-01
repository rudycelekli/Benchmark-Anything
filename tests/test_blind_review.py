import json

import pytest

from benchmark_anything.authoring import generate
from benchmark_anything.blind_review import (
    BlindReviewLabels,
    BlindReviewPlan,
    audit_blind_review,
    make_review_packet,
)
from benchmark_anything.bundles import export
from benchmark_anything.cli import main
from benchmark_anything.contracts import canonical, digest


@pytest.fixture
def review(tmp_path):
    suite, cases = generate(seed=42)
    case = next(case for case in cases if case.task.family == "aggregation")
    workspace = tmp_path / "suite"
    public, private = export(workspace, suite, cases)
    plan = BlindReviewPlan.model_validate(
        {
            "schema_version": "blind-review-plan/v1",
            "panel_id": "review-aggregation",
            "suite_digest": digest(public),
            "blinding_key": "b" * 64,
            "sampling_plan": "Curated synthetic test",
            "review_protocol": "Check visible requirement before examining the oracle",
            "proposals": [
                {
                    "id": "reference-author-secret",
                    "task_id": case.task.id,
                    "candidate_author": "private-author",
                    "kind": "positive-control",
                    "changes": case.private.witness.changes,
                },
                {
                    "id": "bad-control",
                    "task_id": case.task.id,
                    "candidate_author": "private-author",
                    "kind": "negative-control",
                    "critical": True,
                    "changes": {},
                },
            ],
        }
    )
    packet = make_review_packet(public, private, plan)
    labels = BlindReviewLabels.model_validate(
        {
            "schema_version": "blind-review-labels/v1",
            "packet_sha256": packet["packet_sha256"],
            "reviewer": "independent-test-reviewer",
            "labels": {
                ref: {
                    "label": "valid" if candidate["changes"] else "invalid",
                    "rationale": "Synthetic labels for regression testing.",
                }
                for ref, candidate in packet["candidates"].items()
            },
        }
    )
    return workspace, public, private, case, plan, packet, labels


def test_blind_review_cli_projects_and_audits_exact_proposals(review, tmp_path, capsys):
    workspace, _, _, case, plan, packet, labels = review
    for hidden in (
        case.task.id,
        "reference-author-secret",
        "private-author",
        "positive-control",
        "negative-control",
        "critical",
        "oracle_ref",
        "witness_ref",
        plan.blinding_key,
    ):
        assert hidden not in canonical(packet).decode()
    plan_path = tmp_path / "plan.json"
    plan_path.write_bytes(canonical(plan))
    labels_path = tmp_path / "labels.json"
    labels_path.write_bytes(canonical(labels))
    args = [str(workspace), "--plan", str(plan_path)]
    assert main(["oracle-review-packet", *args]) == 0
    assert json.loads(capsys.readouterr().out) == packet
    assert main(["audit-blind-review", *args, "--labels", str(labels_path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["confusion"]["true_accept"] == report["confusion"]["true_reject"] == 1
    assert report["blinded_review"]["labels_sha256"] == digest(labels)


def test_audit_refuses_changed_plan_missing_labels_and_conflicted_reviewer(review):
    _, public, private, case, plan, _, labels = review
    changed = plan.model_copy(deep=True)
    changed.proposals[0].candidate_author = "different-private-author"
    with pytest.raises(ValueError, match="different packet"):
        audit_blind_review(public, private, changed, labels)
    changed_labels = labels.model_copy(deep=True)
    changed_labels.labels.pop(next(iter(changed_labels.labels)))
    with pytest.raises(ValueError, match="cover every"):
        audit_blind_review(public, private, plan, changed_labels)
    with pytest.raises(ValueError, match="reviewer must differ"):
        audit_blind_review(
            public,
            private,
            plan,
            labels.model_copy(update={"reviewer": case.private.oracle.author}),
        )


def test_audit_preserves_control_label_disagreement_as_an_abstention(review):
    _, public, private, _, plan, packet, labels = review
    ref = next(ref for ref, candidate in packet["candidates"].items() if not candidate["changes"])
    labels.labels[ref].label = "valid"
    report = audit_blind_review(public, private, plan, labels)
    assert report["blinded_review"]["control_label_conflicts"] == [
        {"candidate": ref, "expected_label": "invalid", "reviewed_label": "valid"}
    ]
    assert report["controls"]["negative-control"]["abstained"] == 1
    assert report["confusion"]["true_reject"] == 0
