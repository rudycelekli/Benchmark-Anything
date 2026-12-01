# BenchmarkAnything status and roadmap

**Status as of December 1, 2026.** The public alpha is `0.5.0a4`. The release and
integration paths have passed engineering checks. The [scientific acceptance gates](acceptance.md#release-gates)
remain **INCONCLUSIVE** pending independent review, reproduction, and adoption evidence.

## What shipped

- **Install and run locally.** The wheel and source archive from commit `21f53b5` are
  available on PyPI and GitHub. Their SHA-256 checksums match across both channels.
  Fresh PyPI installs on Python 3.11 and 3.12 passed the action-order demo, replayed
  the 100-task synthetic baseline, and matched all six CI rehearsal verdicts.
  [PyPI](https://pypi.org/project/benchmark-anything/0.5.0a4/) ·
  [GitHub prerelease](https://github.com/rudycelekli/Benchmark-Anything/releases/tag/v0.5.0a4) ·
  [Publication verification](https://github.com/rudycelekli/Benchmark-Anything/actions/runs/46734318940)
- **Author benchmarks.** The alpha includes editable starters, before-and-after file
  capture, structured answer imports, and graders for text, JSON, TOML, and simulated
  stateful workflows. [Authoring guide](workflow-authoring.md)
- **Keep verdicts stable in CI.** All 10 package jobs passed at the release commit,
  covering Python 3.11–3.13 on Linux, macOS, and Windows, plus Docker adapter tests.
  The copy-ready GitHub workflow fetched the Action by an exact commit, matched six
  synthetic verdicts, and retained the report when a deliberate mismatch failed.
  The first verified result took 10.8 seconds of runner time after Python setup.
  [Release CI](https://github.com/rudycelekli/Benchmark-Anything/actions/runs/46733898894) ·
  [Onboarding rehearsal](https://github.com/rudycelekli/Benchmark-Anything/actions/runs/46708993749) ·
  [Integration guide](protocol.md#use-the-github-action)
- **Audit the grader.** Operators can freeze proposals, check sampling overlap, gather
  blinded ballots and adjudication offline, and preregister paired grader comparisons.
  New registrations bind the evaluator's package files by content.
  [Grader review protocol](benchmark-validity.md)

## Evidence and open gaps

| Area | Verified so far | Still needed |
| --- | --- | --- |
| Grader validity | Two private, frozen pilots cover four historical maintenance workflows from three repositories. One matched comparison is registered. The planned submissions in that comparison remain unscored, and zero independent ballots have been recorded. | Two eligible independent reviewers, a third adjudicator where needed, and a scored comparison that reports false accepts, false rejects, abstentions, and denominators. |
| Reproducibility | Maintainer-run Linux and macOS checks reproduced all six synthetic verdicts and the canonical report hash. | An independent operator reproduces the protected comparison from the frozen artifacts and records the environment and matched verdicts. |
| Adoption | The public intake is open. The pilot ledger records zero independent authors, external reproductions, team CI integrations, and observed onboarding sessions. | An outside team runs an authorized workflow it already checks by hand. Observe first validated task time, including stopped sessions, and capture expected pass and fail runs in the team's CI. |
| Generalization | Public results cover synthetic tasks and development checks. The private pilots use curated cases from public history. | A separate protected holdout, matched baselines, a registered sampling design, and independent evidence before broad quality or market-leadership claims. |

The 100-task baseline is a synthetic release check. The 10.8-second timing covers
the hosted runner and excludes human setup. [Public results](results.md) ·
[Reproduction receipt](evidence/synthetic-regression-reproduction.json)

## What happens next

1. **Start the two independent pilots.** Recruit two eligible reviewers for the frozen
   grader pilot and one outside team for a real CI trial. Agree on what data can be
   shared and how the observer will record consent and evidence.
   [Volunteer guide](independent-pilot.md)
2. **Score and reproduce the protected comparison.** Collect original ballots
   independently, adjudicate disagreements if needed, and run the registered comparison.
   Have a separate operator reproduce the result. Publish approved aggregate findings
   and retain protected inputs and ballots in controlled storage.
   [Qualification protocol](benchmark-validity.md#next-qualification-gate)
3. **Measure adoption and onboarding.** Record expected pass and fail runs on the team's
   real workflow. Work toward the existing 90-day gate of five independent authors,
   three external reproductions, two CI integrations, and five observed onboarding
   sessions, with a median time to first validated task below 30 minutes.
   [Acceptance gate D](acceptance.md#release-gates)
