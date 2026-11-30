# Benchmark Anything upstream research

Source audit for the first Benchmark Anything release candidate, conducted on 30 November 2026. The project acceptance specification defines 24 criteria across outcome validity, task authoring, evaluator audit, runtime, reproducibility, and governance. This audit examines three projects named as design references and two evaluation frameworks that overlap with the proposed execution contract. It informs design and baseline selection. Gate A remains open until the matched authoring and independent review study is complete.

## Findings

1. **REA provides the closest precedent for generating an environment from observed behavior.** Its evidence-to-environment path preserves capture provenance and gives fidelity a separate comparison procedure. Its environment smoke check exercises package compatibility and a small tool surface. An authored workflow reward and independent domain review still need evidence of their own. [REA environment documentation][rea-env] · [REA guide evidence][rea-guide]
2. **rust-anything provides the closest precedent for testing the evaluator.** It checks recorded parity, defends the recording and caller contract, publishes comparison relaxations, and plants wrong ports with expected reasons for rejection. Its generated held-out checks are runtime- and language-specific. Its plugin evaluation protocol exists, with results explicitly unpublished at the revision examined. [rust-anything checking contract][rust-how] · [rust-anything plugin experiment][rust-evals]
3. **Craft Anything provides the closest precedent for an understandable authoring experience.** Its study, build, check and ready states are backed by persistent project and evidence records. Its product distinguishes operating modes and records uncertainty. Its tool allowlist has a different authority boundary from isolation enforced outside the agent. [Craft Anything README][craft-readme] · [Craft Anything engine dispatch][craft-engine] · [Craft Anything file formats][craft-formats]
4. **Harbor and Inspect AI are credible baselines for execution and scoring.** Harbor already models tasks, solutions, local or remote sandboxes, transferred results, and an optional separate verifier. Inspect already implements a composable dataset, solver, scorer and log pipeline. A Benchmark Anything contribution needs evidence about producing better benchmark tasks or more defensible promotion evidence under equal conditions. [Harbor separate verifier][harbor-separate] · [Inspect scorers][inspect-score]

## Sources and evidence levels

| Project | Source revision audited | Manifest version or license | Evidence reviewed |
| --- | --- | --- | --- |
| REA | [4b19f283d349cfa32589122635a084e9d87067f4][rea-tree] | `rea-agents` 7.0.0, MIT | Read implementation, contracts, tests, test-lane descriptions, and evidence notes |
| rust-anything | [1cc3cd4f618cc0f07305d901122240732fce4098][rust-tree] | 5.1.0, MIT OR Apache-2.0 | Read gate, recording, self-test, comparison contract, and trial protocol |
| Craft Anything | [d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e][craft-tree] | 0.6.1, MIT OR Apache-2.0 | Read evidence and policy code, rebuild checks, schema documentation, and live test definitions |
| Inspect AI | [0d03d5dcb79805f459a378cff4944703ffc8126b][inspect-tree] | MIT, Python ≥3.11 at audited revision | Read scorer and model mock source, evaluation entry point, and primary docs. PyPI smoke version tracked separately below |
| Harbor | [cf4bd0043f4e3a91847edf1b799343caf74cf182][harbor-tree] | 0.27.0, Apache-2.0, Python ≥3.12 | Read task config, task loader, trial boundaries, and primary packaging docs |

These are source revisions and manifest declarations. They do not establish correspondence to a registry release binary. Claims about upstream real runs below are attributed to the maintainers. No upstream agent setup was run and no sign-in, model credits, or external evaluation data were used. Cross-project conclusions are design inferences from the inspected material.

## REA

### Evidence moves through a contract

The CLI and MCP surfaces expose related application operations. Evidence records tie observations to artifact, provider, environment, scenario, or capture information. A separate reconstruction obligation ledger turns evidence into inspectable requirements. The ledger is a distinct deliverable from an ordinary successful tool response. It assigns an identifier to the result and records a digest of the closure state. This makes it possible to distinguish a change in underlying evidence from a change to a display summary. [REA README][rea-readme] · [Evidence ledger code][rea-ledger] · [Obligation evaluation code][rea-eval]

The closure contract has four useful properties:

| Property | Observed design | Transfer to benchmark engineering |
| --- | --- | --- |
| Evidence is traceable | A claim cites input Evidence records. Reviewed obligations must have review evidence. | Every candidate should cite the source snapshot and authoring rule version. |
| Authority has a level | A static analysis fact can suggest an obligation. Packaged-process observations and verifiers are required for certain runtime claims. | A synthetic fixture can qualify the runner mechanics. It cannot prove the workload reflects an observed real task. |
| Proof has applicability | Fixture and verifier proof bind the exact owner implementation digest and obligation revision. | Bind witness, oracle audit and accepted result to exact task, verifier and environment identities. |
| Closure remains unresolved when evidence is incomplete | Ambiguous ownership, contradictions, missing dependencies and unresolved references affect closure. | Publish an explicit inconclusive state when an independent reviewer or required result is missing. |

The tests exercise practical boundary cases. One test keeps a packaged-process claim open when unit evidence is green. Others distinguish a timeout with unknown exit code from nonzero exit and cancellation, keep an unobserved original case open, and withhold readiness when manifest references name records absent from the evidence bundle. That is a stronger design pattern for release gates than collapsing all unsuccessful cases into a single score. [Obligation contract][rea-obligation] · [Closure tests][rea-closure] · [Authority tests][rea-authority]

### From capture to an executable environment

REA documents an offline build path that reads a capture, projects a manifest, binds the projection to the original capture, prepares initial state or recorded-response replay, and exports a bundle that can run under AgentEnv. The projection describes a tool surface while keeping bodies and headers in the underlying evidence. The serving path checks the capture identity against the manifest parent. It records which source observation a response used, whether supplied arguments matched, and whether the underlying record or response was truncated. For supported stateful paths, a state change has evidence requirements of its own. [Environment build, manifest and replay][rea-env]

Fidelity is a separate experiment. The comparison workflow starts with independently retained probes, resets state for each probe and measures new sequences rather than testing only the source capture that defined the environment. It has explicit rules for equivalence, including scoped identifiers that may change on re-seeding and time fields that may vary by format. That is a useful reminder that normalization is part of the measurement contract. Record exactly which values normalize, why, and what they can hide. [Fidelity comparison][rea-fidelity]

The document distinguishes a runnable environment from evidence for a useful benchmark. The compatibility lane qualifies a source-owned capture and one pinned framework release. The guide says the exported smoke test checks the tool count and optionally a read status. Its illustrative workflow reward is a separate authoring step. Treat input captures as evidence for available actions and observed state, then specify independent success, negative controls, realistic preconditions, and tool budgets for each task. [Compatibility lane][rea-compat] · [Guide evidence][rea-guide] · [Workflow definition][rea-agent-lane]

### Verification strategy and scope

REA separates source, boundary, compiled acceptance and toolchain-specific lanes. Many provider checks depend on local tools and platforms. Catalog or schema parity qualifies the interface. A provider fixture qualifies the exercised route. An installed client test qualifies a specific configuration. Domain generalization and agent success require a different experiment. Stryker configurations select particular source ranges and publish diagnostic reports. The code sets no blanket Stryker break threshold. Benchmark Anything can borrow the lane structure and keep its B-11 assurance threshold in its own release decision. [Test strategy][rea-testing] · [Mutation workflow][rea-mutation] · [Mutation configuration][rea-stryker]

An import adapter would need to accept only reviewed and authorized data, record replay and projection coverage, strip sensitive source material before any export, and preserve an explicit link to an independently authored outcome oracle. The initial three Benchmark Anything domains can implement the same discipline with small local fixtures and a versioned demonstration format.

## rust-anything

### Comparative evidence is an operational contract

rust-anything organizes the workflow around discovering a migration unit, preparing a bridge, recording original behavior, implementing a replacement, comparing it under replay, applying gates, and then enabling or rolling it back. Unit comparisons differentiate argument types, values and, on supported paths, mutations and output. Its contract distinguishes errors by type under ordinary parity rather than always requiring the same message. It discloses older recordings that lack observed post-call state. The whole-app flow evaluates CLI or HTTP behavior and can optionally include explicitly observed external effects and database snapshots. These measurements cover the dimensions captured by the selected harness. [Workflow and comparison rules][rust-how] · [Decision log][rust-decisions] · [Whole-app contract][rust-app]

The recording code has separate functions for source fingerprinting, saved coverage, stale-source checks, case-file tamper checks, and named policy relaxations. It preserves the hashed original prefix of cases while permitting marked append workflows. A recorded source change is visible as drift. The integration lesson is to store the frozen task package and each later supplement as distinct evidence identities. Version increments and invalidations can then preserve old receipts while preventing accidental comparison. [Recording implementation][rust-record] · [Drift implementation][rust-drift]

### A passing replay and a passing gate answer different questions

Replay checks observed agreement. The gate adds independent checks for prerequisites and accepted tolerances. The documentation describes passing checks with known differences, limited or skipped observations, a legacy recording, and relaxed numeric or ordering rules. Those options are surfaced in reports and sometimes require explicit acceptance counts. Keep any Benchmark Anything equivalent inside the immutable scoring policy and make comparison refuse to pool runs when policies differ. [Gate implementation][rust-gate] · [Gate and relaxation contract][rust-how]

The runtime-held-out check described in the audited documentation covers TypeScript or JavaScript N-API ports. It draws both fresh and locally perturbed cases, reports its seed and coverage, and preserves a visible path for skips or lack of novel cases. The project explicitly holds weaker coverage for other targets. This is a good pattern for reporting available evidence, but a randomized check built from the same generator does not substitute for an independently authored protected set. [Held-out implementation][rust-fuzz] · [Held-out integration tests][rust-held-out] · [Comparison limitations][rust-how]

### Test the evaluator with outcomes it is expected to refuse

The self-test puts one intentionally wrong implementation at a time into a scratch case. It distinguishes the correct control, expected refusal, known gap and unexpected outcome. Crucially, a wrong implementation only earns credit when the intended checker refuses it. An unrelated build failure does not establish that the relevant check works. This is directly relevant to B-10 and B-11. The maintainer documentation includes a sequence of 34-row reports and discloses known gaps. The latest comparison described there is 28 caught, four known gaps, and two correct controls passed under the named macOS conditions. Those counts describe its selected scenarios. They establish neither an independent false-acceptance bound nor a Benchmark Anything result. [Self-test implementation][rust-selftest] · [Documented self-test and limitations][rust-how]

For Benchmark Anything, the primary unit should be a reviewed non-equivalent invalid candidate. The review establishes whether a mutant actually violates the task, whether another correct solution exists, and which checker has authority. Record valid controls, invalid controls, equivalent candidates, abstentions, and invalid trials with their own denominators. If correctness requires preserved untouched state, the verifier should inspect it. If the construct measures behavior on unseen inputs, a single fixed-output check is insufficient by construction.

### A valuable baseline protocol with no published model comparison

The repository contains a matched with-plugin and without-plugin design. Three small language tasks use the same prompt, available tools and starting files in each arm. The checked-in held-out files have 40, 45 and 36 calls. The post-run scorer checks that the caller did not change and that each function entered a library bearing Rust markers. The author acknowledges that this does not quantify how much work the Rust code actually does. The documents publish no model trial results. They describe a default 18 agent runs across three tasks, two arms and three repetitions, with the use of a real agent potentially billed to the operator. [Eval design and limitations][rust-evals] · [Post-run scoring code][rust-eval-score]

The comparison demonstrates how to design an instrumented process check. Candidate and result identity can matter when systems can answer correctly through an unintended route. A benchmark that measures the business result alone might accept multiple routes. A benchmark that claims use of a particular tool or interface must enforce or instrument that pathway and disclose the instrument's coverage.

## Craft Anything

### Product workflow and evidence model

Craft Anything maps study, build, check and ready into both a guided project UI and a deeper workbench. The source contains separate study, project, check, rebuild and persistence components. Its records include versioned project state, investigation questions, progress and checks. Users can supply clarification and approval at the stage where they matter, while structured output serves the CLI and automation surfaces. Benchmark Anything can adapt this shape into a smaller funnel where users move from source selection to task candidates, witness and verifier evidence, independent approval and an export. Ready-to-review and accepted are distinct milestone requirements. [Rebuild orchestration][craft-rebuild] · [Project format notes][craft-formats] · [README workflow][craft-readme]

The evidence object contains subject, operation, input parameters, result, confidence, authority, coverage, limitations, locations and parent evidence links. The code recomputes its identifier from canonicalized content and checks it when verifying records. It deliberately excludes summary, subject display name and a target-content flag from the identity. Its canonicalization orders keys by UTF-16 and bounds nested traversal. Any integrity or classification policy needs to specify exactly which fields are covered and how deep or ambiguous inputs are handled. Benchmark Anything should bind critical public/private classification and scorer authority in its own contract. [Evidence representation][craft-evidence] · [Canonicalization][craft-canonical]

The confidence, coverage and authority dimensions are useful independently. A verifier may report an exact observed file comparison while covering only a single fixture. A broad sampled review can have good coverage but weak agreement. Combining these into one quality badge would hide both forms of uncertainty.

### Policy applies at execution, and OS isolation is a separate boundary

Clean Room uses a positive tool allowlist. New tools and plugins are outside that mode by default. The engine checks availability and checks the policy again in dispatch. The user can configure access to different analysis modes. The project README and status document make clear that a coding agent's native permissions may differ from restrictions imposed on the product's tools. An external process boundary is required for protected data. For Benchmark Anything, an agent should receive only a public envelope and a harness-owned task allocation. Private witness, verifier, labels, protected comparisons and provider secrets belong in separate execution contexts. [Clean Room policy][craft-policy] · [Engine enforcement][craft-engine] · [Known limits][craft-status]

### Verification observes multiple outcomes, with qualified reuse

Website checks have both comparisons to source observations and checks on properties of the produced output. One optional accessibility floor checks observable signals such as page language, named controls and image alt attributes. Its implementation uses the produced page's accessibility data so the same defect in a reference does not automatically pass. This is a useful distinction between differential agreement and invariant compliance. Neither dimension should substitute for the other when both are required. [Accessibility floor implementation][craft-a11y] · [Checking implementation][craft-check]

The result reuse code retains only a nonempty successful check round and fingerprints the things that could change its result, including project location, target kind, chosen stack, mode and plugin identities. If the key is unavailable or checks fail, a subsequent run checks again. The project status distinguishes this scripted recovery verification from a live provider run. Benchmark Anything can reuse a result for a fully bound task, agent configuration, environment, oracle, protocol and runtime version. The same cache logic is unsafe for claiming a new evaluator attempt after any of those change. [Check reuse implementation][craft-kept] · [Build progress records][craft-status]

### Upstream live evidence and its limits

The status document reports an upstream Windows headless run with a website example at 96% visual likeness, a small desktop example reaching Ready on a build check, and a game example stopped in Build. These are distinct completion definitions and one historical sequence. The code's website integration test is explicitly opt-in, requires an authenticated live agent, and asserts that a project reached Ready, produced a built page, and attained at least 80% on its best recorded check. It does not establish coverage of every mode, page, workflow or provider. We used only these methodological lessons and independently authored benchmark examples. [Maintainer status][craft-status] · [Opt-in integration test][craft-live]

## Inspect AI and Harbor as baseline implementations

| Capability | Inspect AI | Harbor | Benchmark Anything research question |
| --- | --- | --- | --- |
| Authoring format | Python tasks bind datasets, solvers and scorers | Portable task directory binds instruction, config, environment, verifier and optional solution | How much effort does each author need to define the same task, witness, controls and accepted variants? |
| Evaluation | Configurable solvers, task scorers and metrics | Jobs orchestrate agents, sandboxes and verifiers | Do the same candidate artifacts receive the same verdict under a shared oracle? |
| Verifier integrity | Owners choose scorer quality and sandbox setup | Separate verification environment is configurable, and task configuration governs artifact transfer | How many independently labeled, non-equivalent invalid candidates do the authored verifiers reject? |
| Failure handling | Run configuration, errors, logs and metrics | Trial lifecycle, role timeouts and structured exceptions | Which run failures become controlled errors, and which still need manual reconciliation? |
| Reporting | Eval logs, exported data and a viewer | Trial/job receipts, execution logs and regrading | Can a reviewer rebuild an acceptance decision from stored artifact identities and permissions? |

Inspect's standard scorer source defines a `match` scorer with explicit matching options and metrics. Its mock provider accepts programmatically supplied outputs and lets an offline test drive the same solver/scorer path without model inference. This supports a cheap deterministic control. It does not qualify model quality or imply that gold matching is the correct scorer for every construct. [Inspect mock provider][inspect-mock] · [Inspect match scorer][inspect-match] · [Inspect task and scorer docs][inspect-score]

Harbor's task loader validates the package structure and computes a task checksum. Its trial code records separate phases and supports a verifier that starts in a separate environment. Tasks omitting the separation setting use shared verification unless a verifier-specific environment selects separate mode. The verifier can receive explicitly declared artifacts alongside the agent artifact directory. Decide separation deliberately in any comparative experiment and pin the image and network policy. Harbor’s built-in `oracle` and `nop` agents provide source-visible reference and null controls. [Harbor task loader][harbor-task] · [Harbor config][harbor-config] · [Harbor trial][harbor-trial] · [Harbor agent registry][harbor-agents] · [Separate verifier contract][harbor-separate]

### Inspect AI local reproduction

Inspect AI 0.3.292 ran two completed Python 3.12 trials on 30 November 2026, with no credentials or external model. The task asks for the sum of 2 and 3. Its mock candidate `5` received the correct verdict `C`, and mock candidate `6` received the incorrect verdict `I`. Both runs completed successfully, so a run failure could be distinguished from an incorrect candidate. These two trials exercise the released scorer path only. They do not validate a benchmark or compare two real agent configurations.

| Artifact | SHA-256 |
| --- | --- |
| Control script | `380f24369af4b19840365fb472cf73bc46268ac67f010457a6daa739f163b69b` |
| Correct-control eval log | `22ef33610dacff74be9e8ef6295fe56dce11965a9f0b97e89379a0c2c67f0a0d` |
| Incorrect-control eval log | `94f29320998a092e4fbc3279302b84188c81906ee12b61e5ddbaf8ca83334e32` |

Save the following as `inspect_smoke.py` and run `uv run --no-project --python 3.12 --with inspect-ai==0.3.292 python inspect_smoke.py` from an empty working directory. The dependency installation requires access to the package index. The trial itself uses a local mock.

```python
from inspect_ai import Task, eval
from inspect_ai.dataset import Sample
from inspect_ai.model import ModelOutput, get_model
from inspect_ai.scorer import match
from inspect_ai.solver import generate

for value, expected in [("5", "C"), ("6", "I")]:
    baseline = Task(
        dataset=[Sample(input="Add the entries 2 and 3. Return only the sum.", target="5")],
        solver=[generate()],
        scorer=match(location="exact"),
    )
    model = get_model("mockllm/model", custom_outputs=[ModelOutput.from_content("mockllm", value)])
    log = eval(baseline, model=model, display="none", log_dir="./inspect-logs")[0]
    assert log.status == "success", log.status
    verdict = log.samples[0].scores["match"].value
    assert verdict == expected, verdict
    print(f"candidate={value!r} scorer={verdict} status={log.status}")
```

### Harbor local reproduction

The Harbor smoke task expresses the same sum as a required file. It ran Harbor 0.27.0 on Python 3.12 with Docker 29.9.3, a cached image pinned by digest, an explicit `no-network` policy, verifier separation, one CPU, 256 MB of memory, and 20-second limits per role. The authored solution writes the file in the agent sandbox. The verifier checks exact bytes in its own sandbox after artifact transfer. Both built-in agents ran without a model. The measured scope covers the task and verifier path. [Separate verifier contract][harbor-separate] · [Network policy documentation][harbor-network] · [Telemetry settings][harbor-telemetry]

| Control | Reward | Trial exceptions | Elapsed trial time | Trial receipt SHA-256 |
| --- | ---: | ---: | ---: | --- |
| `oracle` writes the correct file | 1.0 | 0 | 16.403 s | `7cced92e90a3da62c81d6960c81df0e40ea4af6f3b6b9f020ddab51e7c389b04` |
| `nop` leaves the required file absent | 0.0 | 0 | 15.645 s | `f631fea26f136c068eaca2c98d9183c2da9a5590f0aecbaa553ab8f0d7a79d14` |

One trial ran per control on 30 November 2026. The task configuration hash was `ea78b22413cc1054077f4965e979a5e44b4057acb462a55258dbbe58c3043227` and the verifier script hash was `0aa4edbbd7b207972760ec2c3328802e1f08220fda06dab4f8c9acf3f39477ca`. Timing is descriptive for this host and setup. The four raw result receipts are retained in the local `runs/framework-evidence/` directory. The recipe in this report recreates the fixtures independently of that scratch directory.

Create `sum-task/instruction.md` containing the one line `Add the entries 2 and 3. Write only the sum and a newline to /logs/artifacts/sum.txt.` and finish it with a newline. Use the following `sum-task/task.toml`.

```toml
schema_version = "1.4"

[agent]
timeout_sec = 20

[environment]
docker_image = "python@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b"
cpus = 1
memory_mb = 256
network_mode = "no-network"

[verifier]
timeout_sec = 20
environment_mode = "separate"
```

Save the reference below as `sum-task/solution/solve.sh`.

```sh
#!/bin/sh
set -eu
mkdir -p /logs/artifacts
printf '%s\n' "$((2 + 3))" > /logs/artifacts/sum.txt
```

Save the verifier as `sum-task/tests/test.sh`.

```sh
#!/bin/sh
set -eu
mkdir -p /logs/verifier
if test -f /logs/artifacts/sum.txt && printf '%s\n' 5 | cmp -s - /logs/artifacts/sum.txt; then
    printf '%s\n' 1 > /logs/verifier/reward.txt
else
    printf '%s\n' 0 > /logs/verifier/reward.txt
fi
```

With the image available to the local Docker daemon, run both controls.

```sh
chmod +x sum-task/solution/solve.sh sum-task/tests/test.sh
export HARBOR_TELEMETRY=off
uv run --no-project --python 3.12 --with harbor==0.27.0 harbor run \
  -p sum-task -a oracle -e docker --jobs-dir ./harbor-oracle
uv run --no-project --python 3.12 --with harbor==0.27.0 harbor run \
  -p sum-task -a nop -e docker --jobs-dir ./harbor-nop
```

## Matched baseline study

The supplied specification requires both framework reproduction and a study against manual authoring and prompt-only generation. A plain smoke case only checks a declared framework path. It gives no authoring-quality, cost or discrimination estimate.

1. Freeze the construct, task families, environments, candidate count by family, primary metrics, stopping rule, budget, and review rubric before collecting comparative results. Sample across repository maintenance, structured transformation and sandboxed file workflows. Assign a source, template and underlying rule group before splitting, and keep groups atomic.
2. Randomize equivalent source packets across manual authoring, prompt-only authoring, Inspect-based authoring, Harbor-based authoring, and Benchmark Anything. Give each arm the same time budget, source rights, package requirements and definition of acceptance. If a framework lacks a first-party authoring step, have the same author use the framework's documented authoring interface and count manual preparation.
3. Blind reviewers to authoring arm. Independently score clarity, realism, construct alignment and solvability, record agreement and adjudicate disagreements. Require a witness, independently authored positive and negative controls, and a matched verifier run for every candidate selected for promotion.
4. Measure all submitted candidates and exclusions. Report accepted-task yield, successful verifications, critical false acceptance, false rejection, conclusive coverage, manual review minutes and fully loaded cost. Pair comparisons on source group and report uncertainty at the group level. Keep provider errors and environment failures outside the task-success numerator and visible in the denominator accounting.
5. Freeze the accepted protected suites and the exact scoring policy before target runs. Use three agent/model configurations and a non-LLM baseline with matched budgets. Preserve raw results, failed candidates, timing, uncertainty, declared exposures and signed or independently approved promotion evidence where supported.

### Release evidence decisions

| Spec criteria | What the source audit supports | What an independent decision still requires |
| --- | --- | --- |
| B-01, B-03, B-17, B-23 | Versioned manifests, source linkage, witness/verifier model, applicability and stable receipts are feasible designs. | Verify full schema, rights, witness isolation, export boundaries and correction procedure against the delivered artifact. |
| B-02, B-04–B-09, B-13 | Captures, recorded cases and scripts offer candidate-generation inputs. Supported capability varies by provider and domain. | Collect acceptance, diversity, deduplication and review evidence. Freeze protected data outside automated optimization. |
| B-10–B-12 | Differential checks, adverse controls, isolated execution and replay lanes are established approaches. | Measure independent valid/invalid samples and observed failure bounds. Audit equivalence, critical survivors and replay on the requested sample sizes. |
| B-14, B-15, B-20 | Existing examples reinforce matched comparisons and disclosed environments. | Run the registered discrimination and fully loaded cost experiments. Report inconclusive results where samples or budgets are insufficient. |
| B-16, B-18, B-19, B-21 | Execution frameworks offer concrete interfaces for independent verifiers and receipts. | Qualify runtime boundaries, provider integrations, 1,000-trial resilience, protected separation and reports at named revisions. |
| B-22, B-24 | Evidence identity and explicit incomplete states provide usable design precedents. | Verify rights and obtain an independent release decision with named evidence and owners for every mandatory criterion. |

The three inspiration projects and both frameworks overlap with parts of the specification. A credible differentiation claim depends on independently measured improvements in validity, author effort, cost, or reproducibility at a fixed task scope and quality threshold. An implementation demonstration alone cannot close Gate A.

## Source links

[rea-tree]: https://github.com/morluto/rea/tree/4b19f283d349cfa32589122635a084e9d87067f4
[rea-readme]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/README.md
[rea-env]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/agent-environments.md
[rea-fidelity]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/agent-environments.md#measure-fidelity-against-the-application
[rea-compat]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/agent-environments.md#compatibility-verification
[rea-guide]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/website/evidence/rl-environments.md
[rea-obligation]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/reference/reconstruction-obligation-ledgers.md
[rea-ledger]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/src/application/investigation/EvidenceLedger.ts
[rea-eval]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/src/application/ReconstructionObligationLedgerEvaluation.ts
[rea-closure]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/src/application/ReconstructionObligationLedger.closure.test.ts
[rea-authority]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/src/application/ReconstructionObligationLedger.authority.test.ts
[rea-testing]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/docs/development/testing.md
[rea-agent-lane]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/.github/workflows/real-agentenv.yml
[rea-mutation]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/.github/workflows/mutation.yml
[rea-stryker]: https://github.com/morluto/rea/blob/4b19f283d349cfa32589122635a084e9d87067f4/stryker.config.mjs
[rust-tree]: https://github.com/erkamyaman/rust-anything/tree/1cc3cd4f618cc0f07305d901122240732fce4098
[rust-how]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/docs/how-it-works.md
[rust-app]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/docs/whole-apps.md
[rust-evals]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/docs/evals.md
[rust-eval-score]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/evals/score.py
[rust-decisions]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/DECISIONS.md
[rust-record]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/src/recording.rs
[rust-drift]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/src/drift.rs
[rust-gate]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/src/gate.rs
[rust-fuzz]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/src/fuzz.rs
[rust-held-out]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/tests/held_out.rs
[rust-selftest]: https://github.com/erkamyaman/rust-anything/blob/1cc3cd4f618cc0f07305d901122240732fce4098/src/selftest.rs
[craft-tree]: https://github.com/storytold/craft-anything/tree/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e
[craft-readme]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/README.md
[craft-status]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/docs/STATUS.md
[craft-formats]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/docs/file-formats.md
[craft-rebuild]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/ai/src/rebuild/mod.rs
[craft-policy]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/engine/src/clean_room.rs
[craft-engine]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/engine/src/lib.rs
[craft-evidence]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/evidence/src/lib.rs
[craft-canonical]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/evidence/src/canonical.rs
[craft-a11y]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/ai/src/rebuild/kinds/a11y_floor.rs
[craft-check]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/ai/src/rebuild/check.rs
[craft-kept]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/crates/ai/src/rebuild/kept_check.rs
[craft-live]: https://github.com/storytold/craft-anything/blob/d65920460f8dcdf1a55dee2ce9fcd7eed3a7df9e/apps/craft-anything-cli/tests/live_rebuild.rs
[inspect-tree]: https://github.com/UKGovernmentBEIS/inspect_ai/tree/0d03d5dcb79805f459a378cff4944703ffc8126b
[inspect-score]: https://inspect.aisi.org.uk/scorers.html
[inspect-mock]: https://github.com/UKGovernmentBEIS/inspect_ai/blob/0d03d5dcb79805f459a378cff4944703ffc8126b/src/inspect_ai/model/_providers/mockllm.py
[inspect-match]: https://github.com/UKGovernmentBEIS/inspect_ai/blob/0d03d5dcb79805f459a378cff4944703ffc8126b/src/inspect_ai/scorer/_match.py
[harbor-tree]: https://github.com/harbor-framework/harbor/tree/cf4bd0043f4e3a91847edf1b799343caf74cf182
[harbor-separate]: https://github.com/harbor-framework/harbor/blob/cf4bd0043f4e3a91847edf1b799343caf74cf182/docs-mintlify/tasks/separate-verifier.mdx
[harbor-config]: https://github.com/harbor-framework/harbor/blob/cf4bd0043f4e3a91847edf1b799343caf74cf182/src/harbor/models/task/config.py
[harbor-task]: https://github.com/harbor-framework/harbor/blob/cf4bd0043f4e3a91847edf1b799343caf74cf182/src/harbor/models/task/task.py
[harbor-trial]: https://github.com/harbor-framework/harbor/blob/cf4bd0043f4e3a91847edf1b799343caf74cf182/src/harbor/trial/trial.py
[harbor-agents]: https://github.com/harbor-framework/harbor/blob/cf4bd0043f4e3a91847edf1b799343caf74cf182/src/harbor/agents/factory.py
[harbor-network]: https://docs.harborframework.com/tasks/network-policies
[harbor-telemetry]: https://docs.harborframework.com/telemetry/telemetry
