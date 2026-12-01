import json

import pytest

from benchmark_anything.bundles import load_workspace
from benchmark_anything.cli import main


@pytest.mark.parametrize(
    ("kind", "environment"),
    [
        ("file-workflow", "text-tree/v1"),
        ("artifact", "artifact-rules/v1"),
        ("dataset", "json-answer/v1"),
    ],
)
def test_starter_compiles_and_audits_with_reported_commands(tmp_path, capsys, kind, environment):
    output = tmp_path / f"{kind} with spaces"
    assert main(["starter", kind, "--out", str(output)]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["kind"] == kind and receipt["synthetic"] is True
    assert sorted(path.name for path in output.iterdir()) == sorted(receipt["files"])
    assert main(receipt["compile"][1:]) == 0
    assert main(receipt["audit"][1:]) == 0
    public, _ = load_workspace(output / "workspace")
    assert len(public.tasks) == 1 and public.tasks[0].environment == environment
    original = (output / receipt["files"][0]).read_bytes()
    assert main(["starter", kind, "--out", str(output)]) == 2
    assert (output / receipt["files"][0]).read_bytes() == original


def test_starter_lists_runnable_catalog(capsys):
    assert main(["starter"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schema_version"] == "benchmark-starter-catalog/v1"
    assert set(result["starters"]) == {"file-workflow", "artifact", "dataset"}
