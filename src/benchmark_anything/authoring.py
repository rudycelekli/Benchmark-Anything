"""Generate reproducible pilot cases and ingest explicitly authorized snapshots."""

from __future__ import annotations

import hashlib
import hmac
import random
import re
import subprocess
from pathlib import Path

from .contracts import (
    BenchmarkCase,
    Limits,
    NumericToleranceRule,
    Oracle,
    PrivateTask,
    Provenance,
    PublicTask,
    Suite,
    ToleranceOracle,
    Witness,
    canonical,
    digest,
    oracle_profile,
)
from .evaluator import commitment

DEFAULT_LIMITS = Limits(
    timeout_seconds=30, max_tokens=4096, max_output_bytes=65_536, memory_mb=256, cpus=1.0
)


def make_case(
    *,
    task_id: str,
    domain: str,
    family: str,
    prompt: str,
    before: dict[str, str],
    after: dict[str, str],
    provenance: Provenance,
    source_group: str,
    template_group: str,
    rule_group: str,
    author_key: bytes,
    json_paths: list[str] | None = None,
    split: str = "development",
    oracle_author: str = "producer",
    witness_author: str = "producer",
    witness_changes: dict[str, str | None] | None = None,
    limits: Limits = DEFAULT_LIMITS,
    environment: str = "text-tree/v1",
    tolerances: dict[str, list[NumericToleranceRule]] | None = None,
) -> BenchmarkCase:
    if len(author_key) < 32:
        raise ValueError("author key must contain at least 32 bytes")
    if tolerances is None:
        oracle = Oracle(
            version="text-tree/v1",
            expected=after,
            json_paths=json_paths or [],
            author=oracle_author,
        )
    else:
        if environment not in {"text-tree/v1", "json-answer/v1"}:
            raise ValueError("numeric tolerances require a file-state or JSON answer task")
        oracle = ToleranceOracle(
            version="json-tolerance/v1",
            expected=after,
            json_paths=json_paths or [],
            author=oracle_author,
            tolerances=tolerances,
        )
        environment = (
            "json-answer-tolerance/v1" if environment == "json-answer/v1" else "json-tolerance/v1"
        )
    changes = {path: content for path, content in after.items() if before.get(path) != content}
    changes.update(dict.fromkeys(set(before) - set(after)))
    if not changes:
        raise ValueError("the expected state must differ from the initial state")
    witness = Witness(
        changes=changes if witness_changes is None else witness_changes, author=witness_author
    )

    def salt(purpose: str) -> str:
        message = canonical([task_id, purpose, provenance.source_sha256])
        return hmac.new(author_key, message, hashlib.sha256).hexdigest()

    private = PrivateTask(
        task_id=task_id,
        source_group=source_group,
        template_group=template_group,
        rule_group=rule_group,
        oracle=oracle,
        oracle_salt=salt("oracle"),
        witness=witness,
        witness_salt=salt("witness"),
    )
    task = PublicTask(
        schema_version="1",
        id=task_id,
        domain=domain,
        family=family,
        split=split,
        prompt=prompt,
        environment=environment,
        inputs=before,
        permitted_actions=["write", "delete"] if None in changes.values() else ["write"],
        limits=limits.model_copy(),
        provenance=provenance,
        oracle_ref=commitment(oracle, private.oracle_salt),
        witness_ref=commitment(witness, private.witness_salt),
    )
    return BenchmarkCase(task=task, private=private)


def _pilot_records(seed: int, index: int) -> list[tuple]:
    rng = random.Random(digest([seed, index]))
    name = f"component-{rng.randrange(10_000, 99_999)}"
    port = rng.randrange(1_024, 49_151)
    values = [rng.randrange(1, 99) for _ in range(5)]
    data = lambda value: canonical(value).decode()
    return [
        (
            "repository",
            "config-change",
            f"Set server.port to {port} in config.json. Preserve every other field and file.",
            {
                "config.json": data(
                    {"server": {"port": 80, "host": "localhost"}, "component": name}
                ),
                "README.md": f"# {name}\n",
            },
            {
                "config.json": data(
                    {"server": {"port": port, "host": "localhost"}, "component": name}
                ),
                "README.md": f"# {name}\n",
            },
            ["config.json"],
        ),
        (
            "repository",
            "documentation-sync",
            "Regenerate PORTS.md from services.json. Use a heading '# Ports', followed by one line '- NAME: PORT' per service in name order, with a final newline.",
            {"services.json": data({name: port, "cache": port + 1}), "PORTS.md": "# Stale\n"},
            {
                "services.json": data({name: port, "cache": port + 1}),
                "PORTS.md": f"# Ports\n- cache: {port + 1}\n- {name}: {port}\n",
            },
            [],
        ),
        (
            "structured-data",
            "aggregation",
            "Create summary.json with fields count, sum and minimum for the numbers in values.json. Preserve the input.",
            {"values.json": data(values)},
            {
                "values.json": data(values),
                "summary.json": data(
                    {"count": len(values), "sum": sum(values), "minimum": min(values)}
                ),
            },
            ["summary.json"],
        ),
        (
            "structured-data",
            "normalization",
            "Create normalized.json as an array of unique names from records.json. Trim whitespace, lowercase each entry, and sort ascending. Preserve the input.",
            {"records.json": data([f" {name.upper()} ", " BETA ", name, " alpha", "beta"])},
            {
                "records.json": data([f" {name.upper()} ", " BETA ", name, " alpha", "beta"]),
                "normalized.json": data(["alpha", "beta", name]),
            },
            ["normalized.json"],
        ),
        (
            "file-workflow",
            "archive-and-index",
            "Move the intake file to archive/ with the same basename and bytes. Update index.json to contain the archived relative path in the files array. Keep keep.txt unchanged.",
            {
                f"intake/{name}.txt": str(values),
                "index.json": data({"files": []}),
                "keep.txt": name,
            },
            {
                f"archive/{name}.txt": str(values),
                "index.json": data({"files": [f"archive/{name}.txt"]}),
                "keep.txt": name,
            },
            ["index.json"],
        ),
    ]


def generate(*, seed: int = 0, per_family: int = 1) -> tuple[Suite, list[BenchmarkCase]]:
    """Create public, synthetic development fixtures with reproducible demo commitments."""
    if not 1 <= per_family <= 100:
        raise ValueError("per_family must be between 1 and 100")
    cases = []
    public_demo_key = hashlib.sha256(canonical(["public-demo-key/v1", seed])).digest()
    for index in range(per_family):
        for domain, family, prompt, before, after, json_paths in _pilot_records(seed, index):
            provenance = Provenance(
                source=f"synthetic:{family}",
                source_sha256=digest([prompt, before, after]),
                source_date="2026-11-30",
                license="MIT",
                permitted_use="Public synthetic development fixture",
                synthetic=True,
                known_exposure="Generator and public demo key are part of the source package.",
            )
            cases.append(
                make_case(
                    task_id=f"{family}-{index + 1:03}",
                    domain=domain,
                    family=family,
                    prompt=prompt,
                    before=before,
                    after=after,
                    json_paths=json_paths,
                    provenance=provenance,
                    source_group="synthetic-pilot",
                    template_group=family,
                    rule_group=family,
                    author_key=public_demo_key,
                )
            )
    return suite_for(cases, seed=seed, suite_id="synthetic-pilot"), cases


def suite_for(
    cases: list[BenchmarkCase], *, seed: int, suite_id: str, version: str = "0.1.0"
) -> Suite:
    distribution: dict[str, int] = {}
    for case in cases:
        family = case.task.family
        distribution[family] = distribution.get(family, 0) + 1
    oracle = oracle_profile([case.task for case in cases])
    suite = Suite(
        schema_version="1",
        id=suite_id,
        version=version,
        construct="Produce a valid terminal text-file state from an instruction and initial files.",
        population="Agents that can propose bounded JSON text-file edits.",
        scope="Repository maintenance, structured data transformations and file workflows.",
        task_distribution=distribution,
        split_policy="Source, template and rule groups cannot straddle splits.",
        allowed_tools=["Read public task input and submit a text-file change map."],
        scoring_rules="Pass if final inventory and contents match the private oracle. Declared JSON paths compare structurally.",
        oracle_version=oracle,
        provenance="See individual task provenance.",
        limitations=["Text-file effects only.", "Suite validity requires independent review."],
        primary_metric="pass@1",
        stopping_rule="One recorded attempt per task per run.",
        seed=seed,
    )

    if oracle == "text-tree/v1":
        return suite
    if oracle == "artifact-rules/v1":
        return suite.model_copy(
            update={
                "measured_construct": "Produce a valid artifact under declared semantic and write-scope checks.",
                "scoring_rules": "Require all artifact assertions and preserve files outside the declared write scope.",
                "limitations": [
                    "Artifact checks cover only their declared properties.",
                    "Suite validity requires independent review.",
                ],
            }
        )
    if oracle == "json-tolerance/v1":
        return suite.model_copy(
            update={
                "scoring_rules": "Compare marked JSON values under declared decimal tolerances and require exact structure elsewhere.",
                "limitations": [
                    "Tolerance rules apply to explicitly selected JSON values.",
                    "Suite validity requires independent review.",
                ],
            }
        )
    return suite.model_copy(
        update={
            "measured_construct": "Complete a specified task under its declared file or simulated action contract.",
            "population": "Agents that can submit bounded files or ordered tool actions.",
            "scope": "Offline file-state and synthetic tool-state benchmarks.",
            "allowed_tools": ["Read public task inputs and submit the declared artifact."],
            "scoring_rules": "Apply the per-task oracle. Stateflow may require order and effect counts. Numeric rules apply only at declared JSON values. Artifact rules check declared properties and write scope.",
            "limitations": [
                "Stateflow replays submitted action sequences without live tool feedback.",
                "Suite validity requires independent review.",
            ],
        }
    )


def git_snapshots(
    repository: Path, before: str, after: str, paths: list[str]
) -> tuple[dict[str, str], dict[str, str], tuple[str, str]]:
    """Read selected tracked blobs from two commits without checkout or project execution."""
    import os

    git_environment = dict(
        os.environ,
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
    )
    git_environment.pop("GIT_DIR", None)
    git_environment.pop("GIT_WORK_TREE", None)

    def git(*args: str) -> bytes:
        return subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(repository), *args],
            capture_output=True,
            check=True,
            timeout=15,
            env=git_environment,
        ).stdout

    if not paths or len(set(paths)) != len(paths):
        raise ValueError("supply one or more unique tracked paths")
    from .contracts import validate_tree

    validate_tree(dict.fromkeys(paths))
    commits = tuple(
        git("rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}").decode().strip()
        for revision in (before, after)
    )
    states = []
    for commit in commits:
        state: dict[str, str] = {}
        for line in git("ls-tree", "-z", commit, "--", *paths).split(b"\x00"):
            if not line:
                continue
            metadata, path_bytes = line.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            path = path_bytes.decode()
            if path not in paths or kind != "blob" or mode != "100644":
                raise ValueError(
                    "snapshot must contain only explicitly selected regular text blobs"
                )
            if not re.fullmatch(r"[0-9a-f]{40,64}", oid):
                raise ValueError("unexpected git object ID")
            if int(git("cat-file", "-s", oid)) > 250_000:
                raise ValueError("snapshot blob exceeds size limit")
            state[path] = git("cat-file", "blob", oid).decode()
        states.append(state)
    if set(paths) != states[0].keys() | states[1].keys():
        raise ValueError("each selected path must exist in at least one snapshot")
    return states[0], states[1], (commits[0], commits[1])
