"""Task-level estimates and paired family-cluster comparisons."""

from __future__ import annotations

import html
import math
import random
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .contracts import Result, Run

OUTCOMES = ("pass", "fail", "invalid_submission", "agent_error", "timeout", "infrastructure_error")
MIN_FAMILIES = 5


def _quantile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (position - lower) * (ordered[upper] - ordered[lower])


def _index(run: Run) -> dict[str, Result]:
    results = {}
    for result in run.results:
        if result.task_id in results:
            raise ValueError(f"duplicate task outcome: {result.task_id}")
        if result.status not in OUTCOMES:
            raise ValueError(f"unknown outcome status: {result.status}")
        if not math.isfinite(result.seconds) or result.seconds < 0:
            raise ValueError(f"invalid duration for task: {result.task_id}")
        results[result.task_id] = result
    return results


def _metrics(results: list[Result]) -> dict[str, Any]:
    counts = Counter(result.status for result in results)
    eligible = len(results) - counts["infrastructure_error"]
    return {
        "task_count": len(results),
        "eligible_task_count": eligible,
        "pass_count": counts["pass"],
        "pass_at_1": counts["pass"] / eligible if eligible else None,
        "outcomes": dict.fromkeys(OUTCOMES, 0) | dict(counts),
    }


def _slices(results: list[Result], property_name: str) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[Result]] = defaultdict(list)
    for result in results:
        groups[getattr(result, property_name)].append(result)
    return {name: _metrics(group) for name, group in sorted(groups.items())}


def _tokens(results: list[Result], property_name: str) -> dict[str, Any]:
    observations = [
        amount for result in results if (amount := getattr(result, property_name)) is not None
    ]
    return {
        "observed_total": sum(observations) if observations else None,
        "reported_task_count": len(observations),
    }


def _protocol(run: Run) -> dict[str, Any]:
    return {
        "suite_id": run.suite_id,
        "suite_version": run.suite_version,
        "suite_digest": run.suite_digest,
        "package_version": run.package_version,
        "split": run.split,
        "seed": run.seed,
        "environment": dict(run.environment),
        "budgets": {
            task_id: limits.model_dump(mode="json") for task_id, limits in run.budgets.items()
        },
    }


def summarize(run: Run) -> dict[str, Any]:
    """Compute one attempt per task with an explicit infrastructure denominator."""
    results = list(_index(run).values())
    durations = [result.seconds for result in results]
    return {
        "report_version": "1",
        "kind": "run_summary",
        "protocol": _protocol(run),
        "adapter_id": run.adapter_id,
        "models": sorted({result.model for result in results if result.model}),
        "metrics": _metrics(results),
        "by_family": _slices(results, "family"),
        "by_domain": _slices(results, "domain"),
        "excluded_tasks": sorted(
            result.task_id for result in results if result.status == "infrastructure_error"
        ),
        "latency_seconds": {
            "attempts": len(durations),
            "sum": sum(durations),
            "median": _quantile(durations, 0.50),
            "p95": _quantile(durations, 0.95),
        },
        "usage": {
            "input_tokens": _tokens(results, "input_tokens"),
            "output_tokens": _tokens(results, "output_tokens"),
            "cost_usd": None,
        },
        "task_evidence": [
            {
                "task_id": result.task_id,
                "family": result.family,
                "domain": result.domain,
                "status": result.status,
                "seconds": result.seconds,
                "model": result.model,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "evidence_hash": result.evidence_hash,
            }
            for result in sorted(results, key=lambda result: result.task_id)
        ],
        "uncertainty": {
            "interval": None,
            "method": None,
            "reason": "Use a protocol-matched paired comparison for family-cluster uncertainty.",
        },
        "limitations": [
            "pass@1 gives each eligible task one trial and one vote.",
            (
                "Infrastructure errors are excluded. Invalid submissions, agent errors and budget "
                "timeouts count as unsuccessful attempts."
            ),
            (
                "Latency summarizes recorded attempts, including infrastructure errors. Summed attempt "
                "time can differ from end-to-end wall-clock time."
            ),
            "Token totals cover attempts with reported usage. Monetary cost was unmeasured.",
            "Protected task identifiers and outcomes remain under the evaluator's access policy.",
        ],
    }


def _interval(
    clusters: list[list[int]], *, resamples: int, seed: int, excluded: int
) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "method": "paired percentile cluster bootstrap by task family",
        "confidence_level": 0.95,
        "interval": None,
        "cluster_count": len(clusters),
        "resamples": 0,
        "seed": seed,
        "reason": None,
    }
    if excluded:
        evidence["reason"] = "Infrastructure gaps prevent inference on the full paired task set."
        return evidence
    if len(clusters) < MIN_FAMILIES:
        evidence["reason"] = (
            f"At least {MIN_FAMILIES} fully observed task-family clusters are required."
        )
        return evidence
    sizes = [(sum(cluster), len(cluster)) for cluster in clusters]
    if len({total / count for total, count in sizes}) == 1:
        evidence["reason"] = (
            "The observed family effects yield a degenerate resampling distribution."
        )
        return evidence
    generator = random.Random(seed)
    estimates = []
    for _ in range(resamples):
        draw = generator.choices(sizes, k=len(sizes))
        estimates.append(sum(total for total, _ in draw) / sum(count for _, count in draw))
    evidence["interval"] = [_quantile(estimates, 0.025), _quantile(estimates, 0.975)]
    evidence["resamples"] = resamples
    return evidence


def compare(
    baseline: Run, candidate: Run, *, resamples: int = 2000, seed: int = 0
) -> dict[str, Any]:
    """Estimate candidate-minus-baseline pass@1 for protocol-matched tasks."""
    if type(resamples) is not int or not 100 <= resamples <= 100_000:
        raise ValueError("bootstrap resamples must be an integer between 100 and 100,000")
    if type(seed) is not int:
        raise ValueError("bootstrap seed must be an integer")
    protocol = _protocol(baseline)
    candidate_protocol = _protocol(candidate)
    differences = [key for key, value in protocol.items() if candidate_protocol[key] != value]
    if differences:
        raise ValueError(f"incompatible run protocol fields: {', '.join(differences)}")
    left, right = _index(baseline), _index(candidate)
    if left.keys() != right.keys():
        raise ValueError("paired comparison requires identical task ID sets")
    if not baseline.budgets or set(left) != set(baseline.budgets):
        raise ValueError("paired comparison requires complete runs with declared budgets")

    clusters: dict[str, list[int]] = defaultdict(list)
    excluded = []
    eligible = []
    for key in sorted(left):
        first, second = left[key], right[key]
        if (first.domain, first.family) != (second.domain, second.family):
            raise ValueError(f"paired task domain or family differs: {key}")
        if "infrastructure_error" in (first.status, second.status):
            excluded.append(key)
            continue
        clusters[first.family].append(int(second.status == "pass") - int(first.status == "pass"))
        eligible.append(key)

    effects = [change for cluster in clusters.values() for change in cluster]
    return {
        "report_version": "1",
        "kind": "paired_comparison",
        "protocol": protocol,
        "baseline_adapter_id": baseline.adapter_id,
        "candidate_adapter_id": candidate.adapter_id,
        "task_count": len(left),
        "paired_task_count": len(eligible),
        "excluded_tasks": excluded,
        "baseline_pass_at_1": (
            sum(left[key].status == "pass" for key in eligible) / len(eligible)
            if eligible
            else None
        ),
        "candidate_pass_at_1": (
            sum(right[key].status == "pass" for key in eligible) / len(eligible)
            if eligible
            else None
        ),
        "delta_pass_at_1": sum(effects) / len(effects) if effects else None,
        "pairs_improved": effects.count(1),
        "pairs_regressed": effects.count(-1),
        "pairs_unchanged": effects.count(0),
        "by_family": {
            family: {
                "paired_task_count": len(changes),
                "delta_pass_at_1": sum(changes) / len(changes),
            }
            for family, changes in sorted(clusters.items())
        },
        "uncertainty": _interval(
            list(clusters.values()), resamples=resamples, seed=seed, excluded=len(excluded)
        ),
        "baseline": summarize(baseline),
        "candidate": summarize(candidate),
        "limitations": [
            (
                "The point estimates cover complete pairs. Every family is resampled with its original "
                "tasks to preserve within-family dependence."
            ),
            "The interval reflects sampling of observed families and may be unstable with few families.",
            "Shared sources across families can create additional dependence that this interval does not model.",
            (
                "A ranking or promotion decision also requires a preregistered practical effect, "
                "protected evaluation and independent review."
            ),
        ],
    }


def _escape(value: Any) -> str:
    text = html.escape(str(value), quote=False).replace("\n", " ").replace("\r", " ")
    for character in ("\\", "|", "`", "*", "_", "[", "]", "#", "~"):
        text = text.replace(character, f"\\{character}")
    return text


def _percentage(value: float | None) -> str:
    return "Unavailable" if value is None else f"{100 * value:.2f}%"


def _number(value: float | None) -> str:
    return "Unavailable" if value is None else f"{value:.4f}"


def _table(columns: tuple[str, ...], rows: list[tuple[Any, ...]]) -> list[str]:
    return [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
        *("| " + " | ".join(_escape(value) for value in row) + " |" for row in rows),
        "",
    ]


def _markdown_summary(summary: dict[str, Any]) -> list[str]:
    metric = summary["metrics"]
    latency = summary["latency_seconds"]
    usage = summary["usage"]
    lines = [
        f"- Adapter **{_escape(summary['adapter_id'])}**",
        "- Reported models "
        + (", ".join(_escape(value) for value in summary["models"]) or "Unavailable"),
        f"- Pass@1 **{_percentage(metric['pass_at_1'])}** ({metric['pass_count']}/{metric['eligible_task_count']} eligible tasks)",
        f"- Total tasks {metric['task_count']} including {len(summary['excluded_tasks'])} excluded infrastructure errors",
        f"- Attempt latency (seconds) median {_number(latency['median'])}, p95 {_number(latency['p95'])}",
        "",
        "## Outcome counts",
        "",
    ]
    lines.extend(_table(("Outcome", "Count"), list(metric["outcomes"].items())))
    for heading, distribution in (
        ("Family", summary["by_family"]),
        ("Domain", summary["by_domain"]),
    ):
        lines.extend([f"## Outcomes by {heading.lower()}", ""])
        lines.extend(
            _table(
                (heading, "Tasks", "Eligible", "Pass@1"),
                [
                    (
                        label,
                        values["task_count"],
                        values["eligible_task_count"],
                        _percentage(values["pass_at_1"]),
                    )
                    for label, values in distribution.items()
                ],
            )
        )
    lines.extend(["## Usage and evidence", ""])
    lines.extend(
        _table(
            ("Usage", "Observed total", "Reporting tasks"),
            [
                (
                    label,
                    values["observed_total"]
                    if values["observed_total"] is not None
                    else "Unavailable",
                    values["reported_task_count"],
                )
                for label, values in usage.items()
                if label.endswith("_tokens")
            ],
        )
    )
    lines.extend(
        [
            f"- Monetary cost {usage['cost_usd'] if usage['cost_usd'] is not None else 'Unmeasured'}",
            "",
        ]
    )
    if summary["task_evidence"]:
        lines.extend(
            _table(
                ("Task", "Outcome", "Evidence hash"),
                [
                    (item["task_id"], item["status"], item["evidence_hash"])
                    for item in summary["task_evidence"]
                ],
            )
        )
    return lines


def markdown(summary: dict[str, Any]) -> str:
    """Render the corresponding machine-readable report without verdict internals."""
    kind = summary["kind"]
    protocol = summary["protocol"]
    lines = [
        "# Benchmark run" if kind == "run_summary" else "# Paired benchmark comparison",
        "",
        f"Suite **{_escape(protocol['suite_id'])}** version {_escape(protocol['suite_version'])}",
        "",
        "## Protocol",
        "",
    ]
    lines.extend(
        _table(
            ("Field", "Value"),
            [
                ("Suite digest", protocol["suite_digest"]),
                ("Harness version", protocol["package_version"]),
                ("Split", protocol["split"]),
                ("Run seed", protocol["seed"]),
                *sorted(protocol["environment"].items()),
            ],
        )
    )
    budgets = protocol.get("budgets")
    if budgets:
        lines.extend(
            _table(("Task", "Limits"), [(task, limits) for task, limits in sorted(budgets.items())])
        )
    else:
        lines.extend(["The suite digest identifies the task and budget manifest.", ""])
    if kind == "run_summary":
        lines.extend(_markdown_summary(summary))
    elif kind == "paired_comparison":
        lines.extend(
            _table(
                ("Adapter", "Paired pass@1"),
                [
                    (summary["baseline_adapter_id"], _percentage(summary["baseline_pass_at_1"])),
                    (summary["candidate_adapter_id"], _percentage(summary["candidate_pass_at_1"])),
                ],
            )
        )
        delta = summary["delta_pass_at_1"]
        difference = f"{100 * delta:+.2f} percentage points" if delta is not None else "Unavailable"
        lines.extend(
            [
                f"- Matched tasks {summary['paired_task_count']}/{summary['task_count']}",
                f"- Pairs excluded for infrastructure errors {len(summary['excluded_tasks'])}",
                f"- Candidate difference **{difference}**",
                (
                    f"- Improved pairs {summary['pairs_improved']}, regressed pairs {summary['pairs_regressed']}, "
                    f"unchanged pairs {summary['pairs_unchanged']}"
                ),
                "",
            ]
        )
        lines.extend(
            _table(
                ("Family", "Matched tasks", "Pass@1 difference"),
                [
                    (
                        family,
                        result["paired_task_count"],
                        f"{100 * result['delta_pass_at_1']:+.2f} pp",
                    )
                    for family, result in summary["by_family"].items()
                ],
            )
        )
        lines.extend(["## Run diagnostics", ""])
        baseline, candidate = summary["baseline"], summary["candidate"]
        lines.extend(
            _table(
                ("Outcome", "Baseline", "Candidate"),
                [
                    (
                        name,
                        baseline["metrics"]["outcomes"][name],
                        candidate["metrics"]["outcomes"][name],
                    )
                    for name in OUTCOMES
                ],
            )
        )
        if summary["excluded_tasks"]:
            lines.extend(
                [
                    "Excluded tasks "
                    + ", ".join(_escape(task) for task in summary["excluded_tasks"]),
                    "",
                ]
            )
    else:
        raise ValueError(f"unknown report kind: {kind}")
    uncertainty = summary["uncertainty"]
    lines.extend(["## Uncertainty", ""])
    if uncertainty["interval"] is None:
        lines.extend([_escape(uncertainty["reason"]), ""])
    else:
        lower, upper = uncertainty["interval"]
        lines.extend(
            [
                f"95% interval {100 * lower:+.2f} to {100 * upper:+.2f} percentage points.",
                "",
                (
                    f"{_escape(uncertainty['method'].capitalize())} with {uncertainty['cluster_count']} families "
                    f"and {uncertainty['resamples']} resamples using seed {uncertainty['seed']}."
                ),
                "",
            ]
        )
    lines.extend(
        ["## Limitations", "", *(f"- {_escape(item)}" for item in summary["limitations"]), ""]
    )
    return "\n".join(lines)
