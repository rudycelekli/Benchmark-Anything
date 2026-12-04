# Benchmark validity and independent review

BenchmarkAnything aims to make a score traceable to a frozen task, a recorded submission and an
evaluator whose decisions can be checked against human labels. A benchmark measures a defined
population and operating protocol. Establishing a market-leading claim would require an agreed
comparison protocol, representative workflows and independent evidence.

## Findings from primary research

| Practice | What the evidence supports | Application here |
| --- | --- | --- |
| Audit the evaluator | OpenAI's 2026 audit of SWE-Bench Pro found both narrow tests that rejected valid implementations and low-coverage tests that accepted incomplete ones. Its automated pipeline and human annotation campaign identified 27.4% and 34.1% of the 731 public tasks, respectively. [Audit](https://openai.com/index/separating-signal-from-noise-coding-evaluations/) | Freeze candidate proposals, collect outcome labels before revealing the oracle, and measure false accepts and false rejects. |
| Constrain exposure | The SWE-Bench Pro Verified authors identify gold-solution and evaluator leakage as sources of inflated results. [Paper](https://arxiv.org/abs/2609.08149) | Bind scores to exact task versions and separate public examples from protected evaluations. Record known exposure. Treat generated examples as development evidence. |
| Measure repeatability | τ-bench measures all-success reliability across repeated trials in simulated user and tool interactions. [Paper](https://arxiv.org/abs/2406.12045) | Use the existing `pass-at-k` report to distinguish any-success from all-success. The current stateflow runner replays submitted action sequences offline. |
| Match protocols and report tradeoffs | HELM advocates standardizing scenarios and measuring multiple dimensions to make tradeoffs visible. [Paper](https://arxiv.org/abs/2211.09110) | Match task IDs, budgets and harness configuration before drawing a comparison. Record pass rates, observed latency, tokens and measured cost separately. |
| Measure human effort | METR uses human completion times as a task-length anchor and quantifies uncertainty over task families, tasks and attempts. [Methodology](https://metr.org/blog/2025-03-19-measuring-ai-ability-to-complete-long-tasks/) | Collect real human timing and review effort before attempting any task-horizon or cost-saving claim. |
| Retain attempts for review | Inspect supports rescoring saved evaluation logs. [Scoring workflow](https://inspect.aisi.org.uk/scoring.html) | Replay exact recorded attempts from the private ledger. Use separate labels to assess whether the re-derived decision is correct. |

## Blind the first review

Keep a private review plan describing the suite, candidate change maps, sampling, candidate
authors, and any control or mutant designations. Generate a fresh hexadecimal key for each plan
with `python -c "import secrets; print(secrets.token_hex(32))"`. Store it only in the plan.

```sh
benchmark-anything schema blind-review-plan
benchmark-anything schema blind-review-labels
benchmark-anything oracle-review-packet WORKSPACE --plan PLAN.json > PACKET.json
benchmark-anything oracle-review-page PACKET.json --out REVIEW.html
benchmark-anything oracle-validate-ballot PACKET.json --ballot LABELS.json > RECEIPT.json
benchmark-anything audit-blind-review WORKSPACE --plan PLAN.json \
  --labels LABELS.json > AUDIT.json
```

Give an authorized reviewer the packet or the generated HTML page. The HTML runs offline in a
browser and requires neither a Python installation nor access to the evaluator workspace. It shows
a line diff for eligible edits, with the complete original and proposed text available. Large or
expensive comparisons fall back to the full text.

Use **Save draft** before closing the page during a review. Store the file with your private
review materials. When resuming, open the same page and choose **Open draft**. The page checks the
packet and adjudication projection before restoring entries. Send the completed ballot or
resolution from **Download ballot** or **Download resolution**. Drafts contain unfinished work
and use a separate format from the final review records.

Validate each completed ballot as it arrives. The intake command needs only the original
blinded packet and the returned ballot. It checks the packet digest, record format and
exact candidate coverage, then emits a receipt with digests, record type and candidate count.
Reviewer authentication, independence checks and grading remain part of the audit workflow.

Reviewers see each task's prompt, inputs, environment, limits and allowed actions, plus proposed
changes. They return the packet digest, their identity,
and a `valid`, `invalid`, or `abstain` label and rationale for every opaque proposal ID. The
packet omits oracle and reference metadata, private case IDs, reviewer identities, control
designations and scorer outcomes. Task input and proposal content can still identify a source or
contain private data. Review the packet before disclosing either artifact. A reference used as a
positive control is visible as an unlabeled proposal.

The evaluator regenerates the packet and checks its digest and full candidate coverage. The
commitment binds private plan metadata and selected cases. A changed proposal, control
designation or sampling plan requires a new review. The audit checks declared reviewer
independence against candidate, oracle and witness authors. The operator authenticates reviewers.
If a review contradicts a control's declared polarity, the audit preserves that disagreement
and treats the control as an abstention until it can be adjudicated.

## Run a two-reviewer panel

Send the same packet to both reviewers separately. Each reviewer returns a complete
`blind-review-labels` ballot. The audit checks both packet digests and compares declared
identities with the candidate, witness and oracle authors. Store the original ballots
with the plan and protect all review files.

```sh
benchmark-anything audit-blind-panel WORKSPACE --plan PLAN.json \
  --labels FIRST.json SECOND.json > PRELIMINARY.json
benchmark-anything oracle-adjudication-packet WORKSPACE --plan PLAN.json \
  --labels FIRST.json SECOND.json > DISPUTES.json
benchmark-anything oracle-review-page DISPUTES.json --out RESOLVE.html
benchmark-anything schema blind-review-adjudication
benchmark-anything oracle-validate-ballot DISPUTES.json --ballot RESOLUTION.json > RESOLUTION-RECEIPT.json
benchmark-anything audit-blind-panel WORKSPACE --plan PLAN.json \
  --labels FIRST.json SECOND.json --adjudication RESOLUTION.json > FINAL.json
```

The preliminary report counts disagreements and abstentions and stays private. Share
`RESOLVE.html` or `DISPUTES.json` with the independent adjudicator. The projection creates an anonymous packet
only for unresolved proposals and the task inputs needed to decide them. It runs no grading
and omits declared identities, control flags, witness references and evaluator outcomes.
Review free-text inputs, proposals and rationales for identifying details before sharing.
An empty packet means there are no disagreements or abstentions to adjudicate. The page
checks the adjudication projection digest when it is generated, shows the two original
decisions and rationales, and exports a resolution bound to the original packet and ballots.
Regenerate older dispute packets with the current CLI to include the projection digest.

The resolution refers to the packet and ballot digests listed in `DISPUTES.json`. It covers
exactly the candidates that disagreed or had an abstention. A resolution can still record an abstention. It cannot
overwrite a conclusive agreement. A control whose reviewed label contradicts the planned
polarity is separately flagged and excluded from conclusive scoring.

The final report keeps both original labels and rationales alongside the resolution. It
reports raw agreement and Cohen's kappa for conclusive paired ratings before adjudication.
The label matrix includes abstentions. Kappa is unavailable when the paired labels provide
no variation to estimate agreement beyond chance. The report withholds confidence bounds on
evaluator error while any candidate label remains unresolved. Authenticate the identities and
document real-world independence and sample design in the study record.

### Check the sampling frame

Before sending a review packet, run the preflight from the operator workspace. It inspects
the exact packet and reports aggregate group counts without running the grader or reading
any ballots.

```sh
benchmark-anything oracle-sampling-preflight WORKSPACE --plan PLAN.json > SAMPLING.json
```

Exit `0` covers a curated plan or an independent-candidate plan that passes the group screen.
Exit `1` flags an independent-candidate declaration with known overlap or an empty candidate
sample. Exit `2` covers invalid inputs. Match the report's packet digest to the packet sent for
review, and retain it with the study record.

The audit lists how many sampled candidates share a task, source, template or rule group.
The row-level Wilson intervals and the one-sided exact false-acceptance bound require a
nonempty sample declared as independent, conclusive sample labels and no repeated groups
in any of those dimensions. Authored controls and mutants stay outside this denominator.
When the screen finds overlap, it keeps observed verdict counts and rates and records why
the intervals were withheld. Distinct groups pass this screen. The study record still needs
to substantiate independent sampling. Clustered designs need an analysis registered for
their sampling unit.

## Reproduce a scoring gap

From a source checkout with the package installed, try the reviewer handoff on a synthetic packet.
Open `review.html` locally and download a practice ballot.

```sh
python scripts/demo_blind_review.py --packet > review-packet.json
benchmark-anything oracle-review-page review-packet.json --out review.html
python scripts/demo_blind_review.py --disputes > disputes.json
benchmark-anything oracle-review-page disputes.json --out resolve.html
```

To rehearse intake without entering labels in the browser, generate the synthetic records.

```sh
python scripts/demo_blind_review.py --ballot > practice-ballot.json
benchmark-anything oracle-validate-ballot review-packet.json --ballot practice-ballot.json
python scripts/demo_blind_review.py --resolution > practice-resolution.json
benchmark-anything oracle-validate-ballot disputes.json --ballot practice-resolution.json
```

To see how the grader and the synthetic fixture labels disagree, run:

```sh
python scripts/demo_blind_review.py
python scripts/demo_blind_review.py --panel
```

The script checks three hand-authored submissions for the public artifact scenario. A complete
handoff passed and an out-of-range sample count failed. A submission containing only the required
phrase passed even though the prompt also asks for a brief handoff. That disagreement is a **false
accept** under the synthetic label. The example rule set checks for a literal phrase and cannot
establish whether the handoff conveys the required information. The three labels are test fixtures.
They support a regression claim about the audit path and a concrete coverage finding, with no
population error-rate estimate. The panel variant adds a synthetic second reviewer who
disagrees on the phrase-only submission. The preliminary report abstains on that case.
An independent fixture adjudication resolves it as incomplete, exposing the false accept
while preserving the original disagreement.

## Compare scoring revisions on the same submissions

Bind the panel to the baseline workspace. Compile the challenger with the same instructions,
input files, action permissions, budgets and public task metadata. The comparison permits
different oracle and witness commitments and rejects changes to the rest of each compared task.
This measures changes in grading policy within the same runtime.

```sh
benchmark-anything compare-oracles BASELINE CHALLENGER --plan PLAN.json \
  --labels FIRST.json SECOND.json --adjudication RESOLUTION.json
python scripts/demo_blind_review.py --compare
```

Both configurations grade the same submissions against the same resolved labels. The report
records fixes, regressions, errors that persist, and pairs that both grade correctly. Unresolved
labels remain unscored on both sides. Treat the paired counts as descriptive and keep protected
reports private.

The synthetic demo adds a reference-specific phrase requirement to an artifact checker. It
rejects a previously accepted incomplete handoff but also rejects a valid alternative wording.
Both graders make one error on the three submissions. The paired report reveals the tradeoff
that the aggregate count hides.

## Compare with an external grader

Run the external grader separately on the same submissions in the frozen review packet.
Use the artifact and runtime rules agreed for the study. Provide any private scorer material
through the external grader's own authorized custody path. Match candidate IDs exactly and
record the evaluator name, version and configuration digest. Use `error` for grader or
infrastructure failures and `fail` for a completed rejection.

```sh
benchmark-anything schema external-oracle-verdicts
benchmark-anything compare-external-oracle WORKSPACE --plan PLAN.json \
  --labels FIRST.json SECOND.json --adjudication RESOLUTION.json \
  --verdicts EXTERNAL_VERDICTS.json
uv run --with jsonschema==4.23.0 python scripts/demo_blind_review.py --external
```

The import requires the exact packet digest and every candidate ID. Both graders' accuracy
counts use only conclusive candidates scored by both. The report retains external errors,
abstentions and individual transitions so a missing score cannot pass as a rejection.
The operator attests how external verdicts were produced and retains the replay or logs.
The import verifies correspondence to the packet. It cannot reproduce an external run.

The example runs an independent JSON Schema rule on three synthetic artifacts. Its extra
text requirement rejects the phrase-only submission that the native fixture accepts. It
preserves the valid alternative and rejects the bad numeric range as before. This is an
integration rehearsal on a curated panel. The example does not establish comparative accuracy
on real workflows.

## Freeze promotion criteria before scoring

Create a registration before collecting reviewer labels or inspecting a score. The command
binds the baseline, challenger, review packet, package version and thresholds. It never
grades a submission. Save the printed SHA-256 in the study record independently of the
registration file. The digest identifies the frozen content. A dated study record or
external timestamp establishes when it was registered.

New registrations also bind the evaluator package's Python and HTML files by content.
A different build with the same package version is rejected before scoring when those
files differ. Record and verify the exact wheel checksum, dependency lock and interpreter
environment in the study record. With both digests from that record, verify the wheel
before installing it, with only the wheel and registration on hand. The command checks
the wheel bytes and package metadata, and for v2 it also checks the registered Python
and HTML inventory. A v1 receipt has a null code digest because those registrations
recorded only the version. Use the original wheel digest for either version.

```sh
benchmark-anything schema oracle-comparison-criteria
benchmark-anything schema oracle-comparison-registration
benchmark-anything register-oracle-comparison BASELINE CHALLENGER --plan PLAN.json \
  --criteria CRITERIA.json > REGISTRATION.json
benchmark-anything oracle-verify-wheel EVALUATOR.whl \
  --wheel-sha256 "$FROZEN_WHEEL_SHA256" --registration REGISTRATION.json \
  --registration-sha256 "$FROZEN_REGISTRATION_SHA256" > WHEEL-RECEIPT.json
benchmark-anything compare-oracles BASELINE CHALLENGER --plan PLAN.json \
  --labels FIRST.json SECOND.json --adjudication RESOLUTION.json \
  --registration REGISTRATION.json --registration-sha256 "$FROZEN_REGISTRATION_SHA256"
python scripts/demo_blind_review.py --gate
```

An empty JSON object for criteria uses the conservative defaults. The panel must contain at
least one valid and one invalid scored pair and at least one fixed error. Regressions, remaining
false accepts, and remaining false rejects must be zero. The thresholds can be set in the
criteria file. A critical false accept always rejects the candidate. Missing coverage or
unresolved labels keep a passing candidate inconclusive. A known violation of a maximum
still rejects it. Registered comparisons return a nonzero exit code for rejection or
inconclusive evidence and print the full report in either case.

These are operational decisions about the fixed panel. A preregistered scientific study
also pins the exact software artifact and sampling design and justifies its coverage and
uncertainty targets.

## Check a grader for sensitivity to JSON layout

A labeled panel can reveal false accepts and false rejects. A layout probe tests a narrower
property automatically. Given a submitted proposal, it changes whitespace between JSON tokens
one file at a time. It preserves key order, array order, string escapes, and numeric spelling,
including exact decimal digits. It runs without generating another model answer.

```sh
benchmark-anything probe-json-layout WORKSPACE --task TASK_ID \
  --proposal PROPOSAL.json --json-path report.json --fail-on-flip
python scripts/demo_oracle_probe.py
```

Select written JSON files explicitly. Repeat `--json-path` to cover more than one file.
The report binds the task and proposals by digest, gives the original and variant verdicts,
and records variants skipped under the task's output budget. Skips make coverage partial.
`--fail-on-flip` exits nonzero when a variant crosses the acceptance boundary.

Add `--include-key-order` to reverse member order in each JSON object, including objects
inside arrays. This variant preserves array element order, original string and number
spellings, and separator whitespace. Inputs with duplicate decoded keys are rejected.
Objects with fewer than two members create no change on their own. Reports with this
option use `json-layout-probe/v2`.

The demo compares two scorers on the same archive-and-index task and proposal. The
byte-exact scorer rejected both whitespace variants. The structural scorer accepted both.
The task asks for a JSON object and specifies bytes only for the archived text file. This
makes a layout flip actionable. A task whose visible requirements specify a canonical byte
format can legitimately produce flips. The probe is a diagnostic over these transformations
and provides no population error estimate.

Run `python scripts/demo_oracle_probe.py --include-key-order` for a two-key index.
The byte-exact grader rejected the reordered index and both whitespace variants.
The structural grader accepted all three. Both accepted the original submission.

## Next qualification gate

On a protected suite of authorized workflows, freeze candidate-generation and sampling plans
before scoring. Include multiple valid solutions, plausible incomplete answers and failures that
look correct from final state alone. Use at least two independent reviewers on the overlap set
and preserve disagreements and adjudication. Report error counts with denominators and document
every critical false accept.

Compare BenchmarkAnything with a matched baseline on the same workflows. Measure false
acceptance, false rejection, engineer time to author and validate a task, and cost per accepted
task. Reproduce the study independently before making a superiority claim. The project’s
existing [acceptance ledger](acceptance.md) defines scientific release thresholds.
