"""Compile an authorized, bounded file-state observation into a development case."""

from __future__ import annotations

import hmac
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from .authoring import DEFAULT_LIMITS, make_case
from .contracts import (
    BenchmarkCase,
    Contract,
    Domain,
    Limits,
    Oracle,
    Provenance,
    PublicTask,
    Slug,
    Split,
    Text,
    canonical,
    digest,
    validate_tree,
)
from .evaluator import audit

MAX_CAPTURE_BYTES = 4_000_000
Action = Literal["write", "delete"]
ObservationKind = Literal["initial", "intermediate", "final"]


class WorkflowObservation(Contract):
    """Complete file state observed at an ordered checkpoint."""

    id: Slug
    kind: ObservationKind
    files: dict[str, str]
    summary: Text | None = None

    @field_validator("files")
    @classmethod
    def portable_text_files(cls, files: dict[str, str]) -> dict[str, str]:
        validate_tree(files)
        for content in files.values():
            content.encode("utf-8")
        return files


class WorkflowCaptureSettings(Contract):
    """Author-owned permissions and task instructions for file observations."""

    id: Slug
    title: Text
    objective: Text
    domain: Domain
    family: Slug
    rights_attested: Literal[True]
    public_export_allowed: bool
    split: Split = "development"
    source_group: Slug
    template_group: Slug
    rule_group: Slug
    capture_author: Text = "workflow-capture"
    permitted_actions: Annotated[list[Action], Field(min_length=1, max_length=2)]
    json_paths: list[str] = Field(default_factory=list)
    limits: Limits = Field(default_factory=lambda: DEFAULT_LIMITS.model_copy())

    @field_validator("rights_attested", mode="before")
    @classmethod
    def explicit_attestation(cls, value: object) -> object:
        if value is not True:
            raise ValueError("workflow source rights require an explicit true attestation")
        return value

    @model_validator(mode="after")
    def valid_permissions(self) -> WorkflowCaptureSettings:
        if not self.public_export_allowed and self.split != "protected":
            raise ValueError("a workflow that cannot be shared must use the protected split")
        if len(set(self.permitted_actions)) != len(self.permitted_actions):
            raise ValueError("declared workflow actions must be unique")
        return self


class WorkflowCapture(WorkflowCaptureSettings):
    """Operator-authored evidence. Intermediate observations are evaluator-only."""

    schema_version: Literal["workflow-capture/v1"]
    provenance: Provenance
    observations: Annotated[list[WorkflowObservation], Field(min_length=2, max_length=64)]

    @model_validator(mode="after")
    def valid_sequence(self) -> WorkflowCapture:
        initial, *intermediate, final = self.observations
        if (
            initial.kind != "initial"
            or final.kind != "final"
            or any(observation.kind != "intermediate" for observation in intermediate)
        ):
            raise ValueError("workflow requires one initial and one final observation in order")
        if len({row.id for row in self.observations}) != len(self.observations):
            raise ValueError("observation identifiers must be unique")
        if initial.files == final.files:
            raise ValueError("the final file state must differ from the initial file state")

        actions = set(self.permitted_actions)
        for before, after in zip(self.observations, self.observations[1:]):
            if before.files.keys() - after.files.keys() and "delete" not in actions:
                raise ValueError("observed deletion exceeds declared workflow actions")
            if "write" not in actions and any(
                before.files.get(path) != content for path, content in after.files.items()
            ):
                raise ValueError("observed write exceeds declared workflow actions")
        if self.json_paths:
            if "write" not in actions:
                raise ValueError("structural JSON scoring requires permission to write")
            Oracle(
                version="text-tree/v1",
                expected=final.files,
                json_paths=self.json_paths,
                author=self.capture_author,
            )
        if len(canonical(self)) > MAX_CAPTURE_BYTES:
            raise ValueError("workflow capture exceeds the aggregate size limit")
        return self


def authoring_view(capture: WorkflowCapture) -> dict:
    """Return only metadata intended for the prompt author and public paths."""
    capture = WorkflowCapture.model_validate(capture.model_dump(mode="python"))
    return {
        "workflow_id": capture.id,
        "title": capture.title,
        "objective": capture.objective,
        "domain": capture.domain,
        "family": capture.family,
        "permitted_actions": list(capture.permitted_actions),
        "observation_ids": [row.id for row in capture.observations],
        "initial_paths": sorted(capture.observations[0].files),
    }


def build_workflow_case(
    capture: WorkflowCapture, *, author_key: bytes, prompt: str | None = None
) -> BenchmarkCase:
    """Build and control-check a task with an exact terminal-state oracle."""
    if not isinstance(author_key, bytes) or len(author_key) < 32:
        raise ValueError("author key must contain at least 32 bytes")
    capture = WorkflowCapture.model_validate(capture.model_dump(mode="python"))
    # Bind the private trace to both case commitments without exposing a digest that could
    # serve as a public guessing oracle for low-entropy final states.
    capture_key = hmac.digest(
        author_key, canonical(["workflow-capture/v1", digest(capture)]), "sha256"
    )
    case = make_case(
        task_id=capture.id,
        domain=capture.domain,
        family=capture.family,
        prompt=capture.objective if prompt is None else prompt,
        before=capture.observations[0].files,
        after=capture.observations[-1].files,
        provenance=capture.provenance,
        source_group=capture.source_group,
        template_group=capture.template_group,
        rule_group=capture.rule_group,
        author_key=capture_key,
        json_paths=capture.json_paths,
        split=capture.split,
        oracle_author=capture.capture_author,
        witness_author=capture.capture_author,
        limits=capture.limits,
    )
    # The generic case compiler infers at least "write". Keep the capture's explicit boundary,
    # including delete-only workflows, and use the evaluator to verify the derived witness.
    case = BenchmarkCase(
        task=PublicTask.model_validate(
            case.task.model_dump(mode="python") | {"permitted_actions": capture.permitted_actions}
        ),
        private=case.private,
    )
    if not audit(case)["passed"]:
        raise ValueError("workflow does not produce a distinct, representable terminal-state task")
    return case
