"""Convert authorized local JSONL rows into exact-answer benchmark tasks."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from .authoring import DEFAULT_LIMITS, make_case, suite_for
from .contracts import (
    BenchmarkCase,
    Contract,
    Limits,
    NumericToleranceRule,
    Provenance,
    Slug,
    Split,
    Suite,
    Text,
    canonical,
    digest,
    identity_key,
    strict_json,
)

MAX_DATASET_BYTES = 32_000_000
MAX_ROW_BYTES = 200_000
MAX_ROWS = 10_000

QUESTION_FILE = "question.json"
ANSWER_FILE = "answer.json"

_RULES = {
    "multiple-choice": 'Set "answer" to the ID of exactly one option from the question file.',
    "exact-string": 'Set "answer" to an exact JSON string. Preserve its case and whitespace.',
    "numeric-json": (
        'Set "answer" to the requested JSON value. Match the shape and exact values except '
        "where a numeric tolerance is declared."
    ),
    "structured-json": (
        'Set "answer" to the requested JSON value. Object key order and JSON formatting '
        "are ignored. Array order, value types and integer versus decimal forms matter."
    ),
}


class DatasetConfig(Contract):
    """Operator attestation and controlled metadata for one local source."""

    schema_version: Literal["1"] = "1"
    id: Slug
    version: Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")] = "0.1.0"
    seed: Annotated[int, Field(ge=0)] = 0
    split: Split = "development"
    source: Text
    source_date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    license: Text
    permitted_use: Text
    known_exposure: Text
    synthetic: bool
    rights_attested: Literal[True]
    public_export_allowed: bool
    reference_author: Text
    source_group: Slug | None = None
    template_group: Slug | None = None
    rule_group: Slug | None = None
    limits: Limits = Field(default_factory=lambda: DEFAULT_LIMITS.model_copy(deep=True))

    @field_validator("source_date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        date.fromisoformat(value)
        return value

    @field_validator("rights_attested", mode="before")
    @classmethod
    def validate_attestation(cls, value: object) -> bool:
        if value is not True:
            raise ValueError("dataset import rights must be explicitly attested")
        return True

    @model_validator(mode="after")
    def validate_visibility(self) -> DatasetConfig:
        if self.split != "protected" and not self.public_export_allowed:
            raise ValueError("a dataset that cannot be shared must use the protected split")
        return self


class Choice(Contract):
    id: Slug
    text: Text


class Question(Contract):
    id: Slug
    question: Text


class MultipleChoiceRow(Question):
    kind: Literal["multiple-choice"]
    options: Annotated[list[Choice], Field(min_length=2, max_length=20)]
    answer: Slug

    @model_validator(mode="after")
    def validate_options(self) -> MultipleChoiceRow:
        option_ids = {option.id for option in self.options}
        if len(option_ids) != len(self.options):
            raise ValueError("option IDs must be unique")
        if len({option.text for option in self.options}) != len(self.options):
            raise ValueError("option texts must be distinct")
        if self.answer not in option_ids:
            raise ValueError("answer must refer to an option ID")
        return self


class ExactStringRow(Question):
    kind: Literal["exact-string"]
    answer: Annotated[str, Field(max_length=32_000)]


class StructuredJSONRow(Question):
    kind: Literal["structured-json"]
    answer: JsonValue


class NumericJSONRow(Question):
    kind: Literal["numeric-json"]
    reference_json: Annotated[Text, Field(max_length=32_000)]
    tolerances: Annotated[list[NumericToleranceRule], Field(min_length=1, max_length=128)]


DatasetRow = Annotated[
    MultipleChoiceRow | ExactStringRow | StructuredJSONRow | NumericJSONRow,
    Field(discriminator="kind"),
]
_ROWS = TypeAdapter(DatasetRow)


class _ReferenceBudgetError(ValueError):
    """The expected answer cannot fit under the declared task output budget."""


def _make_dataset_case(
    row: DatasetRow, config: DatasetConfig, *, author_key: bytes
) -> BenchmarkCase:
    public_question: dict[str, object] = {
        "kind": row.kind,
        "question": row.question,
    }
    if isinstance(row, MultipleChoiceRow):
        public_question["options"] = [option.model_dump(mode="json") for option in row.options]
    policies = None
    scoring = _RULES[row.kind]
    if isinstance(row, NumericJSONRow):
        answer = '{"answer":' + row.reference_json + "}"
        policies = {
            ANSWER_FILE: [
                rule.model_copy(update={"pointer": "/answer" + rule.pointer})
                for rule in row.tolerances
            ]
        }
        declared = canonical([rule.model_dump(mode="json") for rule in row.tolerances]).decode()
        scoring += f" Numeric tolerance rules relative to the answer: {declared}."
    else:
        answer = canonical({"answer": row.answer}).decode()
    if len(canonical({ANSWER_FILE: answer})) > config.limits.max_output_bytes:
        raise _ReferenceBudgetError("reference answer exceeds the configured output limit")
    inputs = {QUESTION_FILE: canonical(public_question).decode()}
    fields = {
        "source": config.source,
        "source_date": config.source_date,
        "license": config.license,
        "permitted_use": config.permitted_use,
        "known_exposure": config.known_exposure,
        "synthetic": config.synthetic,
    }
    return make_case(
        task_id=row.id,
        domain="structured-data",
        family=row.kind,
        prompt=(
            f"Read the task data in {QUESTION_FILE} and create {ANSWER_FILE}. "
            'Write one JSON object containing only the key "answer". '
            f"{scoring} Leave {QUESTION_FILE} unchanged."
        ),
        before=inputs,
        after={**inputs, ANSWER_FILE: answer},
        # A public checksum over an unredacted row would reveal low-entropy answers.
        # Use the public projection here; make_case separately commits the answer with a secret salt.
        provenance=Provenance(**fields, source_sha256=digest(public_question)),
        source_group=config.source_group or f"dataset-{digest(identity_key(config.source))}",
        template_group=config.template_group or f"dataset-{row.kind}-v1",
        rule_group=config.rule_group or f"dataset-{row.kind}-v1",
        author_key=author_key,
        json_paths=[ANSWER_FILE],
        split=config.split,
        oracle_author=config.reference_author,
        witness_author=config.reference_author,
        limits=config.limits,
        environment="json-answer/v1",
        tolerances=policies,
    )


def import_dataset(
    path: Path, config: DatasetConfig, *, author_key: bytes
) -> tuple[Suite, list[BenchmarkCase]]:
    """Read local authorized UTF-8 JSONL, treating question and reference data as inert values."""
    config = DatasetConfig.model_validate(config.model_dump(mode="python"))
    if type(author_key) is not bytes or len(author_key) < 32:
        raise ValueError("dataset author key must be at least 32 bytes")
    if not path.is_file():
        raise ValueError("dataset source must be a local file")
    cases = []
    seen_ids: set[str] = set()
    seen_questions: set[str] = set()
    dataset_bytes = 0
    with path.open("rb") as stream:
        for row_number in range(1, MAX_ROWS + 2):
            data = stream.readline(MAX_ROW_BYTES + 1)
            if not data:
                break
            if row_number > MAX_ROWS:
                raise ValueError("dataset has too many rows")
            dataset_bytes += len(data)
            if dataset_bytes > MAX_DATASET_BYTES:
                raise ValueError("dataset exceeds the total size limit")
            if len(data) > MAX_ROW_BYTES:
                raise ValueError(f"dataset row {row_number} exceeds the size limit")
            try:
                row = _ROWS.validate_python(strict_json(data.decode("utf-8")))
            except (ValueError, RecursionError):
                raise ValueError(
                    f"dataset row {row_number} is not valid UTF-8 JSONL for a supported task"
                ) from None
            if row.id in seen_ids:
                raise ValueError(f"dataset row {row_number} repeats a task ID")
            try:
                case = _make_dataset_case(row, config, author_key=author_key)
            except _ReferenceBudgetError:
                raise ValueError(
                    f"dataset row {row_number} exceeds the configured output limit"
                ) from None
            except (ValidationError, ValueError, RecursionError):
                raise ValueError(
                    f"dataset row {row_number} exceeds the evaluator domain or size constraints"
                ) from None
            public_sha = case.task.provenance.source_sha256
            if public_sha in seen_questions:
                raise ValueError(f"dataset row {row_number} repeats a public task")
            seen_ids.add(row.id)
            seen_questions.add(public_sha)
            cases.append(case)
    if not cases:
        raise ValueError("dataset must contain at least one row")
    suite = suite_for(cases, seed=config.seed, suite_id=config.id, version=config.version)
    if any(case.task.family == "numeric-json" for case in cases):
        return suite.model_copy(
            update={
                "measured_construct": "Produce acceptable reference answers for authorized questions under declared scoring rules.",
                "scope": "Multiple choice, exact string, structured JSON and scoped numeric answer comparisons.",
                "provenance": "Question projections are public. Salted commitments bind reference answers and rules.",
            }
        ), cases
    return suite.model_copy(
        update={
            "measured_construct": (
                "Produce an exact reference answer for authorized questions under a bounded "
                "structured-output protocol."
            ),
            "scope": "Multiple choice, exact string and structured JSON answer tasks.",
            "provenance": (
                "See individual task provenance. Public source checksums cover the question "
                "projection. Salted commitments bind references separately."
            ),
            "limitations": [
                "A single exact reference per task.",
                "Rights, exposure and benchmark validity require independent review.",
            ],
        }
    ), cases
