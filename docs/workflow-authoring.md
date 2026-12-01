# Workflow authoring and benchmark formats

## Executable formats

| Input | Public task | Evaluator authority | Coverage |
| --- | --- | --- | --- |
| Authorized answer-labeled JSONL | One question and optional answer choices | Private reference JSON with a salted commitment | Multiple choice, exact strings and structural JSON |
| Authorized recorded file workflow | Initial files, allowed writes/deletes and task instructions | Captured final file inventory and contents, plus a derived private witness | UTF-8 text and selected JSON structure |
| Authorized artifact scenario | Inputs, allowed file paths and task instructions | Private acceptance rules, write scope and witness | Multiple valid UTF-8 text and JSON deliverables |
| Authorized Git change | Selected regular UTF-8 blobs and task instructions | Expected final contents from a selected commit | Terminal file state |

The [frontier census](frontier-benchmark-census.md) covers current and historical benchmarks using
these patterns. Recreating a named benchmark requires its own authorized assets, task selection,
harness, scoring rules and independent parity checks. Dedicated evaluators cover exact-decimal numeric tolerances, disconnected tool-state simulations
and aggregation of independent rubric reviews. Desktop and browser interaction, code execution
against private regression tests, and direct image and video scoring require separate runtimes.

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

## Capture a real file workflow

Given before and after directories, record only the paths declared in a capture configuration.
Use `benchmark-anything schema file-capture-config` to inspect its fields. The configuration
states the objective, allowed actions, rights and provenance. Use synthetic or approved files
and keep the capture with the evaluator because it contains the expected final state.

This example runs a local Python command that counts rows in a CSV file.

```sh
mkdir -p demo/csv-capture/before demo/csv-capture/after
printf 'id\n1\n2\n3\n' > demo/csv-capture/before/entries.csv
cp demo/csv-capture/before/entries.csv demo/csv-capture/after/entries.csv
python -c 'import csv,json; from pathlib import Path; p=Path("demo/csv-capture/after"); count=len(list(csv.DictReader((p/"entries.csv").read_text().splitlines()))); (p/"report.json").write_text(json.dumps({"count":count}))'
benchmark-anything capture-files \
  --before demo/csv-capture/before --after demo/csv-capture/after \
  --config examples/file-capture-config.json --out demo/csv-capture/capture.json
benchmark-anything workflow demo/csv-capture/capture.json --out demo/csv-capture/workspace
benchmark-anything audit demo/csv-capture/workspace
```

The capture reads two stable snapshots. It executes no commands and collects no unlisted
files. Select paths relative to the snapshot roots, including unchanged files the agent
must preserve. Creations and deletions are inferred from selected path presence and must
fit the configured permissions. Files are bounded UTF-8 text. The capture preserves
original line endings, refuses selected symlinks, and identifies the initial tree in
provenance without including a raw digest of the reference output in the public task.
Use the existing workflow compiler to verify whether the capture can serve as a task.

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

## Grade deliverables with multiple valid answers

An artifact scenario defines the initial text files, paths the agent may change, acceptance rules
and one valid reference proposal. Compile and audit the included synthetic example.

```sh
benchmark-anything schema artifact-scenario
benchmark-anything artifact-workflow examples/artifact-delivery.json --out demo/delivery
benchmark-anything audit demo/delivery
cat > demo/delivery-proposal.json <<'JSON'
{"changes":{"report.json":"{\"status\":\"ready\",\"sample_count\":4}","handoff.md":"Ready for review. The final delivery is attached."}}
JSON
benchmark-anything verify demo/delivery --task artifact-delivery --proposal demo/delivery-proposal.json
```

Every rule must pass. Files outside the declared writable paths stay untouched. A proposal that
resubmits a protected file with identical bytes still fails the write-scope check. Deletes also
require delete permission.

| Rule | Checks |
| --- | --- |
| `file-present` / `file-absent` | Whether the final tree contains the named path |
| `text-contains` | A literal case-sensitive substring |
| `json-equals` | Exact structural equality at the pointer against the raw JSON in `value_json` |
| `json-type` | The selected JSON value's type. `integer` requires an integer literal |
| `json-range` | Inclusive numeric bounds supplied as decimal strings. Either bound may be omitted |
| `json-absent` | A missing field or out-of-range array index in a valid JSON file |
| `toml-equals` | Exact typed equality with `value_toml` after parsing both documents. The optional pointer selects the same path from each |

JSON pointers use [RFC 6901](https://www.rfc-editor.org/rfc/rfc6901) and start at the file's root.
Use `""` to select the whole document. JSON checks reject duplicate keys and invalid JSON.
The user-facing objective should describe the allowed deliverables and their requirements.
The public task contains inputs and instructions. The private bundle contains the rule definitions
and the reference. Keep restricted sources in the protected split.

Use `toml-equals` when a configuration's meaning matters. To require all parsed settings to
match, omit the pointer or set it to `""`. A pointer can restrict the comparison to a selected
table or value. Comments, equivalent literal formatting and table ordering are ignored.
Array order and value types are preserved. Duplicate keys or tables, non-finite decimals
and documents outside the parser's size and depth limits fail. The rule checks document
content without running a package build or loading the configuration into an application.

```sh
benchmark-anything artifact-workflow examples/artifact-toml.json --out demo/packaging
benchmark-anything audit demo/packaging
```

Compilation runs the reference, no-op, out-of-scope and invalid-path controls. Add independent
examples of good and bad deliverables before depending on a new task's scores. The example's
substring check measures whether the phrase occurs. Assessing the quality of the handoff requires
additional evidence, such as an independently reviewed rubric.
