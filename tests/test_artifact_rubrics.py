import json

import pytest
from pydantic import ValidationError

from benchmark_anything.artifact_rubrics import (
    Assessment,
    Criterion,
    EvidenceRef,
    Rubric,
    RubricAdjudication,
    RubricPanel,
    RubricReport,
    RubricReview,
    aggregate_rubric,
    panel_review_digest,
)
from benchmark_anything.contracts import digest

ARTIFACT = "b" * 64
EVIDENCE = [EvidenceRef(location="private://restricted-review-evidence", sha256="a" * 64)]


def _rubric(**updates) -> Rubric:
    return Rubric(
        **(
            {
                "id": "briefing-quality",
                "description": "Assess a synthetic briefing artifact.",
                "pass_threshold_bps": 7500,
                "criteria": [
                    Criterion(
                        id="accuracy",
                        description="Claims must agree with the source.",
                        weight=40,
                        min_score=-1,
                        max_score=3,
                        blocker_min_score=1,
                    ),
                    Criterion(
                        id="clarity",
                        description="The structure must support the reader.",
                        weight=60,
                        min_score=0,
                        max_score=3,
                    ),
                ],
            }
            | updates
        )
    )


def _review(rubric, reviewer, **scores):
    return RubricReview(
        reviewer=reviewer,
        artifact_sha256=ARTIFACT,
        rubric_sha256=digest(rubric),
        assessments=[
            Assessment(criterion_id=key, abstention_reason="Private source is unavailable")
            if score is None
            else Assessment(criterion_id=key, score=score, evidence=EVIDENCE)
            for key, score in scores.items()
        ],
    )


def _panel(rubric, reviews, **updates) -> RubricPanel:
    return RubricPanel(
        **(
            {
                "panel_id": "panel-01",
                "artifact_author": "candidate-author",
                "artifact_sha256": ARTIFACT,
                "rubric_sha256": digest(rubric),
                "reviews": reviews,
            }
            | updates
        )
    )


def test_pass_binds_artifact_and_reports_weighted_score_without_raw_evidence():
    rubric = _rubric()
    reviews = [_review(rubric, name, accuracy=3, clarity=2) for name in ("first", "second")]
    panel = _panel(rubric, reviews)
    report = aggregate_rubric(rubric, panel, artifact_sha256=ARTIFACT)
    assert report.verdict == "pass"
    assert report.reason == "threshold-met"
    assert report.panel_sha256 == digest(panel)
    assert report.review_set_sha256 == panel_review_digest(panel)
    assert report.coverage == 1.0
    assert report.score_lower_bound == report.score_upper_bound == 0.8
    assert report.criteria[0].blocker == "pass"
    assert RubricReport.model_validate_json(report.model_dump_json()) == report
    output = json.dumps(report.model_dump(mode="json"))
    assert "restricted-review-evidence" not in output
    assert "second" not in output
    assert "candidate-author" not in output


def test_high_weighted_score_cannot_pass_a_failed_mandatory_criterion():
    rubric = _rubric(pass_threshold_bps=5000)
    panel = _panel(
        rubric, [_review(rubric, reviewer, accuracy=0, clarity=3) for reviewer in ("one", "two")]
    )
    report = aggregate_rubric(rubric, panel, artifact_sha256=ARTIFACT)
    assert report.score_lower_bound == 0.7
    assert (report.verdict, report.reason) == ("fail", "blocker-failed")
    assert report.criteria[0].blocker == "fail"


def test_empty_and_missing_criteria_cannot_silently_improve_scores():
    rubric = _rubric(minimum_coverage_bps=4000, pass_threshold_bps=6000)
    panel = _panel(
        rubric,
        [_review(rubric, "one", accuracy=3), _review(rubric, "two", accuracy=3, clarity=None)],
    )
    report = aggregate_rubric(rubric, panel, artifact_sha256=ARTIFACT)
    assert report.coverage == report.score_lower_bound == 0.4
    assert report.score_upper_bound == 1.0
    assert (report.verdict, report.reason) == ("inconclusive", "threshold-uncertain")
    assert report.criteria[1].missing_reviews == report.criteria[1].abstentions == 1
    assert report.criteria[1].rated_reviews == 0
    assert report.criteria[1].status == "insufficient-reviews"

    report = aggregate_rubric(rubric, _panel(rubric, []), artifact_sha256=ARTIFACT)
    assert report.verdict == "inconclusive"
    assert report.coverage == 0.0


def test_coverage_gates_even_when_lower_score_meets_threshold():
    rubric = _rubric(minimum_coverage_bps=8000, pass_threshold_bps=4000)
    panel = _panel(rubric, [_review(rubric, name, accuracy=3) for name in ("one", "two")])
    report = aggregate_rubric(rubric, panel, artifact_sha256=ARTIFACT)
    assert report.score_lower_bound == 0.4
    assert (report.verdict, report.reason) == ("inconclusive", "coverage-insufficient")


def test_independent_adjudication_binds_disagreement_and_preserves_raw_score_range():
    rubric = _rubric()
    reviews = [
        _review(rubric, "review-one", accuracy=0, clarity=3),
        _review(rubric, "review-two", accuracy=3, clarity=3),
    ]
    panel = _panel(rubric, reviews)
    unresolved = aggregate_rubric(rubric, panel, artifact_sha256=ARTIFACT)
    assert (unresolved.verdict, unresolved.reason) == ("inconclusive", "blocker-unresolved")
    assert unresolved.criteria[0].distinct_scores == [0, 3]
    adjudication = RubricAdjudication(
        criterion_id="accuracy",
        adjudicator="independent-third",
        panel_sha256=panel_review_digest(panel),
        score=2,
        rationale="Compared independent evidence with the frozen rubric.",
        evidence=EVIDENCE,
    )

    settled = _panel(rubric, reviews, adjudications=[adjudication])
    report = aggregate_rubric(rubric, settled, artifact_sha256=ARTIFACT)
    assert report.verdict == "pass"
    assert report.score_lower_bound == report.score_upper_bound == 0.9
    assert report.criteria[0].status == "adjudicated"
    assert report.criteria[0].rated_reviews == 2
    assert report.criteria[0].distinct_scores == [0, 3]
    assert report.criteria[0].evidence_references == 3
    assert report.panel_sha256 != unresolved.panel_sha256
    assert report.review_set_sha256 == unresolved.review_set_sha256

    with pytest.raises(ValidationError, match="different panel evidence"):
        _panel(rubric, reviews[::-1], adjudications=[adjudication])
    with pytest.raises(ValidationError, match="independent of the author and reviewers"):
        _panel(
            rubric,
            reviews,
            adjudications=[adjudication.model_copy(update={"adjudicator": " REVIEW-ONE "})],
        )
    with pytest.raises(ValueError, match="conflicting ratings with quorum"):
        aggregate_rubric(
            rubric,
            _panel(
                rubric,
                reviews,
                adjudications=[adjudication.model_copy(update={"criterion_id": "clarity"})],
            ),
            artifact_sha256=ARTIFACT,
        )


def test_binding_assessments_and_normalized_identities_fail_closed():
    rubric = _rubric()
    first = _review(rubric, "review-one", accuracy=3)
    panel = _panel(rubric, [first])
    with pytest.raises(ValueError, match="different artifact bytes"):
        aggregate_rubric(rubric, panel, artifact_sha256="c" * 64)
    with pytest.raises(ValueError, match="different rubric"):
        aggregate_rubric(_rubric(pass_threshold_bps=7000), panel, artifact_sha256=ARTIFACT)
    with pytest.raises(ValidationError, match="different artifact or rubric"):
        _panel(rubric, [first.model_copy(update={"rubric_sha256": "d" * 64})])
    with pytest.raises(ValidationError, match="unique and independent"):
        _panel(rubric, [first, _review(rubric, " ＲＥＶＩＥＷ－ＯＮＥ ", accuracy=3)])
    with pytest.raises(ValidationError, match="unique and independent"):
        _panel(rubric, [_review(rubric, " CANDIDATE-AUTHOR ", accuracy=3)])

    with pytest.raises(ValueError, match="out of bounds"):
        aggregate_rubric(
            rubric, _panel(rubric, [_review(rubric, "one", accuracy=4)]), artifact_sha256=ARTIFACT
        )
    with pytest.raises(ValueError, match="unknown criterion"):
        aggregate_rubric(
            rubric, _panel(rubric, [_review(rubric, "one", unknown=0)]), artifact_sha256=ARTIFACT
        )


@pytest.mark.parametrize("score", [0, 3])
def test_exact_threshold_and_definite_failure(score):
    rubric = _rubric(pass_threshold_bps=6000)
    panel = _panel(
        rubric, [_review(rubric, name, accuracy=1, clarity=score) for name in ("one", "two")]
    )
    report = aggregate_rubric(rubric, panel, artifact_sha256=ARTIFACT)
    assert report.score_lower_bound == (0.2 if score == 0 else 0.8)
    assert report.verdict == ("fail" if score == 0 else "pass")
    exact = _rubric(pass_threshold_bps=8000)
    if score == 3:
        bound_panel = _panel(
            exact, [_review(exact, name, accuracy=1, clarity=score) for name in ("one", "two")]
        )
        assert aggregate_rubric(exact, bound_panel, artifact_sha256=ARTIFACT).verdict == "pass"


def test_schema_rejects_ambiguous_or_unfounded_assessments():
    with pytest.raises(ValidationError, match="abstention requires a reason"):
        Assessment(criterion_id="accuracy")
    with pytest.raises(ValidationError, match="requires evidence"):
        Assessment(criterion_id="accuracy", score=3)
    with pytest.raises(ValidationError, match="cannot declare an abstention"):
        Assessment(criterion_id="accuracy", score=3, evidence=EVIDENCE, abstention_reason="reason")
    with pytest.raises(ValidationError, match="criterion minimum"):
        Criterion(id="invalid", description="Invalid", weight=1, min_score=1, max_score=1)
    with pytest.raises(ValidationError, match="blocker threshold"):
        Criterion(
            id="invalid",
            description="Invalid",
            weight=1,
            min_score=1,
            max_score=2,
            blocker_min_score=3,
        )
    with pytest.raises(ValidationError, match="minimum_coverage_bps"):
        _rubric(minimum_coverage_bps=0)
