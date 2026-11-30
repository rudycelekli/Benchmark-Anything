# Stateful workflow evaluation

BenchmarkAnything can grade an authorized file workflow by comparing its terminal snapshot. A stateful
workflow can also require an observable sequence, such as reviewing a ticket before closing it, or a
specific number of effects, such as recording one handoff. A submitted sequence of tool calls makes
those requirements observable. Each evaluation starts from a fresh synthetic record store and applies
the proposed calls in order. Live interaction, tool feedback during generation, external delivery,
and concurrent actors require separate evaluation environments.

## Design evidence

| Benchmark | Method | Implication |
| --- | --- | --- |
| τ²-bench | The paper introduces a shared environment where a user and an agent can each use tools. The repository's evaluation guide treats a reference trajectory as one way to reach the expected database state and applies an action check when the task explicitly selects it. | Only require an order when it expresses the construct. Validate a reference locally, then test alternative sequences that preserve the outcome and policy. [Paper](https://arxiv.org/abs/2506.07982v1) · [Pinned evaluation guide](https://github.com/sierra-research/tau2-bench/blob/768f3d8fe8528b4f32a5096f9ed008ae50f48ead/docs/evaluation.md) |
| AutomationBench | The benchmark starts from simulated business data and scores the resulting state through programmatic assertions. Its repository distinguishes assertion-level partial credit, strict task completion, and a separate held-out leaderboard set. | Preserve the reset state, tool definitions, and oracle revision. Report strict completion and assertion diagnostics under their own definitions. Distinguish public examples from held-out scores. [Paper](https://arxiv.org/abs/2604.18934v1) · [Pinned README](https://github.com/zapier/AutomationBench/blob/4a8e1061254004d9dac807054eed33fad7d1ff14/README.md) |
| AgentBench | Its interactive environments evaluate decision-making over multiple turns. | A future interactive harness should expose observations after each action. Compare those trials separately because a submitted batch measures planning under a fixed initial observation. [Paper](https://arxiv.org/abs/2308.03688v3) |
| GDPval | Blinded domain experts compare work deliverables, and OpenAI publishes an experimental automated grading service alongside the expert evaluation. | Measure artifact quality from recorded rubric decisions and evidence. A second source of judgments needs its own validation against independent labels before its scores can stand in for expert review. [OpenAI methodology](https://openai.com/index/gdpval/) |

These methods motivate the design. Reproducing an official score requires that benchmark's tasks,
environment, tool behavior, population, budgets, grader, and aggregation. BenchmarkAnything uses its
own operator-authored scenarios and decision rules.

## Public tool and submission contract

The task environment is `stateflow/v1`. The solver receives instructions plus `workflow.json`,
which carries a `tool-state/v1` specification with initial JSON records, finite named tools, and a
maximum action count. A tool binds a name to a supported read, create, update, or delete operation and
a declared record scope. Mutation tools can further restrict fields. Use synthetic identifiers and
values. In a business workflow, an operation name describes a change to the simulated record store.
The simulator makes no network requests and performs no external actions.

The solver submits `actions.json` through the usual file-change envelope. The following example
shows the content of that file before encoding it as a file change:

```json
{
  "actions": [
    {"tool": "inspect-ticket", "record_id": "ticket-a"},
    {"tool": "close-ticket", "record_id": "ticket-a", "data": {"status": "closed"}}
  ]
}
```

The submitted object selects a known tool and its arguments. Tool definitions, record scopes,
permissions, and limits come from the scenario. The runtime validates the action sequence and
evaluates it against a fresh copy of the fixed initial state. An over-budget action count is rejected
before mutation. A denied or conflicting action stops replay. Applied events before the stop remain
diagnostic evidence. A rejected sequence is ineligible for a pass even if that prefix reached the
target state.

This design keeps three concepts distinct:

- A **public observation** is information available for planning, such as the initial state.
- An **applied event** is a replayed, permitted action, with its position, tool, target, and outcome.
- An **effect** is a successful mutation. A repeated or same-value write still counts as a mutation
  call. Matching the final state alone cannot establish that a side effect occurred exactly once.

The sequence is submitted as one batch. A read can supply evidence that a modeled step was requested,
while the solver sees no new replay result during submission. Replay measures effects within the
declared store. Measuring real delivery, downstream state, concurrency, or retry behavior requires
independent observations from a qualified runtime.

## Private oracle and reference

The evaluator owns the expected record state, effect constraints, ordered milestones, and reference
sequence. Scenario authoring records the source and its permitted use. A restricted scenario belongs
in a protected workspace. Keep the original scenario and private bundle under evaluator control and
share the public task projection only where authorized.

The oracle checks these dimensions together:

| Check | Meaning | Example |
| --- | --- | --- |
| Terminal state | Compare the complete resulting record store against the expected state. Include records and fields that must be preserved. | The target ticket closes and the unrelated queue remains unchanged. |
| Ordered milestones | Match the declared events as an ordered subsequence, using exact JSON data where the oracle specifies it. | Review the ticket before closing it. Other permitted events can occur between these milestones. |
| Effect counts | Enforce a lower and upper bound on successful mutations for each declared tool and target. | Exactly one handoff effect on the declared ticket means minimum and maximum are both 1. |
| Unlisted effects | Reject additional successful mutations by default. Enable them only when the construct admits them and the oracle still checks the full terminal state. | A transient write to an unrelated record cannot disappear from the action evidence merely because a later write restores the original value. |

The reference supplies a positive control. It demonstrates one sequence that passes the configured
oracle. The solver need only satisfy the declared state, order, and effect constraints. Where the
policy allows multiple routes, record at least one independent alternate positive control. Document
the operational justification for each order or exact-count requirement. Treat artifact formatting,
explanatory quality, and human preference as separate criteria.

```sh
benchmark-anything state-workflow SCENARIO.json --out WORKSPACE
benchmark-anything audit WORKSPACE
benchmark-anything verify WORKSPACE --task TASK_ID --proposal PROPOSAL.json
```

Use the regular run ledger for candidate attempts and replay. Register the suite and protocol
digests, input snapshot, public tool scope, oracle version, reference evidence, run configuration,
and attempt IDs. Keep private expected values and action payloads in authorized storage. Report
aggregate results with denominators, exclusions, repeated-attempt identity, and enough evidence to
reproduce the comparison. Milestones are private grading conditions on this batch. Recovery from
a checkpoint in an interactive environment would need its own state and event integrity contract.

## Expert rubric evidence

When an artifact's quality requires professional judgment, score it against a frozen rubric and
separate reviewer ballots. Bind each ballot to the artifact and rubric bytes. A criterion should
identify the evidence a reviewer can see, its permissible scores, its weight, and whether failure
blocks acceptance. In a handoff example, an omitted required owner can block acceptance even when
presentation quality is high.

The rubric defines integer score bounds, positive integer weights, a minimum resolved weight, a
reviewer quorum of at least two, and an aggregate pass threshold. Each criterion can also define a
mandatory minimum score. A reviewer gives a bounded score with an evidence reference or records an
abstention with a reason. The report counts missing, abstained, and rated judgments separately.

Exact agreement at quorum resolves a criterion. An adjudicator outside the author and reviewer set
can resolve conflicting scores at quorum. The adjudication binds to the exact review set and
references evidence. Preserve the original ballots. The report carries the criterion scores,
coverage, disagreements, and artifact, rubric, and panel digests. Keep names, ballot rationales, and
raw evidence locations with the operator.

Normalize each resolved criterion within its declared range before weighting. Unresolved criteria
contribute zero to the lower bound and their full possible weight to the upper bound. Divide both
by the full rubric weight. Coverage is the resolved fraction of that same weight. The bounds express
the range permitted by the missing judgments. They are deterministic bounds, with no sampling
confidence level. A confirmed blocker failure fails the task. Unresolved blockers and insufficient
coverage produce an inconclusive decision. Once those checks are satisfied, a lower bound at or
above the threshold passes, an upper bound below the threshold fails, and a range that crosses the
threshold remains inconclusive.

```sh
benchmark-anything grade-rubric --rubric RUBRIC.json --panel PANEL.json --artifact DELIVERABLE
```

The operator verifies reviewer independence and access to the referenced evidence. The evaluator
verifies artifact and rubric digests and enforces the declared arithmetic and coverage rules.
Measuring agreement, validity, and bias requires a separate study against blinded human decisions.

## Verification and release evidence

| Control | Expected observation |
| --- | --- |
| Reference sequence | Pass across fresh replays with identical state and effect evidence. |
| Alternative valid sequence | Pass despite harmless differences from the reference when the scenario permits them. |
| Reordered required milestones | Fail even when replay reaches the expected terminal record values. |
| Repeated same-value mutation | Fail when the declared upper effect bound is exceeded. |
| Unlisted mutation followed by restoration | Fail under the default unlisted-effect rule. |
| Wrong record or field | Reject with an attributable policy denial. |
| Malformed action or budget overflow | Reject before the malformed or over-budget batch can produce effects. |
| Two runs of the same task | Both start from the same initial records. Preserve any divergent receipts for investigation. |
| Missing or conflicting rubric ballots | Report insufficient evidence or an unresolved judgment under the rubric policy. |
| High rubric aggregate with a blocked criterion | Preserve the blocker in the final decision. |

Record the number of attempted cases in each control family and preserve any unexpected acceptance.
Use a matched held-out panel to estimate false acceptance and false rejection. Replicate across
independent operators before making a reliability claim beyond the local fixtures. A qualified
interactive runtime needs further tests for observation visibility, per-turn timeouts, actor
permissions, fresh resets, and unauthorized side effects. A qualified live connector also needs an
isolated test tenant, an explicit environment and retry contract, and proof that relevant external
effects are observable. The current [acceptance ledger](acceptance.md) tracks release evidence
separately from the existence of the implementation.

B-10 sets v1 targets of at most 1% false acceptance, at most 5% false rejection, and zero observed
critical false accepts. Report invalid and valid denominators separately, and include confidence
intervals with the sampling assumptions. For example, under independent Bernoulli trials, zero
false accepts across 299 representative invalid submissions yields an exact one-sided 95% upper
bound below 1%. Fixed synthetic cases and repeated variations from a shared scenario can establish
fixture behavior. A population estimate needs an independently selected sample and an analysis
that accounts for dependence across related scenarios.

## Reference fixtures

The [pickup scenario](../examples/stateflow-pickup.json) uses a synthetic record store. It requires
a read before the two named writes, and permits each write once. Tests include a correct state
with reversed order, an idempotent duplicate write, and a transient change to an unrelated
record that is later restored. All three preserve the expected terminal state and fail the
relevant action check. An extra read is admissible under this example’s private contract.

Run `trace-state WORKSPACE --task pickup-queue --proposal PROPOSAL.json` to review the simulated
event and mutation records alongside the evaluator verdict. The proposal uses the normal change
map containing `actions.json`. Keep trace artifacts in evaluator storage when the case is restricted.
The public source digest covers only the state specification. Salted commitments bind the private
oracle and reference to the full scenario.

The [example rubric](../examples/pickup-rubric.json) and [panel](../examples/pickup-rubric-panel.json)
use fictional reviewers and bind the included briefing by exact bytes. Use `rubric-panel-digest`
to attach a separate adjudication to the original reviews. The output pass/fail/inconclusive
status expresses the supplied judgments under the stated rubric. A release acceptance decision
requires independently collected evidence.
