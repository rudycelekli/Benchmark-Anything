# Benchmark protocol and operator guide

## Contract

A suite declares its construct, population, scope, family counts, split policy, allowed tools, scoring rule, oracle version, provenance, limitations, metric, stopping rule and seed. Each task declares its prompt, domain, family, split, initial UTF-8 files, actions and resource limits. Generate current JSON Schemas with `benchmark-anything schema suite`, `schema task`, `schema run`, `schema review` or `schema release-evidence`. The CLI validates paths, cross-file invariants, group allocations and checksums beyond what JSON Schema captures.

The text-tree adapter protocol sends one JSON task on stdin and expects one JSON object of the form:

```json
{"changes":{"archive/batch.txt":"full text\n","intake/batch.txt":null}}
```

Strings replace whole files and null deletes an existing file when deletion is allowed. The evaluator applies the proposal to a fresh copy of the input map. It checks the final path inventory, byte-equivalent text (UTF-8) and JSON structure on declared JSON paths. JSON ignores whitespace and key order. Array order and integer versus fractional representations are significant. The evaluator rejects duplicate keys, traversal paths, ambiguous case-insensitive paths, conflicting paths and oversized payloads. It does not execute repository files or submitted text.

The private expected state and witness use separate SHA-256 commitments with private salts for authored cases. Synthetic demonstration salts are reproducible and intentionally public. Commitments and checksums detect inconsistencies against known digests. The operator must obtain the authoritative digest through a trusted channel.

## Author, audit and release

1. Obtain rights and select a source. Capture the initial state and required final state. Express behavior in the prompt and list the files that must be preserved.
2. Use the CLI to create a development draft. SDK authors can use `make_case` with a separate witness and private author key, then `suite_for` and `export`. Keep the key secret. Assign group identifiers that describe the actual source, template and rule families.
3. Run the evaluator controls. Audit uses the witness, a JSON formatting variant where applicable, missing changes, wrong content, unexpected output, a no-op and an invalid path. These are constructed probes. Independent candidate labeling and mutant adjudication remain necessary for scientific acceptance.
4. Freeze the suite digest. Collect `Review` records against the exact public task digest. Use independent reviewer identities and retain raw labels, rights records, split-generation records and protected results in controlled storage. The protected runner requires at least one independent review and blocks on any negative review in the attached records. Operators authenticate reviewers and adjudicate their evidence.
5. Build a criterion record using `schema release-evidence`. Record the preregistered mandatory criteria, thresholds, decisions, measurement, reviewer and artifact locator. Run `benchmark-anything decision evidence.json` to aggregate recorded decisions. Missing criteria stay inconclusive. The command trusts the supplied records and cannot independently verify thresholds or identities.

A workspace has `public/` for shareable development and regression tasks, `private/` for evaluator data and reviews, and `operator/` when the complete task inventory includes protected prompts. The SDK and evaluator use both operator and private inputs. A protected-only suite has no public task export. Use `export` to copy only the public projection. Review prompt and provenance fields for disclosure rights before sharing. Do not copy the whole workspace into an agent directory.

An evaluator can score a proposal from an external producer with `benchmark-anything verify
WORKSPACE --task TASK_ID --proposal PROPOSAL.json`. The command is an operator interface. Its
workspace contains the private contract, and even a pass/fail result can reveal information about a
protected task through repeated queries.

## Runners

- **No-op** submits an empty change set.
- **Docker** accepts an already-local digest-pinned image on a local Unix Docker engine. It starts a fresh non-root container without host mounts, network access, elevated capabilities or inherited host secrets. The root filesystem is read-only. It enforces PID, CPU, memory, wall-time and output limits. Use an approved image and dedicated executor for adversarial content. Kernel/runtime isolation and protection against escapes require separate qualification.
- **OpenAI** uses Chat Completions JSON mode for compatible model IDs. **Anthropic** uses Messages with a JSON output instruction. The CLI requires `--authorize-provider`, an explicit model and its credential environment variable. The SDK constructors give programmatic access and callers authorize disclosures before calling them. Only task fields cross the boundary. Provider service limits, retention and billing follow the selected account configuration. [OpenAI API](https://developers.openai.com/api/reference/resources/chat), [Anthropic API](https://platform.claude.com/docs/en/api/messages/create).

The runner saves atomic checkpoint records under a file lock. Repeating the same command skips recorded tasks. Use a new output file for a new attempt or to rerun an infrastructure failure. A controller killed after an adapter call but before its result checkpoint may repeat that call on restart. Use pinned inputs, credentials and configuration under a dedicated evaluator identity. Checkpoint files are operator-controlled evidence and are not signed by the runtime.

`validate` and `audit` exit 1 for failing controls. Contract/configuration, missing files and command errors exit 2. A completed `run` exits 0 and emits structured outcomes even when tasks fail. `report` emits JSON or Markdown. `compare` requires a compatible protocol and matching complete task sets, reports pass@1 and explicit infrastructure exclusions, and computes paired family-cluster uncertainty when the data supports it. It leaves an interval unavailable for incomplete or degenerate samples.

## Scope of the first release

The current verifier handles terminal text-state equivalence. The package has no command-running repository oracle, binary filesystem mode, arbitrary external evaluator plugin or automatic near-duplicate adjudication. The development generator creates parameterized candidates. Protected suites require independent design, rights review, leakage checks and an evidence-based promotion decision.

## Freeze a multi-source suite

Use `compose` with one or more authored workspaces, an explicit suite contract and an optional
complete task-ID-to-split map. The suite's declared family counts must match the composed tasks.
A source, template or rule group may occupy only one split. The public pilot stays in development. Protected tasks cannot move to a shareable split. Git authoring defaults to a group derived from the declared source identity. Use one canonical group across repository aliases.
Reviews remain attached only to task digests that survive composition unchanged. Reviewers should
label the frozen task version. Use `attach-reviews WORKSPACE --reviews REVIEWS.json --out NEW_WORKSPACE`
to preserve the earlier workspace and add records. The review file is a list of objects conforming
to `schema review`.

```sh
benchmark-anything compose --workspace repo-a --workspace workflow-b \
  --suite contract.json --assignments splits.json --out frozen
benchmark-anything attach-reviews frozen --reviews reviews.json --out reviewed
```

`audit-diversity` reports domain, family, split and split-pair coverage. Its deterministic lexical
and structural screen suggests candidates for independent adjudication. The evaluator can tune the
threshold and bound the screened pair and emitted finding counts. The report records unexamined
pairs and omitted findings alongside exact input reuse. Treat the report as operator-only.

## Audit a reviewer-labeled oracle panel

Create the candidate panel from `schema candidate-panel`. Bind each record to the complete suite,
public task and complete case digests. Preserve the labels, rationale and review protocol. Label
candidate behavior before inspecting the oracle verdict, and retain evaluator and candidate author
identities separately. `audit-oracle WORKSPACE --panel PANEL.json` reports false acceptance and
rejection, critical misses, conclusive coverage and mutation results by role. Curated controls
remain descriptive. The sampled-candidate section reports two-sided Wilson intervals and a one-sided exact false-acceptance upper bound for declared independent candidate sampling. An actual
independent operator verifies identities, sampling and promotion.

## Keep private submissions and replay them

The optional `run --evidence FILE.sqlite` creates a private, protocol-bound attempt ledger. It
records each completed dispatch before generating its JSON checkpoint verdict. If that checkpoint
write is interrupted, the next invocation can regrade the stored submission. A failure before the
ledger commit can still repeat a dispatch. Continue using the same two output paths and arguments.
A checkpoint created without a ledger cannot retroactively acquire the original submissions.

`replay WORKSPACE --run RUN.json --evidence FILE.sqlite` regrades the completed split and records
matches or mismatches without invoking an adapter. Store the database and run separately from the
public export. Both may contain private information. The operator controls custody and trusted
digests. SQLite checksums detect inconsistency; they do not authenticate a malicious writer.

For repeated trials, start fresh outputs and set distinct `--replicate` values under the same
suite, budget and adapter configuration. `pass-at-k -k 2 RUN1.json RUN2.json` calculates the
task-level combinatorial estimator with infrastructure outcomes counted separately. Track provider
revision and sampling independence in the study protocol. Repeats increase attempt counts while
task counts stay fixed.

## Run evaluator regression checks in CI

Use a private evaluator workspace and a manifest of known verdicts. A manifest fixes the
suite digest and the submitted changes and expected verdict for each check. Author those
expectations separately from the evaluator under test. The command checks them without
running a model or reading a provider credential.

```sh
benchmark-anything schema evaluator-regression-plan
benchmark-anything ci-demo --out demo/evaluator-ci
benchmark-anything freeze-regression demo/evaluator-ci/workspace \
  --plan demo/evaluator-ci/plan.json --out demo/evaluator-ci/frozen.json
benchmark-anything check-regression demo/evaluator-ci/workspace \
  --manifest demo/evaluator-ci/frozen.json
```

The plan contains explicit expected verdicts. The freeze command binds them to the current
suite digest and checks them before writing a new manifest. A disagreement prints a report
and leaves the destination empty. Use the resulting manifest and workspace together in CI.

Run `benchmark-anything ci-demo` by itself for a temporary rehearsal. Passing `--out`
keeps the workspace, plan, frozen manifest and report. Use a new report filename when
running the GitHub Action against that directory.

The synthetic example includes correct actions, equivalent JSON layout, reversed order,
a duplicate write, an empty proposal, and a malformed action document. Keep submitted
proposals and the evaluator workspace private when using restricted cases. The report includes
proposal digests and verdicts, so it also belongs with the evaluator for protected tasks.

The check emits JSON with expected and actual verdicts. Exit `0` means every check matched.
Exit `1` means at least one verdict drifted. Exit `2` covers invalid inputs, including a
manifest bound to another suite. Point the command at the same frozen workspace in each
CI run to test software changes against the same scoring policy. To compare two intentionally
different scoring policies on the same labeled submissions, use `compare-oracles`.

### Review a manifest revision

Compare two frozen manifests before adopting a revision in CI. The comparison lists
added and removed check IDs, changes to task IDs, expected verdicts and proposal
digests, and whether the suite binding changed. A row reorder changes the manifest
digest but leaves the check inventory unchanged. A renamed check appears as a removal
and an addition.

```sh
benchmark-anything compare-regression-manifests frozen.json candidate.json > changes.json
benchmark-anything compare-regression-manifests frozen.json candidate.json --fail-on-change
```

The command reads only the manifests and emits digests and check metadata.
`--fail-on-change` returns `1` when the suite binding or a check changes. Invalid
inputs return `2`. Keep reports with the evaluator when check IDs or expectations
are sensitive.

### Use the GitHub Action

For a first run without supplying any files, copy the
[onboarding rehearsal](../.github/workflows/evaluator-onboarding.yml) into your repository's
`.github/workflows/` directory and run **Evaluator onboarding rehearsal** from the Actions tab.
It fetches a pinned synthetic fixture author, calls the pinned Action, and checks that a
deliberately incorrect expectation fails. The run publishes synthetic verdict reports and
runner time from Python setup to the first verified Action result. Queue time and human setup
are outside that measurement.

### Run your own checks

Copy this workflow to `.github/workflows/evaluator-regression.yml` in a repository
authorized to store or retrieve your evaluator files. Prepare the workspace and manifest
with the commands above and place them at the paths below. For a private fixture stored
outside Git, add a step to provision it before the regression check.

```yaml
name: Evaluator regression
on: workflow_dispatch
permissions:
  contents: read
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262
        with:
          persist-credentials: false
      - uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065
        with:
          python-version: '3.12'
      - name: Check evaluator verdicts
        uses: rudycelekli/Benchmark-Anything@2fca1bbfd159b91943bd82cc57d0aa91664b4cb5
        with:
          workspace: evaluator/workspace
          manifest: evaluator/regression.json
          report-path: evaluator/report.json
```

Run **Evaluator regression** from the Actions tab after adding the workflow to your
default branch. The run log reports the matched count. Change one expected verdict
in a disposable copy of the manifest and run the check against that copy to verify
that your workflow fails on a grader disagreement. When the check is ready to enforce,
run it on the events your team uses for trusted evaluator changes.

Pin the action to a verified commit for production workflows. It builds and installs the
package from that revision in an isolated Python environment with hash-checked build and
runtime dependencies. Set `wheel-path` to a trusted local wheel to test a candidate distribution
against the same locked runtime dependencies. With an Action revision that supports it,
set `wheel-sha256` to the digest from your approved artifact record. The Action hashes a
private copy before installation and rejects mismatches. A wheel-based verdict run
exposes the measured hash as `tested-wheel-sha256`. The Action stops before grading if
the wheel's dependency requirements conflict with the lock. It writes the report before failing
on a verdict mismatch. Outputs include checked and matched counts, the pass flag, and the
runtime dependency lock digest. Keep reports with protected task IDs in authorized storage.

### Guard an approved manifest in CI

On an Action revision that supports the manifest guard, provide a `baseline-manifest`
from an approved revision or an access-controlled artifact. Keep it independent of
the candidate revision so that a proposed change cannot update both inputs.
Add these inputs to the Action's `with` block alongside the candidate `manifest`.

```yaml
baseline-manifest: evaluator/approved/frozen.json
manifest-diff-path: evaluator/manifest-diff.json
```

The Action writes the manifest diff to a new file and stops before grading if a
check or suite binding changed. A row reorder alone passes. When the comparison
passes, grading uses the same candidate snapshot and writes its normal verdict
report. Omitting `baseline-manifest` runs the regular verdict check.

The [package workflow](../.github/workflows/ci.yml) uses this action on its clean wheels,
compares source and wheel verdicts, and verifies that a deliberately changed verdict fails
the action and retains the report.

### Verify a reproduction

Provide the frozen fixture through an approved channel to a second operator. Record the
package or Action commit, dependency lock digest, Python version and OS for each run.
Compare the two JSON reports once the operator has run the same manifest independently.

```sh
benchmark-anything compare-regression-reports baseline.json reproduction.json \
  --manifest frozen.json > parity.json
```

Exit `0` means every actual verdict matched, including any repeated failure to meet an
expectation. Exit `1` means a verdict changed. Exit `2` means malformed evidence or different
frozen inputs. With `--manifest`, the command checks the supplied manifest digest and
verifies that every frozen check appears in both reports with its original task, proposal
digest, and expected verdict. The receipt then includes `manifest_verified: true`.
Without the manifest, the command compares the check inventory claimed in the reports.
Both modes record report digests and package versions. Operator identity, environment
provenance and disclosure approval come from the study record.
