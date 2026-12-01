# Join the independent pilot

Help test BenchmarkAnything on a workflow people already check by hand. You can author
a task, reproduce a frozen result, try a real CI check, or review proposed changes
independently.

[Volunteer for the independent pilot](https://github.com/rudycelekli/Benchmark-Anything/issues/new?template=independent-pilot.yml)

The interest form is public. A generic workflow description is enough. Keep private
files, reports, ballots, and credentials in your approved storage. Agree on a private
channel and what can be shared before exchanging study material.

## Pick a role

| Role | What you would do |
| --- | --- |
| Author a benchmark | Pick one authorized workflow with known expected behavior. Compile a task, prepare valid and invalid submissions, and retain the initial audit and verdicts. |
| Reproduce a result | Use a fresh environment and the exact frozen inputs. Record the run environment and compare your report with the reference. |
| Try a real CI check | Freeze known expectations for your team's workflow, then verify a passing check and a deliberate failure in your team's CI. |
| Review submissions | Inspect the task and proposed changes in an offline browser. Label each valid, invalid, or abstain, explain why, and return the ballot privately. Reviewers work separately and must be independent of candidate, grader, and reference authorship. |

## Get to the first useful result

You can [install the published alpha](../README.md#try-the-offline-demo) to try the
offline demo. For CI, the [copy-ready rehearsal](protocol.md#use-the-github-action)
runs six synthetic verdict checks with the Action pinned to a commit. This requires
no model credential and no files from your team. For authoring and grading your own
task, follow the [workflow guide](workflow-authoring.md) from a pinned source checkout.

Record when you begin the instructions and when you first validate a task from your
authorized workflow against an expected verdict established by its owner. Note any
interruptions, help, or point where you had to stop. Record the first expected pass
and fail in CI separately. People trying the synthetic demo can share optional feedback
about setup. Those runs are tracked separately from real-workflow adoption.

## What counts as evidence

- For reproduction, retain both reports and their [verdict comparison](protocol.md#verify-a-reproduction),
  along with the package or Action commit, Python version, dependency lock, and OS.
- For integration, retain the run identifiers and the expected negative-control result.
- For review, retain the original ballots and any adjudication tied to the same packet.
- For any public write-up, share only the aggregate findings and artifacts approved by the participants.

The [acceptance ledger](acceptance.md#release-gates) records the participation,
reproduction, integration, and onboarding thresholds for the study.
