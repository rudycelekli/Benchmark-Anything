"""Replay bounded tool calls against an in-memory record store.

The public tool catalog owns operation and scope. An action only names a tool and
record and supplies data. No connector or executable is involved in replay.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, JsonValue, field_validator, model_validator

from .contracts import Contract, Slug, canonical

MAX_RECORDS = 128
MAX_TOOLS = 64
MAX_ACTIONS = 128
MAX_FIELDS = 64
MAX_STATE_BYTES = 250_000
MAX_SEQUENCE_BYTES = 250_000

Operation = Literal["read", "create", "update", "delete"]
EventStatus = Literal["applied", "denied", "conflict"]
Reason = Literal[
    "action_limit",
    "unknown_tool",
    "record_out_of_scope",
    "field_out_of_scope",
    "write_data_required",
    "data_not_allowed",
    "record_already_exists",
    "record_not_found",
    "state_limit",
]
RecordData = Annotated[dict[Slug, JsonValue], Field(max_length=MAX_FIELDS)]
RecordStore = Annotated[dict[Slug, RecordData], Field(max_length=MAX_RECORDS)]


def _check_size(value: object, limit: int, label: str) -> None:
    try:
        size = len(canonical(value))
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError(f"{label} must contain bounded, finite JSON") from None
    if size > limit:
        raise ValueError(f"{label} exceeds the serialized size limit")


class ToolSpec(Contract):
    """A public, fixed operation with an explicit capability scope."""

    operation: Operation
    allowed_records: Annotated[list[Slug], Field(min_length=1, max_length=MAX_RECORDS)]
    allowed_fields: Annotated[list[Slug], Field(max_length=MAX_FIELDS)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def valid_scope(self) -> ToolSpec:
        if len(set(self.allowed_records)) != len(self.allowed_records) or len(
            set(self.allowed_fields)
        ) != len(self.allowed_fields):
            raise ValueError("tool scope items must be unique")
        if bool(self.allowed_fields) != (self.operation in {"create", "update"}):
            raise ValueError("only create and update tools require an allowed field scope")
        return self


class StateSpec(Contract):
    """Initial input and tools for a fresh replay."""

    schema_version: Literal["tool-state/v1"] = "tool-state/v1"
    initial: RecordStore
    tools: Annotated[dict[Slug, ToolSpec], Field(min_length=1, max_length=MAX_TOOLS)]
    max_actions: Annotated[int, Field(ge=1, le=MAX_ACTIONS)] = 32

    @field_validator("initial")
    @classmethod
    def bounded_state(cls, initial: RecordStore) -> RecordStore:
        _check_size(initial, MAX_STATE_BYTES, "initial state")
        return initial


class Action(Contract):
    """One proposed call. Operation and authorization come from the catalog."""

    tool: Slug
    record_id: Slug
    data: RecordData | None = None


class ActionSequence(Contract):
    """A complete ordered batch of proposed calls."""

    actions: Annotated[list[Action], Field(max_length=MAX_ACTIONS)]

    @model_validator(mode="after")
    def bounded_sequence(self) -> ActionSequence:
        _check_size(self, MAX_SEQUENCE_BYTES, "action sequence")
        return self


class ReplayEvent(Contract):
    index: Annotated[int, Field(ge=1, le=MAX_ACTIONS)]
    tool: Slug
    record_id: Slug
    operation: Operation | None
    status: EventStatus
    reason: Reason | None
    data: RecordData | None


class ReplayReport(Contract):
    """Ordered accepted effects and first rejection, if present."""

    state: RecordStore
    events: list[ReplayEvent]
    effects: list[ReplayEvent]
    status: Literal["completed", "rejected"]
    violation_count: Literal[0, 1]


def _policy_rejection(action: Action, tool: ToolSpec) -> Reason | None:
    if action.record_id not in tool.allowed_records:
        return "record_out_of_scope"
    if tool.operation in {"read", "delete"}:
        return "data_not_allowed" if action.data is not None else None
    if action.data is None or (tool.operation == "update" and not action.data):
        return "write_data_required"
    if action.data.keys() - set(tool.allowed_fields):
        return "field_out_of_scope"
    return None


def _event(
    index: int,
    action: Action,
    tool: ToolSpec | None,
    status: EventStatus,
    reason: Reason | None = None,
) -> ReplayEvent:
    return ReplayEvent(
        index=index,
        tool=action.tool,
        record_id=action.record_id,
        operation=tool.operation if tool is not None else None,
        status=status,
        reason=reason,
        data=action.data if status == "applied" else None,
    )


def replay_actions(spec: StateSpec, submission: ActionSequence) -> ReplayReport:
    """Apply a batch to fresh state and stop on the first denied or conflicting call."""
    spec = StateSpec.model_validate(spec.model_dump(mode="python"))
    submission = ActionSequence.model_validate(submission.model_dump(mode="python"))
    state = spec.initial
    events: list[ReplayEvent] = []
    effects: list[ReplayEvent] = []

    if len(submission.actions) > spec.max_actions:
        action = submission.actions[spec.max_actions]
        events.append(
            _event(
                spec.max_actions + 1,
                action,
                spec.tools.get(action.tool),
                "denied",
                "action_limit",
            )
        )
        return ReplayReport(
            state=state, events=events, effects=effects, status="rejected", violation_count=1
        )

    for index, action in enumerate(submission.actions, start=1):
        tool = spec.tools.get(action.tool)
        if tool is None:
            events.append(_event(index, action, None, "denied", "unknown_tool"))
            break
        rejection = _policy_rejection(action, tool)
        if rejection is not None:
            events.append(_event(index, action, tool, "denied", rejection))
            break

        record_id = action.record_id
        exists = record_id in state
        if tool.operation == "create" and exists:
            events.append(_event(index, action, tool, "conflict", "record_already_exists"))
            break
        if tool.operation != "create" and not exists:
            events.append(_event(index, action, tool, "conflict", "record_not_found"))
            break

        applied = _event(index, action, tool, "applied")
        if tool.operation == "read":
            events.append(applied)
            continue

        candidate = state.copy()
        if tool.operation == "delete":
            del candidate[record_id]
        elif tool.operation == "create":
            assert action.data is not None
            candidate[record_id] = action.data
        else:
            assert action.data is not None
            candidate[record_id] = state[record_id] | action.data
        if (
            len(candidate) > MAX_RECORDS
            or (record_id in candidate and len(candidate[record_id]) > MAX_FIELDS)
            or len(canonical(candidate)) > MAX_STATE_BYTES
        ):
            events.append(_event(index, action, tool, "denied", "state_limit"))
            break
        state = candidate
        events.append(applied)
        effects.append(applied)
    else:
        return ReplayReport(
            state=state, events=events, effects=effects, status="completed", violation_count=0
        )

    return ReplayReport(
        state=state, events=events, effects=effects, status="rejected", violation_count=1
    )
