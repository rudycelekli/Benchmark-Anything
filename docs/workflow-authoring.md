# Workflow authoring and benchmark formats

## Executable formats

| Input | Public task | Evaluator authority | Coverage |
| --- | --- | --- | --- |
| Authorized answer-labeled JSONL | One question and optional answer choices | Private reference JSON with a salted commitment | Multiple choice, exact strings and structural JSON |
| Authorized recorded file workflow | Initial files, allowed writes/deletes and task instructions | Captured final file inventory and contents, plus a derived private witness | UTF-8 text and selected JSON structure |
| Authorized Git change | Selected regular UTF-8 blobs and task instructions | Expected final contents from a selected commit | Terminal file state |

The [frontier census](frontier-benchmark-census.md) covers current and historical benchmarks using
these patterns. Recreating a named benchmark requires its own authorized assets, task selection,
harness, scoring rules and independent parity checks. Desktop and browser interaction, connected-app
simulation, code execution against private regression tests, image and video inputs, numerical
tolerances and rubric-based grading need dedicated runtimes or evaluators.

## Import answer-labeled datasets

Use `schema dataset-config` and `schema dataset-row` to inspect the contracts. Supply one UTF-8
JSON object per line and a separate configuration file with provenance, reference author, source
rights and export approval. The row kind is `multiple-choice`, `exact-string` or
`structured-json`. Choice rows identify options by ID. String rows preserve case and whitespace.
Structured JSON ignores formatting and object key order. Arrays are ordered, and
integer and decimal representations remain distinct.

```sh
benchmark-anything import-dataset examples/answer-dataset.jsonl \
  --config examples/answer-dataset-config.json --out demo/answers
benchmark-anything audit demo/answers
```

The `json-answer/v1` task provides `question.json` and expects `answer.json` with a single
`answer` field. The runner grades it with the same private text-tree evaluator. Ollama can submit
that answer through its native structured-output interface. Other adapters can use the normal
file-change protocol. The exported task excludes reference rows and their raw hashes. Keep
restricted sources in the protected split and use independent review before launching that split.

## Record and compile a workflow

A capture records explicit source rights, export policy, source provenance, allowed actions,
and an ordered list of complete file snapshots. Mark the first snapshot initial, the last final,
and any snapshots between as intermediate. Snapshot IDs are stable within the capture.
The compiler checks every observed transition against declared actions and validates the final
state with the private witness. A decisive change must be visible in the captured final state.
Intermediate observations establish provenance but do not impose a required action order.
Concurrent browser actions and side effects outside the observed file tree are outside this evaluator.

```sh
benchmark-anything schema workflow-capture
benchmark-anything workflow examples/recorded-workflow.json --out demo/orders
```

An authorized restricted workflow can be compiled directly into a protected workspace.
The AI authoring lane accepts export-approved development captures only. Ensure the title,
objective, initial path names and observation IDs are fit for the selected authoring adapter.
The model receives these fields and the permitted action names. Snapshot contents, intermediate
summaries, final path listings, private references and evaluator outputs stay with the operator.

## Ask a model to draft instructions

```sh
benchmark-anything draft-workflow examples/recorded-workflow.json \
  --adapter ollama --model "$LOCAL_MODEL" --out runs/draft.json
benchmark-anything schema workflow-review
```

Ollama uses the loopback server at `127.0.0.1:11434`, an installed local GGUF model and
native structured output. The recorded adapter ID includes the model digest reported by the
server. Run an approved local daemon and keep its model pinned during a study. Docker can use the
normal proposal protocol. OpenAI and Anthropic are opt-in with `--authorize-provider` and the
corresponding API credential. The default `operator` draft carries the captured objective through
without a model call. [Ollama chat API](https://docs.ollama.com/api/chat)

The draft reports a candidate prompt, cited observation IDs and open questions. It never sets
permissions, resource limits, oracle logic, license, or rights labels. The CLI prints the draft
digest. A review record must bind to that digest before compilation:

```json
{
  "draft_sha256": "replace with the printed 64-character digest",
  "reviewer": "operator-identity",
  "decision": "approve",
  "rationale": "Checked scope and expected outcomes against the original capture.",
  "final_prompt": "Provide the reviewed final wording here if the draft has open questions."
}
```

```sh
benchmark-anything review-draft examples/recorded-workflow.json \
  --draft runs/draft.json --review runs/review.json --out demo/reviewed-orders
benchmark-anything audit demo/reviewed-orders
```

Keep the source capture, draft and review together in private evidence storage. Compilation refuses
a stale capture, a mismatched review, unsupported proposal fields or evidence IDs, and unresolved
questions without reviewed final wording. This review approves wording for a development task.
It is distinct from independent acceptance of the benchmark's construct, witness or oracle.

## Qualify a benchmark

Use controls and independent candidate labels before interpreting scores. Define error exclusions,
model/harness identity, exact input and held-out allocations, allowed resources and stopping rules.
For repeated tests, `pass-at-k` reports both any-success across k attempts and the all-success
consistency estimator. When exactly k scored attempts are available, the latter measures whether
all k succeeded. Match the comparison protocol before interpreting a difference.

## Grade numeric results at declared JSON pointers

Use a `numeric-json` row when the scoring policy permits rounding or another measurable
error on specific numeric fields. Keep the authoritative answer as JSON text in
`reference_json` so importing the row preserves every digit. Use decimal strings for the
tolerance values.

```sh
benchmark-anything import-dataset examples/numeric-answers.jsonl \
  --config examples/answer-dataset-config.json --out demo/numeric
benchmark-anything audit demo/numeric
```

The row's pointers are relative to the value of `answer`. Use `""` for the answer itself,
`/mean_mm` for a field, or `/readings/0` for an array element. Use the escaping defined by
[RFC 6901](https://www.rfc-editor.org/rfc/rfc6901).

A numeric value passes when its absolute error is at most the larger of the absolute
tolerance and the relative tolerance multiplied by the magnitude of the reference value.
For example, relative tolerance `"0.01"` is one percent. At a zero reference, the absolute
threshold controls. Every named path must point to a numeric reference value, and all
thresholds must be nonnegative. Relative tolerance is capped at one.

The evaluator compares exact decimal values at those paths. Units, unlisted fields,
object keys, array order, file inventory and input preservation still follow their
declared exact checks. Boolean and string values cannot substitute for a number.
Reference values stay private. The prompt exposes the applicable tolerance rules.
Set tolerances from the underlying measurement resolution or accepted domain error
before comparing systems.

SDK authors can also use `make_case(..., tolerances={"report.json": [NumericToleranceRule(...)]})`
with `report.json` in `json_paths`. The SDK rule points into the whole file.
