"""Discover and write editable synthetic authoring examples from an installed wheel."""

from pathlib import Path

from .bundles import atomic_json
from .contracts import digest

_SOURCE = {
    "source": "BenchmarkAnything original synthetic starter",
    "source_date": "2026-11-30",
    "license": "MIT",
    "permitted_use": "Public development example",
    "known_exposure": "Distributed with BenchmarkAnything.",
    "synthetic": True,
}
CATALOG = {
    "file-workflow": {
        "use_when": "The workflow has a known before and after file state.",
        "files": ["fixture.json"],
        "authoring_command": "author",
    },
    "artifact": {
        "use_when": "Different deliverables can satisfy the same acceptance rules.",
        "files": ["scenario.json"],
        "authoring_command": "artifact-workflow",
    },
    "dataset": {
        "use_when": "Each question or record has a reference answer.",
        "files": ["questions.jsonl", "dataset.json"],
        "authoring_command": "import-dataset",
    },
}


def _file_workflow(directory: Path) -> list[str]:
    atomic_json(
        directory / "fixture.json",
        {
            **_SOURCE,
            "task_id": "starter-file-workflow",
            "domain": "file-workflow",
            "family": "starter-normalization",
            "prompt": "Change job.json so its status is ready. Keep input.txt untouched.",
            "before": {"job.json": '{"status":"pending"}', "input.txt": "Demo job\n"},
            "after": {"job.json": '{"status":"ready"}', "input.txt": "Demo job\n"},
            "source_group": "starter-files",
            "template_group": "starter-file-workflow",
            "rule_group": "starter-normalization",
            "json_paths": ["job.json"],
        },
    )
    return ["author", "--fixture", str(directory / "fixture.json")]


def _artifact(directory: Path) -> list[str]:
    inputs = {"intake.txt": "The example intake is ready for review.\n"}
    atomic_json(
        directory / "scenario.json",
        {
            "schema_version": "artifact-scenario/v1",
            "id": "starter-artifact",
            "domain": "file-workflow",
            "family": "starter-deliverable",
            "objective": "Create handoff.md containing 'Ready for review'. Keep intake.txt unchanged.",
            "rights_attested": True,
            "public_export_allowed": True,
            "provenance": {**_SOURCE, "source_sha256": digest(inputs)},
            "source_group": "starter-artifacts",
            "template_group": "starter-artifact",
            "rule_group": "starter-deliverable",
            "inputs": inputs,
            "permitted_actions": ["write"],
            "oracle": {
                "version": "artifact-rules/v1",
                "writable_paths": ["handoff.md"],
                "rules": [
                    {"kind": "text-contains", "path": "handoff.md", "needle": "Ready for review"}
                ],
                "author": "starter-oracle",
            },
            "reference": {
                "changes": {"handoff.md": "# Ready for review\n"},
                "author": "starter-reference",
            },
        },
    )
    return ["artifact-workflow", str(directory / "scenario.json")]


def _dataset(directory: Path) -> list[str]:
    atomic_json(
        directory / "questions.jsonl",
        {
            "kind": "exact-string",
            "id": "starter-receipt",
            "question": "Return the uppercase word READY.",
            "answer": "READY",
        },
    )
    atomic_json(
        directory / "dataset.json",
        {
            **_SOURCE,
            "id": "starter-answers",
            "rights_attested": True,
            "public_export_allowed": True,
            "reference_author": "starter-reference",
        },
    )
    return [
        "import-dataset",
        str(directory / "questions.jsonl"),
        "--config",
        str(directory / "dataset.json"),
    ]


_BUILDERS = {"file-workflow": _file_workflow, "artifact": _artifact, "dataset": _dataset}


def write_starter(kind: str, output: Path) -> dict:
    if kind not in _BUILDERS:
        raise ValueError("unknown starter")
    try:
        output.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        raise ValueError("starter output already exists. Choose a new directory") from None
    command = _BUILDERS[kind](output)
    workspace = str(output / "workspace")
    return {
        "schema_version": "benchmark-starter/v1",
        "kind": kind,
        "synthetic": True,
        "path": str(output),
        "files": CATALOG[kind]["files"],
        "compile": ["benchmark-anything", *command, "--out", workspace],
        "audit": ["benchmark-anything", "audit", workspace],
    }
