"""Independent evaluators for offline benchmark task contracts."""

from __future__ import annotations

from .contracts import (
    ANSWER_ENVIRONMENTS,
    ArtifactOracle,
    Attempt,
    BenchmarkCase,
    FileOracle,
    PublicTask,
    StateOracle,
    TaskOracle,
    ToleranceOracle,
    canonical,
    digest,
    numeric_rules,
    strict_json,
    task_oracle_version,
    validate_tree,
)


def commitment(value: object, salt: str) -> str:
    return digest([salt, value.model_dump(mode="json")])


def bind(case: BenchmarkCase) -> None:
    task, private = case.task, case.private
    if task.id != private.task_id:
        raise ValueError("public and private task IDs differ")
    if task.oracle_ref != commitment(private.oracle, private.oracle_salt):
        raise ValueError(f"{task.id}: oracle commitment mismatch")
    if task.witness_ref != commitment(private.witness, private.witness_salt):
        raise ValueError(f"{task.id}: witness commitment mismatch")

    if task_oracle_version(task) != private.oracle.version:
        raise ValueError("task environment and oracle version do not match")
    if isinstance(private.oracle, ArtifactOracle):
        from .artifact_workflow import validate_artifact_binding

        validate_artifact_binding(task, private.oracle)
    if isinstance(private.oracle, StateOracle):
        from .state_workflow import validate_state_binding

        validate_state_binding(task, private.oracle)
    if task.environment in ANSWER_ENVIRONMENTS and isinstance(private.oracle, FileOracle):
        if (
            set(private.oracle.expected) != {"question.json", "answer.json"}
            or private.oracle.expected["question.json"] != task.inputs["question.json"]
            or private.oracle.json_paths != ["answer.json"]
        ):
            raise ValueError(
                "JSON answer oracle must preserve the question and score only answer.json"
            )
        expected = private.oracle.expected["answer.json"]
        if isinstance(private.oracle, ToleranceOracle):
            from .numeric_compare import parse_numeric_json

            answer = parse_numeric_json(expected)
        else:
            answer = strict_json(expected)
        if not isinstance(answer, dict) or set(answer) != {"answer"}:
            raise ValueError("JSON answer oracle must expect one answer field")


def judge(task: PublicTask, oracle: TaskOracle, attempt: Attempt) -> tuple[str, str]:
    if attempt.status != "submitted":
        return attempt.status, attempt.detail
    if attempt.output_tokens is not None and attempt.output_tokens > task.limits.max_tokens:
        return "invalid_submission", "token budget exceeded"
    try:
        if len(canonical(attempt.changes)) > task.limits.max_output_bytes:
            return "invalid_submission", "output budget exceeded"
        validate_tree(attempt.changes)
    except (UnicodeError, ValueError, RecursionError):
        return "invalid_submission", "invalid file map"
    if task_oracle_version(task) != oracle.version:
        raise ValueError("task environment and oracle version do not match")
    if isinstance(oracle, StateOracle):
        from .state_workflow import grade_stateflow

        return grade_stateflow(task, oracle, attempt.changes)
    if isinstance(oracle, ArtifactOracle) and attempt.changes.keys() - set(oracle.writable_paths):
        return "fail", "proposal writes outside the declared artifact scope"
    try:
        state = dict(task.inputs)
        for path, content in attempt.changes.items():
            if content is None:
                if "delete" not in task.permitted_actions or path not in state:
                    return "invalid_submission", "delete was not permitted"
                del state[path]
            elif "write" not in task.permitted_actions:
                return "invalid_submission", "write was not permitted"
            else:
                state[path] = content
        validate_tree(state)
    except (UnicodeError, ValueError, RecursionError):
        return "invalid_submission", "invalid file map"
    if isinstance(oracle, ArtifactOracle):
        from .artifact_checks import evaluate_artifact_rules

        if not evaluate_artifact_rules(oracle.rules, state):
            return "fail", "one or more artifact requirements were not met"
        return "pass", "artifact requirements and write scope verified"
    if state.keys() != oracle.expected.keys():
        return "fail", "final file inventory differs"
    for path, expected in oracle.expected.items():
        if not _same_file(state[path], expected, oracle=oracle, path=path):
            return "fail", "final file content differs"
    return "pass", "required final state verified"


def _same_file(first: str, second: str, *, oracle: FileOracle, path: str) -> bool:
    if isinstance(oracle, ToleranceOracle) and path in oracle.tolerances:
        from .numeric_compare import match_numeric_json

        return match_numeric_json(first, second, numeric_rules(oracle.tolerances[path]))
    return _same_content(first, second, structural=path in oracle.json_paths)


def _same_content(first: str, second: str, *, structural: bool) -> bool:
    if not structural:
        return first == second
    try:
        return canonical(strict_json(first)) == canonical(strict_json(second))
    except (UnicodeError, ValueError, RecursionError):
        return False


def audit(case: BenchmarkCase) -> dict:
    """Run constructed controls. Human adjudication is a separate evidence source."""
    bind(case)
    task, private = case.task, case.private
    if isinstance(private.oracle, StateOracle):
        from .state_workflow import audit_stateflow

        return audit_stateflow(case)
    if isinstance(private.oracle, ArtifactOracle):
        from .artifact_workflow import audit_artifact

        return audit_artifact(case)
    expected = private.oracle.expected
    witness = private.witness.changes
    positive = {
        "witness": judge(task, private.oracle, Attempt(status="submitted", changes=witness))[0]
    }
    skipped: list[str] = []
    equivalent: list[str] = []
    for path in private.oracle.json_paths:
        alternate = dict(witness)
        alternate[path] = "\n " + expected[path] + "\n"
        if len(canonical(alternate)) > task.limits.max_output_bytes:
            skipped.append(f"json_format:{path}")
            continue
        positive[f"json_format:{path}"] = judge(
            task, private.oracle, Attempt(status="submitted", changes=alternate)
        )[0]
    mutants = {"no_op": {}, "extra_file": dict(witness), "invalid_path": dict(witness)}
    extra = "unexpected.txt"
    while extra in expected or extra in task.inputs:
        extra = "_" + extra
    mutants["extra_file"][extra] = "unexpected"
    mutants["invalid_path"]["../outside.txt"] = "unexpected"
    for path in witness:
        partial = dict(witness)
        del partial[path]
        if partial or len(witness) > 1:
            name = f"omitted_change:{path}"
            if (
                path in task.inputs
                and path in expected
                and _same_file(task.inputs[path], expected[path], oracle=private.oracle, path=path)
            ):
                equivalent.append(name)
            else:
                mutants[name] = partial
    for path, content in witness.items():
        if content is not None:
            mutants[f"wrong_content:{path}"] = {**witness, path: content + "\nINVALID"}
    negative = {
        name: judge(task, private.oracle, Attempt(status="submitted", changes=changes))[0]
        for name, changes in mutants.items()
    }
    return {
        "task_id": task.id,
        "positive_controls": positive,
        "negative_controls": negative,
        **({"equivalent_controls": equivalent} if equivalent else {}),
        **({"skipped_budget_controls": skipped} if skipped else {}),
        "passed": all(status == "pass" for status in positive.values())
        and all(status != "pass" for status in negative.values()),
    }
