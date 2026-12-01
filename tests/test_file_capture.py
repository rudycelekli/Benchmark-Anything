import json
from pathlib import Path

import pytest

from benchmark_anything.bundles import load_workspace, read_json
from benchmark_anything.cli import main
from benchmark_anything.contracts import digest
from benchmark_anything.file_capture import MAX_FILE_BYTES, FileCaptureConfig, capture_files
from benchmark_anything.workflow import WorkflowCapture

EXAMPLE = Path(__file__).parents[1] / "examples" / "file-capture-config.json"


@pytest.fixture
def snapshots(tmp_path):
    before, after = (tmp_path / name for name in ("before", "after"))
    for directory in (before, after):
        directory.mkdir()
        (directory / "entries.csv").write_bytes(b"id\r\n1\r\n2\r\n")
        (directory / "excluded.txt").write_bytes(b"private sentinel")
    (after / "report.json").write_bytes(b'{"count":2}\n')
    return before, after, FileCaptureConfig.model_validate(read_json(EXAMPLE))


def test_capture_cli_compiles_and_audits_selected_files(tmp_path, capsys, snapshots):
    before, after, _ = snapshots
    output = tmp_path / "evidence" / "capture.json"
    arguments = [
        "capture-files",
        "--before",
        str(before),
        "--after",
        str(after),
        "--config",
        str(EXAMPLE),
        "--out",
        str(output),
    ]
    assert main(arguments) == 0
    receipt = json.loads(capsys.readouterr().out)
    capture = WorkflowCapture.model_validate(read_json(output))
    assert capture.observations[0].files == {"entries.csv": "id\r\n1\r\n2\r\n"}
    assert capture.provenance.source_sha256 == digest(capture.observations[0].files)
    assert receipt["capture_sha256"] == digest(capture)
    assert "private sentinel" not in output.read_text()
    workspace = tmp_path / "workspace"
    assert main(["workflow", str(output), "--out", str(workspace)]) == 0
    assert main(["audit", str(workspace)]) == 0
    public, private = load_workspace(workspace)
    assert public.tasks[0].inputs == capture.observations[0].files
    assert private.tasks[0].witness.changes == {"report.json": '{"count":2}\n'}
    assert main(arguments) == 2
    assert "destination exists" in capsys.readouterr().err


def test_capture_checks_paths_permissions_encoding_and_budgets(snapshots):
    before, after, config = snapshots
    (before / "report.json").write_bytes(b'{"count":2}\n')
    (after / "report.json").unlink()
    with pytest.raises(ValueError, match="deletion exceeds"):
        capture_files(before, after, config)
    capture = capture_files(
        before, after, config.model_copy(update={"permitted_actions": ["delete"], "json_paths": []})
    )
    assert "report.json" not in capture.observations[-1].files

    for contents, message in (
        (b"\xff", "UTF-8"),
        (b"x\x00", "UTF-8"),
        (b"a" * (MAX_FILE_BYTES + 1), "per-file limit"),
    ):
        (after / "report.json").write_bytes(contents)
        with pytest.raises(ValueError, match=message):
            capture_files(before, after, config)
    with pytest.raises(ValueError, match="portable path"):
        capture_files(before, after, config.model_copy(update={"paths": ["../outside"]}))
    with pytest.raises(ValueError, match="at least one snapshot"):
        capture_files(before, after, config.model_copy(update={"paths": ["missing.txt"]}))


def test_capture_refuses_file_and_ancestor_symlinks(tmp_path, snapshots):
    before, after, config = snapshots
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("outside snapshot")
    (after / "report.json").unlink()
    try:
        (after / "report.json").symlink_to(outside / "private.txt")
        (before / "linked").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("creating symlinks requires privileges on this host")
    with pytest.raises(ValueError, match="symlinks"):
        capture_files(before, after, config)
    with pytest.raises(ValueError, match="symlinks"):
        capture_files(before, after, config.model_copy(update={"paths": ["linked/private.txt"]}))


def test_file_identity_uses_common_birth_timestamp_when_available():
    from types import SimpleNamespace

    from benchmark_anything.file_capture import _fingerprint

    common = {"st_size": 10, "st_ino": 42, "st_dev": 3, "st_mtime_ns": 108}
    path_attributes = SimpleNamespace(**common, st_ctime_ns=2, st_birthtime_ns=2)
    descriptor_attributes = SimpleNamespace(**common, st_ctime_ns=11, st_birthtime_ns=2)
    assert _fingerprint(path_attributes) == _fingerprint(descriptor_attributes)
    descriptor_attributes.st_size = 12
    assert _fingerprint(path_attributes) != _fingerprint(descriptor_attributes)
