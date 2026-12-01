"""Regrade one frozen blinded panel across two oracle configurations."""

from collections import Counter
from typing import Annotated, Literal

from pydantic import Field

from . import __version__
from .blind_review import (
    BlindAdjudication,
    BlindReviewLabels,
    BlindReviewPlan,
    audit_blind_panel,
    make_review_packet,
)
from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, BenchmarkCase, Contract, Digest, digest, identity_key
from .evaluator import judge

Bundle = tuple[PublicBundle, PrivateBundle]
Count = Annotated[int, Field(ge=0, le=10_000)]


class OracleComparisonCriteria(Contract):
    minimum_valid_pairs: Annotated[int, Field(ge=1, le=10_000)] = 1
    minimum_invalid_pairs: Annotated[int, Field(ge=1, le=10_000)] = 1
    minimum_fixed: Count = 1
    maximum_regressions: Count = 0
    maximum_false_accepts: Count = 0
    maximum_false_rejects: Count = 0


class OracleComparisonRegistration(Contract):
    schema_version: Literal["oracle-comparison-registration/v1"]
    package_version: str
    baseline_sha256: Digest
    challenger_sha256: Digest
    packet_sha256: Digest
    criteria: OracleComparisonCriteria


def _match_tasks(
    baseline: Bundle, challenger: Bundle, plan: BlindReviewPlan
) -> dict[str, BenchmarkCase]:
    baseline_cases = {case.task.id: case for case in matching_cases(*baseline)}
    challenger_cases = {case.task.id: case for case in matching_cases(*challenger)}
    task_ids = {proposal.task_id for proposal in plan.proposals}
    committed_fields = {"oracle_ref", "witness_ref"}
    for task_id in sorted(task_ids):
        original = baseline_cases.get(task_id)
        revised = challenger_cases.get(task_id)
        if original is None or revised is None:
            raise ValueError(f"{task_id}: comparison requires the task in both workspaces")
        if original.task.model_dump(exclude=committed_fields) != revised.task.model_dump(
            exclude=committed_fields
        ):
            raise ValueError(f"{task_id}: public task changed between oracle configurations")
    return {task_id: challenger_cases[task_id] for task_id in sorted(task_ids)}


def _registration(
    baseline: Bundle,
    challenger: Bundle,
    plan: BlindReviewPlan,
    criteria: OracleComparisonCriteria,
) -> OracleComparisonRegistration:
    return OracleComparisonRegistration(
        schema_version="oracle-comparison-registration/v1",
        package_version=__version__,
        baseline_sha256=digest(baseline[0]),
        challenger_sha256=digest(challenger[0]),
        packet_sha256=make_review_packet(*baseline, plan)["packet_sha256"],
        criteria=criteria,
    )


def register_oracle_comparison(
    baseline: Bundle,
    challenger: Bundle,
    plan: BlindReviewPlan,
    criteria: OracleComparisonCriteria,
) -> OracleComparisonRegistration:
    """Freeze the exact comparison inputs and limits without reading labels or grading."""
    _match_tasks(baseline, challenger, plan)
    return _registration(baseline, challenger, plan, criteria)


def _gate(report: dict, registration: OracleComparisonRegistration) -> dict:
    criteria = registration.criteria
    challenger = report["challenger"]
    transitions = report["transitions"]
    critical = sum(
        row["critical"] and row["challenger"]["comparison"] == "false_accept"
        for row in report["outcomes"]
    )

    def maximum(observed: int, limit: int) -> dict:
        return {
            "observed": observed,
            "maximum": limit,
            "status": "REJECT" if observed > limit else "ACCEPT",
        }

    coverage = [
        challenger["true_accept"] + challenger["false_reject"],
        challenger["true_reject"] + challenger["false_accept"],
    ]
    pending = transitions["abstain"]
    insufficient = (
        coverage[0] < criteria.minimum_valid_pairs or coverage[1] < criteria.minimum_invalid_pairs
    )
    checks = {
        "minimum_valid_pairs": {
            "observed": coverage[0],
            "minimum": criteria.minimum_valid_pairs,
            "status": "ACCEPT" if coverage[0] >= criteria.minimum_valid_pairs else "INCONCLUSIVE",
        },
        "minimum_invalid_pairs": {
            "observed": coverage[1],
            "minimum": criteria.minimum_invalid_pairs,
            "status": "ACCEPT" if coverage[1] >= criteria.minimum_invalid_pairs else "INCONCLUSIVE",
        },
        "resolved_labels": {"observed": pending, "status": "INCONCLUSIVE" if pending else "ACCEPT"},
        "minimum_fixed": {
            "observed": transitions["fixed"],
            "minimum": criteria.minimum_fixed,
            "status": (
                "ACCEPT"
                if transitions["fixed"] >= criteria.minimum_fixed
                else "INCONCLUSIVE"
                if pending or insufficient
                else "REJECT"
            ),
        },
        "maximum_regressions": maximum(transitions["regression"], criteria.maximum_regressions),
        "maximum_false_accepts": maximum(
            challenger["false_accept"], criteria.maximum_false_accepts
        ),
        "maximum_false_rejects": maximum(
            challenger["false_reject"], criteria.maximum_false_rejects
        ),
        "critical_false_accepts": maximum(critical, 0),
    }
    statuses = {check["status"] for check in checks.values()}
    decision = next(status for status in ("REJECT", "INCONCLUSIVE", "ACCEPT") if status in statuses)
    return {
        "registration_sha256": digest(registration),
        "decision": decision,
        "checks": checks,
        "scope": "Fixed reviewed panel. The digest establishes identity, and the operator records timing.",
    }


def paired_transition(baseline: str, challenger: str) -> str:
    """Classify a paired change between graders against the same conclusive label."""
    if challenger == baseline:
        return "same_error" if challenger.startswith("false_") else "both_correct"
    return "regression" if challenger.startswith("false_") else "fixed"


def compare_oracles(
    baseline: tuple[PublicBundle, PrivateBundle],
    challenger: tuple[PublicBundle, PrivateBundle],
    plan: BlindReviewPlan,
    first: BlindReviewLabels,
    second: BlindReviewLabels,
    adjudication: BlindAdjudication | None = None,
    *,
    registration: OracleComparisonRegistration | None = None,
    registration_sha256: str | None = None,
) -> dict:
    """Keep the public task and submitted changes fixed while changing the oracle."""
    challenger_cases = _match_tasks(baseline, challenger, plan)
    if (registration is None) != (registration_sha256 is None):
        raise ValueError("registered comparisons require both a registration and its frozen digest")
    if registration is not None:
        registration = OracleComparisonRegistration.model_validate(
            registration.model_dump(mode="python")
        )
        if digest(registration) != registration_sha256:
            raise ValueError("registration digest differs from the frozen value")
        if registration != _registration(baseline, challenger, plan, registration.criteria):
            raise ValueError("registration differs from this suite pair, packet or package version")
    participants = {identity_key(first.reviewer), identity_key(second.reviewer)}
    if adjudication is not None:
        participants.add(identity_key(adjudication.adjudicator))
    for task_id, case in challenger_cases.items():
        if participants & {
            identity_key(case.private.oracle.author),
            identity_key(case.private.witness.author),
        }:
            raise ValueError(f"{task_id}: reviewer or adjudicator authored the challenger case")

    reference = audit_blind_panel(*baseline, plan, first, second, adjudication)
    proposals = {proposal.id: proposal for proposal in plan.proposals}
    outcomes = []
    baseline_counts: Counter[str] = Counter()
    challenger_counts: Counter[str] = Counter()
    transitions: Counter[str] = Counter()
    for row in reference["outcomes"]:
        proposal = proposals[row["id"]]
        case = challenger_cases[proposal.task_id]
        status = None
        original_comparison = row["comparison"]
        label = row["label"]
        if label == "abstain":
            comparison = transition = "abstain"
        else:
            attempt = Attempt(status="submitted", changes=proposal.changes)
            status, _ = judge(case.task, case.private.oracle, attempt)
            accepted = status == "pass"
            if label == "valid":
                comparison = "true_accept" if accepted else "false_reject"
            else:
                comparison = "false_accept" if accepted else "true_reject"
            transition = paired_transition(original_comparison, comparison)
        baseline_counts[original_comparison] += 1
        challenger_counts[comparison] += 1
        transitions[transition] += 1
        outcomes.append(
            {
                "id": row["id"],
                "task_id": row["task_id"],
                "kind": row["kind"],
                "label": label,
                "critical": row["critical"],
                "baseline": {"status": row["oracle_status"], "comparison": original_comparison},
                "challenger": {"status": status, "comparison": comparison},
                "transition": transition,
            }
        )

    cells = ("true_accept", "true_reject", "false_accept", "false_reject", "abstain")
    panel = reference["blinded_panel"]
    report = {
        "schema_version": "oracle-comparison/v1",
        "package_version": __version__,
        "suite_sha256": {"baseline": digest(baseline[0]), "challenger": digest(challenger[0])},
        "packet_sha256": panel["packet_sha256"],
        "ballot_sha256": panel["ballot_sha256"],
        "adjudication_sha256": panel["adjudication_sha256"],
        "matched_tasks": len(challenger_cases),
        "sampling_diagnostics": reference["sampling_diagnostics"],
        "scored_pairs": len(outcomes) - transitions["abstain"],
        "control_label_conflicts": panel["control_label_conflicts"],
        "baseline": {name: baseline_counts[name] for name in cells},
        "challenger": {name: challenger_counts[name] for name in cells},
        "transitions": {
            name: transitions[name]
            for name in ("both_correct", "same_error", "fixed", "regression", "abstain")
        },
        "critical_regressions": [
            row["id"] for row in outcomes if row["critical"] and row["transition"] == "regression"
        ],
        "outcomes": outcomes,
        "limitations": [
            "Descriptive paired counts for this fixed panel. No population inference.",
            "The report includes task IDs and grading outcomes. Keep protected results private.",
        ],
    }
    if registration is not None:
        report["gate"] = _gate(report, registration)
    return report
