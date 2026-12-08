# Changelog

## Unreleased

- Pin evaluator wheels by SHA-256 in the GitHub Action and record the installed wheel's digest.
- Optionally guard a frozen manifest in the GitHub Action and retain the diff when a revision is blocked.
- Review added, removed, and modified evaluator checks between two frozen regression manifests.
- Verify that two CI reports cover the original frozen regression manifest before comparing verdicts.
- Probe whether equivalent JSON object-key order changes evaluator verdicts.
- Verify a frozen evaluator wheel against its comparison registration before installation.
- Validate a returned blind ballot or adjudication against its packet offline and emit a receipt.

## 0.5.0a4

- Add suite-bound evaluator regression checks and a reusable GitHub Action with retained reports.
- Hash-lock the Action's dependencies and record the runtime lock digest alongside its verdict counts.
- Freeze authored regression plans into manifests only after the expected verdicts match.
- Compare frozen regression reports across runs and identify changed verdicts.
- Withhold independent-candidate intervals when sampled rows share declared source, task, template, or rule groups.
- Preflight a frozen review plan for sampling overlap before collecting labels or running the grader.
- Bind new matched grader registrations to the evaluator package's file hashes, even across builds with the same version.
- Grade TOML configuration structurally with whole-document or scoped typed equality.
- Bundle an offline CI rehearsal that exports a workspace, plan, manifest, and evidence report.

- Capture explicitly selected text files from before and after directories for workflow compilation.

- Ship editable authoring starters for file workflows, artifact checks, and labeled datasets.

- Probe JSON whitespace invariance without changing token spellings or rerunning an agent.

- Add dual blinded ballots, immutable adjudication bindings and pre-adjudication agreement metrics.
- Export anonymous adjudication packets for disputed submissions without running the grader.
- Compare two oracle configurations against the same adjudicated submissions to detect fixes and regressions.
- Freeze oracle comparison criteria and emit a CI-ready acceptance decision with per-check evidence.
- Import packet-bound external grader verdicts and compare them over a shared scored denominator.

- Add packet-bound blinded evaluator reviews and a reproducible artifact scoring-gap example.
- Generate an offline browser ballot directly from a blinded review packet.
- Show bounded line diffs in offline review and adjudication pages.
- Save and resume packet-bound local drafts for reviews and adjudication.
- Resolve disputed or abstained reviews in the browser and export a ballot-bound resolution.

## 0.5.0a3

- Add a no-credentials `baseline` command with optional evidence retention and replay.
- Publish task-level results for the first local-model format study.

- Compile text and JSON deliverables with seven declarative checks and explicit mutable file paths.
- Accept different outputs that satisfy the same rules, protect existing inputs outside the
  writable scope and mix artifact tasks with existing evaluator formats.


- Verify public release checksums and run the demo from a clean install.
- Import numeric JSON answer benchmarks and score named values with exact-decimal absolute
  and relative tolerances.
- Support scoped numeric tolerance rules in file-state tasks and mixed suites.

## 0.5.0a1

- Bundle an offline demo in the Python distribution.
- Add an exact-tag release workflow with distribution checks, a clean wheel install, and
  checksum verification before PyPI publishing.

## 0.4.0

- Add offline stateflow benchmarks for scoped read, create, update and delete actions.
- Grade full terminal record state, required ordered milestones and minimum or maximum mutation counts.
- Add offline trace inspection, structured local-model submissions and mixed-oracle workspace support.
- Aggregate evidence-linked artifact rubrics with blocker criteria, abstentions, coverage and adjudication.
- Include synthetic stateflow and artifact demonstrations with a reproducible design guide.

## 0.3.0

- Document benchmark practices across five frontier developer disclosures and primary benchmark sources.
- Import authorized multiple-choice, exact-string and structured-JSON datasets.
- Compile recorded file workflows with capture-bound evidence, explicit export approval and protected custody.
- Draft instructions with local Ollama or an authorized provider, then bind operator review to the exact draft.
- Grade native structured Ollama answers through the private evaluator and report all-attempt consistency.

## 0.2.0

- Compose frozen multi-source suites, assign group-safe splits and record reviews in a new workspace.
- Audit exact input reuse and near-duplicate candidates with explicit coverage and bounded processing.
- Measure oracle false acceptance, false rejection and mutant outcomes on reviewer-labeled panels.
- Save candidate submissions to a private SQLite ledger and replay verdicts without agent dispatch.
- Estimate task-level pass@k from matched replicate runs, with infrastructure exclusions.
- Stage bundle exports before publication and report equivalent or over-budget constructed controls.
- Lock CI dependencies and run digest-pinned Docker integration tests on Linux.

## 0.1.0

- Introduce the CLI, SDK, text-tree task protocol, witness and mutation checks, isolated Docker runner,
  OpenAI and Anthropic proposal adapters, public MCP server and paired reporting.
