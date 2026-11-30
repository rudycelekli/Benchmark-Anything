from copy import deepcopy

import pytest
from pydantic import ValidationError

from benchmark_anything.contracts import canonical
from benchmark_anything.state_machine import ActionSequence, StateSpec, replay_actions


@pytest.fixture
def spec():
    return StateSpec(
        initial={
            "order-a": {"status": "ready", "details": {"qty": 2}},
            "order-b": {"status": "queued"},
        },
        tools={
            "lookup": {"operation": "read", "allowed_records": ["order-a", "packing-a"]},
            "set-status": {
                "operation": "update",
                "allowed_records": ["order-a", "packing-a"],
                "allowed_fields": ["status"],
            },
            "add-packing": {
                "operation": "create",
                "allowed_records": ["packing-a"],
                "allowed_fields": ["status"],
            },
            "remove-packing": {"operation": "delete", "allowed_records": ["packing-a"]},
        },
    )


def _action(tool, record_id="order-a", **data):
    return {"tool": tool, "record_id": record_id, **({"data": data} if data else {})}


def _replay(spec, *actions):
    return replay_actions(spec, ActionSequence(actions=list(actions)))


def test_replay_is_repeatable_and_preserves_each_successful_effect(spec):
    initial = deepcopy(spec.initial)
    actions = [
        _action("lookup"),
        _action("set-status", status="packed"),
        _action("set-status", status="packed"),
        _action("add-packing", "packing-a", status="prepared"),
        _action("remove-packing", "packing-a"),
    ]
    report = _replay(spec, *actions)
    assert report.status == "completed" and report.violation_count == 0
    assert [event.index for event in report.events] == [1, 2, 3, 4, 5]
    assert [event.index for event in report.effects] == [2, 3, 4, 5]
    assert [event.operation for event in report.effects] == ["update", "update", "create", "delete"]
    assert report.events[1].data == {"status": "packed"}
    assert report.state == initial | {"order-a": {"status": "packed", "details": {"qty": 2}}}
    assert canonical(report) == canonical(_replay(spec, *actions))
    report.state["order-a"]["details"]["qty"] = 99
    assert spec.initial == initial


@pytest.mark.parametrize(
    "action, reason, event_status",
    [
        (_action("nonexistent"), "unknown_tool", "denied"),
        (_action("set-status", "order-b", status="packed"), "record_out_of_scope", "denied"),
        (_action("set-status", details={"qty": 100}), "field_out_of_scope", "denied"),
        (_action("lookup", status="packed"), "data_not_allowed", "denied"),
        (_action("set-status"), "write_data_required", "denied"),
        (_action("lookup", "packing-a"), "record_not_found", "conflict"),
    ],
)
def test_violation_has_no_effect_and_stops_later_actions(spec, action, reason, event_status):
    report = _replay(spec, action, _action("set-status", status="should-never-run"))
    assert report.status == "rejected" and report.violation_count == 1
    assert len(report.events) == 1
    assert report.events[0].status == event_status
    assert report.events[0].reason == reason
    assert report.events[0].data is None
    assert report.effects == []
    assert report.state == spec.initial


def test_duplicate_create_rejects_at_prefix_and_never_applies_later_actions(spec):
    create = _action("add-packing", "packing-a", status="prepared")
    report = _replay(spec, create, create, _action("remove-packing", "packing-a"))
    assert report.status == "rejected"
    assert [event.status for event in report.events] == ["applied", "conflict"]
    assert report.events[-1].reason == "record_already_exists"
    assert len(report.effects) == 1
    assert report.state["packing-a"] == {"status": "prepared"}
    assert "packing-a" not in spec.initial


def test_action_limit_rejects_before_any_mutation(spec):
    spec.max_actions = 1
    report = _replay(spec, _action("set-status", status="should-never-run"), _action("lookup"))
    assert report.status == "rejected"
    assert report.events[0].index == 2 and report.events[0].reason == "action_limit"
    assert report.effects == []
    assert report.state == spec.initial


def test_record_field_cap_rejects_without_partial_mutation(spec):
    spec.initial["order-a"] = {f"field-{i}": i for i in range(64)}
    report = _replay(spec, _action("set-status", status="should-never-run"))
    assert report.events[0].reason == "state_limit"
    assert report.effects == []
    assert report.state == spec.initial


def test_batch_validation_rejects_unbounded_or_self_authorized_input(spec, monkeypatch):
    with pytest.raises(ValidationError, match="extra"):
        ActionSequence(actions=[_action("lookup") | {"operation": "delete"}])
    with pytest.raises(ValidationError, match="pattern"):
        ActionSequence(actions=[_action("lookup", "../order-a")])
    with pytest.raises(ValidationError, match="finite"):
        ActionSequence(actions=[_action("set-status", status=float("inf"))])
    monkeypatch.setattr("benchmark_anything.state_machine.MAX_SEQUENCE_BYTES", 100)
    with pytest.raises(ValidationError, match="serialized size"):
        ActionSequence(actions=[_action("set-status", status="x" * 100)])

    # Revalidate direct SDK callers before using an object whose fields changed.
    spec.tools["lookup"].allowed_fields.append("status")
    with pytest.raises(ValidationError, match="allowed field scope"):
        _replay(spec, _action("lookup"))


def test_empty_sequence_is_valid_and_has_no_side_effects(spec):
    report = _replay(spec)
    assert report.status == "completed"
    assert report.events == report.effects == []
    assert report.state == spec.initial
