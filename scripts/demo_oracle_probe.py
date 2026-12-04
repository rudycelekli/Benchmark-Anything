"""Compare graders on equivalent JSON for a public synthetic archive-and-index task."""

import argparse
from pathlib import Path

from benchmark_anything.authoring import make_case
from benchmark_anything.bundles import read_json
from benchmark_anything.contracts import Provenance, canonical, digest
from benchmark_anything.oracle_probe import probe_json_layout


def demo(*, include_key_order: bool = False) -> dict:
    path = Path(__file__).resolve().parents[1] / "examples" / "workflow-capture.json"
    fixture = read_json(path)
    if include_key_order:
        fixture["prompt"] = (
            "Move intake/batch.txt to archive/batch.txt without changing its bytes. "
            "Replace index.json with an object containing a files array with the archived path "
            "and a count of 1. Keep notes.txt unchanged."
        )
        fixture["after"]["index.json"] = '{"files":["archive/batch.txt"],"count":1}'
    key = bytes.fromhex(digest("public-layout-check-fixture/v1"))
    provenance = {
        name: fixture[name]
        for name in (
            "source",
            "source_date",
            "license",
            "permitted_use",
            "synthetic",
            "known_exposure",
        )
    }
    provenance["source_sha256"] = digest([fixture["before"], fixture["after"]])
    settings = {
        name: fixture[name]
        for name in (
            "task_id",
            "domain",
            "family",
            "prompt",
            "before",
            "after",
            "source_group",
            "template_group",
            "rule_group",
        )
    }
    settings["provenance"] = Provenance.model_validate(provenance)
    settings["author_key"] = key
    result = {}
    for label, structural_paths in (("byte_exact", []), ("structural", fixture["json_paths"])):
        case = make_case(**settings, json_paths=structural_paths)
        result[label] = probe_json_layout(
            case,
            case.private.witness.changes,
            fixture["json_paths"],
            include_key_order=include_key_order,
        )
    assert result["byte_exact"]["acceptance_flips"] == (3 if include_key_order else 2)
    assert result["structural"]["acceptance_flips"] == 0
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-key-order", action="store_true")
    print(canonical(demo(include_key_order=parser.parse_args().include_key_order)).decode())
