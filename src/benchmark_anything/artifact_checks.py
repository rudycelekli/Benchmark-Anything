"""Declarative checks on the final contents of text and JSON files."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_MISSING = object()
_INVALID = object()
_JSON_TYPES = {
    "null": (type(None),),
    "boolean": (bool,),
    "number": (int, Decimal),
    "integer": (int,),
    "string": (str,),
    "array": (list,),
    "object": (dict,),
}


class _PathRule(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )

    path: Annotated[str, Field(min_length=1, max_length=250)]

    @field_validator("path")
    @classmethod
    def _portable_path(cls, path: str) -> str:
        from .contracts import validate_tree

        validate_tree({path: None})
        return path


class FilePresent(_PathRule):
    kind: Literal["file-present"]


class FileAbsent(_PathRule):
    kind: Literal["file-absent"]


class TextContains(_PathRule):
    kind: Literal["text-contains"]
    needle: Annotated[str, Field(min_length=1, max_length=32_000)]

    @field_validator("needle")
    @classmethod
    def _nonblank_needle(cls, needle: str) -> str:
        if not needle.strip():
            raise ValueError("text needle must be nonblank")
        return needle


class _JsonRule(_PathRule):
    pointer: Annotated[str, Field(max_length=1024)]

    @field_validator("pointer")
    @classmethod
    def _valid_pointer(cls, pointer: str) -> str:
        from .numeric_compare import _unescape_pointer

        _unescape_pointer(pointer)
        return pointer


class JsonEquals(_JsonRule):
    kind: Literal["json-equals"]
    value_json: str

    @field_validator("value_json")
    @classmethod
    def _bounded_value(cls, value: str) -> str:
        from .numeric_compare import parse_numeric_json

        try:
            parse_numeric_json(value)
        except ValueError:
            raise ValueError("invalid or oversized JSON comparison value") from None
        return value


class JsonAbsent(_JsonRule):
    kind: Literal["json-absent"]


class JsonRange(_JsonRule):
    kind: Literal["json-range"]
    minimum: Annotated[str, Field(max_length=274)] | None = None
    maximum: Annotated[str, Field(max_length=274)] | None = None

    @model_validator(mode="after")
    def _ordered_bounds(self) -> JsonRange:
        from .numeric_compare import _numeric_token

        if self.minimum is None and self.maximum is None:
            raise ValueError("JSON range requires a minimum or maximum")
        minimum = _numeric_token(self.minimum) if self.minimum is not None else None
        maximum = _numeric_token(self.maximum) if self.maximum is not None else None
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError("JSON range minimum must not exceed maximum")
        return self


class JsonType(_JsonRule):
    kind: Literal["json-type"]
    expected_type: Literal["null", "boolean", "number", "integer", "string", "array", "object"]


ArtifactRule = Annotated[
    FilePresent | FileAbsent | TextContains | JsonEquals | JsonAbsent | JsonRange | JsonType,
    Field(discriminator="kind"),
]


def _resolve_pointer(document: object, pointer: str) -> object:
    from .numeric_compare import _ARRAY_INDEX, _unescape_pointer

    node = document
    for token in _unescape_pointer(pointer):
        if isinstance(node, dict):
            if token not in node:
                return _MISSING
            node = node[token]
        elif isinstance(node, list) and _ARRAY_INDEX.fullmatch(token):
            if len(token) > len(str(len(node))) or int(token) >= len(node):
                return _MISSING
            node = node[int(token)]
        else:
            return _INVALID
    return node


def _evaluate_json(rule: JsonEquals | JsonAbsent | JsonRange | JsonType, document: object) -> bool:
    from .numeric_compare import _matches, _numeric_token, parse_numeric_json

    value = _resolve_pointer(document, rule.pointer)
    if isinstance(rule, JsonAbsent):
        return value is _MISSING
    if value is _MISSING or value is _INVALID:
        return False
    if isinstance(rule, JsonEquals):
        reference = parse_numeric_json(rule.value_json)
        return _matches(value, reference, {}, ())
    if isinstance(rule, JsonType):
        return type(value) in _JSON_TYPES[rule.expected_type]
    if type(value) not in _JSON_TYPES["number"]:
        return False
    return (rule.minimum is None or value >= _numeric_token(rule.minimum)) and (
        rule.maximum is None or value <= _numeric_token(rule.maximum)
    )


def evaluate_artifact_rules(rules: list[ArtifactRule], files: dict[str, str]) -> bool:
    """Require every rule to pass, parsing each referenced JSON file at most once."""
    from .numeric_compare import parse_numeric_json

    parsed: dict[str, object] = {}
    for rule in rules:
        content = files.get(rule.path)
        if isinstance(rule, FileAbsent):
            if content is not None:
                return False
        elif content is None:
            return False
        elif isinstance(rule, TextContains):
            if rule.needle not in content:
                return False
        elif not isinstance(rule, FilePresent):
            if rule.path not in parsed:
                try:
                    parsed[rule.path] = parse_numeric_json(content)
                except ValueError:
                    return False
            if not _evaluate_json(rule, parsed[rule.path]):
                return False
    return True


def evaluate_artifact_rule(rule: ArtifactRule, content: str | None) -> bool:
    """Check one file's contents, using None to represent an absent file."""
    return evaluate_artifact_rules([rule], {rule.path: content} if content is not None else {})
