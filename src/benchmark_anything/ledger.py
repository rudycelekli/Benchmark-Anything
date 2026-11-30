"""A private, durable ledger of candidate attempts for deterministic regrading."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from stat import S_ISREG
from typing import Annotated

from pydantic import Field

from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, BenchmarkCase, Contract, Digest, Result, Run, canonical, digest
from .evaluator import judge


class Observation(Contract):
    task_digest: Digest
    seconds: Annotated[float, Field(ge=0)]
    attempt: Attempt


def grade(case: BenchmarkCase, observation: Observation) -> Result:
    task = case.task
    if observation.task_digest != digest(task):
        raise ValueError(f"{task.id}: attempt belongs to a different task")
    attempt = observation.attempt
    status, detail = judge(task, case.private.oracle, attempt)
    return Result(
        task_id=task.id,
        family=task.family,
        domain=task.domain,
        status=status,
        seconds=observation.seconds,
        input_tokens=attempt.input_tokens,
        output_tokens=attempt.output_tokens,
        model=attempt.model,
        detail=detail,
        evidence_hash=digest([observation.task_digest, digest(attempt), status]),
    )


class EvidenceLedger:
    """One protocol per SQLite database. The evaluator owns database custody."""

    def __init__(self, database: sqlite3.Connection) -> None:
        self.database = database

    @classmethod
    @contextmanager
    def open(cls, path: Path, run: Run, *, readonly: bool = False) -> Iterator[EvidenceLedger]:
        try:
            existing = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not S_ISREG(existing.st_mode):
                raise ValueError("evidence ledger path must be a regular file")
        protocol = digest(run.model_dump(mode="json", exclude={"results"}))
        database = None
        try:
            if readonly:
                uri = f"{path.resolve().as_uri()}?mode=ro"
                database = sqlite3.connect(uri, uri=True, timeout=0)
            else:
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                try:
                    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    pass
                else:
                    os.close(descriptor)
                database = sqlite3.connect(path, timeout=0)
            if not readonly:
                with database:
                    database.execute(
                        "CREATE TABLE IF NOT EXISTS protocol (id INTEGER PRIMARY KEY CHECK(id = 1), "
                        "sha256 TEXT NOT NULL)"
                    )
                    database.execute(
                        "CREATE TABLE IF NOT EXISTS observations (task_id TEXT PRIMARY KEY, "
                        "body BLOB NOT NULL, sha256 TEXT NOT NULL)"
                    )
                    database.execute(
                        "INSERT OR IGNORE INTO protocol(id, sha256) VALUES (1, ?)", (protocol,)
                    )
            stored = database.execute("SELECT sha256 FROM protocol WHERE id = 1").fetchone()
            if stored != (protocol,):
                raise ValueError("evidence ledger protocol does not match this run")
            yield cls(database)
        except sqlite3.DatabaseError as error:
            raise ValueError("evidence ledger could not be opened or verified") from error
        finally:
            if database is not None:
                database.close()

    def task_ids(self) -> set[str]:
        return {row[0] for row in self.database.execute("SELECT task_id FROM observations")}

    def get(self, task_id: str) -> Observation | None:
        row = self.database.execute(
            "SELECT body, sha256 FROM observations WHERE task_id = ?", (task_id,)
        ).fetchone()
        if row is None:
            return None
        body, expected = row
        observation = Observation.model_validate_json(body)
        if digest(observation) != expected:
            raise ValueError(f"{task_id}: observation checksum mismatch")
        return observation

    def record(self, task_id: str, observation: Observation) -> None:
        with self.database:
            self.database.execute(
                "INSERT INTO observations(task_id, body, sha256) VALUES (?, ?, ?)",
                (task_id, canonical(observation), digest(observation)),
            )


def replay(public: PublicBundle, private: PrivateBundle, recorded: Run, ledger_path: Path) -> dict:
    """Re-derive verdicts from a private ledger. Performs no candidate dispatch."""
    if digest(public) != recorded.suite_digest:
        raise ValueError("run belongs to a different suite")
    cases = {
        case.task.id: case
        for case in matching_cases(public, private)
        if case.task.split == recorded.split
    }
    if set(cases) != {entry.task_id for entry in recorded.results}:
        raise ValueError("replay requires a complete run for the selected split")
    if recorded.environment.get("oracle") != public.suite.oracle_version:
        raise ValueError("oracle protocol does not match")
    mismatches = []
    with EvidenceLedger.open(ledger_path, recorded, readonly=True) as ledger:
        if ledger.task_ids() != set(cases):
            raise ValueError("evidence ledger and run inventories differ")
        for recorded_result in recorded.results:
            task_id = recorded_result.task_id
            observation = ledger.get(task_id)
            if observation is None:
                raise ValueError(f"{task_id}: observation missing")
            if grade(cases[task_id], observation) != recorded_result:
                mismatches.append(task_id)
    return {
        "schema_version": "1",
        "suite_digest": recorded.suite_digest,
        "run_digest": digest(recorded),
        "checked": len(recorded.results),
        "matched": len(recorded.results) - len(mismatches),
        "mismatches": mismatches,
    }
