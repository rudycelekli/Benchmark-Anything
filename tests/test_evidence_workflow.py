import sqlite3
from pathlib import Path

import pytest

from benchmark_anything.adapters import NoOp
from benchmark_anything.authoring import generate, make_case, suite_for
from benchmark_anything.bundles import export, load_workspace
from benchmark_anything.composition import append_reviews, compose
from benchmark_anything.contracts import Review, digest
from benchmark_anything.ledger import replay
from benchmark_anything.runner import run


class CountingAgent(NoOp):
    id = "counting-noop"

    def __init__(self):
        self.dispatched = []

    def propose(self, task):
        self.dispatched.append(task.id)
        return super().propose(task)


def test_ledger_recovers_when_checkpoint_write_was_interrupted(tmp_path, monkeypatch):
    suite, cases = generate()
    public, private = export(tmp_path / "suite", suite, cases)
    checkpoint = tmp_path / "result.json"
    evidence = tmp_path / "attempts.sqlite"
    agent = CountingAgent()

    def interrupted(*_, **__):
        raise OSError("simulated checkpoint interruption")

    with monkeypatch.context() as patch:
        patch.setattr("benchmark_anything.runner.atomic_json", interrupted)
        with pytest.raises(OSError, match="simulated"):
            run(public, private, agent, checkpoint=checkpoint, evidence=evidence)

    assert agent.dispatched == [cases[0].task.id]
    assert not checkpoint.exists()
    recorded = run(public, private, agent, checkpoint=checkpoint, evidence=evidence)
    assert agent.dispatched == [case.task.id for case in cases]
    assert replay(public, private, recorded, evidence)["matched"] == len(cases)
    run(public, private, agent, checkpoint=checkpoint, evidence=evidence)
    assert len(agent.dispatched) == len(cases)


def test_regrading_detects_mismatched_verdict_and_tampered_evidence(tmp_path):
    suite, cases = generate()
    public, private = export(tmp_path / "suite", suite, cases)
    evidence = tmp_path / "attempts.sqlite"
    recorded = run(public, private, NoOp(), evidence=evidence)
    original = recorded.results[0]
    recorded.results[0] = original.model_copy(update={"status": "pass"})
    assert replay(public, private, recorded, evidence)["mismatches"] == [original.task_id]
    with sqlite3.connect(evidence) as database:
        database.execute(
            "UPDATE observations SET sha256 = ? WHERE task_id = ?", ("0" * 64, original.task_id)
        )
    with pytest.raises(ValueError, match="checksum"):
        replay(public, private, recorded, evidence)


def test_evidence_rejects_conflicting_checkpoint_or_protocol(tmp_path):
    suite, cases = generate()
    public, private = export(tmp_path / "suite", suite, cases)
    evidence = tmp_path / "attempts.sqlite"
    checkpoint = tmp_path / "run.json"
    with pytest.raises(ValueError, match="separate"):
        run(public, private, NoOp(), checkpoint=evidence, evidence=evidence)
    run(public, private, NoOp(), checkpoint=checkpoint)
    with pytest.raises(ValueError, match="disagree"):
        run(public, private, NoOp(), checkpoint=checkpoint, evidence=evidence)
    with pytest.raises(ValueError, match="evidence ledger protocol"):
        run(public, private, CountingAgent(), evidence=evidence)


def fixture_case(base, prefix):
    return make_case(
        task_id=f"{prefix}-001",
        domain="repository",
        family="config-change",
        prompt=f"Update the {prefix} file.",
        before={f"{prefix}.txt": "old"},
        after={f"{prefix}.txt": "new"},
        provenance=base.task.provenance,
        source_group=prefix,
        template_group=prefix,
        rule_group=prefix,
        author_key=b"x" * 32,
    )


def test_compose_and_append_protected_review(tmp_path: Path):
    _, samples = generate()
    left, right = (fixture_case(samples[0], name) for name in ("left", "right"))
    for case in (left, right):
        export(tmp_path / case.task.id, suite_for([case], seed=1, suite_id=case.task.id), [case])
    contract = suite_for([left, right], seed=42, suite_id="joined")
    workspace = tmp_path / "joined"
    sources = [tmp_path / left.task.id, tmp_path / right.task.id]
    with pytest.raises(ValueError, match="cover every"):
        compose(sources, workspace, contract, {left.task.id: "development"})
    assert not workspace.exists()
    expected_hash = compose(
        sources, workspace, contract, {left.task.id: "development", right.task.id: "protected"}
    )
    public, private = load_workspace(workspace)
    protected = next(task for task in public.tasks if task.split == "protected")
    assert not private.reviews

    downgraded = tmp_path / "downgraded"
    with pytest.raises(ValueError, match="cannot move"):
        compose(
            [workspace],
            downgraded,
            contract,
            {left.task.id: "development", right.task.id: "regression"},
        )
    assert not downgraded.exists()

    review = Review(
        task_id=protected.id,
        task_digest=digest(protected),
        reviewer="independent-example",
        clarity=True,
        realism=True,
        solvability=True,
        alignment=True,
        witness_verified=True,
        notes="Synthetic test record.",
    )
    updated = tmp_path / "reviewed"
    assert append_reviews(workspace, updated, [review]) == expected_hash
    new_public, new_private = load_workspace(updated)
    assert (
        run(new_public, new_private, NoOp(), split="protected").results[0].task_id == protected.id
    )
    assert not load_workspace(workspace)[1].reviews

    dissent = review.model_copy(update={"reviewer": "second-reviewer", "realism": False})
    conflicted = tmp_path / "conflicted"
    append_reviews(updated, conflicted, [dissent])
    conflict_public, conflict_private = load_workspace(conflicted)
    with pytest.raises(ValueError, match="unresolved negative review"):
        run(conflict_public, conflict_private, NoOp(), split="protected")

    with pytest.raises(ValueError, match="already reviewed"):
        append_reviews(
            updated,
            tmp_path / "duplicate",
            [review.model_copy(update={"reviewer": " INDEPENDENT-EXAMPLE "})],
        )
    with pytest.raises(ValueError, match="must differ"):
        append_reviews(
            workspace,
            tmp_path / "self-review",
            [review.model_copy(update={"reviewer": "ＰＲＯＤＵＣＥＲ"})],
        )


def test_incomplete_export_is_not_visible(tmp_path, monkeypatch):
    suite, cases = generate()
    destination = tmp_path / "broken"
    original = __import__("benchmark_anything.bundles", fromlist=["write_bundle"]).write_bundle

    def broken(path, bundle):
        if bundle.kind == "private":
            raise OSError("simulated storage failure")
        original(path, bundle)

    monkeypatch.setattr("benchmark_anything.bundles.write_bundle", broken)
    with pytest.raises(OSError, match="simulated"):
        export(destination, suite, cases)
    assert not destination.exists()
    assert not list(tmp_path.glob(".benchmark-export-*"))


def test_redundant_valid_witness_write_is_an_equivalent_mutant():
    from benchmark_anything.evaluator import audit

    _, samples = generate()
    case = make_case(
        task_id="test-equivalent",
        domain="repository",
        family="config-change",
        prompt="Update a.txt and preserve config.json.",
        before={"a.txt": "old", "config.json": '{"x":1}'},
        after={"a.txt": "new", "config.json": '{"x":1}'},
        provenance=samples[0].task.provenance,
        source_group="fixture",
        template_group="fixture",
        rule_group="fixture",
        author_key=b"x" * 32,
        json_paths=["config.json"],
        witness_changes={"a.txt": "new", "config.json": '{ "x": 1 }'},
    )
    output = audit(case)
    assert output["passed"]
    assert output["equivalent_controls"] == ["omitted_change:config.json"]
    assert output["negative_controls"]["omitted_change:a.txt"] == "fail"


def test_existing_lock_sidecar_data_and_invalid_ledger_path_are_preserved(tmp_path):
    suite, cases = generate()
    target = tmp_path / "suite"
    sidecar = tmp_path / "suite.export.lock"
    sidecar.write_text("unrelated existing data")
    with pytest.raises(ValueError, match="occupied"):
        export(target, suite, cases)
    assert sidecar.read_text() == "unrelated existing data"
    public, private = export(tmp_path / "available", suite, cases)
    checkpoint = tmp_path / "result.json"
    checkpoint_lock = tmp_path / "result.json.lock"
    checkpoint_lock.write_text("unrelated checkpoint data")
    with pytest.raises(ValueError, match="occupied"):
        run(public, private, NoOp(), checkpoint=checkpoint)
    assert checkpoint_lock.read_text() == "unrelated checkpoint data"

    bad_evidence = tmp_path / "directory.sqlite"
    bad_evidence.mkdir()
    with pytest.raises(ValueError, match="evidence ledger"):
        run(public, private, NoOp(), evidence=bad_evidence)


def test_oversized_exports_fail_before_publication(tmp_path, monkeypatch):
    suite, cases = generate()
    from benchmark_anything.bundles import PublicBundle
    from benchmark_anything.contracts import canonical

    public = PublicBundle(suite=suite, tasks=[case.task for case in cases])
    monkeypatch.setattr("benchmark_anything.bundles.MAX_BUNDLE_BYTES", len(canonical(public)))
    destination = tmp_path / "oversized"
    with pytest.raises(ValueError, match="size limit"):
        export(destination, suite, cases)
    assert not destination.exists()
