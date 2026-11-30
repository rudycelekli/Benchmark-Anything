from __future__ import annotations

import pytest

from benchmark_anything.authoring import DEFAULT_LIMITS
from benchmark_anything.contracts import Result, Run
from benchmark_anything.reporting import compare, markdown, summarize


def run(statuses, *, adapter="baseline", environment=None):
    return Run(
        suite_id="study",
        suite_version="0.1.0",
        suite_digest="a" * 64,
        package_version="0.1.0",
        adapter_id=adapter,
        split="protected",
        seed=13,
        environment={"python": "3.13"} if environment is None else environment,
        budgets={f"task-{index}": DEFAULT_LIMITS for index in range(len(statuses))},
        results=[
            Result(
                task_id=f"task-{index}",
                family=f"family-{index // 2}",
                domain="structured-data",
                status=status,
                seconds=float(index + 1),
                input_tokens=100 if status == "pass" else None,
                output_tokens=0 if status == "pass" else None,
                model="test-model" if status == "pass" else "",
                detail="PRIVATE ORACLE DIAGNOSTIC",
                evidence_hash="b" * 64,
            )
            for index, status in enumerate(statuses)
        ],
    )


def test_summary_uses_task_level_denominator_and_omits_private_details():
    result = summarize(run(["pass", "timeout", "infrastructure_error", "invalid_submission"]))
    assert result["metrics"]["eligible_task_count"] == 3
    assert result["metrics"]["pass_at_1"] == 1 / 3
    assert result["excluded_tasks"] == ["task-2"]
    assert result["metrics"]["outcomes"]["infrastructure_error"] == 1
    assert result["usage"]["output_tokens"] == {"observed_total": 0, "reported_task_count": 1}
    assert result["latency_seconds"]["median"] == 2.5
    assert "PRIVATE ORACLE" not in str(result)
    assert "1/3 eligible tasks" in markdown(result)
    assert result["usage"]["cost_usd"] is None


def test_empty_run_is_unavailable_instead_of_zero_success():
    result = summarize(run([]))
    assert result["metrics"]["pass_at_1"] is None
    assert result["latency_seconds"]["p95"] is None
    assert "Unavailable" in markdown(result)


def test_paired_bootstrap_is_deterministic_and_uses_family_clusters():
    baseline = run(["fail"] * 10)
    candidate = run(["pass"] * 2 + ["fail"] * 8, adapter="candidate")
    result = compare(baseline, candidate, resamples=1000, seed=6543)
    assert result["delta_pass_at_1"] == 0.2
    assert result["pairs_improved"] == 2
    assert result["pairs_unchanged"] == 8
    assert result["uncertainty"]["cluster_count"] == 5
    # The two successes always move together because they share one family.
    assert result["uncertainty"]["interval"] == [0.0, 0.6]
    assert result == compare(baseline, candidate, resamples=1000, seed=6543)
    assert "+20.00 percentage points" in markdown(result)


def test_infrastructure_exclusion_is_symmetric_and_blocks_interval():
    baseline = run(["pass"] * 10)
    candidate = run(["infrastructure_error"] + ["pass"] * 9, adapter="candidate")
    result = compare(baseline, candidate)
    assert result["excluded_tasks"] == ["task-0"]
    assert result["paired_task_count"] == 9
    assert result["baseline_pass_at_1"] == result["candidate_pass_at_1"] == 1
    assert result["uncertainty"]["interval"] is None
    assert "Infrastructure gaps" in result["uncertainty"]["reason"]


def test_compare_rejects_conflicting_metadata_and_task_sets():
    baseline = run(["pass"])
    with pytest.raises(ValueError, match="environment"):
        compare(baseline, run(["pass"], environment={"python": "3.12"}))
    with pytest.raises(ValueError, match="suite_digest"):
        compare(baseline, baseline.model_copy(update={"suite_digest": "c" * 64}))
    with pytest.raises(ValueError, match="identical task ID sets"):
        compare(baseline, baseline.model_copy(update={"results": []}))
    changed_family = baseline.results[0].model_copy(update={"family": "different"})
    with pytest.raises(ValueError, match="domain or family differs"):
        compare(baseline, baseline.model_copy(update={"results": [changed_family]}))


def test_withholds_intervals_for_sparse_and_degenerate_observations():
    few = compare(run(["pass"]), run(["fail"]))
    assert few["uncertainty"]["interval"] is None
    assert "At least 5" in few["uncertainty"]["reason"]
    complete = run(["pass"] * 10)
    degenerate = compare(complete, complete)
    assert degenerate["uncertainty"]["interval"] is None
    assert "degenerate" in degenerate["uncertainty"]["reason"]


def test_paired_comparison_rejects_missing_or_incomplete_budget_inventory():
    complete = run(["pass", "fail"])
    legacy = complete.model_copy(update={"budgets": {}})
    partial = complete.model_copy(update={"results": complete.results[:1]})
    for sample in (legacy, partial):
        with pytest.raises(ValueError, match="complete runs with declared budgets"):
            compare(sample, sample)
