"""Bind blinded candidate labels to a frozen task, submission, and private review plan."""

from __future__ import annotations

import hmac
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, Contract, Digest, Slug, Text, canonical, digest
from .oracle_study import (
    CandidateKind,
    CandidatePanel,
    Label,
    LabeledCandidate,
    Sampling,
    audit_study,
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


def audit_blind_review(
    public: PublicBundle, private: PrivateBundle, plan: BlindReviewPlan, labels: BlindReviewLabels
) -> dict:
    labels = BlindReviewLabels.model_validate(labels.model_dump(mode="python"))
    packet, cases, proposals = _packet(public, private, plan)
    if labels.packet_sha256 != digest(packet):
        raise ValueError("review labels belong to a different packet")
    if labels.labels.keys() != proposals.keys():
        raise ValueError("review labels must cover every packet candidate exactly once")

    equivalence = {"valid": "equivalent", "invalid": "non-equivalent", "abstain": "unresolved"}
    candidates = []
    control_conflicts = []
    for review_id, proposal in proposals.items():
        case = cases[proposal.task_id]
        decision = labels.labels[review_id]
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
                reviewer=labels.reviewer,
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
    return {
        **audit_study(public, private, panel),
        "blinded_review": {
            "packet_sha256": labels.packet_sha256,
            "labels_sha256": digest(labels),
            "control_label_conflicts": control_conflicts,
        },
    }
