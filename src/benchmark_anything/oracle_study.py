"""Assess oracle outcomes against a frozen panel of independently supplied labels."""

from __future__ import annotations

from collections import Counter, defaultdict
from math import exp, expm1, fsum, lgamma, log, log1p, sqrt
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, BenchmarkCase, Contract, Digest, Slug, Text, digest, identity_key
from .evaluator import judge

CandidateKind = Literal["candidate", "positive-control", "negative-control", "mutant"]
Label = Literal["valid", "invalid", "abstain"]
Equivalence = Literal["equivalent", "non-equivalent", "unresolved"]
Sampling = Literal["curated", "independent-candidates"]

_Z_95 = 1.959963984540054


class LabeledCandidate(Contract):
    id: Slug
    task_id: Slug
    task_digest: Digest
    case_digest: Digest
    candidate_author: Text
    reviewer: Text
    kind: CandidateKind
    label: Label
    critical: bool = False
    mutant_equivalence: Equivalence | None = None
    rationale: Text
    attempt: Attempt

    @field_validator("candidate_author", "reviewer", "rationale")
    @classmethod
    def require_meaningful_text(cls, value: str) -> str:
        if not identity_key(value):
            raise ValueError("candidate provenance fields must have nonblank text")
        return value

    @model_validator(mode="after")
    def validate_label(self) -> LabeledCandidate:
        if self.attempt.status != "submitted":
            raise ValueError("candidate panels contain submitted proposals")
        if identity_key(self.candidate_author) == identity_key(self.reviewer):
            raise ValueError("candidate reviewer must differ from the candidate author")
        if self.kind == "mutant":
            disposition = {
                "equivalent": "valid",
                "non-equivalent": "invalid",
                "unresolved": "abstain",
            }
            if disposition.get(self.mutant_equivalence) != self.label:
                raise ValueError("mutant equivalence and review label disagree")
        elif self.mutant_equivalence is not None:
            raise ValueError("only mutants can declare equivalence")

        expected = {"positive-control": "valid", "negative-control": "invalid"}
        if self.kind in expected and self.label not in ("abstain", expected[self.kind]):
            raise ValueError("control polarity and review label disagree")
        if self.critical and self.label == "valid":
            raise ValueError("criticality applies to invalid or unresolved outcomes")
        return self


class CandidatePanel(Contract):
    schema_version: Literal["1"] = "1"
    panel_id: Slug
    suite_digest: Digest
    sampling: Sampling = "curated"
    sampling_plan: Text
    review_protocol: Text
    candidates: Annotated[list[LabeledCandidate], Field(min_length=1, max_length=10_000)]

    @field_validator("sampling_plan", "review_protocol")
    @classmethod
    def require_plan(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("the sampling and review declarations must have nonblank text")
        return value

    @model_validator(mode="after")
    def unique_proposals(self) -> CandidatePanel:
        identifiers: set[str] = set()
        submissions: set[tuple[str, str]] = set()
        for row in self.candidates:
            if row.id in identifiers:
                raise ValueError("duplicate candidate ID")
            proposal = (row.task_id, digest(row.attempt.changes))
            if proposal in submissions:
                raise ValueError("duplicate proposed changes for the same task")
            identifiers.add(row.id)
            submissions.add(proposal)
        return self


def _metric(count: int, total: int, sampling: Sampling) -> dict:
    if not total:
        return {"numerator": count, "denominator": total, "rate": None, "interval_95": None}
    rate = count / total
    interval = None
    if sampling == "independent-candidates":
        z_squared = _Z_95**2
        scale = 1 + z_squared / total
        center = (rate + z_squared / (2 * total)) / scale
        radius = _Z_95 * sqrt(rate * (1 - rate) / total + z_squared / (4 * total**2)) / scale
        interval = [max(0.0, center - radius), min(1.0, center + radius)]
    return {"numerator": count, "denominator": total, "rate": rate, "interval_95": interval}


def _exact_upper_95(observed: int, n: int) -> float | None:
    """Invert the lower binomial tail for a one-sided Clopper–Pearson bound."""
    if not n:
        return None
    if observed == 0:
        return -expm1(log(0.05) / n)
    if observed == n:
        return 1.0
    log_factorial = lgamma(n + 1)
    coefficients = [log_factorial - lgamma(k + 1) - lgamma(n - k + 1) for k in range(observed + 1)]
    low, high = observed / n, 1.0
    for _ in range(48):
        probability = (low + high) / 2
        failure = log1p(-probability)
        ratio = log(probability) - failure
        terms = [
            coefficient + n * failure + count * ratio
            for count, coefficient in enumerate(coefficients)
        ]
        peak = max(terms)
        log_tail = peak + log(fsum(exp(term - peak) for term in terms))
        if log_tail > log(0.05):
            low = probability
        else:
            high = probability
    return high


def _mutation_summary(rows: list[dict], sampling: Sampling) -> dict:
    conclusive = [row for row in rows if row["mutant_equivalence"] != "unresolved"]
    invalid = [row for row in conclusive if row["mutant_equivalence"] == "non-equivalent"]
    killed = sum(row["comparison"] == "true_reject" for row in invalid)
    return {
        "submitted": len(rows),
        "equivalent": len(conclusive) - len(invalid),
        "non_equivalent": len(invalid),
        "unresolved": len(rows) - len(conclusive),
        "killed": killed,
        "survived": len(invalid) - killed,
        "critical_survivors": sum(
            row["critical"] and row["comparison"] == "false_accept" for row in invalid
        ),
        "kill_rate": _metric(killed, len(invalid), sampling),
        "conclusive_coverage": _metric(len(conclusive), len(rows), sampling),
    }


def _control_summary(counts: Counter, expected: str) -> dict:
    submitted = counts.total()
    return {
        "submitted": submitted,
        "expected_verdict": counts[expected],
        "opposite_verdict": submitted - counts[expected] - counts["abstain"],
        "abstained": counts["abstain"],
    }


def check_sampling_groups(
    sampled_tasks: list[str], cases: dict[str, BenchmarkCase]
) -> tuple[dict, list[str]]:
    """Describe known overlap using the case metadata bound to the frozen workspace."""
    group_sizes = {
        "task": Counter(sampled_tasks),
        "source": Counter(cases[task_id].private.source_group for task_id in sampled_tasks),
        "template": Counter(cases[task_id].private.template_group for task_id in sampled_tasks),
        "rule": Counter(cases[task_id].private.rule_group for task_id in sampled_tasks),
    }
    groups = {
        name: {
            "distinct": len(counts),
            "repeated": sum(size > 1 for size in counts.values()),
            "maximum_candidates_per_group": max(counts.values(), default=0),
        }
        for name, counts in group_sizes.items()
    }
    reasons = [] if sampled_tasks else ["empty-candidate-sample"]
    reasons.extend(
        f"repeated-{name}-groups" for name, counts in groups.items() if counts["repeated"]
    )
    return groups, reasons


def _sampling_diagnostics(
    panel: CandidatePanel, cases: dict[str, BenchmarkCase], *, withhold_on_any_abstention: bool
) -> dict:
    sampled = [item for item in panel.candidates if item.kind == "candidate"]
    groups, reasons = check_sampling_groups([item.task_id for item in sampled], cases)
    unresolved = sum(item.label == "abstain" for item in sampled)
    if unresolved:
        reasons.append("unresolved-sampled-labels")
    elif withhold_on_any_abstention and any(item.label == "abstain" for item in panel.candidates):
        reasons.append("unresolved-panel-labels")
    sampling = "curated" if reasons else panel.sampling
    return {
        "declared_sampling": panel.sampling,
        "effective_sampling": sampling,
        "inference_withheld": sampling != panel.sampling,
        "withholding_reasons": reasons if panel.sampling == "independent-candidates" else [],
        "candidate_rows": len(sampled),
        "candidate_abstentions": unresolved,
        "group_coverage": groups,
    }


def audit_study(
    public: PublicBundle,
    private: PrivateBundle,
    panel: CandidatePanel,
    *,
    withhold_on_any_abstention: bool = False,
) -> dict:
    """Score a read-only candidate panel against the exact validated workspace."""
    panel = CandidatePanel.model_validate(panel.model_dump(mode="python"))
    cases = {case.task.id: case for case in matching_cases(public, private)}
    if panel.suite_digest != digest(public):
        raise ValueError("candidate panel belongs to a different suite")
    task_digests = {task_id: digest(case.task) for task_id, case in cases.items()}
    private_case_digests = {}
    for item in panel.candidates:
        case = cases.get(item.task_id)
        if case is None:
            raise ValueError(f"{item.id}: task is outside the audited suite")
        if item.task_id not in private_case_digests:
            private_case_digests[item.task_id] = digest(case)
        if (
            item.task_digest != task_digests[item.task_id]
            or item.case_digest != private_case_digests[item.task_id]
        ):
            raise ValueError(f"{item.id}: evidence refers to a stale task or case")
        authors = {
            identity_key(case.private.oracle.author),
            identity_key(case.private.witness.author),
        }
        if identity_key(item.reviewer) in authors:
            raise ValueError(f"{item.id}: reviewer must differ from oracle and witness authors")

    comparisons = {
        ("valid", True): "true_accept",
        ("valid", False): "false_reject",
        ("invalid", True): "false_accept",
        ("invalid", False): "true_reject",
    }
    rows = []
    for item in sorted(panel.candidates, key=lambda entry: entry.id):
        case = cases[item.task_id]
        if item.label == "abstain":
            verdict = None
            comparison = "abstain"
        else:
            verdict, _ = judge(case.task, case.private.oracle, item.attempt)
            comparison = comparisons[item.label, verdict == "pass"]
        rows.append(
            {
                "id": item.id,
                "task_id": item.task_id,
                "family": case.task.family,
                "split": case.task.split,
                "kind": item.kind,
                "label": item.label,
                "critical": item.critical,
                "mutant_equivalence": item.mutant_equivalence,
                "oracle_status": verdict,
                "comparison": comparison,
            }
        )

    counts = Counter(row["comparison"] for row in rows)
    invalid = counts["true_reject"] + counts["false_accept"]
    valid = counts["true_accept"] + counts["false_reject"]
    counts_by_kind = defaultdict(Counter)
    mutants = defaultdict(list)
    for row in rows:
        counts_by_kind[row["kind"]][row["comparison"]] += 1
        if row["kind"] == "mutant":
            mutants[row["family"]].append(row)

    sampled = counts_by_kind["candidate"]
    sampled_invalid = sampled["true_reject"] + sampled["false_accept"]
    sampled_valid = sampled["true_accept"] + sampled["false_reject"]
    sampling_diagnostics = _sampling_diagnostics(
        panel, cases, withhold_on_any_abstention=withhold_on_any_abstention
    )
    sampling = sampling_diagnostics["effective_sampling"]
    return {
        "schema_version": "1",
        "panel_id": panel.panel_id,
        "suite_digest": panel.suite_digest,
        "panel_digest": digest(panel),
        "sampling": sampling,
        "sampling_diagnostics": sampling_diagnostics,
        "interval_method": (
            "95% two-sided Wilson score" if sampling == "independent-candidates" else None
        ),
        "candidates": len(rows),
        "suite_tasks": len(cases),
        "sampled_tasks": len({row["task_id"] for row in rows}),
        "label_coverage": _metric(valid + invalid, len(rows), "curated"),
        "confusion": {name: counts[name] for name in (*comparisons.values(), "abstain")},
        "oracle_status_counts": dict(
            sorted(Counter(row["oracle_status"] or "not_evaluated" for row in rows).items())
        ),
        "false_acceptance_rate": _metric(counts["false_accept"], invalid, "curated"),
        "false_rejection_rate": _metric(counts["false_reject"], valid, "curated"),
        "sampled_candidate_accuracy": {
            "false_acceptance_rate": _metric(sampled["false_accept"], sampled_invalid, sampling),
            "false_rejection_rate": _metric(sampled["false_reject"], sampled_valid, sampling),
            "abstained": sampled["abstain"],
            "false_acceptance_exact_upper_95": (
                _exact_upper_95(sampled["false_accept"], sampled_invalid)
                if sampling == "independent-candidates"
                else None
            ),
        },
        "by_kind": {
            kind: {name: kind_counts[name] for name in (*comparisons.values(), "abstain")}
            for kind, kind_counts in sorted(counts_by_kind.items())
        },
        "critical_labeled_invalid": sum(
            row["critical"] and row["label"] == "invalid" for row in rows
        ),
        "critical_false_accepts": sum(
            row["critical"] and row["comparison"] == "false_accept" for row in rows
        ),
        "critical_abstentions": sum(
            row["critical"] and row["comparison"] == "abstain" for row in rows
        ),
        "controls": {
            "positive-control": _control_summary(counts_by_kind["positive-control"], "true_accept"),
            "negative-control": _control_summary(counts_by_kind["negative-control"], "true_reject"),
        },
        "mutants": _mutation_summary(
            [row for family in mutants.values() for row in family], "curated"
        ),
        "mutants_by_family": {
            name: _mutation_summary(family, "curated") for name, family in sorted(mutants.items())
        },
        "outcomes": rows,
        "limitations": [
            "The operator must authenticate reviewers and enforce the declared sampling protocol.",
            "Intervals cover only candidate rows from the declared sampling frame.",
            "Intervals assume independent Bernoulli draws. Group diagnostics screen known overlap.",
            "Treat observations from curated or dependent panels as descriptive.",
            (
                "Overall error rates describe the recorded candidate and control mixture. "
                "Use by-kind counts to examine that mixture."
            ),
            "Preserve the source labels and panel privately. This report includes task IDs and verdicts.",
        ],
    }
