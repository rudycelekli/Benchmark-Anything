# BenchmarkAnything

BenchmarkAnything turns an authorized change into a versioned evaluation task. Agents receive instructions and an initial file tree. An evaluator applies the proposed changes and checks the entire final state, including files the agent was supposed to preserve. Witnesses and oracles stay with the evaluator.

**Public alpha · v0.5.0a3.** The package includes development fixtures across repository maintenance, structured data and file workflows. The [acceptance ledger](docs/acceptance.md) tracks the independent evidence required to qualify a scientific benchmark. See the [quality roadmap](docs/quality-roadmap.md) for engineering, research, and adoption milestones.

## Try the offline demo

Install the [PyPI alpha](https://pypi.org/project/benchmark-anything/0.5.0a3/) with Python
3.11 or newer. The [GitHub release](https://github.com/rudycelekli/Benchmark-Anything/releases/tag/v0.5.0a3) also has
the wheel, checksums, and demo video.

```sh
python -m pip install benchmark-anything==0.5.0a3
benchmark-anything demo
benchmark-anything baseline
```

[Watch the 25-second demo](https://github.com/rudycelekli/Benchmark-Anything/releases/download/v0.5.0a3/benchmarkanything-action-order.mp4). The demo verifies three action sequences that reach the same final state. Only the submission
that follows the required order and mutation count passes. Run `benchmark-anything demo --out demo/offline`
to export its synthetic task and evaluator workspace.

## Install and run

With Python 3.11 or newer, from this source tree:

```sh
python -m pip install .
benchmark-anything generate --out demo/suite --seed 42 --per-family 20
benchmark-anything validate demo/suite
benchmark-anything audit demo/suite
benchmark-anything run demo/suite --adapter noop --out runs/noop.json
benchmark-anything report runs/noop.json
benchmark-anything export demo/suite --out demo/public-export
```

This creates 100 synthetic development candidates across five rule families. The no-op baseline should achieve 0/100 on this fixture suite. For the task-specific Python reference agent, use an approved, already-local Python container image pinned by repository digest. The agent reads the public task from stdin and returns one proposal on stdout.

```sh
benchmark-anything run demo/suite --adapter docker \
  --image "python@sha256:$PYTHON_IMAGE_DIGEST" \
  --agent-arg=python --agent-arg=-c --agent-arg="$(cat examples/pilot_agent.py)" \
  --out runs/python-agent.json
benchmark-anything compare runs/noop.json runs/python-agent.json
```

The included agent is specific to the five pilot templates. See the [protocol and operator guide](docs/protocol.md) for image prerequisites, remote provider behavior, checkpoints and holdout custody.

## Benchmark results

[![Local models passed 6/11 and 5/11 synthetic tasks. All 200 evaluator-control verdicts and 22 local-model verdicts replayed.](docs/results-overview.png)](docs/results.md)

The first [public results](docs/results.md) include a 100-task offline sanity baseline and
two local models evaluated on the same 11 public synthetic tasks. The results include
task-level failures and replay receipts.

From the alpha wheel or a current source install, run the offline baseline without a model, Docker, or credentials.

```sh
benchmark-anything baseline
benchmark-anything baseline --out runs/my-baseline
```

The second command saves the workspace, per-attempt evidence, and replay reports in a new directory.

## Keep grading stable in CI

The source candidate includes [offline evaluator regression checks](docs/protocol.md#run-evaluator-regression-checks-in-ci).
Run `benchmark-anything ci-demo` in the source candidate for a six-check rehearsal.
Freeze known-good and known-bad submissions and use the reusable GitHub Action to fail a pull
request if an expected verdict changes.

Teams with an existing workflow and volunteers who want to reproduce results or review
submissions can [join the independent pilot](docs/independent-pilot.md).

## Create your first benchmark

The unreleased source build includes an editable starter catalog. List the available starters,
create one, then compile and audit it. Start with synthetic data and update the provenance
before adapting it to your own inputs.

```sh
python -m pip install .
benchmark-anything starter
benchmark-anything starter artifact --out demo/first-benchmark
benchmark-anything artifact-workflow demo/first-benchmark/scenario.json --out demo/first-benchmark/workspace
benchmark-anything audit demo/first-benchmark/workspace
```

The catalog also includes an exact file workflow and a labeled dataset. Each starter returns
the compile and audit commands as JSON argument lists for scripts and agents.

## Author a task from a workflow or Git

If your workflow already produced before and after files, [capture the selected paths](docs/workflow-authoring.md#capture-a-real-file-workflow)
and compile them into a benchmark.

```sh
benchmark-anything author --fixture examples/workflow-capture.json --out demo/workflow

benchmark-anything author --repository /path/to/authorized-repo \
  --before FIRST_COMMIT --after SECOND_COMMIT --path config.json --json-path config.json \
  --id update-config --family config-change --prompt 'Set the server port to 8443.' \
  --source 'example-configuration-repo' --license MIT \
  --permitted-use 'Approved evaluation use' --known-exposure 'Public repository' \
  --out demo/git
```

Git authoring reads the selected regular UTF-8 blobs at the resolved commits. The task author defines the construct, determines whether the selected files capture all relevant effects, and independently reviews the expected state before promotion.

## SDK and MCP

```python
from pathlib import Path

from benchmark_anything.adapters import NoOp
from benchmark_anything.authoring import generate
from benchmark_anything.bundles import export
from benchmark_anything.reporting import summarize
from benchmark_anything.runner import run

suite, cases = generate(seed=42)
public, private = export(Path("sdk-suite"), suite, cases)
summary = summarize(run(public, private, NoOp()))
print(summary["metrics"])
```

Install the optional MCP extra with `python -m pip install '.[mcp]'`, then launch
`python -m benchmark_anything.mcp demo/public-export` over stdio. The server exposes suite metadata, task IDs and public task inputs. It refuses an export containing protected tasks. See the [agent skill](skills/benchmark-anything/SKILL.md).

## Development

```sh
uv sync --locked --extra dev --extra mcp
uv run --locked --extra dev --extra mcp pytest -q
uv run --locked --extra dev ruff check src tests examples
uv build
```

The source and original fixtures are MIT licensed. Each imported task carries its own source license and permitted use.

## Evaluator evidence

Record candidate submissions privately and regrade them without invoking the agent:

```sh
benchmark-anything run demo/suite --out runs/baseline.json --evidence runs/baseline.sqlite
benchmark-anything replay demo/suite --run runs/baseline.json --evidence runs/baseline.sqlite
benchmark-anything audit-diversity demo/suite --max-pairs 20000
```

The [operator guide](docs/protocol.md) covers frozen suites, independent review, and repeated-run metrics.
The [benchmark validity guide](docs/benchmark-validity.md) explains how to blind reviewers to the
evaluator and measure which valid submissions it rejects or incomplete submissions it accepts.

## Convert a dataset or recorded workflow

```sh
benchmark-anything import-dataset examples/answer-dataset.jsonl \
  --config examples/answer-dataset-config.json --out demo/answer-benchmark
benchmark-anything workflow examples/recorded-workflow.json --out demo/order-triage
benchmark-anything audit demo/answer-benchmark
benchmark-anything audit demo/order-triage
```

To draft workflow instructions with an installed local model, run:

```sh
benchmark-anything draft-workflow examples/recorded-workflow.json \
  --adapter ollama --model "$LOCAL_MODEL" --out runs/workflow-draft.json
```

The model sees the authorized brief, and a reviewer approves or edits the wording before
compilation. Scoring comes from the captured final state. See the [workflow guide](docs/workflow-authoring.md)
and [frontier benchmark census](docs/frontier-benchmark-census.md) for the supported formats and the
test requirements of richer benchmark families.

## Grade simulated actions and artifact reviews

```sh
benchmark-anything state-workflow examples/stateflow-pickup.json --out demo/stateflow
benchmark-anything audit demo/stateflow
benchmark-anything grade-rubric --rubric examples/pickup-rubric.json   --panel examples/pickup-rubric-panel.json --artifact examples/pickup-briefing.txt
```

Stateflow checks the final record store, required action order and mutation counts against a
private oracle. It can detect a duplicate write or an out-of-scope write that was later reversed.
The rubric command aggregates supplied evidence-linked ratings and exposes missing or disputed
criteria. The sample ratings are synthetic. See the [stateful evaluation guide](docs/stateful-runtime-design.md).

## Score deliverables with more than one valid answer

```sh
benchmark-anything artifact-workflow examples/artifact-delivery.json --out demo/delivery
benchmark-anything audit demo/delivery
```

Artifact workflows check text and JSON deliverables for required files, phrases, exact values,
types, missing fields and numeric ranges. Only declared paths may change. See the
[artifact workflow guide](docs/workflow-authoring.md#grade-deliverables-with-multiple-valid-answers).
