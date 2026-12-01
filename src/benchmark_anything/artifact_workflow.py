"""Compile text and JSON deliverables with declarative acceptance rules."""

from __future__ import annotations

import hmac
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .authoring import DEFAULT_LIMITS
from .contracts import (
    ArtifactOracle,
    Attempt,
    BenchmarkCase,
    Contract,
    Domain,
    Limits,
    PrivateTask,
    Provenance,
    PublicTask,
    Slug,
    Split,
    Text,
    Witness,
    canonical,
    digest,
    validate_tree,
)
from .evaluator import audit, commitment, judge

MAX_SCENARIO_BYTES = 2_000_000


class ArtifactScenario(Contract):
    schema_version: Literal["artifact-scenario/v1"]
    id: Slug
    family: Slug
    domain: Domain
    objective: Text
    rights_attested: Literal[True]
    public_export_allowed: bool
    split: Split = "development"
    provenance: Provenance
    source_group: Slug
    template_group: Slug
    rule_group: Slug
    inputs: dict[str, str]
    permitted_actions: list[Literal["write", "delete"]]
    oracle: ArtifactOracle
    reference: Witness
    limits: Limits = Field(default_factory=lambda: DEFAULT_LIMITS.model_copy())

    @field_validator("rights_attested", mode="before")
    @classmethod
    def explicit_rights(cls, value: object) -> object:
        if value is not True:
            raise ValueError("artifact workflows need explicit source-rights attestation")
        return value

    @model_validator(mode="after")
    def accepts_scope(self) -> ArtifactScenario:
        if not self.public_export_allowed and self.split != "protected":
            raise ValueError("restricted artifact workflows must use the protected split")
        if len(canonical(self)) > MAX_SCENARIO_BYTES:
            raise ValueError("artifact workflow scenario exceeds its byte limit")
        validate_tree(self.inputs)
        return self


def validate_artifact_binding(task: PublicTask, oracle: ArtifactOracle) -> None:
    inventory = dict.fromkeys([*task.inputs, *oracle.writable_paths])
    validate_tree(inventory)
    if {rule.path for rule in oracle.rules} - inventory.keys():
        raise ValueError("artifact rule references an undeclared path")


def build_artifact_case(scenario: ArtifactScenario, *, author_key: bytes) -> BenchmarkCase:
    if type(author_key) is not bytes or len(author_key) < 32:
        raise ValueError("artifact workflow author key must be at least 32 bytes")
    scenario = ArtifactScenario.model_validate(scenario.model_dump(mode="python"))
    capture = digest(scenario)

    def salt(purpose: str) -> str:
        return hmac.digest(
            author_key, canonical(["artifact-scenario/v1", purpose, capture]), "sha256"
        ).hex()

    oracle, witness = scenario.oracle, scenario.reference
    oracle_salt, witness_salt = salt("oracle"), salt("witness")
    path_list = canonical(sorted(oracle.writable_paths)).decode()
    case = BenchmarkCase(
        task=PublicTask(
            schema_version="1",
            id=scenario.id,
            domain=scenario.domain,
            family=scenario.family,
            split=scenario.split,
            environment="artifact-rules/v1",
            prompt=(
                f"{scenario.objective}\n\n"
                f"Submit changes only to these paths: {path_list}. "
                "Leave all other paths untouched."
            ),
            inputs=scenario.inputs,
            permitted_actions=scenario.permitted_actions,
            limits=scenario.limits,
            provenance=scenario.provenance.model_copy(
                update={"source_sha256": digest(scenario.inputs)}
            ),
            oracle_ref=commitment(oracle, oracle_salt),
            witness_ref=commitment(witness, witness_salt),
        ),
        private=PrivateTask(
            task_id=scenario.id,
            source_group=scenario.source_group,
            template_group=scenario.template_group,
            rule_group=scenario.rule_group,
            oracle=oracle,
            oracle_salt=oracle_salt,
            witness=witness,
            witness_salt=witness_salt,
        ),
    )
    if not audit(case)["passed"]:
        raise ValueError("artifact workflow witness or constructed evaluator controls failed")
    return case


def audit_artifact(case: BenchmarkCase) -> dict:
    task, private = case.task, case.private
    oracle = private.oracle
    if not isinstance(oracle, ArtifactOracle):
        raise TypeError("artifact workflow needs an artifact oracle")
    witness = private.witness.changes
    scope = set(oracle.writable_paths)
    known = set(task.inputs) | scope
    unexpected = next(
        f"audit-extra-{index}.txt"
        for index in range(len(known) + 1)
        if f"audit-extra-{index}.txt" not in known
    )

    def verdict(changes: dict[str, str | None]) -> str:
        return judge(task, oracle, Attempt(status="submitted", changes=changes))[0]

    positive = {"witness": verdict(witness)}
    negative = {
        "no_op": verdict({}),
        "outside_scope": verdict({**witness, unexpected: "unexpected"}),
        "invalid_path": verdict({**witness, "../outside.txt": "unexpected"}),
    }
    protected = sorted(set(task.inputs) - scope)
    if protected:
        path = protected[0]
        negative["rewrite_protected"] = verdict({**witness, path: task.inputs[path]})
    return {
        "task_id": task.id,
        "positive_controls": positive,
        "negative_controls": negative,
        "passed": all(status == "pass" for status in positive.values())
        and all(status != "pass" for status in negative.values()),
    }
