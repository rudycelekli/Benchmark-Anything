import json

from benchmark_anything.bundles import load_workspace
from benchmark_anything.cli import main
from benchmark_anything.demo import run_demo


def test_demo_runs_without_an_output_directory():
    result = run_demo()
    assert result["verified"] and result["same_terminal_state"]
    assert result["workspace"] is None
    assert result["results"]["inspect_then_update"]["status"] == "pass"
    assert result["results"]["update_then_inspect"]["status"] == "fail"
    assert result["results"]["duplicate_update"]["status"] == "fail"


def test_demo_cli_emits_json_and_exports_optional_workspace(tmp_path, capsys):
    out = tmp_path / "demo"
    assert main(["demo", "--format", "json", "--out", str(out)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["verified"] and result["workspace"] == str(out)
    bundle, _ = load_workspace(out)
    assert bundle.tasks[0].environment == "stateflow/v1"
