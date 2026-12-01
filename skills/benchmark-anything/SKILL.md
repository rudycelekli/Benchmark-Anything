---
name: benchmark-anything
description: Author, audit, run, compare and export bounded benchmark tasks using BenchmarkAnything.
---

Use `benchmark-anything --help` to inspect available operations. In versions that expose
`starter`, it lists the bundled authoring examples. Use
`benchmark-anything starter artifact --out PATH` to create an editable example. Execute
the JSON `compile` and `audit` lists as argument vectors. Review input rights before
replacing the original synthetic data. Run `generate` for synthetic
development fixtures or `author` with an authorized repository or workflow capture. Use `schema`
to inspect the versioned contracts. Run `validate` and `audit` before evaluating with `run`.

Provide agents only the public task or a public export. The stdio server
`python -m benchmark_anything.mcp PATH_TO_PUBLIC_EXPORT` lists and reads public tasks. Keep
operator and private bundles, reviews and protected results in access-controlled storage.
Use remote providers only with permission to disclose the selected inputs to that provider.
Record the suite digest, adapter, split and run manifest before reporting comparisons.

For an evaluator-owned run, use `--evidence` with a private SQLite path, then `replay` to reproduce
verdicts. Use `audit-diversity` to screen overlap and `audit-oracle` with independently labeled
candidate panels. Keep both audit reports and the SQLite file with the evaluator.

Use `import-dataset` for explicitly authorized answer-labeled JSONL. Use `workflow` to compile
an authorized file workflow, or `draft-workflow` followed by `review-draft` to refine development
instructions with a model and operator review. Use the workflow and dataset schemas as input
contracts. Choose a dedicated evaluator when the result depends on behavior outside the recorded
file tree.

Use `state-workflow` for synthetic disconnected record-store action sequences. Use `trace-state`
to inspect replay and `grade-rubric` to aggregate digest-bound reviewer ballots. Do not treat
offline batches as evidence of live tool interaction or a rubric pass as release approval.
