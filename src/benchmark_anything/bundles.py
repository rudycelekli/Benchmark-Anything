"""Checksummed directory bundles with physically separate evaluator material."""

from __future__ import annotations

import os
import tempfile
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from .contracts import (
    BenchmarkCase,
    Contract,
    Digest,
    PrivateTask,
    PublicTask,
    Review,
    Suite,
    canonical,
    canonical_chunks,
    digest,
    identity_key,
    oracle_profile,
    strict_json,
)
from .evaluator import audit, bind
from .locking import exclusive_sidecar

MAX_BUNDLE_BYTES = 256_000_000


class PublicBundle(Contract):
    kind: Literal["public"] = "public"
    suite: Suite
    tasks: Annotated[list[PublicTask], Field(min_length=1, max_length=10_000)]


class PrivateBundle(Contract):
    kind: Literal["private"] = "private"
    suite_digest: Digest
    tasks: Annotated[list[PrivateTask], Field(min_length=1, max_length=10_000)]
    reviews: list[Review]


class Manifest(Contract):
    schema_version: Literal["1"] = "1"
    payload_sha256: Digest
    kind: Literal["private", "public"]


def read_json(path: Path, limit: int | None = None) -> object:
    if limit is None:
        limit = MAX_BUNDLE_BYTES
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"{path.name} exceeds size limit")
    return strict_json(data)


def atomic_json(path: Path, value: object, *, limit: int | None = None) -> None:
    descriptor, raw_path = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temp = Path(raw_path)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            if limit is None:
                stream.write(canonical(value))
            else:
                size = 1  # Trailing newline.
                for chunk in canonical_chunks(value):
                    size += len(chunk)
                    if size > limit:
                        raise ValueError(f"{path.name} exceeds size limit")
                    stream.write(chunk)
            stream.write(b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def write_bundle(directory: Path, bundle: PublicBundle | PrivateBundle) -> None:
    directory.mkdir(mode=0o700, parents=True)
    _write_bundle_files(directory, bundle)


def _write_bundle_files(directory: Path, bundle: PublicBundle | PrivateBundle) -> None:
    atomic_json(directory / "bundle.json", bundle, limit=MAX_BUNDLE_BYTES)
    atomic_json(
        directory / "manifest.json", Manifest(payload_sha256=digest(bundle), kind=bundle.kind)
    )


def read_bundle(
    directory: Path, kind: Literal["public", "private"]
) -> PublicBundle | PrivateBundle:
    manifest = Manifest.model_validate(read_json(directory / "manifest.json", 4096))
    payload = read_json(directory / "bundle.json")
    if manifest.kind != kind or digest(payload) != manifest.payload_sha256:
        raise ValueError("bundle checksum or kind mismatch")
    if kind == "public":
        public = PublicBundle.model_validate(payload)
        _validate_public(public)
        return public
    return PrivateBundle.model_validate(payload)


def _validate_public(public: PublicBundle) -> None:
    if public.suite.oracle_version != oracle_profile(public.tasks):
        raise ValueError("suite oracle profile does not match its task environments")
    if len({task.id for task in public.tasks}) != len(public.tasks):
        raise ValueError("duplicate public task ID")
    if dict(Counter(task.family for task in public.tasks)) != public.suite.task_distribution:
        raise ValueError("task distribution differs from suite contract")
    fingerprints = [digest([task.domain, task.prompt, task.inputs]) for task in public.tasks]
    if len(set(fingerprints)) != len(fingerprints):
        raise ValueError("duplicate canonical task")


def matching_cases(public: PublicBundle, private: PrivateBundle) -> list[BenchmarkCase]:
    _validate_public(public)
    if private.suite_digest != digest(public):
        raise ValueError("private bundle belongs to a different public bundle")
    hidden = {task.task_id: task for task in private.tasks}
    if len(hidden) != len(private.tasks) or set(hidden) != {task.id for task in public.tasks}:
        raise ValueError("public and private task inventories differ")
    groups: dict[tuple[str, str], str] = {}
    cases = []
    for task in public.tasks:
        case = BenchmarkCase(task=task, private=hidden[task.id])
        bind(case)
        for field in ("source_group", "template_group", "rule_group"):
            key = (field, getattr(case.private, field))
            if groups.setdefault(key, task.split) != task.split:
                raise ValueError(f"{field} spans multiple splits")
        cases.append(case)
    reviews: set[tuple[str, str]] = set()
    task_index = {task.id: task for task in public.tasks}
    for review in private.reviews:
        key = (review.task_id, identity_key(review.reviewer))
        task = task_index.get(review.task_id)
        if task is None or digest(task) != review.task_digest or key in reviews:
            raise ValueError("review references a stale, unknown or already reviewed task")
        private_task = hidden[review.task_id]
        if key[1] in {
            identity_key(private_task.oracle.author),
            identity_key(private_task.witness.author),
        }:
            raise ValueError("task reviewer must differ from the oracle and witness authors")
        reviews.add(key)
    return cases


def export(
    directory: Path, suite: Suite, cases: list[BenchmarkCase], reviews: list[Review] | None = None
) -> tuple[PublicBundle, PrivateBundle]:
    public = PublicBundle(suite=suite, tasks=[case.task for case in cases])
    private = PrivateBundle(
        suite_digest=digest(public), tasks=[case.private for case in cases], reviews=reviews or []
    )
    matching_cases(public, private)
    for case in cases:
        if not audit(case)["passed"]:
            raise ValueError(f"{case.task.id}: evaluator controls failed")
    publishable = [task for task in public.tasks if task.split != "protected"]
    with _staged_directory(directory) as staging:
        if len(publishable) != len(public.tasks):
            write_bundle(staging / "operator", public)
            if publishable:
                distribution = dict(Counter(task.family for task in publishable))
                projection = PublicBundle(
                    suite=suite.model_copy(
                        update={
                            "task_distribution": distribution,
                            "oracle_version": oracle_profile(publishable),
                        }
                    ),
                    tasks=publishable,
                )
                write_bundle(staging / "public", projection)
        else:
            write_bundle(staging / "public", public)
        write_bundle(staging / "private", private)
    return public, private


def load_workspace(directory: Path) -> tuple[PublicBundle, PrivateBundle]:
    operator_dir = directory / "operator"
    public = read_bundle(operator_dir if operator_dir.is_dir() else directory / "public", "public")
    private = read_bundle(directory / "private", "private")
    assert isinstance(public, PublicBundle) and isinstance(private, PrivateBundle)
    matching_cases(public, private)
    return public, private


def export_public(directory: Path, destination: Path) -> PublicBundle:
    public = read_bundle(directory / "public", "public")
    assert isinstance(public, PublicBundle)
    if any(task.split == "protected" for task in public.tasks):
        raise ValueError("public export contains protected prompts")
    with _staged_directory(destination) as staging:
        _write_bundle_files(staging, public)
    return public


@contextmanager
def _staged_directory(destination: Path) -> Iterator[Path]:
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with exclusive_sidecar(Path(str(destination) + ".export.lock")):
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"bundle destination exists: {destination}")
        with tempfile.TemporaryDirectory(
            dir=destination.parent, prefix=".benchmark-export-"
        ) as temp:
            staging = Path(temp) / "bundle"
            staging.mkdir(mode=0o700)
            yield staging
            staging.rename(destination)
