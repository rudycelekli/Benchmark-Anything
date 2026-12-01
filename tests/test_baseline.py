import json

from benchmark_anything.bundles import load_workspace, read_json
from benchmark_anything.cli import main
from benchmark_anything.contracts import Run
from benchmark_anything.ledger import replay


def test_baseline_retains_replayable_evidence_and_refuses_existing_output(tmp_path, capsys):
    output = tmp_path / "baseline"
    assert main(["baseline", "--out", str(output)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert read_json(output / "baseline.json") == report
    assert report["verified"] and report["tasks"] == 100
    assert len(report["families"]) == 5
    assert report["results"]["noop"]["pass_count"] == 0
    assert report["results"]["reference_control"]["pass_count"] == 100
    public, private = load_workspace(output / "workspace")
    for name in ("noop", "reference_control"):
        recorded = Run.model_validate(read_json(output / f"{name}.json"))
        receipt = replay(public, private, recorded, output / f"{name}.sqlite")
        assert receipt["matched"] == receipt["checked"] == 100
        assert not receipt["mismatches"]
    assert main(["baseline", "--out", str(output)]) == 2
    assert "already exists" in capsys.readouterr().err
    assert read_json(output / "baseline.json") == report
