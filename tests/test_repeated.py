import pytest

from benchmark_anything.adapters import NoOp
from benchmark_anything.authoring import generate
from benchmark_anything.bundles import PrivateBundle, PublicBundle
from benchmark_anything.contracts import digest
from benchmark_anything.repeated import pass_at_k
from benchmark_anything.runner import run


def _base():
    suite, cases = generate()
    public = PublicBundle(suite=suite, tasks=[case.task for case in cases])
    private = PrivateBundle(
        suite_digest=digest(public), tasks=[case.private for case in cases], reviews=[]
    )
    return run(public, private, NoOp())


def test_task_level_pass_at_k_counts_distinct_replicates_and_infrastructure():
    baseline = _base()
    runs = [baseline.model_copy(deep=True, update={"replicate": f"rep-{i}"}) for i in range(3)]
    runs[0].results[0].status = "pass"
    runs[1].results[1].status = "infrastructure_error"
    runs[2].results[1].status = "infrastructure_error"

    result = pass_at_k(runs, k=2)
    assert result["task_count"] == 5 and result["eligible_task_count"] == 4
    first = next(item for item in result["tasks"] if item["task_id"] == baseline.results[0].task_id)
    second = next(
        item for item in result["tasks"] if item["task_id"] == baseline.results[1].task_id
    )
    assert first["pass_at_k"] == pytest.approx(2 / 3)
    assert second["pass_at_k"] is None and second["infrastructure_errors"] == 2
    assert result["pass_at_k"] == pytest.approx(1 / 6)


def test_replicate_refuses_shared_identity_changed_protocol_and_partial_runs():
    baseline = _base()
    with pytest.raises(ValueError, match="unique"):
        pass_at_k([baseline, baseline], k=1)
    other = baseline.model_copy(update={"replicate": "second", "adapter_id": "other"})
    with pytest.raises(ValueError, match="same suite, adapter and protocol"):
        pass_at_k([baseline, other], k=1)
    partial = baseline.model_copy(update={"replicate": "second", "results": baseline.results[1:]})
    with pytest.raises(ValueError, match="complete"):
        pass_at_k([baseline, partial], k=1)


def test_any_attempt_and_all_attempts_measure_different_things():
    baseline = _base()
    runs = [baseline.model_copy(deep=True, update={"replicate": f"rep-{i}"}) for i in range(3)]
    runs[0].results[0].status = runs[1].results[0].status = "pass"
    result = pass_at_k(runs, k=2)
    first = next(item for item in result["tasks"] if item["task_id"] == baseline.results[0].task_id)
    assert first["pass_at_k"] == 1
    assert first["pass_all_k"] == pytest.approx(1 / 3)
    assert result["pass_all_k"] == pytest.approx(1 / 15)
