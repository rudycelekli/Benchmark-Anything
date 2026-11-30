from pathlib import Path

import pytest

from benchmark_anything.adapters import Ollama
from benchmark_anything.bundles import read_json
from benchmark_anything.cli import main
from benchmark_anything.contracts import Attempt, canonical, digest
from benchmark_anything.workflow import WorkflowCapture, build_workflow_case
from benchmark_anything.workflow_author import DraftReview, apply_draft, draft_workflow

EXAMPLE = Path(__file__).parents[1] / "examples" / "recorded-workflow.json"


def _capture():
    return WorkflowCapture.model_validate(read_json(EXAMPLE))


class FixtureAuthor:
    id = "fixture-author"

    def __init__(self, *, ids=None, questions=None, extra=None):
        self.ids = ["before", "after"] if ids is None else ids
        self.questions = questions or []
        self.extra = extra or {}
        self.received = None

    def propose(self, task):
        self.received = task
        return Attempt(
            status="submitted",
            model="fixture-model",
            changes={
                "draft.json": canonical(
                    {
                        "prompt": "Prepare the sorted ready-order report and preserve existing files.",
                        "rationale": "Condense the operator's objective.",
                        "evidence_ids": self.ids,
                        "open_questions": self.questions,
                        **self.extra,
                    }
                ).decode()
            },
        )


def test_draft_is_bound_to_capture_and_never_controls_the_evaluator():
    capture = _capture()
    adapter = FixtureAuthor()
    draft = draft_workflow(capture, adapter)
    sent = canonical(adapter.received).decode()
    for marker in ("o-07", "working.txt", "Keep this synthetic note", "benchmark-anything-example"):
        assert marker not in sent
    assert "incoming/orders.json" in sent
    assert draft.reported_model == "fixture-model"

    review = DraftReview(
        draft_sha256=digest(draft),
        reviewer="workflow-editor",
        decision="approve",
        rationale="Compared against the source capture.",
        final_prompt=capture.objective,
    )
    same = build_workflow_case(capture, author_key=b"e" * 32)
    case = apply_draft(capture, draft, review, author_key=b"e" * 32)
    assert case == same

    changed = capture.model_copy(update={"title": "Edited capture"})
    with pytest.raises(ValueError, match="different workflow evidence"):
        apply_draft(changed, draft, review, author_key=b"e" * 32)
    rejected = review.model_copy(update={"decision": "reject"})
    with pytest.raises(ValueError, match="did not approve"):
        apply_draft(capture, draft, rejected, author_key=b"e" * 32)
    swapped = review.model_copy(update={"draft_sha256": "0" * 64})
    with pytest.raises(ValueError, match="different draft"):
        apply_draft(capture, draft, swapped, author_key=b"e" * 32)


def test_rejects_unsupported_authority_or_fabricated_evidence():
    capture = _capture()
    with pytest.raises(ValueError, match="observations"):
        draft_workflow(capture, FixtureAuthor(ids=["imaginary-action"]))
    with pytest.raises(ValueError, match="malformed proposal"):
        draft_workflow(capture, FixtureAuthor(extra={"oracle": {"answer": "fabricated"}}))
    draft = draft_workflow(capture, FixtureAuthor(questions=["Does order matter?"]))
    review = DraftReview(
        draft_sha256=digest(draft),
        reviewer="workflow-editor",
        decision="approve",
        rationale="Operator notes.",
    )
    with pytest.raises(ValueError, match="resolve open questions"):
        apply_draft(capture, draft, review, author_key=b"e" * 32)


def test_cli_operator_preview_schema_and_authorized_review(tmp_path, capsys):
    draft_file = tmp_path / "draft.json"
    assert main(["draft-workflow", str(EXAMPLE), "--out", str(draft_file)]) == 0
    assert main(["draft-workflow", str(EXAMPLE), "--out", str(draft_file)]) == 2
    draft_digest = digest(read_json(draft_file))
    review = {
        "draft_sha256": draft_digest,
        "reviewer": "workflow-reviewer",
        "decision": "approve",
        "rationale": "Verified the instructions against the fixture.",
    }
    review_file = tmp_path / "review.json"
    review_file.write_bytes(canonical(review))
    out = tmp_path / "suite"
    assert (
        main(
            [
                "review-draft",
                str(EXAMPLE),
                "--draft",
                str(draft_file),
                "--review",
                str(review_file),
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert main(["audit", str(out)]) == 0
    assert main(["schema", "dataset-row"]) == 0
    assert "structured-json" in capsys.readouterr().out


def test_ollama_resolves_only_local_inventory(monkeypatch):
    requests = []

    def interface(host, path, headers, payload, timeout, cap, **options):
        requests.append((host, path, options))
        if path == "/api/tags":
            return {
                "models": [
                    {
                        "name": "local:latest",
                        "details": {"format": "gguf"},
                        "size": 3_000,
                        "digest": "a" * 64,
                    },
                    {
                        "name": "alias:latest",
                        "details": {"format": "gguf"},
                        "size": 3_000,
                        "digest": "b" * 64,
                        "remote_host": "https://example.invalid",
                    },
                ]
            }
        doc = {
            "prompt": "Summarize ready orders.",
            "rationale": "Condense instructions",
            "evidence_ids": ["before"],
            "open_questions": [],
        }
        return {
            "model": "local:latest",
            "message": {"content": canonical(doc).decode()},
            "prompt_eval_count": 40,
            "eval_count": 20,
        }

    monkeypatch.setattr("benchmark_anything.adapters._post_json", interface)
    adapter = Ollama.from_installed("local")
    output = draft_workflow(_capture(), adapter)
    assert output.adapter_id.endswith("a" * 64)
    assert output.output_tokens == 20
    assert requests == [
        ("127.0.0.1:11434", "/api/tags", {"tls": False, "method": "GET"}),
        ("127.0.0.1:11434", "/api/chat", {"tls": False}),
    ]
    with pytest.raises(ValueError, match="installed local GGUF"):
        Ollama.from_installed("alias")


def test_restricted_capture_can_compile_but_cannot_reach_a_draft_adapter(tmp_path):
    from benchmark_anything.bundles import load_workspace

    capture = _capture().model_copy(update={"public_export_allowed": False, "split": "protected"})
    adapter = FixtureAuthor()
    with pytest.raises(ValueError, match="export-approved development"):
        draft_workflow(capture, adapter)
    assert adapter.received is None
    source = tmp_path / "restricted.json"
    source.write_bytes(canonical(capture))
    destination = tmp_path / "protected-workspace"
    assert main(["workflow", str(source), "--out", str(destination)]) == 0
    assert not (destination / "public").exists()
    assert load_workspace(destination)[0].tasks[0].split == "protected"


def test_remote_drafting_needs_explicit_authorization(tmp_path):
    destination = tmp_path / "draft.json"
    with pytest.raises(SystemExit) as raised:
        main(
            [
                "draft-workflow",
                str(EXAMPLE),
                "--adapter",
                "openai",
                "--model",
                "model",
                "--out",
                str(destination),
            ]
        )
    assert raised.value.code == 2
    assert not destination.exists()
