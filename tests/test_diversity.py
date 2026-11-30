from itertools import combinations
from pathlib import Path

import pytest

from benchmark_anything.authoring import generate, make_case, suite_for
from benchmark_anything.bundles import export
from benchmark_anything.diversity import _split_pairs, audit_diversity


def test_audits_synthetic_candidates_without_claiming_acceptance(tmp_path: Path):
    suite, cases = generate(seed=42, per_family=4)
    public, private = export(tmp_path / "suite", suite, cases)
    result = audit_diversity(public, private, max_pairs=30, max_findings=5)
    assert result == audit_diversity(public, private, max_pairs=30, max_findings=5)
    assert result["task_count"] == result["synthetic_task_count"] == 20
    assert result["allocation"]["development"] == {
        "task_count": 20,
        "observed_fraction": 1.0,
        "target_fraction": 0.5,
    }
    assert result["allocation"]["protected"]["target_fraction"] == 0.3
    assert len(result["families"]) == 5
    assert sum(result["domains"].values()) == 20
    assert result["within_split"]["eligible_pairs"] == 190
    assert result["within_split"]["compared_pairs"] == 30
    assert result["within_split"]["uncompared_pairs"] == 160
    assert result["cross_split"]["coverage_fraction"] is None
    assert result["visibility"] == "evaluator_only"


def test_cross_split_neighbors_and_exact_input_reuse(tmp_path: Path):
    _, generated = generate()
    provenance = generated[0].task.provenance
    cases = []
    for index, split in enumerate(("development", "regression", "protected")):
        group = f"independent-{index}"
        case = make_case(
            task_id=f"task-{index}",
            domain="repository",
            family="config",
            prompt=f"Set server PORT to {8000 + index} in config.json.",
            before={"config.json": '{"server":{"port":5000}}'},
            after={"config.json": f'{{"server":{{"port":{8000 + index}}}}}'},
            provenance=provenance,
            source_group=group,
            template_group=group,
            rule_group=group,
            author_key=b"k" * 32,
            json_paths=["config.json"],
            split=split,
        )
        cases.append(case)
    suite = suite_for(cases, seed=0, suite_id="cross")
    public, private = export(tmp_path / "suite", suite, cases)
    result = audit_diversity(public, private, max_pairs=2, max_findings=1, threshold=1.0)
    assert result["cross_split"]["eligible_pairs"] == 3
    assert result["cross_split"]["coverage_fraction"] == 2 / 3
    assert result["cross_split"]["candidate_pairs"] == 2
    assert result["cross_split"]["candidates_omitted"] == 1
    assert result["cross_split"]["reported_candidates"][0]["similarity"] == 1
    assert result["input_reuse_across_declared_groups"]["cross_split_group_count"] == 1
    assert result["input_reuse_across_declared_groups"]["reported_groups"][0]["task_ids"] == [
        "task-0",
        "task-1",
        "task-2",
    ]
    assert "config.json" not in str(result)


@pytest.mark.parametrize(
    "limits",
    [
        {"threshold": float("nan")},
        {"threshold": 1.1},
        {"threshold": True},
        {"max_pairs": 0},
        {"max_pairs": True},
        {"max_findings": 0},
    ],
)
def test_invalid_limits_are_rejected(tmp_path: Path, limits: dict):
    suite, cases = generate()
    public, private = export(tmp_path / "suite", suite, cases)
    with pytest.raises(ValueError, match=next(iter(limits))):
        audit_diversity(public, private, **limits)


def test_total_pair_coverage_includes_each_pair_once():
    by_split = {
        "development": ["a", "b", "c", "d", "e"],
        "regression": ["f"],
        "protected": ["g", "h", "i"],
    }
    within = list(_split_pairs(by_split, cross_split=False, budget=13))
    cross = list(_split_pairs(by_split, cross_split=True, budget=23))
    assert len(within) == 13
    assert len(cross) == 23
    assert sorted(within + cross) == list(combinations("abcdefghi", 2))
    assert len(set(_split_pairs(by_split, cross_split=True, budget=7))) == 7


def test_feature_truncation_is_observable(tmp_path: Path):
    _, cases = generate()
    original = cases[0]
    case = make_case(
        task_id="large-input",
        domain=original.task.domain,
        family=original.task.family,
        prompt="Keep this scoped.",
        before={"deep.json": '{"outer":[[' + ",".join("1" for _ in range(200)) + "]]}"},
        after={"deep.json": "{}"},
        provenance=original.task.provenance,
        source_group="separate-source",
        template_group="separate-template",
        rule_group="separate-rule",
        author_key=b"k" * 32,
    )
    population = [original, case]
    suite = suite_for(population, seed=0, suite_id="feature-budget")
    public, private = export(tmp_path / "suite", suite, population)
    report = audit_diversity(public, private)
    assert report["method"]["tasks_with_truncated_features"] == 1
