import pytest
from pydantic import ValidationError

from benchmark_anything.adapters import NoOp
from benchmark_anything.authoring import generate, make_case, suite_for
from benchmark_anything.bundles import export, load_workspace
from benchmark_anything.contracts import Attempt, NumericToleranceRule, canonical, digest
from benchmark_anything.datasets import DatasetConfig, import_dataset
from benchmark_anything.evaluator import audit, judge
from benchmark_anything.ledger import replay
from benchmark_anything.runner import run

ROW = {
    "id": "precision",
    "kind": "numeric-json",
    "question": "Return the reported value and unit.",
    "reference_json": '{"value":12345678901234567890.1000000001,"unit":"mm"}',
    "tolerances": [{"pointer": "/value", "absolute": "0.0000000001"}],
}


def _config():
    return DatasetConfig(
        id="numeric-fixtures",
        source="Original synthetic example",
        source_date="2026-11-30",
        license="MIT",
        permitted_use="Public development",
        known_exposure="Synthetic",
        synthetic=True,
        rights_attested=True,
        public_export_allowed=True,
        reference_author="test-producer",
    )


def _import(tmp_path, row=ROW):
    source = tmp_path / "rows.jsonl"
    source.write_bytes(canonical(row) + b"\n")
    return import_dataset(source, _config(), author_key=b"z" * 32)


def _grade(case, value, **other):
    attempt = Attempt(status="submitted", changes={"answer.json": value, **other})
    return judge(case.task, case.private.oracle, attempt)[0]


def test_import_preserves_decimal_precision_and_hides_reference(tmp_path):
    suite, cases = _import(tmp_path)
    [case] = cases
    assert suite.oracle_version == "json-tolerance/v1"
    assert case.task.environment == "json-answer-tolerance/v1"
    assert "12345678901234567890" not in case.task.model_dump_json()
    assert '"pointer":"/value"' in case.task.prompt
    assert audit(case)["passed"]

    assert (
        _grade(case, '{"answer":{"unit":"mm","value":12345678901234567890.1000000002}}') == "pass"
    )
    assert (
        _grade(case, '{"answer":{"unit":"mm","value":12345678901234567890.1000000003}}') == "fail"
    )
    assert (
        _grade(case, '{"answer":{"unit":"cm","value":12345678901234567890.1000000002}}') == "fail"
    )
    assert _grade(case, '{"answer":{"unit":"mm","value":true}}') == "fail"
    assert (
        _grade(case, '{"answer":{"unit":"mm","value":12345678901234567890.1000000002},"extra":0}')
        == "fail"
    )
    assert (
        _grade(
            case,
            '{"answer":{"unit":"mm","value":12345678901234567890.1000000002}}',
            **{"question.json": "unrelated"},
        )
        == "fail"
    )


@pytest.mark.parametrize("pointer", ["/missing", "/unit", "/value/~2"])
def test_invalid_reference_scope_fails_import(tmp_path, pointer):
    row = ROW | {"tolerances": [{"pointer": pointer, "absolute": "0.01"}]}
    with pytest.raises(ValueError, match="row 1"):
        _import(tmp_path, row)


def test_bundle_mixed_profile_and_replay(tmp_path):
    _, [numeric] = _import(tmp_path)
    _, cases = generate(seed=0)
    mixed = [numeric, cases[0]]
    suite = suite_for(mixed, seed=0, suite_id="mixed-test")
    workspace = tmp_path / "bundle"
    export(workspace, suite, mixed)
    public, private = load_workspace(workspace)
    assert public.suite.oracle_version == "mixed/v1"
    ledger = tmp_path / "ledger.sqlite"
    receipt = run(public, private, NoOp(), evidence=ledger)
    assert replay(public, private, receipt, ledger)["matched"] == 2


def test_file_oracle_requires_declared_tolerance_paths():
    _, [sample, *_] = generate()
    details = {
        "task_id": "rounded-file",
        "family": "rounded-result",
        "domain": "file-workflow",
        "prompt": "Create a report whose value rounds to 3.14.",
        "before": {},
        "after": {"report.json": '{"value":3.14}'},
        "author_key": b"z" * 32,
        "provenance": sample.task.provenance,
        "source_group": "numeric-file",
        "template_group": "one",
        "rule_group": "one",
        "tolerances": {"report.json": [NumericToleranceRule(pointer="/value", absolute="0.01")]},
    }
    with pytest.raises(ValidationError, match="declared as JSON paths"):
        make_case(**details)
    case = make_case(**details, json_paths=["report.json"])
    assert case.task.environment == "json-tolerance/v1"
    proposal = Attempt(status="submitted", changes={"report.json": '{"value":3.15}'})
    assert judge(case.task, case.private.oracle, proposal)[0] == "pass"
    assert digest(audit(case)) == digest(audit(case))
