"""Bounded, exact decimal comparisons at explicitly selected JSON pointers."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from fractions import Fraction

from .contracts import MAX_TREE_BYTES, duplicate_free_object

MAX_NUMERIC_DIGITS = 256
MAX_NUMERIC_EXPONENT = 1000
MAX_JSON_DEPTH = 64
MAX_NUMERIC_RULES = 128
MAX_POINTER_LENGTH = 1024

_DECIMAL = re.compile(r"-?(0|[1-9][0-9]*)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?")
_ARRAY_INDEX = re.compile(r"(?:0|[1-9][0-9]*)")
_INVALID_POINTER_ESCAPE = re.compile(r"~(?![01])")

Rules = dict[str, tuple[str, str]]
CompiledRules = dict[tuple[str, ...], tuple[Fraction, Fraction]]


def _numeric_token(value: str) -> Decimal:
    # Bound the token before Decimal construction, including strings supplied as policy.
    if len(value) > MAX_NUMERIC_DIGITS + 18:
        raise ValueError("numeric token exceeds length limit")
    match = _DECIMAL.fullmatch(value)
    if match is None:
        raise ValueError("invalid numeric token")
    coefficient = match[1] + (match[2] or "")
    if len(coefficient) > MAX_NUMERIC_DIGITS:
        raise ValueError("numeric coefficient exceeds digit limit")
    if match[3] is not None and abs(int(match[3])) > MAX_NUMERIC_EXPONENT:
        raise ValueError("numeric exponent exceeds limit")
    number = Decimal(value)
    if not number.is_zero() and abs(number.adjusted()) > MAX_NUMERIC_EXPONENT:
        raise ValueError("numeric magnitude exceeds exponent limits")
    return number


def _integer(value: str) -> int:
    _numeric_token(value)
    return int(value)


def _reject_constant(_: str) -> object:
    raise ValueError("JSON number must be finite")


def parse_numeric_json(text: str) -> object:
    """Parse bounded JSON, preserving integers and exact decimal numbers."""
    if not isinstance(text, str):
        raise ValueError("numeric JSON input must be text")  # noqa: TRY004 - data validation
    try:
        if len(text) > MAX_TREE_BYTES or len(text.encode("utf-8")) > MAX_TREE_BYTES:
            raise ValueError("numeric JSON exceeds size limit")
        value = json.loads(
            text,
            object_pairs_hook=duplicate_free_object,
            parse_float=_numeric_token,
            parse_int=_integer,
            parse_constant=_reject_constant,
        )
    except (UnicodeError, RecursionError):
        raise ValueError("invalid numeric JSON encoding or nesting") from None
    pending = [(value, 0)]
    while pending:
        node, depth = pending.pop()
        if depth > MAX_JSON_DEPTH:
            raise ValueError("numeric JSON exceeds nesting limit")
        if isinstance(node, list):
            pending.extend((child, depth + 1) for child in node)
        elif isinstance(node, dict):
            pending.extend((child, depth + 1) for child in node.values())
    return value


def _unescape_pointer(pointer: str) -> tuple[str, ...]:
    if not isinstance(pointer, str) or len(pointer) > MAX_POINTER_LENGTH:
        raise ValueError("invalid numeric JSON pointer")
    if not pointer:
        return ()
    if not pointer.startswith("/") or _INVALID_POINTER_ESCAPE.search(pointer):
        raise ValueError("invalid numeric JSON pointer")
    return tuple(token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/"))


def _at_pointer(reference: object, path: tuple[str, ...]) -> object:
    node = reference
    for token in path:
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif (
            isinstance(node, list)
            and len(token) <= len(str(len(node)))
            and (_ARRAY_INDEX.fullmatch(token) and int(token) < len(node))
        ):
            node = node[int(token)]
        else:
            raise ValueError("numeric JSON pointer does not resolve in reference")
    return node


def _exact_fraction(value: object) -> Fraction:
    if type(value) is int or isinstance(value, Decimal):
        return Fraction(value)
    raise ValueError("tolerance must target a JSON number")


def _threshold(value: str) -> Fraction:
    if not isinstance(value, str):
        raise ValueError("numeric tolerance must be a decimal string")  # noqa: TRY004 - data validation
    tolerance = Fraction(_numeric_token(value))
    if tolerance < 0:
        raise ValueError("numeric tolerance must be nonnegative")
    return tolerance


def _compile_rules(reference: object, rules: Rules) -> CompiledRules:
    if not isinstance(rules, dict) or not 1 <= len(rules) <= MAX_NUMERIC_RULES:
        raise ValueError("numeric comparison requires a bounded nonempty set of rules")
    compiled = {}
    for pointer, thresholds in rules.items():
        if not isinstance(thresholds, tuple) or len(thresholds) != 2:
            raise ValueError("numeric rule must provide absolute and relative tolerance")
        path = _unescape_pointer(pointer)
        reference_number = _exact_fraction(_at_pointer(reference, path))
        absolute, relative = map(_threshold, thresholds)
        if relative > 1:
            raise ValueError("relative tolerance cannot exceed one")
        compiled[path] = (reference_number, max(absolute, relative * abs(reference_number)))
    return compiled


def validate_numeric_reference(expected: str, rules: Rules) -> None:
    """Raise ValueError when the reference document or a declared rule is invalid."""
    _compile_rules(parse_numeric_json(expected), rules)


def _matches(
    candidate: object, reference: object, rules: CompiledRules, path: tuple[str, ...]
) -> bool:
    if path in rules:
        number, allowance = rules[path]
        try:
            return abs(_exact_fraction(candidate) - number) <= allowance
        except ValueError:
            return False
    if type(candidate) is not type(reference):
        return False
    if isinstance(candidate, dict):
        return candidate.keys() == reference.keys() and all(
            _matches(value, reference[key], rules, (*path, key)) for key, value in candidate.items()
        )
    if isinstance(candidate, list):
        return len(candidate) == len(reference) and all(
            _matches(value, reference[index], rules, (*path, str(index)))
            for index, value in enumerate(candidate)
        )
    if isinstance(candidate, Decimal) and candidate.is_zero() and reference.is_zero():
        return candidate.is_signed() == reference.is_signed()
    return candidate == reference


def match_numeric_json(candidate: str, expected: str, rules: Rules) -> bool:
    """Grade exact JSON structure with inclusive numeric allowances at named pointers."""
    reference = parse_numeric_json(expected)
    compiled = _compile_rules(reference, rules)
    try:
        submitted = parse_numeric_json(candidate)
    except ValueError:
        return False
    return _matches(submitted, reference, compiled, ())
