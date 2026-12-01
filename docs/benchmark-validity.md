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
benchmark-anything audit-blind-review WORKSPACE --plan PLAN.json \
  --labels LABELS.json > AUDIT.json
```

Give an authorized reviewer the packet. They see each task's prompt, inputs, environment, limits
and allowed actions, plus the proposed file changes. They return the packet digest, their identity,
and a `valid`, `invalid`, or `abstain` label and rationale for every opaque proposal ID. The
packet omits oracle and reference metadata, private case IDs, reviewer identities, control
designations and scorer outcomes. Task input and proposal content can still identify a source or
contain private data. Review the packet before disclosure. For example, a reference used as a
positive control is visible as an unlabeled proposal.

The evaluator regenerates the packet and checks its digest and full candidate coverage. The
commitment binds private plan metadata and selected cases. A changed proposal, control
designation or sampling plan requires a new review. The audit checks declared reviewer
independence against candidate, oracle and witness authors. The operator authenticates reviewers.
If a review contradicts a control's declared polarity, the audit preserves that disagreement
and treats the control as an abstention until it can be adjudicated.

## Reproduce a scoring gap

```sh
python scripts/demo_blind_review.py
```

The script checks three hand-authored submissions for the public artifact scenario. A complete
handoff passed and an out-of-range sample count failed. A submission containing only the required
phrase passed even though the prompt also asks for a brief handoff. That disagreement is a **false
accept** under the synthetic label. The example rule set checks for a literal phrase and cannot
establish whether the handoff conveys the required information. The three labels are test fixtures.
They support a regression claim about the audit path and a concrete coverage finding, with no
population error-rate estimate.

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
