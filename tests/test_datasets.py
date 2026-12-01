import json

import pytest
from pydantic import TypeAdapter, ValidationError

from benchmark_anything.bundles import export, load_workspace
from benchmark_anything.contracts import Attempt, canonical, digest
from benchmark_anything.datasets import DatasetConfig, DatasetRow, import_dataset
from benchmark_anything.evaluator import judge

KEY = b"k" * 32


def config(**overrides):
    return DatasetConfig.model_validate(
        {
            "id": "synthetic-question-fixtures",
            "source": "Original synthetic evaluation fixtures",
            "source_date": "2026-11-30",
            "license": "MIT",
            "permitted_use": "Evaluation and sharing the public inputs",
            "known_exposure": "Test-only synthetic questions",
            "synthetic": True,
            "rights_attested": True,
            "public_export_allowed": True,
            "reference_author": "fixture author",
        }
        | overrides
    )


def questions():
    return [
        {
            "id": "color-query",
            "kind": "multiple-choice",
            "question": "Which descriptor is most appropriate for newly fallen snow?",
            "options": [
                {"id": "a", "text": "White"},
                {"id": "b", "text": "Orange"},
            ],
            "answer": "a",
        },
        {
            "id": "exact-query",
            "kind": "exact-string",
            "question": "Capitalize SAMPLE, capitalize only the first letter of exact, join with a hyphen, then pad each end with two spaces.",
            "answer": "  SAMPLE-Exact  ",
        },
        {
            "id": "structured-query",
            "kind": "structured-json",
            "question": "Report status true and score 1. Set evidence to the hyphenated joining of private, fixture and id, followed by null in the same array.",
            "answer": {"status": True, "score": 1, "evidence": ["private-fixture-id", None]},
        },
    ]


def write_dataset(path, rows):
    path.write_bytes(b"".join(canonical(row) + b"\n" for row in rows))
    return path


def score(case, answer_text):
    candidate = Attempt(status="submitted", changes={"answer.json": answer_text})
    return judge(case.task, case.private.oracle, candidate)[0]


def test_import_export_and_structural_verdicts(tmp_path):
    path = write_dataset(tmp_path / "input.jsonl", questions())
    setup = config(seed=7, version="1.0.0")
    suite, cases = import_dataset(path, setup, author_key=KEY)
    _, repeated_cases = import_dataset(path, setup, author_key=KEY)
    assert digest(cases[0]) == digest(repeated_cases[0])
    assert suite.version == "1.0.0"
    assert suite.seed == 7
    assert suite.task_distribution == {
        "multiple-choice": 1,
        "exact-string": 1,
        "structured-json": 1,
    }
    assert len({case.private.source_group for case in cases}) == 1
    assert len({case.private.rule_group for case in cases}) == 3

    directory = tmp_path / "workspace"
    export(directory, suite, cases)
    public, private = load_workspace(directory)
    assert b"private-fixture-id" not in (directory / "public" / "bundle.json").read_bytes()
    assert b"SAMPLE-Exact" not in (directory / "public" / "bundle.json").read_bytes()
    assert b"private-fixture-id" in (directory / "private" / "bundle.json").read_bytes()
    assert private.tasks[0].oracle.author == setup.reference_author

    choice, exact, structured = cases
    assert set(public.tasks[0].inputs) == {"question.json"}
    assert "answer" not in json.loads(public.tasks[0].inputs["question.json"])
    assert score(choice, '{"answer":"a"}') == "pass"
    assert score(choice, '{"answer":"White"}') == "fail"
    assert score(choice, '{"answer":"a","extra":true}') == "fail"
    assert score(exact, '{"answer":"  SAMPLE-Exact  "}') == "pass"
    assert score(exact, '{"answer":"SAMPLE-Exact"}') == "fail"
    assert (
        score(
            structured,
            '{"answer": {"evidence":["private-fixture-id",null],"score":1,"status":true}}',
        )
        == "pass"
    )
    assert (
        score(
            structured, '{"answer":{"status":1,"score":1,"evidence":["private-fixture-id",null]}}'
        )
        == "fail"
    )


def test_private_sources_are_protected_and_projected_digests_hide_the_key(tmp_path):
    path = write_dataset(tmp_path / "input.jsonl", questions()[:1])
    with pytest.raises(ValueError, match="protected"):
        config(public_export_allowed=False)
    with pytest.raises(ValidationError, match="attested"):
        config(rights_attested=1)
    with pytest.raises(ValidationError):
        config(source_date="2026-02-30")
    setup = config(split="protected", public_export_allowed=False)
    suite, first = import_dataset(path, setup, author_key=KEY)
    replacement = questions()[0]
    replacement["answer"] = "b"
    _, second = import_dataset(write_dataset(path, [replacement]), setup, author_key=KEY)
    assert first[0].task.provenance.source_sha256 == second[0].task.provenance.source_sha256
    assert first[0].task.oracle_ref != second[0].task.oracle_ref
    assert first[0].task.witness_ref != second[0].task.witness_ref

    directory = tmp_path / "restricted"
    export(directory, suite, first)
    assert not (directory / "public").exists()
    assert load_workspace(directory)[0].tasks[0].split == "protected"


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"\xff\n",
        b'{"kind":"structured-json","id":"x","question":"Q?","answer":NaN}',
        b'{"kind":"structured-json","id":"x","question":"Q?","answer":{"conflict":1,"conflict":2}}',
        b'{"kind":"exact-string","id":"x","question":"Q?","answer":1}',
        b'{"kind":"exact-string","id":"x","question":"Q?","answer":"abc","secret":"not public"}',
        b'{"kind":"multiple-choice","id":"x","question":"Q?","answer":"b","options":[{"id":"a","text":"One"},{"id":"a","text":"Two"}]}',
    ],
)
def test_rejects_empty_or_malformed_private_source(tmp_path, payload):
    path = tmp_path / "input.jsonl"
    path.write_bytes(payload)
    with pytest.raises(ValueError, match="dataset (row 1|must contain)") as caught:
        import_dataset(path, config(), author_key=KEY)
    assert "not public" not in str(caught.value)


def test_checks_duplicate_questions_and_resource_limits(tmp_path, monkeypatch):
    all_rows = questions()
    path = tmp_path / "input.jsonl"
    first = all_rows[0]
    with pytest.raises(ValueError, match="repeats a task ID"):
        import_dataset(write_dataset(path, [first, first]), config(), author_key=KEY)
    with pytest.raises(ValueError, match="repeats a public task"):
        import_dataset(
            write_dataset(path, [first, first | {"id": "different-id"}]), config(), author_key=KEY
        )
    with pytest.raises(ValueError, match="output limit"):
        import_dataset(
            write_dataset(path, [all_rows[1] | {"answer": "a" * 150}]),
            config(limits=config().limits.model_copy(update={"max_output_bytes": 128})),
            author_key=KEY,
        )
    with monkeypatch.context() as bounds:
        bounds.setattr("benchmark_anything.datasets.MAX_ROWS", 1)
        with pytest.raises(ValueError, match="too many rows"):
            import_dataset(write_dataset(path, all_rows), config(), author_key=KEY)
    monkeypatch.setattr("benchmark_anything.datasets.MAX_ROW_BYTES", 30)
    with pytest.raises(ValueError, match="row 1 exceeds"):
        import_dataset(write_dataset(path, all_rows), config(), author_key=KEY)


def test_row_schema_declares_supported_discriminators():
    assert set(TypeAdapter(DatasetRow).json_schema()["discriminator"]["mapping"]) == {
        "multiple-choice",
        "exact-string",
        "structured-json",
        "numeric-json",
    }
