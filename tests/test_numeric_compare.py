from decimal import Decimal, Inexact, localcontext

import pytest

from benchmark_anything.numeric_compare import (
    MAX_JSON_DEPTH,
    MAX_NUMERIC_DIGITS,
    MAX_NUMERIC_EXPONENT,
    MAX_NUMERIC_RULES,
    MAX_POINTER_LENGTH,
    match_numeric_json,
    parse_numeric_json,
    validate_numeric_reference,
)


def test_absolute_and_relative_tolerance_are_inclusive_at_reference_scale():
    expected = '{"total":-100,"rate":0}'
    rules = {"/total": ("0.1", "0.005"), "/rate": ("0.001", "0.25")}
    assert match_numeric_json('{"total":-100.5,"rate":0.001}', expected, rules)
    assert not match_numeric_json('{"total":-100.50001,"rate":0.001}', expected, rules)
    assert not match_numeric_json('{"total":-100.5,"rate":0.00101}', expected, rules)
    assert not match_numeric_json("101", "100", {"": ("0", "0.00995")})


def test_decimal_comparison_ignores_ambient_context_and_binary_float_rounding():
    expected = "9007199254740993.00000000000000000000"
    boundary = "9007199254740993.00000000000000000001"
    outside = "9007199254740993.00000000000000000002"
    with localcontext() as context:
        context.prec = 3
        context.Emax = 9
        context.Emin = -9
        context.traps[Inexact] = True
        assert match_numeric_json(boundary, expected, {"": ("1e-20", "0")})
        assert not match_numeric_json(outside, expected, {"": ("1e-20", "0")})
        assert match_numeric_json("1e1000", "1e1000", {"": ("0", "0")})


def test_rfc6901_root_escaped_keys_and_array_items():
    assert match_numeric_json("1.0", "1", {"": ("0", "0")})
    expected = '{"a/b":{"~tag":[3,{"":5}]},"~1":6}'
    rules = {"/a~1b/~0tag/1/": ("0.1", "0"), "/~01": ("0.1", "0")}
    assert match_numeric_json('{"~1":5.9,"a/b":{"~tag":[3,{"":5.1}]}}', expected, rules)
    assert not match_numeric_json('{"~1":5.9,"a/b":{"~tag":[{"":5.1},3]}}', expected, rules)


@pytest.mark.parametrize(
    "bad",
    [
        '{"value":1,"labels":["first","second"],"extra":0}',
        '{"value":1}',
        '{"value":true,"labels":["first","second"]}',
        '{"value":"1","labels":["first","second"]}',
        '{"value":1,"labels":["second","first"]}',
        '{"value":1,"value":1,"labels":["first","second"]}',
        '{"value":NaN,"labels":["first","second"]}',
        '{"value":Infinity,"labels":["first","second"]}',
        '{"value":-Infinity,"labels":["first","second"]}',
        "null",
    ],
)
def test_structure_and_candidate_types_cannot_earn_tolerance_credit(bad):
    expected = '{"value":1,"labels":["first","second"]}'
    assert not match_numeric_json(bad, expected, {"/value": ("0.2", "0")})


def test_values_outside_tolerant_paths_remain_typed_and_exact():
    expected = '{"score":1,"count":10,"exact":1.500000000000000001,"zero":-0.0}'
    rules = {"/score": ("0.1", "0")}
    assert match_numeric_json(
        '{"zero":-0.0,"score":1.1,"exact":1.5000000000000000010,"count":10}', expected, rules
    )
    assert not match_numeric_json(
        '{"score":1.1,"count":10.0,"exact":1.500000000000000001,"zero":-0.0}', expected, rules
    )
    assert not match_numeric_json(
        '{"score":1.1,"count":10,"exact":1.500000000000000002,"zero":-0.0}', expected, rules
    )
    assert not match_numeric_json(
        '{"score":1.1,"count":10,"exact":1.500000000000000001,"zero":0.0}', expected, rules
    )


@pytest.mark.parametrize(
    ("value", "rules"),
    [
        ("1", {}),
        ("1", {"#": ("0", "0")}),
        ('{"a~2":1}', {"/a~2": ("0", "0")}),
        ('{"a~":1}', {"/a~": ("0", "0")}),
        ("[1,2]", {"/01": ("0", "0")}),
        ("[1,2]", {"/-": ("0", "0")}),
        ("[1,2]", {"/2": ("0", "0")}),
        ('{"a":"1"}', {"/a": ("0", "0")}),
        ('{"a":true}', {"/a": ("0", "0")}),
        ('{"a":null}', {"/a": ("0", "0")}),
        ('{"a":[]}', {"/a": ("0", "0")}),
        ('{"a":1,"a":2}', {"/a": ("0", "0")}),
        ("1", {"": ("-1", "0")}),
        ("1", {"": ("0", "1.0001")}),
        ("1", {"": ("NaN", "0")}),
        ("1", {"": ("01", "0")}),
        ("1", {"": (" 1", "0")}),
        ("1", {"": ("0", "0", "0")}),
        ("1", {"": (0, "0")}),
        ("1", {"/" + "x" * MAX_POINTER_LENGTH: ("0", "0")}),
    ],
)
def test_invalid_reference_or_policy_raises_instead_of_becoming_a_verdict(value, rules):
    with pytest.raises(ValueError):
        validate_numeric_reference(value, rules)
    with pytest.raises(ValueError):
        match_numeric_json("1", value, rules)


def test_limits_depth_coefficients_exponents_and_rule_count():
    for document in [
        "9" * (MAX_NUMERIC_DIGITS + 1),
        "1e" + str(MAX_NUMERIC_EXPONENT + 1),
        "1e-" + str(MAX_NUMERIC_EXPONENT + 1),
        "[" * (MAX_JSON_DEPTH + 1) + "0" + "]" * (MAX_JSON_DEPTH + 1),
    ]:
        assert not match_numeric_json(document, "1", {"": ("0", "0")})
        with pytest.raises(ValueError, match="limit"):
            parse_numeric_json(document)
    oversized = {f"/{index}": ("0", "0") for index in range(MAX_NUMERIC_RULES + 1)}
    with pytest.raises(ValueError, match="bounded"):
        validate_numeric_reference("[]", oversized)


def test_parser_distinguishes_integer_fractional_and_boolean_tokens():
    actual = parse_numeric_json('{"count":1,"rate":1.0000000000000000001,"approved":true}')
    assert type(actual["count"]) is int
    assert type(actual["rate"]) is Decimal
    assert actual["rate"] == Decimal("1.0000000000000000001")
    assert actual["approved"] is True
