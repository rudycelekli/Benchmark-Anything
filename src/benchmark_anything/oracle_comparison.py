"""Regrade one frozen blinded panel across two oracle configurations."""

from collections import Counter

from . import __version__
from .blind_review import (
    BlindAdjudication,
    BlindReviewLabels,
    BlindReviewPlan,
    audit_blind_panel,
)
from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, digest, identity_key
from .evaluator import judge


def compare_oracles(
    baseline: tuple[PublicBundle, PrivateBundle],
    challenger: tuple[PublicBundle, PrivateBundle],
    plan: BlindReviewPlan,
    first: BlindReviewLabels,
    second: BlindReviewLabels,
    adjudication: BlindAdjudication | None = None,
) -> dict:
    """Keep the public task and submitted changes fixed while changing the oracle."""
    baseline_cases = {case.task.id: case for case in matching_cases(*baseline)}
    challenger_cases = {case.task.id: case for case in matching_cases(*challenger)}
    task_ids = {proposal.task_id for proposal in plan.proposals}
    committed_fields = {"oracle_ref", "witness_ref"}
    participants = {identity_key(first.reviewer), identity_key(second.reviewer)}
    if adjudication is not None:
        participants.add(identity_key(adjudication.adjudicator))
    for task_id in sorted(task_ids):
        original = baseline_cases.get(task_id)
        revised = challenger_cases.get(task_id)
        if original is None or revised is None:
            raise ValueError(f"{task_id}: comparison requires the task in both workspaces")
        if original.task.model_dump(exclude=committed_fields) != revised.task.model_dump(
            exclude=committed_fields
        ):
            raise ValueError(f"{task_id}: public task changed between oracle configurations")
        if participants & {
            identity_key(revised.private.oracle.author),
            identity_key(revised.private.witness.author),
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
            if comparison == original_comparison:
                transition = "same_error" if comparison.startswith("false_") else "both_correct"
            else:
                transition = "regression" if comparison.startswith("false_") else "fixed"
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
    return {
        "schema_version": "oracle-comparison/v1",
        "package_version": __version__,
        "suite_sha256": {"baseline": digest(baseline[0]), "challenger": digest(challenger[0])},
        "packet_sha256": panel["packet_sha256"],
        "ballot_sha256": panel["ballot_sha256"],
        "adjudication_sha256": panel["adjudication_sha256"],
        "matched_tasks": len(task_ids),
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
