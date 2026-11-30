"""Aggregate independently supplied artifact ratings under an explicit rubric."""

from __future__ import annotations

from collections import Counter
from fractions import Fraction
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from .contracts import Contract, Digest, Slug, Text, digest, identity_key

BasisPoints = Annotated[int, Field(ge=0, le=10_000)]
RawScore = Annotated[int, Field(ge=-10_000, le=10_000)]
CriterionState = Literal["consensus", "adjudicated", "insufficient-reviews", "disputed"]


class Criterion(Contract):
    id: Slug
    description: Text
    weight: Annotated[int, Field(ge=1, le=10_000)]
    min_score: RawScore
    max_score: RawScore
    blocker_min_score: RawScore | None = None

    @model_validator(mode="after")
    def validate_bounds(self) -> Criterion:
        if self.min_score >= self.max_score:
            raise ValueError("criterion minimum must be below its maximum")
        blocker = self.blocker_min_score
        if blocker is not None and not self.min_score <= blocker <= self.max_score:
            raise ValueError("blocker threshold must be inside its criterion score bounds")
        return self


class Rubric(Contract):
    schema_version: Literal["artifact-rubric/v1"] = "artifact-rubric/v1"
    id: Slug
    description: Text
    pass_threshold_bps: BasisPoints
    minimum_coverage_bps: Annotated[int, Field(ge=1, le=10_000)] = 10_000
    minimum_reviewers: Annotated[int, Field(ge=2, le=50)] = 2
    criteria: Annotated[list[Criterion], Field(min_length=1, max_length=100)]

    @field_validator("criteria")
    @classmethod
    def unique_criteria(cls, criteria: list[Criterion]) -> list[Criterion]:
        if len({criterion.id for criterion in criteria}) != len(criteria):
            raise ValueError("rubric criterion IDs must be unique")
        return criteria


class EvidenceRef(Contract):
    location: Text
    sha256: Digest | None = None


Evidence = Annotated[list[EvidenceRef], Field(max_length=32)]


class Assessment(Contract):
    criterion_id: Slug
    score: RawScore | None = None
    abstention_reason: Text | None = None
    evidence: Evidence = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_assessment(self) -> Assessment:
        if self.score is None:
            if self.abstention_reason is None:
                raise ValueError("an abstention requires a reason")
        elif self.abstention_reason is not None or not self.evidence:
            raise ValueError("a rating requires evidence and cannot declare an abstention")
        return self


class RubricReview(Contract):
    reviewer: Text
    artifact_sha256: Digest
    rubric_sha256: Digest
    assessments: Annotated[list[Assessment], Field(max_length=100)]

    @field_validator("assessments")
    @classmethod
    def unique_assessments(cls, assessments: list[Assessment]) -> list[Assessment]:
        if len({item.criterion_id for item in assessments}) != len(assessments):
            raise ValueError("a reviewer can assess each criterion once")
        return assessments


class RubricAdjudication(Contract):
    criterion_id: Slug
    adjudicator: Text
    panel_sha256: Digest
    score: RawScore
    rationale: Text
    evidence: Annotated[list[EvidenceRef], Field(min_length=1, max_length=32)]


class RubricPanel(Contract):
    schema_version: Literal["artifact-rubric-panel/v1"] = "artifact-rubric-panel/v1"
    panel_id: Slug
    artifact_sha256: Digest
    rubric_sha256: Digest
    artifact_author: Text
    reviews: Annotated[list[RubricReview], Field(max_length=50)]
    adjudications: Annotated[list[RubricAdjudication], Field(max_length=100)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def validate_panel(self) -> RubricPanel:
        artifact_author = identity_key(self.artifact_author)
        reviewers = [identity_key(review.reviewer) for review in self.reviews]
        reviewer_keys = set(reviewers)
        if artifact_author in reviewer_keys or len(reviewer_keys) != len(reviewers):
            raise ValueError("reviewer identities must be unique and independent of the author")
        for review in self.reviews:
            if (review.artifact_sha256, review.rubric_sha256) != (
                self.artifact_sha256,
                self.rubric_sha256,
            ):
                raise ValueError("review refers to different artifact or rubric evidence")

        if len({row.criterion_id for row in self.adjudications}) != len(self.adjudications):
            raise ValueError("a criterion can have only one adjudication")
        panel_digest = panel_review_digest(self) if self.adjudications else None
        for row in self.adjudications:
            adjudicator = identity_key(row.adjudicator)
            if adjudicator == artifact_author or adjudicator in reviewer_keys:
                raise ValueError("adjudicator must be independent of the author and reviewers")
            if row.panel_sha256 != panel_digest:
                raise ValueError("adjudication refers to different panel evidence")
        return self


class CriterionResult(Contract):
    criterion_id: Slug
    status: CriterionState
    score: RawScore | None
    normalized_score: float | None
    weight: int
    rated_reviews: int
    abstentions: int
    missing_reviews: int
    evidence_references: int
    distinct_scores: list[RawScore]
    blocker: Literal["pass", "fail", "unresolved"] | None


class RubricReport(Contract):
    schema_version: Literal["artifact-rubric-report/v1"] = "artifact-rubric-report/v1"
    verdict: Literal["pass", "fail", "inconclusive"]
    reason: Literal[
        "blocker-failed",
        "blocker-unresolved",
        "coverage-insufficient",
        "threshold-met",
        "threshold-unreachable",
        "threshold-uncertain",
    ]
    artifact_sha256: Digest
    rubric_sha256: Digest
    panel_sha256: Digest
    review_set_sha256: Digest
    pass_threshold_bps: BasisPoints
    minimum_coverage_bps: BasisPoints
    minimum_reviewers: int
    weight_covered: int
    weight_total: int
    coverage: float
    score_lower_bound: float
    score_upper_bound: float
    criteria: list[CriterionResult]
    limitations: list[str]


def panel_review_digest(panel: RubricPanel) -> str:
    """Bind adjudications to the exact submitted review set, excluding adjudications."""
    return digest(panel.model_dump(mode="json", exclude={"adjudications"}))


def _normalize(criterion: Criterion, score: int) -> Fraction:
    if not criterion.min_score <= score <= criterion.max_score:
        raise ValueError(f"criterion score out of bounds: {criterion.id}")
    return Fraction(score - criterion.min_score, criterion.max_score - criterion.min_score)


def _criterion_result(
    criterion: Criterion,
    assessments: list[Assessment],
    adjudication: RubricAdjudication | None,
    reviewer_count: int,
    minimum_reviewers: int,
) -> tuple[CriterionResult, Fraction | None]:
    ratings = [row.score for row in assessments if row.score is not None]
    distinct = sorted(set(ratings))
    for value in distinct:
        _normalize(criterion, value)

    score = None
    if len(ratings) < minimum_reviewers:
        state: CriterionState = "insufficient-reviews"
    elif len(distinct) == 1:
        state = "consensus"
        score = distinct[0]
    else:
        state = "disputed"
    evidence_references = sum(len(row.evidence) for row in assessments)
    if adjudication is not None:
        if state != "disputed":
            raise ValueError(
                f"adjudication requires conflicting ratings with quorum: {criterion.id}"
            )
        state = "adjudicated"
        score = adjudication.score
        evidence_references += len(adjudication.evidence)

    normalized = _normalize(criterion, score) if score is not None else None
    blocker = None
    if criterion.blocker_min_score is not None:
        if score is None:
            blocker = "unresolved"
        elif score >= criterion.blocker_min_score:
            blocker = "pass"
        else:
            blocker = "fail"
    return (
        CriterionResult(
            criterion_id=criterion.id,
            status=state,
            score=score,
            normalized_score=float(normalized) if normalized is not None else None,
            weight=criterion.weight,
            rated_reviews=len(ratings),
            abstentions=len(assessments) - len(ratings),
            missing_reviews=reviewer_count - len(assessments),
            evidence_references=evidence_references,
            distinct_scores=distinct,
            blocker=blocker,
        ),
        normalized,
    )


def aggregate_rubric(rubric: Rubric, panel: RubricPanel, *, artifact_sha256: str) -> RubricReport:
    """Grade frozen ratings. Missing evidence cannot improve the lower score bound."""
    rubric = Rubric.model_validate(rubric.model_dump(mode="python"))
    panel = RubricPanel.model_validate(panel.model_dump(mode="python"))
    if artifact_sha256 != panel.artifact_sha256:
        raise ValueError("panel refers to different artifact bytes")
    if digest(rubric) != panel.rubric_sha256:
        raise ValueError("panel refers to a different rubric")

    assessments: dict[str, list[Assessment]] = {criterion.id: [] for criterion in rubric.criteria}
    for review in panel.reviews:
        for row in review.assessments:
            if row.criterion_id not in assessments:
                raise ValueError("review assesses an unknown criterion")
            assessments[row.criterion_id].append(row)
    adjudications = {row.criterion_id: row for row in panel.adjudications}
    if adjudications.keys() - assessments.keys():
        raise ValueError("adjudication refers to an unknown criterion")

    results: list[CriterionResult] = []
    weighted = Fraction(0)
    covered = 0
    total = sum(criterion.weight for criterion in rubric.criteria)
    for criterion in rubric.criteria:
        result, normalized = _criterion_result(
            criterion,
            assessments[criterion.id],
            adjudications.get(criterion.id),
            len(panel.reviews),
            rubric.minimum_reviewers,
        )
        results.append(result)
        if normalized is not None:
            weighted += normalized * criterion.weight
            covered += criterion.weight
    coverage = Fraction(covered, total)
    lower = weighted / total
    upper = (weighted + total - covered) / total
    threshold = Fraction(rubric.pass_threshold_bps, 10_000)
    blockers = Counter(result.blocker for result in results)
    if blockers["fail"]:
        verdict, reason = "fail", "blocker-failed"
    elif blockers["unresolved"]:
        verdict, reason = "inconclusive", "blocker-unresolved"
    elif coverage < Fraction(rubric.minimum_coverage_bps, 10_000):
        verdict, reason = "inconclusive", "coverage-insufficient"
    elif lower >= threshold:
        verdict, reason = "pass", "threshold-met"
    elif upper < threshold:
        verdict, reason = "fail", "threshold-unreachable"
    else:
        verdict, reason = "inconclusive", "threshold-uncertain"

    return RubricReport(
        verdict=verdict,
        reason=reason,
        artifact_sha256=panel.artifact_sha256,
        rubric_sha256=panel.rubric_sha256,
        panel_sha256=digest(panel),
        review_set_sha256=panel_review_digest(panel),
        pass_threshold_bps=rubric.pass_threshold_bps,
        minimum_coverage_bps=rubric.minimum_coverage_bps,
        minimum_reviewers=rubric.minimum_reviewers,
        weight_covered=covered,
        weight_total=total,
        coverage=float(coverage),
        score_lower_bound=float(lower),
        score_upper_bound=float(upper),
        criteria=results,
        limitations=[
            (
                "Artifact bytes and rubric evidence are digest-bound. Evidence locations and "
                "reviewer independence declarations need operator verification."
            ),
            (
                "Independent studies are required to establish rubric validity and evaluator "
                "agreement in a wider population."
            ),
        ],
    )
