from pathlib import Path

import pytest

from benchmark_anything.adapters import NoOp
from benchmark_anything.authoring import generate, suite_for
from benchmark_anything.bundles import export, load_workspace, read_json
from benchmark_anything.cli import main
from benchmark_anything.contracts import Attempt, canonical, digest
from benchmark_anything.evaluator import audit, judge
from benchmark_anything.ledger import replay
from benchmark_anything.runner import run
from benchmark_anything.state_workflow import StateScenario, build_state_case, trace_stateflow

EXAMPLES = Path(__file__).parents[1] / "examples"
SCENARIO = EXAMPLES / "stateflow-pickup.json"


def _scenario():
    return StateScenario.model_validate(read_json(SCENARIO))


def _case():
    return build_state_case(_scenario(), author_key=b"z" * 32)


def _submission(actions):
    return Attempt(
        status="submitted", changes={"actions.json": canonical({"actions": actions}).decode()}
    )


def test_same_terminal_state_can_fail_order_count_or_extra_effect_control():
    case = _case()
    actions = read_json(SCENARIO)["reference"]["actions"]
    oracle = case.private.oracle
    transient_actions = [
        {"tool": "mark-order", "record_id": "order-8", "data": {"status": "packed"}},
        {"tool": "mark-order", "record_id": "order-8", "data": {"status": "held"}},
    ]
    negative = [
        (list(reversed(actions)), "out of order"),
        ([actions[0], actions[1], actions[1], actions[2]], "required counts"),
        ([*transient_actions, *actions], "required counts"),
    ]
    for candidate, expected in negative:
        attempt = _submission(candidate)
        trace = trace_stateflow(case.task, attempt.changes)
        assert trace.state == oracle.expected_records
        status, reason = judge(case.task, oracle, attempt)
        assert status == "fail" and expected in reason

    extra_read = {"tool": "read-order", "record_id": "order-8"}
    accepted = _submission([extra_read, *actions])
    assert judge(case.task, oracle, accepted)[0] == "pass"


def test_scope_malformed_and_witness_controls():
    case = _case()
    oracle = case.private.oracle
    outcome = audit(case)
    assert outcome["passed"] and outcome["negative_controls"]["duplicate_effect"] == "fail"
    unknown = _submission([{"tool": "unknown", "record_id": "order-7"}])
    assert judge(case.task, oracle, unknown)[0] == "fail"
    assert trace_stateflow(case.task, unknown.changes).effects == []
    invalid = Attempt(status="submitted", changes={"actions.json": '{"actions":[],"actions":[]}'})
    assert judge(case.task, oracle, invalid)[0] == "invalid_submission"

    empty = _scenario().model_copy(
        update={"reference": _scenario().reference.model_copy(update={"actions": []})}
    )
    with pytest.raises(ValueError, match="controls failed"):
        build_state_case(empty, author_key=b"z" * 32)


def test_mixed_workspaces_export_run_and_replay(tmp_path):
    state_case = _case()
    _, pilot = generate()
    cases = [state_case, pilot[0]]
    suite = suite_for(cases, seed=0, suite_id="mixed-example")
    assert suite.oracle_version == "mixed/v1"
    workspace = tmp_path / "mixed"
    expected, _ = export(workspace, suite, cases)
    public, private = load_workspace(workspace)
    assert public == expected
    payload = public.model_dump_json()
    assert "expected_records" not in payload
    assert "reference_author" not in payload
    ledger = tmp_path / "attempts.sqlite"
    result = run(public, private, NoOp(), evidence=ledger)
    assert {entry.status for entry in result.results} == {"fail"}
    assert replay(public, private, result, ledger)["matched"] == 2


def test_protected_projection_cannot_expose_scenario_and_rewrites_public_profile(tmp_path):
    original = _scenario()
    protected = original.model_copy(update={"split": "protected", "public_export_allowed": False})
    case = build_state_case(protected, author_key=b"z" * 32)
    _, pilot = generate()
    cases = [case, pilot[0]]
    suite = suite_for(cases, seed=0, suite_id="protected-mix")
    workspace = tmp_path / "mixed"
    export(workspace, suite, cases)
    payload = read_json(workspace / "public" / "bundle.json")
    assert payload["suite"]["oracle_version"] == "text-tree/v1"
    assert all(task["id"] != protected.id for task in payload["tasks"])
    assert load_workspace(workspace)[0].suite.oracle_version == "mixed/v1"


def test_cli_trace_and_rubric(tmp_path, capsys):
    out = tmp_path / "workspace"
    assert main(["state-workflow", str(SCENARIO), "--out", str(out)]) == 0
    case = _case()
    proposal = tmp_path / "proposal.json"
    proposal.write_bytes(canonical({"changes": case.private.witness.changes}))
    assert (
        main(
            [
                "trace-state",
                str(out),
                "--task",
                case.task.id,
                "--proposal",
                str(proposal),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "grade-rubric",
                "--rubric",
                str(EXAMPLES / "pickup-rubric.json"),
                "--panel",
                str(EXAMPLES / "pickup-rubric-panel.json"),
                "--artifact",
                str(EXAMPLES / "pickup-briefing.txt"),
            ]
        )
        == 0
    )
    assert main(["schema", "state-scenario"]) == 0
    output = capsys.readouterr().out
    assert '"trace":' in output
    assert '"verdict":"pass"' in output
    assert digest(_case()) == digest(case)


def test_public_stateflow_rejects_malformed_detached_input():
    from pydantic import ValidationError

    from benchmark_anything.contracts import PublicTask

    valid = _case().task.model_dump()
    with pytest.raises(ValidationError, match="invalid public stateflow specification"):
        PublicTask.model_validate(valid | {"inputs": {"workflow.json": "{}"}})


def test_verifier_accepts_boundary_budget_with_enclosing_json(tmp_path, capsys):
    case = _case()
    changes = case.private.witness.changes
    budget = len(canonical(changes))
    scenario = _scenario().model_copy(
        update={"limits": case.task.limits.model_copy(update={"max_output_bytes": budget})}
    )
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_bytes(canonical(scenario))
    workspace = tmp_path / "workspace"
    assert main(["state-workflow", str(scenario_path), "--out", str(workspace)]) == 0
    proposal = tmp_path / "proposal.json"
    payload = canonical({"changes": changes})
    assert len(payload) > budget
    proposal.write_bytes(payload)
    assert (
        main(["verify", str(workspace), "--task", case.task.id, "--proposal", str(proposal)]) == 0
    )
    assert '"status":"pass"' in capsys.readouterr().out
