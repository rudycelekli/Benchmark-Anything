import pytest
from pydantic import TypeAdapter, ValidationError

from benchmark_anything import numeric_compare
from benchmark_anything.artifact_checks import (
    ArtifactRule,
    evaluate_artifact_rule,
    evaluate_artifact_rules,
)

RULE = TypeAdapter(ArtifactRule)
PATH = "result/summary.json"


def make_rule(kind, **fields):
    return RULE.validate_python({"kind": kind, "path": PATH, **fields})


@pytest.mark.parametrize(
    ("fields", "content", "expected"),
    [
        ({"kind": "file-present"}, "", True),
        ({"kind": "file-present"}, None, False),
        ({"kind": "file-absent"}, "", False),
        ({"kind": "file-absent"}, None, True),
        ({"kind": "text-contains", "needle": "Ready"}, "Status: Ready", True),
        ({"kind": "text-contains", "needle": "Ready"}, "Status: ready", False),
        ({"kind": "text-contains", "needle": "Ready"}, None, False),
        ({"kind": "json-absent", "pointer": "/a/b"}, "{}", True),
        ({"kind": "json-absent", "pointer": "/a"}, '{"a":null}', False),
        ({"kind": "json-absent", "pointer": "/0"}, "[]", True),
        ({"kind": "json-absent", "pointer": "/01"}, "[]", False),
        ({"kind": "json-absent", "pointer": "/a/b"}, '{"a":null}', False),
        ({"kind": "json-absent", "pointer": ""}, "null", False),
        ({"kind": "json-absent", "pointer": "/a"}, None, False),
        ({"kind": "json-absent", "pointer": "/a"}, '{"b":0,"b":1}', False),
        ({"kind": "json-absent", "pointer": "/a"}, '{"b":Infinity}', False),
        ({"kind": "json-type", "pointer": "", "expected_type": "integer"}, "3", True),
        ({"kind": "json-type", "pointer": "", "expected_type": "integer"}, "3.0", False),
        ({"kind": "json-type", "pointer": "", "expected_type": "number"}, "false", False),
        ({"kind": "json-type", "pointer": "", "expected_type": "number"}, "3.0", True),
        ({"kind": "json-type", "pointer": "", "expected_type": "null"}, "null", True),
        (
            {"kind": "json-equals", "pointer": "/a~1b/~0/0", "value_json": "null"},
            '{"a/b":{"~":[null]}}',
            True,
        ),
        (
            {"kind": "json-equals", "pointer": "/a~1b/~0/0", "value_json": "null"},
            '{"a/b":{"~":[]}}',
            False,
        ),
        ({"kind": "json-equals", "pointer": "", "value_json": '{"a":[true]}'}, '{"a":[1]}', False),
        (
            {"kind": "json-equals", "pointer": "", "value_json": '{"a":true,"b":null}'},
            '{"b":null,"a":true}',
            True,
        ),
        ({"kind": "json-range", "pointer": "", "minimum": "0", "maximum": "1"}, "true", False),
        ({"kind": "json-range", "pointer": "", "minimum": "0", "maximum": "1"}, '"1"', False),
    ],
)
def test_artifact_checks(fields, content, expected):
    rule = RULE.validate_python({"path": PATH, **fields})

    assert evaluate_artifact_rule(rule, content) is expected


def test_exact_decimal_range_and_equality():
    value = "100000000000000000000000000.000000002"
    lower = "100000000000000000000000000.000000001"
    higher = "100000000000000000000000000.000000003"
    equal = make_rule("json-equals", pointer="", value_json=value)
    minimum = make_rule("json-range", pointer="", minimum=value)
    maximum = make_rule("json-range", pointer="", maximum=value)

    assert all(evaluate_artifact_rule(rule, value) for rule in [equal, minimum, maximum])
    assert not evaluate_artifact_rule(equal, lower)
    assert not evaluate_artifact_rule(minimum, lower)
    assert not evaluate_artifact_rule(maximum, higher)


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "file-present", "path": "../answer"},
        {"kind": "file-present", "path": ".Git/config"},
        {"kind": "file-present", "path": "some//answer"},
        {"kind": "file-present", "unexpected": True},
        {"kind": "text-contains", "needle": " "},
        {"kind": "json-absent", "pointer": "not-a-pointer"},
        {"kind": "json-absent", "pointer": "/bad~2escape"},
        {"kind": "json-absent", "pointer": "/" + "a" * 1024},
        {"kind": "json-equals", "pointer": "", "value_json": '{"a":1,"a":2}'},
        {"kind": "json-equals", "pointer": "", "value_json": "0" * 1_000_001},
        {"kind": "json-range", "pointer": ""},
        {"kind": "json-range", "pointer": "", "minimum": 1},
        {"kind": "json-range", "pointer": "", "minimum": "2", "maximum": "1"},
        {"kind": "json-range", "pointer": "", "minimum": "NaN"},
        {"kind": "json-range", "pointer": "", "maximum": "1e1001"},
    ],
)
def test_invalid_rules_rejected(fields):
    with pytest.raises(ValidationError):
        RULE.validate_python({"path": PATH, **fields})


def test_rule_set_caches_json_and_requires_every_condition(monkeypatch):
    parsed = []
    parse_numeric_json = numeric_compare.parse_numeric_json

    def observe(text):
        parsed.append(text)
        return parse_numeric_json(text)

    monkeypatch.setattr(numeric_compare, "parse_numeric_json", observe)
    rules = [
        make_rule("file-present"),
        make_rule("json-type", pointer="/reports", expected_type="array"),
        make_rule("json-range", pointer="/ready_count", minimum="2"),
        make_rule("json-absent", pointer="/error"),
        make_rule("file-absent", path="temporary.txt"),
    ]
    document = '{"reports":[],"ready_count":2}'

    assert evaluate_artifact_rules(rules, {PATH: document})
    assert parsed == [document]
    assert not evaluate_artifact_rules(rules, {PATH: document, "temporary.txt": ""})
