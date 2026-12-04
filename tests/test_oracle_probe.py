import json

import pytest

from benchmark_anything.authoring import generate, suite_for
from benchmark_anything.bundles import atomic_json, export
from benchmark_anything.cli import main
from benchmark_anything.evaluator import commitment
from benchmark_anything.numeric_compare import parse_numeric_json
from benchmark_anything.oracle_probe import json_layout_variants, probe_json_layout


def _aggregation(*, structural=True):
    _, cases = generate(seed=2)
    case = next(case for case in cases if case.task.family == "aggregation")
    if not structural:
        oracle = case.private.oracle.model_copy(update={"json_paths": []})
        case.private.oracle = oracle
        case.task.oracle_ref = commitment(oracle, case.private.oracle_salt)
    return case


def test_layout_variants_preserve_escapes_decimal_lexemes_and_array_order():
    source = r'{"s":" spaced , : \" ] ","numbers":[-0.00,1.230000000000000000000001e-50,2]}'
    variants = json_layout_variants(source)
    for text in variants.values():
        assert parse_numeric_json(text) == parse_numeric_json(source)
        assert r'" spaced , : \" ] "' in text
        assert "-0.00" in text
        assert "1.230000000000000000000001e-50" in text
        assert json_layout_variants(text)["compact"] == source


def test_reverse_key_order_keeps_non_member_bytes_and_nested_array_order():
    source = ' { "a" : [{ "z": -0.00,  "x": 1.230000000000000000000001e-50 }, {}],\n "b": [] }\t'
    expected = ' { "b": [],\n "a" : [{ "x": 1.230000000000000000000001e-50,  "z": -0.00 }, {}] }\t'
    reversed_keys = json_layout_variants(source, include_key_order=True)["reverse-object-keys"]
    assert reversed_keys == expected
    assert parse_numeric_json(reversed_keys) == parse_numeric_json(source)
    for unchanged in ("null", ' [ {} , { "only": 1 } ] '):
        assert (
            json_layout_variants(unchanged, include_key_order=True)["reverse-object-keys"]
            == unchanged
        )
    with pytest.raises(ValueError):
        json_layout_variants(r'{"key":0,"k\u0065y":1}', include_key_order=True)


def test_layout_flips_both_directions_and_ignores_identical_variants():
    strict = _aggregation(structural=False)
    changes = strict.private.witness.changes
    path = "summary.json"
    report = probe_json_layout(strict, changes, [path])
    assert report["baseline"]["verdict"] == "pass"
    assert report["coverage"] == "complete"
    assert report["acceptance_flips"] == report["checked"] == 2

    spaced = {path: json_layout_variants(changes[path])["spaced"]}
    report = probe_json_layout(strict, spaced, [path])
    assert report["baseline"]["verdict"] == "fail"
    assert report["acceptance_flips"] == 1
    assert (
        next(row for row in report["outcomes"] if row["variant"] == "compact")["verdict"] == "pass"
    )

    structural = _aggregation()
    assert probe_json_layout(structural, changes, [path])["acceptance_flips"] == 0


def test_layout_skips_budget_failures_and_rejects_invalid_json_or_paths():
    case = _aggregation()
    case.task.limits.max_output_bytes = 128
    assert _aggregation().task.limits.max_output_bytes > 128
    candidate = {"summary.json": json.dumps(list(range(32)), separators=(",", ":"))}
    report = probe_json_layout(case, candidate, ["summary.json"])
    assert report["coverage"] == "partial"
    assert report["skipped"]
    assert all(row["reason"] == "output_budget" for row in report["skipped"])
    assert report["acceptance_flips"] == 0
    with pytest.raises(ValueError, match="valid bounded JSON"):
        probe_json_layout(case, {"summary.json": '{"a":1,"a":2}'}, ["summary.json"])
    with pytest.raises(ValueError, match="written by the proposal"):
        probe_json_layout(case, {"summary.json": None}, ["summary.json"])


def test_layout_cli_emits_evidence_and_can_fail_on_flips(tmp_path, capsys):
    case = _aggregation(structural=False)
    workspace = tmp_path / "workspace"
    export(workspace, suite_for([case], seed=2, suite_id="test-layout"), [case])
    proposal = tmp_path / "proposal.json"
    atomic_json(proposal, {"changes": case.private.witness.changes})
    args = [
        "probe-json-layout",
        str(workspace),
        "--task",
        case.task.id,
        "--proposal",
        str(proposal),
        "--json-path",
        "summary.json",
    ]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert main([*args, "--fail-on-flip"]) == 1
    assert json.loads(capsys.readouterr().out) == result
    assert len({row["changes_sha256"] for row in result["outcomes"]}) == 2
    assert all("changes" not in row for row in result["outcomes"])
    assert main([*args, "--include-key-order", "--fail-on-flip"]) == 1
    extended = json.loads(capsys.readouterr().out)
    assert extended["schema_version"] == "json-layout-probe/v2"
    reordered = next(row for row in extended["outcomes"] if row["variant"] == "reverse-object-keys")
    assert reordered["acceptance_flipped"]
    structural = _aggregation()
    assert not probe_json_layout(
        structural, case.private.witness.changes, ["summary.json"], include_key_order=True
    )["acceptance_flips"]
