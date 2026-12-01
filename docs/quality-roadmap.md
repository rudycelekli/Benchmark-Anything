# BenchmarkAnything quality roadmap

BenchmarkAnything turns authorized workflows into repeatable tests and helps teams establish
whether the grader is trustworthy. Each quality area needs its own evidence.

| Area | Evidence available | Evidence required |
| --- | --- | --- |
| Installation and onboarding | The published alpha has a verified PyPI and GitHub install. The current source candidate has clean-wheel checks across supported operating systems and Python versions. | Repeat the public download and clean-install checks for each release. Measure first-use time with independent users. |
| Workflow coverage | Text and JSON files, answer datasets, scoped artifacts, and simulated tool workflows have runnable examples. | Qualify real workflows across multiple independent source and template groups. Report coverage and omissions per runtime. |
| Grader validity | Blinded ballots, third-party adjudication, paired grader comparisons, and layout probes have synthetic demonstrations. Reviewers can return a packet-bound ballot from an offline browser. | Run the [independent review protocol](benchmark-validity.md#next-qualification-gate) on frozen protected workflows. Record errors, disagreement, abstention, and critical cases. |
| Reproducibility | Published receipts show replay of saved submissions. CI checks clean wheels and matches a hash-locked source build against the wheel. The [integration guide](protocol.md#use-the-github-action) pins the action to a tested commit. | Obtain independent reproductions. Pin evaluated artifacts, record coverage and environment, and publish permitted receipts. |
| Adoption and value | The [onboarding rehearsal](protocol.md#use-the-github-action) runs the pinned Action in a consumer-style workflow and records runner time to the first verified synthetic result. | Meet the [adoption criteria](acceptance.md#release-gates) through observed outside use. Record time to the first trusted check, engineering effort, and regressions caught. |
| Scientific reporting | The [results page](results.md) reports the small public synthetic study, failures, and replay counts. | Publish a preregistered protected comparison with matched grader inputs, denominators, uncertainty, and measured human effort. |

The immediate outside pilot is a workflow that a team already grades by hand. Record
its current process and effort, prepare authorized examples, freeze expected verdicts,
and verify the checks in the team's CI. Report the observed results with the team and
the evidence needed for others to reproduce them. Teams and reviewers can
[volunteer through the pilot guide](independent-pilot.md).
