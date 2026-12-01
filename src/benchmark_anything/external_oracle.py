"""Pair native and externally recorded verdicts on a frozen candidate packet."""

from collections import Counter
from typing import Annotated, Literal

from pydantic import Field

from . import __version__
from .blind_review import (
    BlindAdjudication,
    BlindReviewLabels,
    BlindReviewPlan,
    _packet,
    audit_blind_panel,
)
from .bundles import PrivateBundle, PublicBundle
from .contracts import Contract, Digest, Text, digest
from .oracle_comparison import paired_transition

ExternalStatus = Literal["pass", "fail", "error"]


class ExternalOracleVerdicts(Contract):
    schema_version: Literal["external-oracle-verdicts/v1"]
    packet_sha256: Digest
    evaluator: Text
    evaluator_version: Text
    configuration_sha256: Digest
    outcomes: Annotated[dict[Digest, ExternalStatus], Field(min_length=1, max_length=10_000)]


def compare_external_oracle(
    public: PublicBundle,
    private: PrivateBundle,
    plan: BlindReviewPlan,
    first: BlindReviewLabels,
    second: BlindReviewLabels,
    verdicts: ExternalOracleVerdicts,
    adjudication: BlindAdjudication | None = None,
) -> dict:
    """Audit native scoring and pair it with operator-supplied external outcomes."""
    verdicts = ExternalOracleVerdicts.model_validate(verdicts.model_dump(mode="python"))
    packet, _, proposals = _packet(public, private, plan)
    if verdicts.packet_sha256 != digest(packet):
        raise ValueError("external verdicts belong to a different packet")
    if verdicts.outcomes.keys() != proposals.keys():
        raise ValueError("external verdicts must account for every packet candidate exactly once")

    native = audit_blind_panel(public, private, plan, first, second, adjudication)
    rows = {row["id"]: row for row in native["outcomes"]}
    native_counts: Counter[str] = Counter()
    external_counts: Counter[str] = Counter()
    transitions: Counter[str] = Counter()
    outcomes = []
    for ref, proposal in sorted(proposals.items()):
        row = rows[proposal.id]
        native_comparison = row["comparison"]
        status = verdicts.outcomes[ref]
        external_comparison = None
        if row["label"] == "abstain":
            transition = "abstain"
        elif status == "error":
            transition = "external_error"
        else:
            if row["label"] == "valid":
                external_comparison = "true_accept" if status == "pass" else "false_reject"
            else:
                external_comparison = "false_accept" if status == "pass" else "true_reject"
            native_counts[native_comparison] += 1
            external_counts[external_comparison] += 1
            transition = paired_transition(native_comparison, external_comparison)
        transitions[transition] += 1
        outcomes.append(
            {
                "id": proposal.id,
                "task_id": row["task_id"],
                "kind": row["kind"],
                "label": row["label"],
                "critical": row["critical"],
                "native": {"status": row["oracle_status"], "comparison": native_comparison},
                "external": {"status": status, "comparison": external_comparison},
                "transition": transition,
            }
        )

    cells = ("true_accept", "true_reject", "false_accept", "false_reject")
    panel = native["blinded_panel"]
    return {
        "schema_version": "external-oracle-comparison/v1",
        "package_version": __version__,
        "suite_sha256": native["suite_digest"],
        "packet_sha256": verdicts.packet_sha256,
        "ballot_sha256": panel["ballot_sha256"],
        "adjudication_sha256": panel["adjudication_sha256"],
        "external_evaluator": {
            "name": verdicts.evaluator,
            "version": verdicts.evaluator_version,
            "configuration_sha256": verdicts.configuration_sha256,
            "verdicts_sha256": digest(verdicts),
        },
        "scored_pairs": native_counts.total(),
        "sampling_diagnostics": native["sampling_diagnostics"],
        "external_errors": sum(status == "error" for status in verdicts.outcomes.values()),
        "control_label_conflicts": panel["control_label_conflicts"],
        "native_on_scored_pairs": {name: native_counts[name] for name in cells},
        "external_on_scored_pairs": {name: external_counts[name] for name in cells},
        "transitions": {
            name: transitions[name]
            for name in (
                "both_correct",
                "same_error",
                "fixed",
                "regression",
                "abstain",
                "external_error",
            )
        },
        "outcomes": sorted(outcomes, key=lambda row: row["id"]),
        "limitations": [
            "The operator supplies and attests the external verdicts, scorer configuration, and controls.",
            "Packet matching establishes the reviewed input identity. The external run is not reproduced here.",
            "Errors and abstentions are excluded from both paired denominators. These counts are descriptive.",
            "Keep reports containing protected task IDs and outcomes private.",
        ],
    }
