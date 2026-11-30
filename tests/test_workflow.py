from copy import deepcopy

import pytest
from pydantic import ValidationError

from benchmark_anything.contracts import Attempt, digest
from benchmark_anything.evaluator import audit, judge
from benchmark_anything.workflow import WorkflowCapture, authoring_view, build_workflow_case

KEY = b"workflow-test-key" * 2


@pytest.fixture
def capture_input():
    return {
        "schema_version": "workflow-capture/v1",
        "id": "shipment-reconciliation",
        "title": "Shipment reconciliation",
        "objective": "Reconcile the shipment record and remove the processed intake note.",
        "domain": "file-workflow",
        "family": "shipment-workflows",
        "rights_attested": True,
        "public_export_allowed": True,
        "provenance": {
            "source": "private-source-label",
            "source_sha256": "0" * 64,
            "source_date": "2026-11-30",
            "license": "Synthetic example",
            "permitted_use": "Test data",
            "synthetic": True,
            "known_exposure": "None",
        },
        "source_group": "synthetic-inventory",
        "template_group": "inventory-reconciliation",
        "rule_group": "shipment-reconciliation",
        "permitted_actions": ["write", "delete"],
        "json_paths": ["record.json"],
        "capture_author": "fixture-operator",
        "observations": [
            {
                "id": "open",
                "kind": "initial",
                "files": {"record.json": '{"stage":"public-initial-value"}', "intake.txt": "Note"},
            },
            {
                "id": "merge",
                "kind": "intermediate",
                "files": {"record.json": '{"stage":"sensitive-intermediate-value"}'},
                "summary": "sensitive-summary",
            },
            {
                "id": "complete",
                "kind": "final",
                "files": {
                    "record.json": '{"stage":"sensitive-final-value"}',
                    "private-final-name.txt": "private-final-value",
                },
            },
        ],
    }


def test_compile_uses_endpoints_and_binds_private_trace(capture_input):
    capture = WorkflowCapture.model_validate(capture_input)
    case = build_workflow_case(capture, author_key=KEY)
    duplicate = build_workflow_case(WorkflowCapture.model_validate(capture_input), author_key=KEY)
    assert digest(case) == digest(duplicate)
    assert case.task.split == "development"
    assert case.task.prompt == capture.objective
    assert case.task.permitted_actions == ["write", "delete"]
    assert case.task.inputs == capture_input["observations"][0]["files"]
    assert case.private.oracle.expected == capture_input["observations"][-1]["files"]
    assert case.private.oracle.author == "fixture-operator"
    assert case.private.witness.author == "fixture-operator"
    assert audit(case)["passed"]
    assert (
        judge(case.task, case.private.oracle, Attempt(status="submitted", changes={}))[0] == "fail"
    )
    witness = dict(case.private.witness.changes)
    witness["record.json"] = '{  "stage": "sensitive-final-value"  }'
    assert (
        judge(case.task, case.private.oracle, Attempt(status="submitted", changes=witness))[0]
        == "pass"
    )

    view = authoring_view(capture)
    assert view["observation_ids"] == ["open", "merge", "complete"]
    assert view["initial_paths"] == ["intake.txt", "record.json"]
    for private_string in (
        "private-source-label",
        "sensitive-intermediate-value",
        "sensitive-final-value",
        "sensitive-summary",
        "private-final-name.txt",
        "public-initial-value",
    ):
        assert private_string not in str(view)
    public_task = case.task.model_dump_json()
    assert "sensitive-final-value" not in public_task
    assert "sensitive-intermediate-value" not in public_task
    assert digest(capture) not in public_task

    changed_intermediate = deepcopy(capture_input)
    changed_intermediate["observations"][1]["summary"] = "Different evidence"
    modified = build_workflow_case(
        WorkflowCapture.model_validate(changed_intermediate), author_key=KEY
    )
    assert modified.private.oracle == case.private.oracle
    assert modified.task.oracle_ref != case.task.oracle_ref


def test_prompt_override_changes_only_prompt(capture_input):
    capture = WorkflowCapture.model_validate(capture_input)
    case = build_workflow_case(capture, author_key=KEY)
    modified = build_workflow_case(capture, author_key=KEY, prompt="Reconcile the record.")
    assert modified.private == case.private
    assert modified.task.model_dump(exclude={"prompt"}) == case.task.model_dump(exclude={"prompt"})
    assert modified.task.prompt == "Reconcile the record."
    with pytest.raises(ValidationError, match="must not be blank"):
        build_workflow_case(capture, author_key=KEY, prompt="  ")
    with pytest.raises(ValueError, match="32 bytes"):
        build_workflow_case(capture, author_key=b"short")


@pytest.mark.parametrize("invalid_right", [False, "true", 1, None])
def test_rights_require_explicit_true(capture_input, invalid_right):
    capture_input["rights_attested"] = invalid_right
    with pytest.raises(ValidationError, match="explicit true"):
        WorkflowCapture.model_validate(capture_input)


def test_missing_final_duplicate_identifier_and_forbidden_path(capture_input):
    original = deepcopy(capture_input)
    capture_input["observations"].pop()
    with pytest.raises(ValidationError, match="one initial and one final"):
        WorkflowCapture.model_validate(capture_input)

    capture_input = deepcopy(original)
    capture_input["observations"][1]["id"] = "open"
    with pytest.raises(ValidationError, match="must be unique"):
        WorkflowCapture.model_validate(capture_input)

    capture_input = original
    capture_input["observations"][1]["files"]["nested/.git/config"] = "Forbidden"
    with pytest.raises(ValidationError, match="invalid or conflicting portable path"):
        WorkflowCapture.model_validate(capture_input)


def test_transient_change_requires_declared_permission(capture_input):
    capture_input["permitted_actions"] = ["write"]
    capture_input["observations"][-1]["files"]["intake.txt"] = "Note"
    with pytest.raises(ValidationError, match="observed deletion"):
        WorkflowCapture.model_validate(capture_input)


def test_delete_only_boundary_is_preserved(capture_input):
    capture_input["json_paths"] = []
    capture_input["permitted_actions"] = ["delete"]
    capture_input["observations"] = [
        {"id": "start", "kind": "initial", "files": {"intake.txt": "Note", "keep.txt": "Retain"}},
        {"id": "end", "kind": "final", "files": {"keep.txt": "Retain"}},
    ]
    case = build_workflow_case(WorkflowCapture.model_validate(capture_input), author_key=KEY)
    assert case.task.permitted_actions == ["delete"]
    assert case.private.witness.changes == {"intake.txt": None}
    assert (
        judge(
            case.task,
            case.private.oracle,
            Attempt(status="submitted", changes={"intake.txt": None, "keep.txt": "Retain"}),
        )[0]
        == "invalid_submission"
    )


def test_semantic_noop_and_aggregate_limit_rejected(capture_input, monkeypatch):
    raw = deepcopy(capture_input)
    raw["observations"] = [
        {"id": "start", "kind": "initial", "files": {"record.json": '{"stage":"valid"}'}},
        {"id": "end", "kind": "final", "files": {"record.json": '{ "stage": "valid" }'}},
    ]
    with pytest.raises(ValueError, match="distinct, representable"):
        build_workflow_case(WorkflowCapture.model_validate(raw), author_key=KEY)

    monkeypatch.setattr("benchmark_anything.workflow.MAX_CAPTURE_BYTES", 100)
    with pytest.raises(ValidationError, match="aggregate size limit"):
        WorkflowCapture.model_validate(capture_input)


def test_invalid_scoring_pointer_and_final_content_rejected_during_capture_validation(
    capture_input,
):
    original = deepcopy(capture_input)
    capture_input["json_paths"] = ["intake.txt"]
    with pytest.raises(ValidationError, match="JSON comparison path missing"):
        WorkflowCapture.model_validate(capture_input)

    original["observations"][-1]["files"]["record.json"] = '{"duplicate":1,"duplicate":2}'
    with pytest.raises(ValidationError, match="duplicate JSON key"):
        WorkflowCapture.model_validate(original)
