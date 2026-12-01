"""Bind blinded candidate labels to a frozen task, submission, and private review plan."""

from __future__ import annotations

import hmac
from collections import Counter
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import (
    Attempt,
    BenchmarkCase,
    Contract,
    Digest,
    Slug,
    Text,
    canonical,
    digest,
    identity_key,
)
from .oracle_study import (
    CandidateKind,
    CandidatePanel,
    Label,
    LabeledCandidate,
    Sampling,
    audit_study,
    check_sampling_groups,
)


class ReviewProposal(Contract):
    id: Slug
    task_id: Slug
    candidate_author: Text
    kind: CandidateKind = "candidate"
    critical: bool = False
    changes: dict[str, str | None]


class BlindReviewPlan(Contract):
    schema_version: Literal["blind-review-plan/v1"]
    panel_id: Slug
    suite_digest: Digest
    blinding_key: Digest
    sampling: Sampling = "curated"
    sampling_plan: Text
    review_protocol: Text
    proposals: Annotated[list[ReviewProposal], Field(min_length=1, max_length=10_000)]

    @model_validator(mode="after")
    def unique_proposals(self) -> BlindReviewPlan:
        if len({row.id for row in self.proposals}) != len(self.proposals):
            raise ValueError("duplicate proposal ID")
        if len({(row.task_id, digest(row.changes)) for row in self.proposals}) != len(
            self.proposals
        ):
            raise ValueError("duplicate proposed changes for the same task")
        return self


class ReviewLabel(Contract):
    label: Label
    rationale: Text


class BlindReviewLabels(Contract):
    schema_version: Literal["blind-review-labels/v1"]
    packet_sha256: Digest
    reviewer: Text
    labels: Annotated[dict[Digest, ReviewLabel], Field(min_length=1, max_length=10_000)]


def _packet(public: PublicBundle, private: PrivateBundle, plan: BlindReviewPlan):
    plan = BlindReviewPlan.model_validate(plan.model_dump(mode="python"))
    if plan.suite_digest != digest(public):
        raise ValueError("blind review plan belongs to a different suite")
    cases = {case.task.id: case for case in matching_cases(public, private)}
    key = bytes.fromhex(plan.blinding_key)

    def opaque(purpose: str, value: str) -> str:
        return hmac.digest(key, canonical([purpose, plan.panel_id, value]), "sha256").hex()

    tasks = {}
    candidates = {}
    proposals = {}
    case_digests = {}
    for row in plan.proposals:
        if row.task_id not in cases:
            raise ValueError(f"{row.id}: task is outside the review suite")
        task = cases[row.task_id].task
        task_ref = opaque("task", row.task_id)
        if task_ref not in tasks:
            case_digests[row.task_id] = digest(cases[row.task_id])
            tasks[task_ref] = task.model_dump(
                mode="json",
                include={"environment", "prompt", "inputs", "permitted_actions", "limits"},
            )
        review_id = opaque("candidate", row.id)
        candidates[review_id] = {"task": task_ref, "changes": row.changes}
        proposals[review_id] = row
    packet = {
        "schema_version": "blind-review-packet/v1",
        "plan_commitment": opaque("plan", digest([digest(plan), case_digests])),
        "tasks": tasks,
        "candidates": candidates,
    }
    return packet, cases, proposals


def make_review_packet(public: PublicBundle, private: PrivateBundle, plan: BlindReviewPlan) -> dict:
    packet, _, _ = _packet(public, private, plan)
    return {"packet_sha256": digest(packet), **packet}


def check_blind_sampling(
    public: PublicBundle, private: PrivateBundle, plan: BlindReviewPlan
) -> dict:
    """Check planned candidate groups against the exact review packet without grading."""
    packet, cases, proposals = _packet(public, private, plan)
    sampled_tasks = [item.task_id for item in proposals.values() if item.kind == "candidate"]
    groups, reasons = check_sampling_groups(sampled_tasks, cases)
    return {
        "schema_version": "blind-sampling-preflight/v1",
        "packet_sha256": digest(packet),
        "suite_sha256": plan.suite_digest,
        "declared_sampling": plan.sampling,
        "candidate_rows": len(sampled_tasks),
        "proposals_by_kind": dict(sorted(Counter(row.kind for row in proposals.values()).items())),
        "group_coverage": groups,
        "group_screen_passed": not reasons,
        "group_screen_reasons": reasons,
        "row_level_intervals_possible": plan.sampling == "independent-candidates" and not reasons,
        "limitations": [
            "Preflight uses frozen group metadata without labels or grader results.",
            "Passing the group screen does not establish representative independent sampling.",
        ],
    }


def _validate_labels(
    labels: BlindReviewLabels, packet_sha256: str, proposals: dict[str, ReviewProposal]
) -> BlindReviewLabels:
    labels = BlindReviewLabels.model_validate(labels.model_dump(mode="python"))
    if labels.packet_sha256 != packet_sha256:
        raise ValueError("review labels belong to a different packet")
    if labels.labels.keys() != proposals.keys():
        raise ValueError("review labels must cover every packet candidate exactly once")
    return labels


def _audit_decisions(
    public: PublicBundle,
    private: PrivateBundle,
    plan: BlindReviewPlan,
    cases: dict[str, BenchmarkCase],
    proposals: dict[str, ReviewProposal],
    decisions: dict[str, tuple[str, ReviewLabel]],
    *,
    withhold_on_abstention: bool = False,
) -> tuple[dict, list[dict]]:
    equivalence = {"valid": "equivalent", "invalid": "non-equivalent", "abstain": "unresolved"}
    candidates = []
    control_conflicts = []
    for review_id, proposal in proposals.items():
        case = cases[proposal.task_id]
        reviewer, decision = decisions[review_id]
        label = decision.label
        expected = {"positive-control": "valid", "negative-control": "invalid"}.get(proposal.kind)
        if expected is not None and label not in (expected, "abstain"):
            control_conflicts.append(
                {"candidate": review_id, "expected_label": expected, "reviewed_label": label}
            )
            label = "abstain"
        candidates.append(
            LabeledCandidate(
                id=proposal.id,
                task_id=proposal.task_id,
                task_digest=digest(case.task),
                case_digest=digest(case),
                candidate_author=proposal.candidate_author,
                reviewer=reviewer,
                kind=proposal.kind,
                label=label,
                critical=proposal.critical and label != "valid",
                mutant_equivalence=equivalence[label] if proposal.kind == "mutant" else None,
                rationale=decision.rationale,
                attempt=Attempt(status="submitted", changes=proposal.changes),
            )
        )
    panel = CandidatePanel(
        panel_id=plan.panel_id,
        suite_digest=plan.suite_digest,
        sampling=plan.sampling,
        sampling_plan=plan.sampling_plan,
        review_protocol=plan.review_protocol,
        candidates=candidates,
    )
    return audit_study(
        public, private, panel, withhold_on_any_abstention=withhold_on_abstention
    ), control_conflicts


def audit_blind_review(
    public: PublicBundle, private: PrivateBundle, plan: BlindReviewPlan, labels: BlindReviewLabels
) -> dict:
    packet, cases, proposals = _packet(public, private, plan)
    labels = _validate_labels(labels, digest(packet), proposals)
    report, control_conflicts = _audit_decisions(
        public,
        private,
        plan,
        cases,
        proposals,
        {ref: (labels.reviewer, decision) for ref, decision in labels.labels.items()},
    )
    return {
        **report,
        "blinded_review": {
            "packet_sha256": labels.packet_sha256,
            "labels_sha256": digest(labels),
            "control_label_conflicts": control_conflicts,
        },
    }


class BlindAdjudication(Contract):
    schema_version: Literal["blind-review-adjudication/v1"]
    packet_sha256: Digest
    ballot_sha256: Annotated[list[Digest], Field(min_length=2, max_length=2)]
    adjudicator: Text
    labels: Annotated[dict[Digest, ReviewLabel], Field(min_length=1, max_length=10_000)]


def _agreement(matrix: dict[str, dict[str, int]]) -> dict:
    labels = ("valid", "invalid")
    total = sum(matrix[a][b] for a in labels for b in labels)
    agreed = sum(matrix[label][label] for label in labels)
    # Calculate chance agreement in counts to keep the degenerate check exact.
    expected = sum(
        sum(matrix[a][b] for b in labels) * sum(matrix[b][a] for b in labels) for a in labels
    )
    scale = total**2 - expected
    return {
        "conclusive_pairs": total,
        "conclusive_agreements": agreed,
        "observed_agreement": agreed / total if total else None,
        "cohen_kappa": (agreed * total - expected) / scale if scale else None,
        "label_matrix": matrix,
    }


def _original_ballots(
    packet_sha256: str,
    cases: dict[str, BenchmarkCase],
    proposals: dict[str, ReviewProposal],
    first: BlindReviewLabels,
    second: BlindReviewLabels,
) -> tuple[list[BlindReviewLabels], set[str], set[str]]:
    ballots = sorted(
        [_validate_labels(item, packet_sha256, proposals) for item in (first, second)],
        key=lambda item: identity_key(item.reviewer),
    )
    left, right = ballots
    reviewers = {identity_key(item.reviewer) for item in ballots}
    authors = {
        identity_key(author)
        for proposal in proposals.values()
        for author in (
            proposal.candidate_author,
            cases[proposal.task_id].private.oracle.author,
            cases[proposal.task_id].private.witness.author,
        )
    }
    if len(reviewers) != 2 or reviewers & authors:
        raise ValueError("panel requires two distinct reviewers independent of the authors")

    pending = {
        ref
        for ref in proposals
        if left.labels[ref].label != right.labels[ref].label or left.labels[ref].label == "abstain"
    }
    return ballots, reviewers | authors, pending


def make_adjudication_packet(
    public: PublicBundle,
    private: PrivateBundle,
    plan: BlindReviewPlan,
    first: BlindReviewLabels,
    second: BlindReviewLabels,
) -> dict:
    """Project only unsettled submissions and anonymous reviews without evaluating candidates."""
    packet, cases, proposals = _packet(public, private, plan)
    packet_sha256 = digest(packet)
    ballots, _, pending = _original_ballots(packet_sha256, cases, proposals, first, second)
    candidates = {}
    tasks = {}
    for ref in sorted(pending):
        candidate = packet["candidates"][ref]
        task_ref = candidate["task"]
        tasks[task_ref] = packet["tasks"][task_ref]
        candidates[ref] = {
            **candidate,
            "original_labels": [ballot.labels[ref].model_dump(mode="json") for ballot in ballots],
        }
    projection = {
        "schema_version": "blind-adjudication-packet/v1",
        "packet_sha256": packet_sha256,
        "ballot_sha256": [digest(ballot) for ballot in ballots],
        "tasks": tasks,
        "candidates": candidates,
    }
    return {"projection_sha256": digest(projection), **projection}


def audit_blind_panel(
    public: PublicBundle,
    private: PrivateBundle,
    plan: BlindReviewPlan,
    first: BlindReviewLabels,
    second: BlindReviewLabels,
    adjudication: BlindAdjudication | None = None,
) -> dict:
    """Measure agreement before adjudication and audit only resolved labels."""
    packet, cases, proposals = _packet(public, private, plan)
    packet_sha256 = digest(packet)
    ballots, participants, pending = _original_ballots(
        packet_sha256, cases, proposals, first, second
    )
    left, right = ballots
    ballot_digests = [digest(item) for item in ballots]
    if adjudication is not None:
        adjudication = BlindAdjudication.model_validate(adjudication.model_dump(mode="python"))
        if identity_key(adjudication.adjudicator) in participants:
            raise ValueError("adjudicator must differ from both reviewers and the authors")
        if adjudication.packet_sha256 != packet_sha256 or sorted(
            adjudication.ballot_sha256
        ) != sorted(ballot_digests):
            raise ValueError("adjudication belongs to a different packet or original ballots")
        if adjudication.labels.keys() != pending:
            raise ValueError("adjudication must cover exactly the unresolved candidates")

    labels = ("valid", "invalid", "abstain")
    matrix = {a: dict.fromkeys(labels, 0) for a in labels}
    outcomes = []
    decisions = {}
    for ref in sorted(proposals):
        a, b = left.labels[ref], right.labels[ref]
        matrix[a.label][b.label] += 1
        if ref not in pending:
            reviewer, decision = left.reviewer, a
            source = "agreement"
        elif adjudication is None:
            reviewer = left.reviewer
            decision = ReviewLabel(label="abstain", rationale="Independent review unresolved.")
            source = "unresolved"
        else:
            reviewer, decision = adjudication.adjudicator, adjudication.labels[ref]
            source = "adjudication"
        decisions[ref] = (reviewer, decision)
        outcomes.append(
            {
                "candidate": ref,
                "original_labels": [a.model_dump(), b.model_dump()],
                "final_review": decision.model_dump(),
                "source": source,
            }
        )

    report, conflicts = _audit_decisions(
        public, private, plan, cases, proposals, decisions, withhold_on_abstention=True
    )
    return {
        **report,
        "blinded_panel": {
            "packet_sha256": packet_sha256,
            "reviewers": [item.reviewer for item in ballots],
            "ballot_sha256": ballot_digests,
            "adjudicator": adjudication.adjudicator if adjudication else None,
            "adjudication_sha256": digest(adjudication) if adjudication else None,
            "agreement": _agreement(matrix),
            "required_adjudication": len(pending),
            "declared_sampling": plan.sampling,
            "inference_withheld": plan.sampling != report["sampling"],
            "unresolved_after_adjudication": report["confusion"]["abstain"],
            "control_label_conflicts": conflicts,
            "outcomes": outcomes,
        },
    }
