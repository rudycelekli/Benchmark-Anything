"""Task-level pass@k from independently dispatched replicate runs."""

from __future__ import annotations

from collections import defaultdict
from math import comb
from statistics import fmean

from .contracts import Run, digest
from .reporting import _index, _protocol


def pass_at_k(runs: list[Run], *, k: int) -> dict:
    if type(k) is not int or not 1 <= k <= len(runs) <= 1000:
        raise ValueError("require 1 <= k <= number of runs <= 1,000")
    if len({run.replicate for run in runs}) != len(runs):
        raise ValueError("replicate identifiers must be unique")
    protocol = _protocol(runs[0])
    adapter = runs[0].adapter_id
    if any(_protocol(run) != protocol or run.adapter_id != adapter for run in runs[1:]):
        raise ValueError("replicates must use the same suite, adapter and protocol")
    indexed = [_index(run) for run in runs]
    task_ids = set(runs[0].budgets)
    if not task_ids or any(set(results) != task_ids for results in indexed):
        raise ValueError("replicate analysis requires complete runs with declared budgets")

    tasks = []
    by_family = defaultdict(list)
    consistency_by_family = defaultdict(list)
    for task_id in sorted(task_ids):
        results = [index[task_id] for index in indexed]
        first = results[0]
        if any(
            (result.family, result.domain) != (first.family, first.domain) for result in results
        ):
            raise ValueError("replicates contain inconsistent task metadata")
        observed = [result for result in results if result.status != "infrastructure_error"]
        models = {result.model for result in observed if result.model}
        if len(models) > 1:
            raise ValueError(f"{task_id}: reported model changed across replicates")
        n = len(observed)
        c = sum(result.status == "pass" for result in observed)
        denominator = comb(n, k) if n >= k else None
        estimate = 1 - comb(n - c, k) / denominator if denominator is not None else None
        consistency = comb(c, k) / denominator if denominator is not None else None
        tasks.append(
            {
                "task_id": task_id,
                "family": first.family,
                "eligible_attempts": n,
                "successful_attempts": c,
                "infrastructure_errors": len(runs) - n,
                "pass_at_k": estimate,
                "pass_all_k": consistency,
            }
        )
        if estimate is not None:
            by_family[first.family].append(estimate)
            consistency_by_family[first.family].append(consistency)

    estimates = [task["pass_at_k"] for task in tasks if task["pass_at_k"] is not None]
    all_estimates = [task["pass_all_k"] for task in tasks if task["pass_all_k"] is not None]
    return {
        "schema_version": "1",
        "kind": "replicate_pass_at_k",
        "suite_sha256": runs[0].suite_digest,
        "adapter_id": adapter,
        "k": k,
        "estimator": "Mean across eligible tasks of 1 - C(n - c, k) / C(n, k)",
        "consistency_estimator": "Mean across eligible tasks of C(c, k) / C(n, k)",
        "replicates": [
            {"id": run.replicate, "sha256": digest(run)}
            for run in sorted(runs, key=lambda run: run.replicate)
        ],
        "task_count": len(tasks),
        "eligible_task_count": len(estimates),
        "pass_at_k": fmean(estimates) if estimates else None,
        "pass_all_k": fmean(all_estimates) if all_estimates else None,
        "by_family": {family: fmean(scores) for family, scores in sorted(by_family.items())},
        "pass_all_k_by_family": {
            family: fmean(scores) for family, scores in sorted(consistency_by_family.items())
        },
        "tasks": tasks,
        "limitations": [
            "A replicate identifier does not certify independent sampling or a fixed provider revision.",
            "Infrastructure outcomes are excluded from n; a task needs at least k eligible attempts.",
            "Repeated attempts do not increase the number of independent tasks.",
        ],
    }
