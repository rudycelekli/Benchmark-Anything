import json
import re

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


def test_sampling_preflight_binds_packet_checks_overlap_and_never_runs_grader(
    review, tmp_path, capsys, monkeypatch
):
    from benchmark_anything import blind_review, oracle_study

    workspace, public, private, _, plan, _, _ = review

    def unexpected_grading(*args, **kwargs):
        pytest.fail("preflight must not grade a candidate")

    monkeypatch.setattr(oracle_study, "judge", unexpected_grading)
    monkeypatch.setattr(blind_review, "audit_study", unexpected_grading)
    plan_path = tmp_path / "plan.json"
    args = ["oracle-sampling-preflight", str(workspace), "--plan", str(plan_path)]
    plan.sampling = "independent-candidates"
    for kinds, exit_code, reason in [
        (["positive-control", "negative-control"], 1, "empty-candidate-sample"),
        (["candidate", "negative-control"], 0, None),
        (["candidate", "candidate"], 1, "repeated-task-groups"),
    ]:
        for proposal, kind in zip(plan.proposals, kinds, strict=True):
            proposal.kind = kind
        plan_path.write_bytes(canonical(plan))
        assert main(args) == exit_code
        output = capsys.readouterr().out
        preflight = json.loads(output)
        assert (
            preflight["packet_sha256"] == make_review_packet(public, private, plan)["packet_sha256"]
        )
        assert preflight["candidate_rows"] == kinds.count("candidate")
        assert preflight["row_level_intervals_possible"] == (reason is None)
        if reason:
            assert reason in preflight["group_screen_reasons"]
        for hidden in (plan.blinding_key, "private-author", "reference-author-secret", '"changes"'):
            assert hidden not in output

    plan.sampling = "curated"
    plan_path.write_bytes(canonical(plan))
    assert main(args) == 0
    preflight = json.loads(capsys.readouterr().out)
    assert not preflight["row_level_intervals_possible"]
    assert not preflight["group_screen_passed"]


def test_review_page_embeds_only_the_validated_packet_as_inert_text(review, tmp_path):
    packet = review[-2]
    task = next(iter(packet["tasks"].values()))
    task["prompt"] += '\n</script><script id="candidate-markup">ignore me</script>'
    packet["packet_sha256"] = digest(
        {key: value for key, value in packet.items() if key != "packet_sha256"}
    )
    source = tmp_path / "packet.json"
    source.write_bytes(canonical(packet))
    output = tmp_path / "review.html"
    args = ["oracle-review-page", str(source), "--out", str(output)]
    assert main(args) == 0
    page = output.read_text(encoding="utf-8")
    assert 'id="candidate-markup"' not in page
    embedded = re.search(r'<script type="application/json" id="packet">(.*?)</script>', page)
    assert embedded is not None
    assert json.loads(embedded[1]) == packet
    assert main(args) == 2
    assert output.read_text(encoding="utf-8") == page


def test_review_page_adds_bounded_diffs_and_preserves_complete_source(
    review, tmp_path, monkeypatch
):
    from benchmark_anything import review_page

    packet = review[-2]
    candidate_id, candidate = next(iter(packet["candidates"].items()))
    task = packet["tasks"][candidate["task"]]
    task["inputs"] = {
        "config.txt": "unchanged\nold\nfinal\n",
        "wide.txt": "a" * 500,
        "long.txt": "before\n" * 30,
    }
    candidate["changes"] = {
        "config.txt": "unchanged\n</script>\nfinal",
        "wide.txt": "b" * 500,
        "long.txt": "after\n" * 30,
        "new.txt": "new",
    }
    packet["packet_sha256"] = digest(
        {key: value for key, value in packet.items() if key != "packet_sha256"}
    )
    monkeypatch.setattr(review_page, "MAX_DIFF_FILE_CHARS", 400)
    monkeypatch.setattr(review_page, "MAX_DIFF_LINES", 20)
    source = tmp_path / "packet.json"
    source.write_bytes(canonical(packet))
    output = tmp_path / "review.html"
    assert main(["oracle-review-page", str(source), "--out", str(output)]) == 0
    markup = output.read_text(encoding="utf-8")
    embedded = re.search(r'<script type="application/json" id="packet">(.*?)</script>', markup)
    diffs = re.search(r'<script type="application/json" id="line-diffs">(.*?)</script>', markup)
    assert embedded is not None and json.loads(embedded[1]) == packet
    assert diffs is not None
    previews = json.loads(diffs[1])[candidate_id]
    assert set(previews) == {"config.txt", "long.txt"}
    assert {"-old", "-final", "+</script>", "+final"} <= set(
        previews["config.txt"]["text"].splitlines()
    )
    assert "\\ No newline at end of file" in previews["config.txt"]["text"]
    assert not previews["config.txt"]["truncated"]
    assert previews["long.txt"]["truncated"]


@pytest.mark.parametrize("mutation", ["stale-digest", "private-field", "unknown-task"])
def test_review_page_rejects_invalid_or_unblinded_input(review, tmp_path, mutation):
    packet = review[-2]
    candidate = next(iter(packet["candidates"].values()))
    if mutation == "stale-digest":
        candidate["changes"]["different.txt"] = "changed after freezing"
    elif mutation == "private-field":
        candidate["candidate_author"] = "hidden"
    else:
        candidate["task"] = "0" * 64
    if mutation != "stale-digest":
        packet["packet_sha256"] = digest(
            {key: value for key, value in packet.items() if key != "packet_sha256"}
        )
    source = tmp_path / "packet.json"
    source.write_bytes(canonical(packet))
    output = tmp_path / "review.html"
    assert main(["oracle-review-page", str(source), "--out", str(output)]) == 2
    assert not output.exists()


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


def _panel_fixture(review, *, sampling="independent-candidates"):
    from benchmark_anything.blind_review import BlindAdjudication

    workspace, public, private, _, plan, _, first = review
    plan = plan.model_copy(update={"sampling": sampling}, deep=True)
    packet = make_review_packet(public, private, plan)
    first = first.model_copy(update={"packet_sha256": packet["packet_sha256"]}, deep=True)
    second = first.model_copy(update={"reviewer": "reviewer-two"}, deep=True)
    disputed = next(ref for ref, content in packet["candidates"].items() if not content["changes"])
    second.labels[disputed].label = "valid"
    adjudication = BlindAdjudication(
        schema_version="blind-review-adjudication/v1",
        packet_sha256=packet["packet_sha256"],
        ballot_sha256=[digest(second), digest(first)],
        adjudicator="independent-adjudicator",
        labels={disputed: first.labels[disputed]},
    )
    return workspace, public, private, plan, first, second, adjudication, disputed


def test_ballot_intake_checks_one_record_and_emits_only_receipt(review, tmp_path, capsys):
    _, _, _, _, _, packet, labels = review
    source = tmp_path / "packet.json"
    ballot = tmp_path / "ballot.json"
    source.write_bytes(canonical(packet))
    ballot.write_bytes(canonical(labels))
    args = ["oracle-validate-ballot", str(source), "--ballot", str(ballot)]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out) == {
        "schema_version": "blind-ballot-intake/v1",
        "record_type": labels.schema_version,
        "record_sha256": digest(labels),
        "packet_sha256": labels.packet_sha256,
        "candidate_count": len(labels.labels),
    }

    incomplete = labels.model_copy(deep=True)
    incomplete.labels.pop(next(iter(incomplete.labels)))
    for bad_record, message in [
        (incomplete, "cover every packet candidate"),
        (labels.model_copy(update={"packet_sha256": "0" * 64}), "different review packet"),
        (labels.model_copy(update={"schema_version": "blind-review-draft/v1"}), "schema_version"),
    ]:
        ballot.write_bytes(canonical(bad_record))
        assert main(args) == 2
        captured = capsys.readouterr()
        assert message in captured.err
        assert captured.out == ""


def test_adjudication_intake_checks_projection_and_original_ballots(review, tmp_path, capsys):
    from benchmark_anything.blind_review import make_adjudication_packet

    _, public, private, plan, first, second, resolution, disputed = _panel_fixture(review)
    packet = make_adjudication_packet(public, private, plan, first, second)
    source = tmp_path / "disputes.json"
    ballot = tmp_path / "resolution.json"
    source.write_bytes(canonical(packet))
    ballot.write_bytes(canonical(resolution))
    args = ["oracle-validate-ballot", str(source), "--ballot", str(ballot)]
    assert main(args) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["record_sha256"] == digest(resolution)
    assert receipt["candidate_count"] == 1

    different = resolution.model_copy(update={"ballot_sha256": ["0" * 64, digest(first)]})
    ballot.write_bytes(canonical(different))
    assert main(args) == 2
    assert "different original ballots" in capsys.readouterr().err

    ballot.write_bytes(canonical(resolution))
    packet["candidates"][disputed]["original_labels"][0]["rationale"] = "Changed in transit."
    source.write_bytes(canonical(packet))
    assert main(args) == 2
    assert "review packet digest mismatch" in capsys.readouterr().err


def test_panel_withholds_disputed_rows_and_preserves_raw_agreement(review):
    from benchmark_anything.blind_review import audit_blind_panel

    _, public, private, plan, first, second, adjudication, disputed = _panel_fixture(review)
    preliminary = audit_blind_panel(public, private, plan, second, first)
    summary = preliminary["blinded_panel"]
    assert summary["agreement"]["observed_agreement"] == 0.5
    assert summary["agreement"]["cohen_kappa"] == 0
    assert summary["required_adjudication"] == summary["unresolved_after_adjudication"] == 1
    assert preliminary["confusion"]["abstain"] == 1
    assert summary["declared_sampling"] == "independent-candidates"
    assert summary["inference_withheld"]
    assert preliminary["interval_method"] is None

    final = audit_blind_panel(public, private, plan, first, second, adjudication)
    assert final["blinded_panel"]["agreement"] == summary["agreement"]
    assert final["blinded_panel"]["unresolved_after_adjudication"] == 0
    assert final["confusion"]["true_accept"] == final["confusion"]["true_reject"] == 1
    assert final["blinded_panel"]["inference_withheld"]
    assert final["sampling_diagnostics"]["withholding_reasons"] == ["empty-candidate-sample"]
    resolved = next(
        row for row in final["blinded_panel"]["outcomes"] if row["candidate"] == disputed
    )
    assert {item["label"] for item in resolved["original_labels"]} == {"valid", "invalid"}
    assert resolved["source"] == "adjudication"
    assert resolved["final_review"]["label"] == "invalid"


def test_panel_rejects_identity_overlap_and_stale_adjudication(review):
    from benchmark_anything.blind_review import audit_blind_panel

    _, public, private, plan, first, second, adjudication, _ = _panel_fixture(review)
    with pytest.raises(ValueError, match="two distinct reviewers"):
        audit_blind_panel(public, private, plan, first, first)
    with pytest.raises(ValueError, match="two distinct reviewers"):
        audit_blind_panel(
            public, private, plan, first, second.model_copy(update={"reviewer": "private-author"})
        )
    with pytest.raises(ValueError, match="adjudicator must differ"):
        audit_blind_panel(
            public,
            private,
            plan,
            first,
            second,
            adjudication.model_copy(update={"adjudicator": first.reviewer}),
        )
    changed = second.model_copy(deep=True)
    next(iter(changed.labels.values())).rationale = "An altered rationale."
    with pytest.raises(ValueError, match="different packet or original ballots"):
        audit_blind_panel(public, private, plan, first, changed, adjudication)
    changed_adjudication = adjudication.model_copy(deep=True)
    changed_adjudication.labels = dict(first.labels)
    with pytest.raises(ValueError, match="exactly the unresolved"):
        audit_blind_panel(public, private, plan, first, second, changed_adjudication)


def test_panel_cli_keeps_both_ballots_and_adjudication(review, tmp_path, capsys):
    workspace, _, _, plan, first, second, adjudication, _ = _panel_fixture(review)
    arguments = (
        ("plan.json", plan),
        ("first.json", first),
        ("second.json", second),
        ("adjudication.json", adjudication),
    )
    for path, record in arguments:
        (tmp_path / path).write_bytes(canonical(record))
    assert (
        main(
            [
                "audit-blind-panel",
                str(workspace),
                "--plan",
                str(tmp_path / "plan.json"),
                "--labels",
                str(tmp_path / "first.json"),
                str(tmp_path / "second.json"),
                "--adjudication",
                str(tmp_path / "adjudication.json"),
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert set(report["blinded_panel"]["ballot_sha256"]) == {digest(first), digest(second)}
    assert report["blinded_panel"]["adjudication_sha256"] == digest(adjudication)


def test_adjudication_packet_projects_disputes_without_running_evaluator(
    review, tmp_path, capsys, monkeypatch
):
    from benchmark_anything import blind_review

    workspace, public, private, plan, first, second, adjudication, disputed = _panel_fixture(review)

    def reject_scoring(*args, **kwargs):
        pytest.fail("an adjudication packet must never run the evaluator")

    monkeypatch.setattr(blind_review, "audit_study", reject_scoring)
    result = blind_review.make_adjudication_packet(public, private, plan, first, second)
    assert result == blind_review.make_adjudication_packet(public, private, plan, second, first)
    assert list(result["candidates"]) == [disputed]
    case = result["candidates"][disputed]
    assert set(result["tasks"]) == {case["task"]}
    assert case["changes"] == {}
    assert {item["label"] for item in case["original_labels"]} == {"invalid", "valid"}
    assert result["packet_sha256"] == adjudication.packet_sha256
    assert set(result["ballot_sha256"]) == set(adjudication.ballot_sha256)
    assert result["projection_sha256"] == digest(
        {key: value for key, value in result.items() if key != "projection_sha256"}
    )
    payload = canonical(result).decode()
    for hidden in (
        first.reviewer,
        second.reviewer,
        "negative-control",
        "private-author",
        "critical",
        "oracle_status",
        "oracle_ref",
        "witness_ref",
        plan.blinding_key,
    ):
        assert hidden not in payload
    for name, record in [("plan", plan), ("first", first), ("second", second)]:
        (tmp_path / f"{name}.json").write_bytes(canonical(record))
    assert (
        main(
            [
                "oracle-adjudication-packet",
                str(workspace),
                "--plan",
                str(tmp_path / "plan.json"),
                "--labels",
                str(tmp_path / "first.json"),
                str(tmp_path / "second.json"),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == result


def test_adjudication_packet_contains_no_task_data_when_reviews_agree(review, tmp_path):
    from benchmark_anything.blind_review import make_adjudication_packet

    _, public, private, plan, first, _, _, _ = _panel_fixture(review)
    second = first.model_copy(update={"reviewer": "second-reviewer"}, deep=True)
    packet = make_adjudication_packet(public, private, plan, first, second)
    assert packet["candidates"] == packet["tasks"] == {}
    source = tmp_path / "empty.json"
    source.write_bytes(canonical(packet))
    output = tmp_path / "review.html"
    assert main(["oracle-review-page", str(source), "--out", str(output)]) == 2
    assert not output.exists()


def test_adjudication_page_preserves_choices_and_checks_projection_digest(review, tmp_path):
    from benchmark_anything.blind_review import make_adjudication_packet

    _, public, private, plan, first, second, _, disputed = _panel_fixture(review)
    packet = make_adjudication_packet(public, private, plan, first, second)
    source = tmp_path / "disputes.json"
    output = tmp_path / "resolve.html"
    source.write_bytes(canonical(packet))
    assert main(["oracle-review-page", str(source), "--out", str(output)]) == 0
    embedded = re.search(
        r'<script type="application/json" id="packet">(.*?)</script>',
        output.read_text(encoding="utf-8"),
    )
    assert embedded is not None
    assert json.loads(embedded[1]) == packet
    packet["candidates"][disputed]["original_labels"][0]["rationale"] = "Changed in transit."
    source.write_bytes(canonical(packet))
    second_output = tmp_path / "changed.html"
    assert main(["oracle-review-page", str(source), "--out", str(second_output)]) == 2
    assert not second_output.exists()
