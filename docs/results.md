# BenchmarkAnything results

![Local model tasks passed and saved verdicts reproduced](results-overview.png)

The overview figure is generated from the versioned evidence below. Rebuild it with
`uv run --no-project --with matplotlib==3.10.8 python scripts/render_results_overview.py`.

## Offline baseline

The seed-42 synthetic pilot has 100 tasks, with 20 tasks in each of five families.
The no-op adapter submits an empty change map. The reference control receives each task's
private witness to check whether the evaluator accepts its known-good submission.

| Control | Passed | Verdicts reproduced |
| --- | ---: | ---: |
| No-op | 0/100 | 100/100 |
| Private reference | 100/100 | 100/100 |

Both controls completed with zero invalid submissions, timeouts, agent errors, or infrastructure
errors. See the [baseline receipt](evidence/offline-baseline-0.5.0a3.json) for the suite digest,
family counts and outcome denominators.

Run from the [alpha wheel](https://github.com/rudycelekli/Benchmark-Anything/releases/tag/v0.5.0a3) or a current source install with Python 3.11 or newer. The first command uses temporary
storage. The second keeps evidence for an independent replay without calling an agent.

```sh
benchmark-anything baseline
benchmark-anything baseline --out runs/my-baseline
benchmark-anything replay runs/my-baseline/workspace \
  --run runs/my-baseline/reference_control.json \
  --evidence runs/my-baseline/reference_control.sqlite
```

## Public local-model study v1

Two installed Ollama models each attempted the same 11 public synthetic development tasks
once on macOS arm64 with BenchmarkAnything 0.5.0a3. The run used the seed-42 pilot
generator, the [answer examples](../examples/answer-dataset.jsonl), the [numeric example](../examples/numeric-answers.jsonl),
the [pickup stateflow](../examples/stateflow-pickup.json), and the [artifact delivery scenario](../examples/artifact-delivery.json).
Each task had a 30-second time limit, a 4,096-token limit, and a 65,536-byte change budget.
The harness ran tasks serially and recorded each observed outcome.

| Model | Pass@1 | Failed checks | Invalid submissions | Median attempt | Replayed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Qwen2.5-Coder 3B | 6/11 | 5 | 0 | 2.23 s | 11/11 |
| Qwen3 4B Instruct | 5/11 | 4 | 2 | 3.94 s | 11/11 |

Both models passed the numeric answer and artifact delivery. Both failed the pickup
workflow. The coder model violated a scope or state precondition and Qwen3 missed
the required action order. There were no infrastructure errors, agent errors, or timeouts.
The [machine-readable results](evidence/public-format-study-v1.json) contain the suite
and model digests, per-task outcomes, replay counts, and observed latency and token use.

The table measures the two model-and-adapter configurations on this exposed fixture set.
The sample has one attempt per task, authored references, and no independent holdout.
The adapter uses format-specific output schemas for some tasks, and latency includes local
runtime overhead. The sample is too small to establish a model ranking. Monetary cost
was unmeasured.

Reproduce with both GGUF models already installed in your local Ollama daemon.

```sh
python -m pip install .
python scripts/run_public_study.py --out runs/my-study \
  --model qwen2.5-coder:3b --model qwen3:4b-instruct-2507-q4_K_M
benchmark-anything replay runs/my-study/workspace \
  --run runs/my-study/model-1.json --evidence runs/my-study/model-1.sqlite
```

Match the reported model digests before comparing fresh runs. Fresh inference can vary.
Replay checks the exact recorded submissions. The study script retains submissions in the
operator's local evidence directory and writes a shareable outcome summary.
See the [acceptance ledger](acceptance.md) for independent qualification criteria.

## Synthetic evaluator reproduction

An isolated macOS arm64 rerun on Python 3.12.11 reproduced all six verdicts from the
hosted Linux run on Python 3.12.16. Both runs used the same evaluator source commit,
runtime dependency lock, suite digest and manifest digest. The canonical verdict reports
had the same SHA-256. This is a maintainer-run test with a synthetic fixture.
[Machine-readable receipt](evidence/synthetic-regression-reproduction.json) ·
[Hosted Linux run](https://github.com/rudycelekli/Benchmark-Anything/actions/runs/46708993749)

[Compare two regression reports](protocol.md#verify-a-reproduction) records verdict
changes while checking that both reports cover the same frozen inputs.

## TOML grading development check

Two valid and three invalid submissions exercise a
[synthetic packaging change](../examples/artifact-toml.json).
The cases cover the reference, equivalent quoting, a commented-out setting,
a duplicate table, and unrelated metadata drift.

| Check | Correct verdicts | False accepts | False rejects |
| --- | ---: | ---: | ---: |
| Two literal substring rules | 1/5 | 3 | 1 |
| Parsed TOML equality | 5/5 | 0 | 0 |

The assertions are in [the artifact workflow test](../tests/test_artifact_workflow.py).
These authored cases test a specific failure mode. Independent protected-workflow
labels are needed to measure grader validity beyond this fixture.

## Sampling dependence check

In a synthetic test, the auditor counted all 100 rejected proposals from one task.
It withheld the independent-candidate confidence bounds and reported the repeated
groups. Separate tests exercise shared sources, templates and rules across different
tasks. Distinct groups with resolved labels retain the independently declared interval.
[Reproducible contract tests](../tests/test_oracle_study.py)

## JSON layout development check

Both graders accepted the original index for a synthetic archive-and-index task. The probe
then changed the index three ways while preserving its JSON values.

| Grader | Spaced JSON | CRLF layout | Reversed object keys |
| --- | --- | --- | --- |
| Byte-exact equality | Reject | Reject | Reject |
| Parsed JSON equality | Accept | Accept | Accept |

Reproduce with `python scripts/demo_oracle_probe.py --include-key-order`. These three
variants exercise one fixture and measure sensitivity to representation on that fixture.
[Probe and report guide](benchmark-validity.md#check-a-grader-for-sensitivity-to-json-layout)
