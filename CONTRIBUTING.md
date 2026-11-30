# Contributing

Use Python 3.11–3.13 and create changes in a feature branch. Run the locked development setup
and the same checks as CI.

```sh
uv sync --locked --extra dev --extra mcp
uv run --no-sync ruff check src tests examples
uv run --no-sync ruff format --check src tests examples
uv run --no-sync pytest -q
uv build
```

For Docker integration, preload a trusted pinned Python image and set
`BENCHMARK_TEST_DOCKER_IMAGE` to its full digest reference before running the adapter tests. Add
fixture regressions for changes to oracle semantics, evidence serialization and public exports.
Keep fixtures synthetic or explicitly cleared for redistribution. Add synthetic data, schemas and
reproduction commands to the repository. Keep provider keys, protected cases, private ledgers,
unapproved work artifacts and third-party confidential material in controlled storage.

Describe protocol compatibility, data handling and verification scope in the pull request. Any
change that can affect a verdict needs a release note and an explicit decision on previously
recorded scores. See the [operator guide](docs/protocol.md) and [acceptance ledger](docs/acceptance.md)
for required benchmark evidence.
