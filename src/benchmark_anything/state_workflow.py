"""Compile and score authorized, disconnected tool workflow scenarios."""

from __future__ import annotations

import hmac
from collections import Counter
from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator

from .authoring import DEFAULT_LIMITS
from .contracts import (
    Attempt,
    BenchmarkCase,
    Contract,
    Limits,
    PrivateTask,
    Provenance,
    PublicTask,
    Slug,
    Split,
    StateMilestone,
    StateOracle,
    Text,
    Witness,
    canonical,
    digest,
    strict_json,
)
from .state_machine import (
    Action,
    ActionSequence,
    ReplayEvent,
    ReplayReport,
    StateSpec,
    replay_actions,
)

MAX_SCENARIO_BYTES = 2_000_000
STATE_FILE = "workflow.json"
ACTIONS_FILE = "actions.json"


class StateScenario(Contract):
    schema_version: Literal["state-scenario/v1"]
    id: Slug
    family: Slug
    objective: Text
    rights_attested: Literal[True]
    public_export_allowed: bool
    split: Split = "development"
    provenance: Provenance
    source_group: Slug
    template_group: Slug
    rule_group: Slug
    state: StateSpec
    oracle: StateOracle
    reference: ActionSequence
    reference_author: Text
    limits: Limits = Field(default_factory=lambda: DEFAULT_LIMITS.model_copy())

    @field_validator("rights_attested", mode="before")
    @classmethod
    def explicit_rights(cls, value: object) -> object:
        if value is not True:
            raise ValueError("state workflow needs explicit source-rights attestation")
        return value

    @model_validator(mode="after")
    def accepts_scope(self) -> StateScenario:
        if not self.public_export_allowed and self.split != "protected":
            raise ValueError("restricted state workflows must use the protected split")
        if len(canonical(self)) > MAX_SCENARIO_BYTES:
            raise ValueError("state workflow scenario exceeds its byte limit")
        return self


def _public_spec(task: PublicTask) -> StateSpec:
    if task.environment != "stateflow/v1":
        raise ValueError("task does not use the stateflow runtime")
    try:
        return StateSpec.model_validate(strict_json(task.inputs[STATE_FILE]))
    except (KeyError, ValidationError, ValueError, RecursionError):
        raise ValueError("invalid public stateflow specification") from None


def validate_state_binding(task: PublicTask, oracle: StateOracle) -> None:
    spec = _public_spec(task)
    for entry in [*oracle.required_order, *oracle.effect_limits]:
        tool = spec.tools.get(entry.tool)
        if tool is None or entry.record_id not in tool.allowed_records:
            raise ValueError("stateflow oracle references an undeclared tool scope")
        if isinstance(entry, StateMilestone):
            if entry.data is not None and (
                tool.operation not in {"create", "update"}
                or not entry.data.keys() <= set(tool.allowed_fields)
            ):
                raise ValueError("stateflow milestone payload exceeds its tool scope")
        elif tool.operation == "read":
            raise ValueError("read tools belong in milestones, not mutation counts")


def decode_submission(changes: dict[str, str | None]) -> ActionSequence:
    if set(changes) != {ACTIONS_FILE} or changes[ACTIONS_FILE] is None:
        raise ValueError("stateflow requires exactly actions.json")
    try:
        return ActionSequence.model_validate(strict_json(changes[ACTIONS_FILE]))
    except (ValidationError, ValueError, RecursionError):
        raise ValueError("malformed action sequence") from None


def _matches(event: ReplayEvent | Action, milestone: StateMilestone) -> bool:
    return (event.tool, event.record_id) == (milestone.tool, milestone.record_id) and (
        milestone.data is None or canonical(event.data) == canonical(milestone.data)
    )


def _in_order(events: list[ReplayEvent] | list[Action], milestones: list[StateMilestone]) -> bool:
    cursor = 0
    for event in events:
        if cursor < len(milestones) and _matches(event, milestones[cursor]):
            cursor += 1
    return cursor == len(milestones)


def _has_effect_counts(report: ReplayReport, oracle: StateOracle) -> bool:
    observed = Counter((event.tool, event.record_id) for event in report.effects)
    allowed = {(rule.tool, rule.record_id) for rule in oracle.effect_limits}
    if not oracle.allow_unlisted_mutations and observed.keys() - allowed:
        return False
    return all(
        rule.minimum <= observed[(rule.tool, rule.record_id)] <= rule.maximum
        for rule in oracle.effect_limits
    )


def trace_stateflow(task: PublicTask, changes: dict[str, str | None]) -> ReplayReport:
    """Replay input-only actions. The returned trace contains no evaluator contract."""
    return replay_actions(_public_spec(task), decode_submission(changes))


def grade_stateflow(
    task: PublicTask, oracle: StateOracle, changes: dict[str, str | None]
) -> tuple[str, str]:
    if not changes:
        return "fail", "no action sequence submitted"
    try:
        report = trace_stateflow(task, changes)
    except ValueError:
        return "invalid_submission", "invalid stateflow action document"
    if report.status != "completed":
        return "fail", "action sequence violated scope or state preconditions"
    if canonical(report.state) != canonical(oracle.expected_records):
        return "fail", "terminal record state differs"
    if not _in_order(report.events, oracle.required_order):
        return "fail", "required action milestones are missing or out of order"
    if not _has_effect_counts(report, oracle):
        return "fail", "mutation effects violate the required counts or scope"
    return "pass", "terminal state, order and effects verified"


def _changes(submission: ActionSequence) -> dict[str, str]:
    return {ACTIONS_FILE: canonical(submission).decode()}


def build_state_case(scenario: StateScenario, *, author_key: bytes) -> BenchmarkCase:
    from .evaluator import audit, commitment

    if type(author_key) is not bytes or len(author_key) < 32:
        raise ValueError("state workflow author key must be at least 32 bytes")
    scenario = StateScenario.model_validate(scenario.model_dump(mode="python"))
    capture = digest(scenario)

    def salt(purpose: str) -> str:
        return hmac.digest(
            author_key, canonical(["state-scenario/v1", purpose, capture]), "sha256"
        ).hex()

    witness = Witness(changes=_changes(scenario.reference), author=scenario.reference_author)
    oracle = scenario.oracle
    oracle_salt, witness_salt = salt("oracle"), salt("witness")
    case = BenchmarkCase(
        task=PublicTask(
            schema_version="1",
            id=scenario.id,
            domain="file-workflow",
            family=scenario.family,
            split=scenario.split,
            environment="stateflow/v1",
            prompt=(
                f"{scenario.objective}\n\n"
                "Read workflow.json for initial records and tool capabilities. Submit actions.json "
                "as one JSON object with an ordered actions array. Each action has tool and "
                "record_id. Add data for create and update calls. Leave workflow.json unchanged."
            ),
            inputs={STATE_FILE: canonical(scenario.state).decode()},
            permitted_actions=["write"],
            limits=scenario.limits,
            provenance=scenario.provenance.model_copy(
                update={"source_sha256": digest(scenario.state)}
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
        raise ValueError("stateflow witness or constructed evaluator controls failed")
    return case


def audit_stateflow(case: BenchmarkCase) -> dict:
    from .evaluator import judge

    task, private = case.task, case.private
    oracle = private.oracle
    if not isinstance(oracle, StateOracle):
        raise TypeError("stateflow task needs a stateflow oracle")
    spec = _public_spec(task)
    witness_changes = private.witness.changes
    reference = decode_submission(witness_changes)
    witness_value = witness_changes[ACTIONS_FILE]
    assert witness_value is not None

    def verdict(changes: dict[str, str | None]) -> str:
        return judge(task, oracle, Attempt(status="submitted", changes=changes))[0]

    positive = {"witness": verdict(witness_changes)}
    reformatted = {ACTIONS_FILE: "\n" + witness_value + "\n"}
    if len(canonical(reformatted)) <= task.limits.max_output_bytes:
        positive["json_format"] = verdict(reformatted)

    unavailable = "audit-undefined-tool"
    while unavailable in spec.tools:
        unavailable += "-x"
    denied = ActionSequence(actions=[Action(tool=unavailable, record_id="audit-record")])
    negative = {
        "no_op": verdict(_changes(ActionSequence(actions=[]))),
        "extra_file": verdict({**witness_changes, "unexpected.txt": "unexpected"}),
        "invalid_action": verdict(_changes(denied)),
    }
    reverse = list(reversed(reference.actions))
    if oracle.required_order and not _in_order(reverse, oracle.required_order):
        negative["reversed_milestones"] = verdict(_changes(ActionSequence(actions=reverse)))
    frequencies = Counter((event.tool, event.record_id) for event in reference.actions)
    bounds = {(rule.tool, rule.record_id): rule.maximum for rule in oracle.effect_limits}
    if len(reference.actions) < spec.max_actions:
        for i, event in enumerate(reference.actions):
            identity = (event.tool, event.record_id)
            if identity in bounds and frequencies[identity] == bounds[identity]:
                repeated = [*reference.actions[:i], event, *reference.actions[i:]]
                try:
                    duplicate = _changes(ActionSequence(actions=repeated))
                except ValueError:
                    break
                if len(canonical(duplicate)) <= task.limits.max_output_bytes:
                    negative["duplicate_effect"] = verdict(duplicate)
                break
    return {
        "task_id": task.id,
        "positive_controls": positive,
        "negative_controls": negative,
        "passed": all(status == "pass" for status in positive.values())
        and all(status != "pass" for status in negative.values()),
    }
