"""Capture selected inert text files from two authorized local snapshots."""

from __future__ import annotations

import os
import stat
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, field_validator

from .contracts import MAX_TREE_BYTES, Provenance, SourceMetadata, digest, validate_tree
from .workflow import WorkflowCapture, WorkflowCaptureSettings, WorkflowObservation

MAX_FILE_BYTES = 250_000
MAX_SELECTED_PATHS = 128


class FileCaptureConfig(WorkflowCaptureSettings):
    schema_version: Literal["file-capture-config/v1"]
    provenance: SourceMetadata
    paths: Annotated[list[str], Field(min_length=1, max_length=MAX_SELECTED_PATHS)]

    @field_validator("paths")
    @classmethod
    def portable_paths(cls, paths: list[str]) -> list[str]:
        if len(set(paths)) != len(paths):
            raise ValueError("selected snapshot paths must be unique")
        validate_tree(dict.fromkeys(paths))
        return paths


def _link_or_reparse(entry: os.stat_result) -> bool:
    return stat.S_ISLNK(entry.st_mode) or bool(
        getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _fingerprint(entry: os.stat_result) -> tuple:
    # Windows reports creation time via lstat() and change time via fstat()
    # for st_ctime_ns on recent CPython. Compare the common birth time there.
    stable_time = getattr(entry, "st_birthtime_ns", entry.st_ctime_ns)
    return (entry.st_dev, entry.st_ino, entry.st_size, entry.st_mtime_ns, stable_time)


def _selected_file(root: Path, path: str) -> tuple[Path, os.stat_result] | None:
    parts = PurePosixPath(path).parts
    location = root
    for index, part in enumerate(parts):
        location = location / part
        try:
            info = location.lstat()
        except FileNotFoundError:
            return None
        if _link_or_reparse(info):
            raise ValueError("snapshot paths cannot contain symlinks or reparse points")
        if index < len(parts) - 1:
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("snapshot path has a non-directory parent")
        elif not stat.S_ISREG(info.st_mode):
            raise ValueError("selected snapshot paths must be regular files")
    return location, info


def _snapshot(directory: Path, paths: list[str]) -> dict[str, str]:
    root = directory.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("snapshot source must be a directory")
    state = {}
    total = 0
    for path in paths:
        selected = _selected_file(root, path)
        if selected is None:
            continue
        location, initial = selected
        if initial.st_size > MAX_FILE_BYTES:
            raise ValueError("selected snapshot file exceeds the per-file limit")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        flags |= getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(location, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or _fingerprint(opened) != _fingerprint(initial):
                raise ValueError("selected snapshot file changed before reading")
            data = stream.read(MAX_FILE_BYTES + 1)
            final = os.fstat(stream.fileno())
        current = _selected_file(root, path)
        if (
            current is None
            or _fingerprint(final) != _fingerprint(initial)
            or _fingerprint(current[1]) != _fingerprint(initial)
            or final.st_ctime_ns != opened.st_ctime_ns
            or current[1].st_ctime_ns != initial.st_ctime_ns
            or len(data) != initial.st_size
        ):
            raise ValueError("selected snapshot file changed while reading")
        total += len(data)
        if total > MAX_TREE_BYTES:
            raise ValueError("snapshot exceeds the total byte limit")
        try:
            if b"\x00" in data:
                raise ValueError("NUL byte")
            state[path] = data.decode("utf-8")
        except ValueError:
            raise ValueError(f"{path}: selected snapshot file must be UTF-8 text") from None
    return state


def capture_files(before: Path, after: Path, config: FileCaptureConfig) -> WorkflowCapture:
    """Return a portable capture with only caller-listed paths."""
    config = FileCaptureConfig.model_validate(config.model_dump(mode="python"))
    paths = sorted(config.paths)
    initial, final = (_snapshot(directory, paths) for directory in (before, after))
    if set(paths) != initial.keys() | final.keys():
        raise ValueError("every selected path must exist in at least one snapshot")
    provenance = Provenance(
        **config.provenance.model_dump(mode="python"), source_sha256=digest(initial)
    )
    return WorkflowCapture(
        **config.model_dump(exclude={"paths", "provenance", "schema_version"}),
        schema_version="workflow-capture/v1",
        provenance=provenance,
        observations=[
            WorkflowObservation(id="before", kind="initial", files=initial),
            WorkflowObservation(id="after", kind="final", files=final),
        ],
    )
