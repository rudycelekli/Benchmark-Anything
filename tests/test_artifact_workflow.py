import json
from pathlib import Path

import pytest

from benchmark_anything.adapters import NoOp
from benchmark_anything.artifact_workflow import ArtifactScenario, build_artifact_case
from benchmark_anything.authoring import generate, suite_for
from benchmark_anything.bundles import export, load_workspace, read_json
from benchmark_anything.cli import main
from benchmark_anything.contracts import Attempt, canonical, digest
from benchmark_anything.evaluator import audit, judge
from benchmark_anything.ledger import replay
from benchmark_anything.runner import run

SCENARIO = Path(__file__).parents[1] / "examples" / "artifact-delivery.json"
AUTHOR_KEY = b"a" * 32
ALTERNATIVE = {
    "report.json": '{"sample_count":4,"status":"ready","reviewer_note":"assembled"}',
    "handoff.md": "Ready for review. The report includes the final delivery counts.",
}


def test_toml_grading_uses_parsed_configuration_in_cli(tmp_path, capsys):
    from benchmark_anything.artifact_checks import TextContains, evaluate_artifact_rules

    path = "pyproject.toml"
    scenario = SCENARIO.with_name("artifact-toml.json")
    raw = read_json(scenario)
    reference = raw["reference"]["changes"][path]
    initial = raw["inputs"][path]
    workspace = tmp_path / "workspace"
    assert main(["artifact-workflow", str(scenario), "--out", str(workspace)]) == 0
    capsys.readouterr()
    public = read_json(workspace / "public" / "bundle.json")
    assert "value_toml" not in json.dumps(public)

    proposal = tmp_path / "proposal.json"
    args = [
        "verify",
        str(workspace),
        "--task",
        raw["id"],
        "--proposal",
        str(proposal),
    ]
    literal_rules = [
        TextContains(kind="text-contains", path=path, needle=needle)
        for needle in ('requires = ["setuptools"]', 'build-backend = "setuptools.build_meta"')
    ]
    literal_matches = 0
    for candidate, status in [
        (reference, "pass"),
        ("# changed comment\n" + reference.replace('"', "'"), "pass"),
        (initial + '# requires = ["setuptools"]\n', "fail"),
        (reference + "\n[build-system]\n", "fail"),
        (reference.replace('name = "sample-tool"', 'name = "different"'), "fail"),
    ]:
        proposal.write_bytes(canonical({"changes": {path: candidate}}))
        assert main(args) == 0
        assert json.loads(capsys.readouterr().out)["status"] == status
        literal_matches += evaluate_artifact_rules(literal_rules, {path: candidate}) == (
            status == "pass"
        )
    assert literal_matches == 1


def test_toml_pointer_with_exact_types_and_escaped_keys():
    from benchmark_anything.artifact_checks import TomlEquals, evaluate_artifact_rule

    expected = '"settings/version" = [1, 1000.5, 2025-01-01]\n'
    rule = TomlEquals(
        kind="toml-equals",
        path="project.toml",
        pointer="/settings~1version",
        value_toml=expected,
    )
    assert evaluate_artifact_rule(rule, expected.replace("1000.5", "+1_000.50") + "extra = true\n")
    assert not evaluate_artifact_rule(rule, expected.replace("[1,", "[true,"))
    assert not evaluate_artifact_rule(rule, expected.replace("2025-01-01", '"2025-01-01"'))
    assert not evaluate_artifact_rule(rule, expected.replace("1000.5", "inf"))
    assert not evaluate_artifact_rule(rule, "other = false")
    with pytest.raises(ValueError, match="does not resolve"):
        TomlEquals(kind="toml-equals", path="project.toml", pointer="/other", value_toml=expected)


def _scenario() -> ArtifactScenario:
    return ArtifactScenario.model_validate(read_json(SCENARIO))


def test_distinct_deliverables_pass_and_controls_fail():
    case = build_artifact_case(_scenario(), author_key=AUTHOR_KEY)
    witness = case.private.witness.changes

    def grade(changes):
        return judge(case.task, case.private.oracle, Attempt(status="submitted", changes=changes))

    assert witness != ALTERNATIVE
    assert grade(witness)[0] == grade(ALTERNATIVE)[0] == "pass"
    for report in [
        '{"status":"ready","sample_count":5}',
        '{"status":"ready","sample_count":4.0}',
        '{"status":"ready","sample_count":2,"internal_id":null}',
        '{"status":"ready","status":"held","sample_count":3}',
    ]:
        assert grade({**witness, "report.json": report}) == (
            "fail",
            "one or more artifact requirements were not met",
        )
    for change in [
        {"intake.txt": case.task.inputs["intake.txt"]},
        {"intake.txt": None},
        {"unrequested.txt": "extra"},
    ]:
        assert grade(witness | change) == (
            "fail",
            "proposal writes outside the declared artifact scope",
        )
    assert audit(case)["passed"]
    assert audit(case)["negative_controls"]["rewrite_protected"] == "fail"


def test_compile_rejects_unbound_rules_paths_and_empty_reference():
    scenario = _scenario()
    oracle = scenario.oracle.model_copy(deep=True)
    oracle.rules[1] = oracle.rules[1].model_copy(update={"path": "typo.txt"})
    with pytest.raises(ValueError, match="undeclared path"):
        build_artifact_case(scenario.model_copy(update={"oracle": oracle}), author_key=AUTHOR_KEY)
    collision = scenario.model_copy(update={"inputs": {"Report.JSON": "keep this"}})
    with pytest.raises(ValueError, match="invalid or conflicting"):
        build_artifact_case(collision, author_key=AUTHOR_KEY)
    empty = scenario.reference.model_copy(update={"changes": {}})
    with pytest.raises(ValueError, match="controls failed"):
        build_artifact_case(scenario.model_copy(update={"reference": empty}), author_key=AUTHOR_KEY)


def test_protected_case_replays_in_mixed_suite_without_public_projection(tmp_path):
    scenario = _scenario().model_copy(update={"public_export_allowed": False})
    with pytest.raises(ValueError, match="must use the protected split"):
        build_artifact_case(scenario, author_key=AUTHOR_KEY)
    scenario = scenario.model_copy(update={"split": "protected"})
    artifact = build_artifact_case(scenario, author_key=AUTHOR_KEY)
    assert digest(artifact) == digest(build_artifact_case(scenario, author_key=AUTHOR_KEY))
    _, pilot = generate()
    cases = [artifact, pilot[0]]
    suite = suite_for(cases, seed=0, suite_id="mixed-artifact")
    workspace = tmp_path / "mixed"
    export(workspace, suite, cases)
    public_projection = read_json(workspace / "public" / "bundle.json")
    assert public_projection["suite"]["oracle_version"] == "text-tree/v1"
    assert [task["id"] for task in public_projection["tasks"]] == [pilot[0].task.id]
    public, private = load_workspace(workspace)
    assert public.suite.oracle_version == "mixed/v1"
    ledger = tmp_path / "attempts.sqlite"
    result = run(public, private, NoOp(), evidence=ledger)
    assert {entry.status for entry in result.results} == {"fail"}
    assert replay(public, private, result, ledger)["matched"] == 1

    development = build_artifact_case(_scenario(), author_key=AUTHOR_KEY)
    cases = [development, pilot[0]]
    suite = suite_for(cases, seed=0, suite_id="mixed-artifact-dev")
    public, private = export(tmp_path / "development", suite, cases)
    ledger = tmp_path / "development.sqlite"
    result = run(public, private, NoOp(), evidence=ledger)
    assert replay(public, private, result, ledger)["matched"] == 2


def test_cli_compiles_and_accepts_alternative_without_exposing_oracle(tmp_path, capsys):
    workspace = tmp_path / "bundle"
    assert main(["artifact-workflow", str(SCENARIO), "--out", str(workspace)]) == 0
    capsys.readouterr()
    public = read_json(workspace / "public" / "bundle.json")
    assert public["suite"]["oracle_version"] == "artifact-rules/v1"
    task = public["tasks"][0]
    assert task["inputs"] == _scenario().inputs
    assert "value_json" not in json.dumps(task)
    assert "BenchmarkAnything example authors" not in json.dumps(task)
    proposal = tmp_path / "proposal.json"
    proposal.write_bytes(canonical({"changes": ALTERNATIVE}))
    assert main(["verify", str(workspace), "--task", task["id"], "--proposal", str(proposal)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "pass"
    assert main(["schema", "artifact-scenario"]) == 0
    assert "ArtifactOracle" in json.loads(capsys.readouterr().out)["$defs"]


def test_ollama_constrains_the_submission_and_receives_only_the_public_task(monkeypatch):
    from benchmark_anything import adapters

    case = build_artifact_case(_scenario(), author_key=AUTHOR_KEY)

    def request(host, path, headers, payload, timeout, byte_cap, **options):
        assert host == "127.0.0.1:11434" and options == {"tls": False}
        assert payload["format"]["required"] == ["changes"]
        assert payload["format"]["properties"]["changes"]["additionalProperties"] == {
            "type": "string"
        }
        assert json.loads(payload["messages"][1]["content"]) == case.task.model_dump(mode="json")
        return {"message": {"content": json.dumps({"changes": ALTERNATIVE})}}

    monkeypatch.setattr(adapters, "_post_json", request)
    adapter = adapters.Ollama("local", "a" * 64)
    attempt = adapter.propose(case.task)
    assert attempt.changes == ALTERNATIVE
    assert judge(case.task, case.private.oracle, attempt)[0] == "pass"
