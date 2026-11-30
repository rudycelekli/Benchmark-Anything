---
name: benchmark-anything
description: Author, audit, run, compare and export bounded benchmark tasks using BenchmarkAnything.
---

Use `benchmark-anything --help` to inspect available operations. Run `generate` for synthetic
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
