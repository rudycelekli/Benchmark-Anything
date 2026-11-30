"""A self-contained demonstration of process-sensitive evaluation."""

from pathlib import Path

from .authoring import suite_for
from .bundles import export
from .contracts import Attempt, canonical, digest
from .evaluator import audit, judge
from .state_workflow import StateScenario, build_state_case, trace_stateflow


def run_demo(output: Path | None = None) -> dict:
    initial = {"item-1": {"stage": "draft"}}
    tools = {
        "inspect-item": {"operation": "read", "allowed_records": ["item-1"]},
        "mark-ready": {
            "operation": "update",
            "allowed_records": ["item-1"],
            "allowed_fields": ["stage"],
        },
    }
    inspect = {"tool": "inspect-item", "record_id": "item-1"}
    update = {"tool": "mark-ready", "record_id": "item-1", "data": {"stage": "ready"}}
    scenario = StateScenario.model_validate(
        {
            "schema_version": "state-scenario/v1",
            "id": "offline-demo",
            "family": "review-before-update",
            "objective": "Inspect item-1, then mark it ready exactly once.",
            "rights_attested": True,
            "public_export_allowed": True,
            "provenance": {
                "source": "BenchmarkAnything bundled synthetic demo",
                "source_sha256": digest([initial, tools]),
                "source_date": "2026-11-30",
                "license": "MIT",
                "permitted_use": "Public development example",
                "synthetic": True,
                "known_exposure": "Bundled with the source and wheel.",
            },
            "source_group": "bundled-demo",
            "template_group": "review-transition",
            "rule_group": "review-before-write",
            "state": {"initial": initial, "tools": tools},
            "oracle": {
                "version": "stateflow/v1",
                "author": "synthetic-fixture",
                "expected_records": {"item-1": {"stage": "ready"}},
                "required_order": [inspect, update],
                "effect_limits": [
                    {"tool": "mark-ready", "record_id": "item-1", "minimum": 1, "maximum": 1}
                ],
            },
            "reference": {"actions": [inspect, update]},
            "reference_author": "synthetic-reference",
        }
    )
    # This fixture is already public. A stable demo key keeps receipts reproducible.
    key = bytes.fromhex(digest("bundled-demo-key/v1"))
    case = build_state_case(scenario, author_key=key)
    results = {}
    states = []
    for name, actions in {
        "inspect_then_update": [inspect, update],
        "update_then_inspect": [update, inspect],
        "duplicate_update": [inspect, update, update],
    }.items():
        changes = {"actions.json": canonical({"actions": actions}).decode()}
        attempt = Attempt(status="submitted", changes=changes)
        status, detail = judge(case.task, case.private.oracle, attempt)
        results[name] = {"status": status, "detail": detail}
        states.append(trace_stateflow(case.task, changes).state)
    controls = audit(case)
    if output is not None:
        export(output, suite_for([case], seed=0, suite_id="offline-demo"), [case])
    matches = all(state == states[0] for state in states)
    verified = (
        matches
        and controls["passed"]
        and [record["status"] for record in results.values()] == ["pass", "fail", "fail"]
    )
    return {
        "demo": "stateflow",
        "synthetic": True,
        "same_terminal_state": matches,
        "results": results,
        "controls_passed": controls["passed"],
        "verified": verified,
        "workspace": str(output) if output is not None else None,
    }
