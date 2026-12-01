"""Benchmark installed local Ollama models on public synthetic fixtures."""

from __future__ import annotations

import argparse
import platform
from pathlib import Path

from benchmark_anything import __version__
from benchmark_anything.adapters import Ollama
from benchmark_anything.artifact_workflow import ArtifactScenario, build_artifact_case
from benchmark_anything.authoring import generate, suite_for
from benchmark_anything.bundles import atomic_json, export, read_json
from benchmark_anything.contracts import digest
from benchmark_anything.datasets import DatasetConfig, import_dataset
from benchmark_anything.ledger import replay
from benchmark_anything.reporting import summarize
from benchmark_anything.runner import run
from benchmark_anything.state_workflow import StateScenario, build_state_case

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SEED = 42
KEY = bytes.fromhex(digest("public-format-study/v1"))


def run_study(output: Path, models: list[str]) -> dict:
    if len(set(models)) != len(models):
        raise ValueError("model names must be unique")
    adapters = [Ollama.from_installed(model) for model in models]
    output.mkdir(mode=0o700, parents=True)
    _, cases = generate(seed=SEED)
    config = DatasetConfig.model_validate(read_json(EXAMPLES / "answer-dataset-config.json"))
    for name in ("answer-dataset.jsonl", "numeric-answers.jsonl"):
        _, answers = import_dataset(EXAMPLES / name, config, author_key=KEY)
        cases.extend(answers)
    state = StateScenario.model_validate(read_json(EXAMPLES / "stateflow-pickup.json"))
    cases.append(build_state_case(state, author_key=KEY))
    artifact = ArtifactScenario.model_validate(read_json(EXAMPLES / "artifact-delivery.json"))
    cases.append(build_artifact_case(artifact, author_key=KEY))
    suite = suite_for(cases, seed=SEED, suite_id="public-format-study")
    public, private = export(output / "workspace", suite, cases)
    results = []
    for index, adapter in enumerate(adapters, 1):
        ledger = output / f"model-{index}.sqlite"
        recorded = run(public, private, adapter, evidence=ledger)
        atomic_json(output / f"model-{index}.json", recorded)
        receipt = replay(public, private, recorded, ledger)
        if receipt["matched"] != len(cases):
            raise RuntimeError("recorded verdicts did not replay")
        summary = summarize(recorded)
        results.append(
            {
                "adapter": adapter.id,
                "metrics": summary["metrics"],
                "latency_seconds": summary["latency_seconds"],
                "usage": summary["usage"],
                "replay": receipt,
                "outcomes": {
                    item.task_id: {"status": item.status, "detail": item.detail}
                    for item in recorded.results
                },
            }
        )
        print(
            f"{adapter.model}: {summary['metrics']['pass_count']}/{len(cases)} passed", flush=True
        )
    report = {
        "schema_version": "public-format-study/v1",
        "package_version": __version__,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "split": "development",
        "seed": SEED,
        "suite_sha256": digest(public),
        "task_oracles": {case.task.id: case.private.oracle.version for case in cases},
        "results": results,
        "limitations": [
            "Public synthetic fixtures with one attempt per model per task.",
            "Tasks exercise different interfaces and share authored templates.",
            "Hardware, backend state and model load affect latency.",
            "Authors supplied references and no independent holdout was used.",
        ],
    }
    atomic_json(output / "results.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", action="append", required=True)
    args = parser.parse_args()
    run_study(args.out, args.model)
