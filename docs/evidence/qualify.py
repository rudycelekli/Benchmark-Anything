"""Run bounded local qualification using synthetic development fixtures."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from collections import Counter
from importlib.metadata import version
from pathlib import Path

from benchmark_anything import __version__
from benchmark_anything.authoring import generate
from benchmark_anything.bundles import export, load_workspace, read_json
from benchmark_anything.contracts import Attempt, PublicTask, digest
from benchmark_anything.evaluator import audit, judge
from benchmark_anything.runner import run

SEED = 20261130
REPLAY_COUNT = 10
EXPECTED = {
    "witness": "pass",
    "no-op": "fail",
    "outside-path": "invalid_submission",
    "missing-proposal": "invalid_submission",
    "agent-crash": "agent_error",
    "agent-timeout": "timeout",
    "provider-unavailable": "infrastructure_error",
    "adapter-exception": "infrastructure_error",
    "incorrect-response-type": "infrastructure_error",
    "extra-file": "fail",
}


class InjectedInterrupt(BaseException):
    pass


class MixedAdapter:
    id = "qualification-fixture/v1"

    def __init__(self, cases, cutoff: int | None = None):
        self.cutoff = cutoff
        self.calls: list[str] = []
        scenarios = tuple(EXPECTED)
        by_family = Counter()
        self.scenarios: dict[str, str] = {}
        for case in cases:
            self.scenarios[case.task.id] = scenarios[by_family[case.task.family] % len(scenarios)]
            by_family[case.task.family] += 1
        self.witnesses = {case.task.id: case.private.witness.changes for case in cases}

    def propose(self, task: PublicTask) -> Attempt:
        if self.cutoff == len(self.calls):
            raise InjectedInterrupt()
        self.calls.append(task.id)
        scenario = self.scenarios[task.id]
        match scenario:
            case "adapter-exception":
                raise RuntimeError("injected adapter failure")
            case "incorrect-response-type":
                return None  # type: ignore[return-value]  # Intentional invalid adapter response.
            case "witness":
                return Attempt(status="submitted", changes=self.witnesses[task.id])
            case "no-op":
                return Attempt(status="submitted", changes={})
            case "outside-path":
                return Attempt(status="submitted", changes={"../outside.txt": "fixture"})
            case "extra-file":
                changes = {**self.witnesses[task.id], "unexpected.txt": "fixture"}
                return Attempt(status="submitted", changes=changes)
            case _:
                return Attempt(status=EXPECTED[scenario], detail=f"injected {scenario}")


def _replay() -> None:
    _, cases = generate(seed=SEED, per_family=6)
    verdicts = [
        judge(
            case.task,
            case.private.oracle,
            Attempt(status="submitted", changes=case.private.witness.changes),
        )[0]
        for case in cases
    ]
    print(
        json.dumps(
            {
                "tasks": len(verdicts),
                "passes": verdicts.count("pass"),
                "verdict_digest": digest(verdicts),
            }
        )
    )


def _runner_qualifications(directory: Path) -> dict:
    controlled = Counter()
    outcomes = Counter()
    checkpoints = []
    for trial in range(2):
        suite, cases = generate(seed=SEED + trial, per_family=100)
        workspace = directory / f"workspace-{trial}"
        export(workspace, suite, cases)
        public, private = load_workspace(workspace)
        checkpoint = directory / f"checkpoint-{trial}.json"
        before = MixedAdapter(cases, cutoff=173)
        try:
            run(public, private, before, checkpoint=checkpoint)
        except InjectedInterrupt:
            persisted_count = len(read_json(checkpoint)["results"])
        else:
            raise AssertionError("interruption failed to interrupt")
        after = MixedAdapter(cases)
        result = run(public, private, after, checkpoint=checkpoint)
        completed = MixedAdapter(cases)
        same_result = run(public, private, completed, checkpoint=checkpoint)
        if (
            persisted_count != 173
            or set(before.calls).intersection(after.calls)
            or len({*before.calls, *after.calls}) != len(cases)
            or completed.calls
            or same_result != result
        ):
            raise AssertionError("checkpoint recovery failed")
        for item in result.results:
            scenario = after.scenarios[item.task_id]
            if item.status != EXPECTED[scenario]:
                raise AssertionError(f"unexpected outcome for {scenario}: {item.status}")
            controlled[scenario] += 1
            outcomes[item.status] += 1
        checkpoints.append(
            {
                "suite_digest": result.suite_digest,
                "persisted_at_interruption": persisted_count,
                "resumed_attempts": len(after.calls),
                "duplicate_adapter_calls": len(set(before.calls).intersection(after.calls)),
                "completed_checkpoint_rerun_calls": len(completed.calls),
                "verdict_digest": digest(
                    [(item.task_id, item.status, item.evidence_hash) for item in result.results]
                ),
            }
        )
    return {
        "structured_results": sum(outcomes.values()),
        "scenario_counts": dict(controlled),
        "outcome_counts": dict(outcomes),
        "controller_interruptions": len(checkpoints),
        "checkpoints": checkpoints,
    }


def qualification() -> dict:
    started = time.monotonic()
    _, cases = generate(seed=SEED, per_family=6)
    controls = [audit(case) for case in cases]
    positive = Counter(
        status for outcome in controls for status in outcome["positive_controls"].values()
    )
    negative = Counter(
        status for outcome in controls for status in outcome["negative_controls"].values()
    )
    if positive["pass"] != sum(positive.values()) or negative["pass"]:
        raise AssertionError("oracle controls failed")
    replays = [
        json.loads(
            subprocess.check_output(
                [sys.executable, __file__, "--replay"],
                env={**os.environ, "PYTHONHASHSEED": str(index)},
                timeout=10,
            )
        )
        for index in range(REPLAY_COUNT)
    ]
    if len({item["verdict_digest"] for item in replays}) != 1 or any(
        item["passes"] != len(cases) for item in replays
    ):
        raise AssertionError("witness replays disagree")
    with tempfile.TemporaryDirectory(prefix="benchmark-anything-qualification-") as work:
        runner_evidence = _runner_qualifications(Path(work))
    return {
        "report_version": "1",
        "package_version": __version__,
        "seed": SEED,
        "scope": "Local synthetic development fixtures with controlled adapter scenarios.",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "filelock": version("filelock"),
            "pydantic": version("pydantic"),
        },
        "oracle_controls": {
            "tasks": len(cases),
            "positive_outcomes": dict(positive),
            "negative_outcomes": dict(negative),
            "control_results_digest": digest(controls),
        },
        "witness_replay": {
            **replays[0],
            "fresh_interpreters": REPLAY_COUNT,
            "total_verdicts": len(cases) * REPLAY_COUNT,
        },
        "runner": runner_evidence,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "limitations": [
            "The producer wrote the fixtures and witnesses. No independent reviewer adjudicated them.",
            "Adapter failures were injected at the typed adapter boundary. No live provider or container was exercised.",
            "Controller interruptions were injected before dispatch and were tracked separately from requested trials.",
            "Timing includes fixture generation, audited exports, child processes and checkpoint writes. No monetary cost was measured.",
        ],
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        _replay()
    else:
        print(json.dumps(qualification(), indent=2, sort_keys=True))
