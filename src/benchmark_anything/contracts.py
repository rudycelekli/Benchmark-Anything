"""Versioned data exchanged across the author, agent, and evaluator boundaries."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterator
from pathlib import PurePosixPath
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from .artifact_checks import ArtifactRule


def nonblank(value: str) -> str:
    if not value.strip():
        raise ValueError("text must not be blank")
    return value


def identity_key(value: str) -> str:
    return normalize("NFKC", value).strip().casefold()


Text = Annotated[str, Field(min_length=1, max_length=32_000), AfterValidator(nonblank)]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,95}$")]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Domain = Literal["repository", "structured-data", "file-workflow"]
Split = Literal["development", "regression", "protected"]
AttemptStatus = Literal[
    "submitted", "invalid_submission", "agent_error", "infrastructure_error", "timeout"
]
ResultStatus = Literal[
    "pass", "fail", "invalid_submission", "agent_error", "infrastructure_error", "timeout"
]
MAX_TREE_BYTES = 1_000_000


def duplicate_free_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate JSON key")
        result[name] = value
    return result


def finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("JSON number is not finite")
    return parsed


def strict_json(text: str | bytes) -> object:
    return json.loads(
        text,
        object_pairs_hook=duplicate_free_object,
        parse_constant=finite_float,
        parse_float=finite_float,
    )


def proposal_transport_limit(max_change_bytes: int) -> int:
    """Bound encoded framing separately from the canonical change budget."""
    return 2 * max_change_bytes + 1024


def canonical_chunks(value: object) -> Iterator[bytes]:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    encoder = json.JSONEncoder(
        sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    )
    return (chunk.encode() for chunk in encoder.iterencode(value))


def canonical(value: object) -> bytes:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(
        value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    ).encode()


def digest(value: object) -> str:
    checksum = hashlib.sha256()
    for chunk in canonical_chunks(value):
        checksum.update(chunk)
    return checksum.hexdigest()


def validate_tree(tree: dict[str, str | None]) -> dict[str, str | None]:
    folded: set[str] = set()
    for path in tree:
        parts = PurePosixPath(path).parts
        if (
            not parts
            or path != "/".join(parts)
            or len(path) > 250
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", part) for part in parts)
            or any(part.lower() in {".", "..", ".git"} for part in parts)
            or path.lower() in folded
        ):
            raise ValueError("invalid or conflicting portable path")
        folded.add(path.lower())
    if any(
        "/".join(path.split("/")[:length]) in folded
        for path in folded
        for length in range(1, len(path.split("/")))
    ):
        raise ValueError("paths conflict with directories")
    if len(canonical(tree)) > MAX_TREE_BYTES:
        raise ValueError("file map exceeds size limit")
    return tree


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, serialize_by_alias=True
    )


class Limits(Contract):
    timeout_seconds: Annotated[int, Field(ge=1, le=900)]
    max_tokens: Annotated[int, Field(ge=1, le=100_000)]
    max_output_bytes: Annotated[int, Field(ge=128, le=MAX_TREE_BYTES)]
    memory_mb: Annotated[int, Field(ge=64, le=8192)]
    cpus: Annotated[float, Field(gt=0, le=8)]


class SourceMetadata(Contract):
    source: Text
    source_date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    license: Text
    permitted_use: Text
    synthetic: bool
    known_exposure: Text


class Provenance(SourceMetadata):
    source_sha256: Digest


ANSWER_ENVIRONMENTS = frozenset({"json-answer/v1", "json-answer-tolerance/v1"})
OracleVersion = Literal["text-tree/v1", "json-tolerance/v1", "stateflow/v1", "artifact-rules/v1"]


class PublicTask(Contract):
    schema_version: Literal["1"]
    id: Slug
    domain: Domain
    family: Slug
    split: Split
    prompt: Text
    environment: Literal[
        "text-tree/v1",
        "json-answer/v1",
        "stateflow/v1",
        "json-tolerance/v1",
        "json-answer-tolerance/v1",
        "artifact-rules/v1",
    ]
    inputs: dict[str, str]
    permitted_actions: list[Literal["write", "delete"]]
    limits: Limits
    provenance: Provenance
    oracle_ref: Digest
    witness_ref: Digest

    @model_validator(mode="after")
    def answer_contract(self) -> PublicTask:
        if self.environment == "stateflow/v1":
            if (
                set(self.inputs) != {"workflow.json"}
                or self.permitted_actions != ["write"]
                or self.domain != "file-workflow"
            ):
                raise ValueError("stateflow tasks require workflow.json and write permission")
            from .state_machine import StateSpec

            try:
                StateSpec.model_validate(strict_json(self.inputs["workflow.json"]))
            except (ValueError, RecursionError):
                raise ValueError("invalid public stateflow specification") from None
            return self
        if self.environment not in ANSWER_ENVIRONMENTS:
            return self
        families = (
            {"numeric-json"}
            if self.environment == "json-answer-tolerance/v1"
            else {"multiple-choice", "exact-string", "structured-json"}
        )
        if (
            set(self.inputs) != {"question.json"}
            or self.permitted_actions != ["write"]
            or self.domain != "structured-data"
        ):
            raise ValueError("JSON answer tasks require exactly question.json and write permission")
        try:
            question = strict_json(self.inputs["question.json"])
        except (ValueError, RecursionError):
            raise ValueError("invalid JSON answer task input") from None
        if (
            not isinstance(question, dict)
            or self.family not in families
            or question.get("kind") != self.family
            or not isinstance(question.get("question"), str)
        ):
            raise ValueError("invalid JSON answer task question")
        keys = (
            {"kind", "question", "options"}
            if self.family == "multiple-choice"
            else {"kind", "question"}
        )
        if set(question) != keys:
            raise ValueError("unexpected fields in public answer task question")
        return self

    @field_validator("inputs")
    @classmethod
    def validate_inputs(cls, value: dict[str, str]) -> dict[str, str]:
        validate_tree(value)
        return value

    @field_validator("permitted_actions")
    @classmethod
    def unique_actions(cls, value: list[str]) -> list[str]:
        if not value or len(value) != len(set(value)):
            raise ValueError("permitted_actions must be nonempty and unique")
        return value


class Suite(Contract):
    schema_version: Literal["1"]
    id: Slug
    version: Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")]
    measured_construct: Text = Field(alias="construct")
    population: Text
    scope: Text
    task_distribution: dict[Slug, Annotated[int, Field(ge=1)]]
    split_policy: Text
    allowed_tools: Annotated[list[Text], Field(min_length=1)]
    scoring_rules: Text
    oracle_version: OracleVersion | Literal["mixed/v1"]
    provenance: Text
    limitations: Annotated[list[Text], Field(min_length=1)]
    primary_metric: Literal["pass@1"]
    stopping_rule: Text
    seed: Annotated[int, Field(ge=0, le=2**63 - 1)]


class Witness(Contract):
    changes: dict[str, str | None]
    author: Text

    _validate_changes = field_validator("changes")(validate_tree)


class FileOracle(Contract):
    # Complete expected terminal state, including files that must stay unchanged.
    expected: dict[str, str]
    json_paths: list[str]
    author: Text

    @model_validator(mode="after")
    def check_tree(self) -> FileOracle:
        validate_tree(self.expected)
        if len(set(self.json_paths)) != len(self.json_paths):
            raise ValueError("duplicate JSON comparison paths")
        for path in self.json_paths:
            if path not in self.expected:
                raise ValueError("JSON comparison path missing from expected tree")
        return self


class Oracle(FileOracle):
    version: Literal["text-tree/v1"]

    @model_validator(mode="after")
    def check_exact_json(self) -> Oracle:
        for path in self.json_paths:
            strict_json(self.expected[path])
        return self


class NumericToleranceRule(Contract):
    pointer: Annotated[str, Field(max_length=1024)]
    absolute: Annotated[str, Field(min_length=1, max_length=300)] = "0"
    relative: Annotated[str, Field(min_length=1, max_length=300)] = "0"


def numeric_rules(rows: list[NumericToleranceRule]) -> dict[str, tuple[str, str]]:
    return {row.pointer: (row.absolute, row.relative) for row in rows}


class ToleranceOracle(FileOracle):
    version: Literal["json-tolerance/v1"]
    tolerances: Annotated[
        dict[str, Annotated[list[NumericToleranceRule], Field(min_length=1, max_length=128)]],
        Field(min_length=1, max_length=128),
    ]

    @model_validator(mode="after")
    def check_tolerance_json(self) -> ToleranceOracle:
        from .numeric_compare import validate_numeric_reference

        if not self.tolerances.keys() <= set(self.json_paths):
            raise ValueError("numeric tolerance files must be declared as JSON paths")
        if sum(map(len, self.tolerances.values())) > 128:
            raise ValueError("numeric oracle supports up to 128 scoped tolerances")
        for path in self.json_paths:
            if path not in self.tolerances:
                strict_json(self.expected[path])
                continue
            rows = self.tolerances[path]
            rules = numeric_rules(rows)
            if len(rules) != len(rows):
                raise ValueError("numeric tolerance pointers must be unique in each file")
            validate_numeric_reference(self.expected[path], rules)
        return self


class StateMilestone(Contract):
    tool: Slug
    record_id: Slug
    data: dict[Slug, JsonValue] | None = None


class StateEffectLimit(Contract):
    tool: Slug
    record_id: Slug
    minimum: Annotated[int, Field(ge=0, le=256)]
    maximum: Annotated[int, Field(ge=0, le=256)]

    @model_validator(mode="after")
    def ordered_bounds(self) -> StateEffectLimit:
        if self.minimum > self.maximum:
            raise ValueError("effect bounds are reversed")
        return self


class StateOracle(Contract):
    version: Literal["stateflow/v1"]
    expected_records: Annotated[dict[Slug, dict[Slug, JsonValue]], Field(max_length=256)]
    required_order: Annotated[list[StateMilestone], Field(max_length=256)] = Field(
        default_factory=list
    )
    effect_limits: Annotated[list[StateEffectLimit], Field(max_length=256)] = Field(
        default_factory=list
    )
    allow_unlisted_mutations: bool = False
    author: Text

    @model_validator(mode="after")
    def validate_limits(self) -> StateOracle:
        identities = {(entry.tool, entry.record_id) for entry in self.effect_limits}
        if len(identities) != len(self.effect_limits):
            raise ValueError("effect limits must have unique tool and record pairs")
        if len(canonical(self)) > MAX_TREE_BYTES:
            raise ValueError("stateflow oracle exceeds size limit")
        return self


class ArtifactOracle(Contract):
    version: Literal["artifact-rules/v1"]
    writable_paths: Annotated[list[str], Field(min_length=1, max_length=64)]
    rules: Annotated[list[ArtifactRule], Field(min_length=1, max_length=128)]
    author: Text

    @model_validator(mode="after")
    def validate_scope(self) -> ArtifactOracle:
        scope = set(self.writable_paths)
        if len(scope) != len(self.writable_paths):
            raise ValueError("artifact writable paths must be unique")
        validate_tree(dict.fromkeys(scope))
        if not scope <= {rule.path for rule in self.rules}:
            raise ValueError("each writable artifact needs an explicit rule")
        if len(canonical(self)) > MAX_TREE_BYTES:
            raise ValueError("artifact oracle exceeds size limit")
        return self


TaskOracle = Annotated[
    Oracle | ToleranceOracle | StateOracle | ArtifactOracle, Field(discriminator="version")
]


def task_oracle_version(task: PublicTask) -> OracleVersion:
    if task.environment in {"stateflow/v1", "artifact-rules/v1"}:
        return task.environment
    if task.environment in {"json-tolerance/v1", "json-answer-tolerance/v1"}:
        return "json-tolerance/v1"
    return "text-tree/v1"


def oracle_profile(tasks: list[PublicTask]) -> OracleVersion | Literal["mixed/v1"]:
    versions = {task_oracle_version(task) for task in tasks}
    if len(versions) > 1:
        return "mixed/v1"
    return next(iter(versions), "text-tree/v1")


class PrivateTask(Contract):
    task_id: Slug
    source_group: Slug
    template_group: Slug
    rule_group: Slug
    oracle: TaskOracle
    oracle_salt: Digest
    witness: Witness
    witness_salt: Digest


class Attempt(Contract):
    status: AttemptStatus
    changes: dict[str, str | None] = Field(default_factory=dict)
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None
    model: str = ""
    detail: str = ""


class Result(Contract):
    task_id: Slug
    family: Slug
    domain: Domain
    status: ResultStatus
    seconds: Annotated[float, Field(ge=0)]
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None
    model: str = ""
    detail: str = ""
    evidence_hash: Digest


class Run(Contract):
    schema_version: Literal["1"] = "1"
    suite_id: Slug
    suite_version: str
    suite_digest: Digest
    adapter_id: str
    package_version: str
    environment: dict[str, str]
    split: Split
    seed: Annotated[int, Field(ge=0)]
    results: list[Result]
    budgets: dict[Slug, Limits] = Field(default_factory=dict)
    replicate: Slug = "primary"

    @model_validator(mode="after")
    def unique_results(self) -> Run:
        if len({result.task_id for result in self.results}) != len(self.results):
            raise ValueError("a run can only hold one result per task")
        return self


class Review(Contract):
    task_id: Slug
    task_digest: Digest
    reviewer: Text
    clarity: bool
    realism: bool
    solvability: bool
    alignment: bool
    witness_verified: bool
    notes: Text


class BenchmarkCase(Contract):
    task: PublicTask
    private: PrivateTask
