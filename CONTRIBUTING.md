# Contributing

Use Python 3.11–3.13 and create changes in a feature branch. Run the locked development setup
and the same checks as CI.

```sh
uv sync --locked --extra dev --extra mcp
uv run --no-sync ruff check src tests examples scripts
uv run --no-sync ruff format --check src tests examples scripts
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

When changing dependencies, refresh the GitHub Action's hash-checked pip requirements from
the project lockfile. Keep the `action-build` group aligned with `build-system.requires`.

```sh
uv export --locked --no-default-groups --no-emit-project --output-file scripts/action-runtime.txt
uv export --locked --only-group action-build --output-file scripts/action-build.txt
```

## Rehearse an alpha release

After package CI passes on the current `main` commit, run the release workflow's
`candidate` channel.

```sh
gh workflow run publish.yml --ref main -f channel=candidate
```

Download `alpha-distributions` for the built wheel, source archive, checksums and source
commit. The separate `alpha-smoke-reports` artifact contains the offline demo, 100-task
baseline, evaluator CI rehearsal and review-page smoke results from the clean wheel.
The candidate channel uses a read-only repository token and skips
the GitHub release and PyPI jobs. A GitHub release run on the matching tag verifies
and promotes the exact distributions built and tested in that run.

## Verify a public release

```sh
python scripts/verify_publication.py 0.5.0a1
python scripts/verify_publication.py 0.5.0a1 --pypi
```

The verifier checks the public Git tag, exact release artifact inventory and downloaded checksums,
then installs the wheel in a clean environment and runs the demo. With `--pypi`, it also requires
matching published metadata and bytes on PyPI and an exact-version pip install from that index. The **Verify public release** workflow runs the
same checks and stores its receipt.
