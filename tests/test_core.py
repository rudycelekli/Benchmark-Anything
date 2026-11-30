from collections import Counter
from pathlib import Path

import pytest

from benchmark_anything.adapters import NoOp
from benchmark_anything.authoring import generate, make_case, suite_for
from benchmark_anything.bundles import export, export_public, load_workspace, read_bundle
from benchmark_anything.contracts import Attempt, Review, digest
from benchmark_anything.evaluator import audit, judge
from benchmark_anything.governance import ReleaseEvidence
from benchmark_anything.runner import run


def test_generation_and_controls():
    suite, cases = generate(seed=42, per_family=20)
    assert len(cases) == 100
    assert set(Counter(case.task.family for case in cases).values()) == {20}
    assert len({case.task.domain for case in cases}) == 3
    assert all(audit(case)["passed"] for case in cases)
    assert digest(suite) == digest(generate(seed=42, per_family=20)[0])
    assert digest(cases[0]) == digest(generate(seed=42, per_family=20)[1][0])
    assert digest(cases[0]) != digest(generate(seed=43, per_family=20)[1][0])


def test_structural_comparison_and_unpermitted_edits():
    _, cases = generate()
    case = next(case for case in cases if case.task.family == "aggregation")
    oracle = case.private.oracle
    witness = case.private.witness.changes
    assert judge(case.task, oracle, Attempt(status="submitted", changes=witness))[0] == "pass"
    for change, status in [
        ({"../escape": "text"}, "invalid_submission"),
        ({"values.json": None}, "invalid_submission"),
        ({"values.json": "tampered"}, "fail"),
        ({"summary.json": '{"count":1,"count":5}'}, "fail"),
        ({"summary.json": '{"count":5,"sum":1e999,"minimum":1}'}, "fail"),
    ]:
        assert judge(case.task, oracle, Attempt(status="submitted", changes=change))[0] == status


def test_export_checksum_and_resume(tmp_path: Path):
    workspace = tmp_path / "nested" / "workspace"
    suite, cases = generate()
    export(workspace, suite, cases)
    public, private = load_workspace(workspace)
    checkpoint = tmp_path / "run.json"
    first = run(public, private, NoOp(), checkpoint=checkpoint)
    assert all(result.status == "fail" for result in first.results)
    assert run(public, private, NoOp(), checkpoint=checkpoint) == first
    bundle = workspace / "public" / "bundle.json"
    bundle.write_bytes(bundle.read_bytes().replace(b"synthetic-pilot", b"synthetic-test"))
    with pytest.raises(ValueError, match="checksum"):
        read_bundle(workspace / "public", "public")


def test_protected_export_and_review_gate(tmp_path: Path):
    _, cases = generate()
    sample = cases[0]
    protected = make_case(
        task_id="protected-case",
        domain=sample.task.domain,
        family="new-family",
        prompt="Private prompt",
        before={"a": "a"},
        after={"a": "private answer"},
        provenance=sample.task.provenance,
        source_group="independent-source",
        template_group="independent-template",
        rule_group="independent-rule",
        author_key=b"x" * 32,
        split="protected",
    )
    population = cases + [protected]
    suite = suite_for(population, seed=0, suite_id="mixed")
    workspace = tmp_path / "workspace"
    public, private = export(workspace, suite, population)
    projection = export_public(workspace, tmp_path / "public")
    assert all(task.split == "development" for task in projection.tasks)
    assert b"Private prompt" not in (tmp_path / "public" / "bundle.json").read_bytes()
    assert b"private answer" not in (workspace / "operator" / "bundle.json").read_bytes()
    with pytest.raises(ValueError, match="independent review"):
        run(public, private, NoOp(), split="protected")
    review = Review(
        task_id=protected.task.id,
        task_digest=digest(protected.task),
        reviewer="another-reviewer",
        clarity=True,
        realism=True,
        solvability=True,
        alignment=True,
        witness_verified=True,
        notes="Test fixture for the approval contract.",
    )
    released = run(
        public, private.model_copy(update={"reviews": [review]}), NoOp(), split="protected"
    )
    assert [result.task_id for result in released.results] == [protected.task.id]


def test_split_group_collision(tmp_path: Path):
    suite, cases = generate()
    first = cases[0]
    moved = first.model_copy(update={"task": first.task.model_copy(update={"split": "protected"})})
    with pytest.raises(ValueError, match="spans multiple splits"):
        export(tmp_path / "workspace", suite, [moved, *cases[1:]])


def test_missing_release_evidence_is_inconclusive():
    evidence = ReleaseEvidence(suite_sha256="0" * 64, mandatory_criteria=["B-01"], records=[])
    assert evidence.decision()["decision"] == "INCONCLUSIVE"
