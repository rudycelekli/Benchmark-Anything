"""Render a standalone browser ballot from a blinded review packet."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .bundles import read_json
from .contracts import Contract, Digest, Limits, Text, canonical, digest

MAX_REVIEW_PAGE_PACKET_BYTES = 16_000_000


class ReviewTask(Contract):
    environment: Text
    prompt: Text
    inputs: dict[str, str]
    permitted_actions: list[Literal["write", "delete"]]
    limits: Limits


class ReviewCandidate(Contract):
    task: Digest
    changes: dict[str, str | None]


class ReviewPacket(Contract):
    schema_version: Literal["blind-review-packet/v1"]
    packet_sha256: Digest
    plan_commitment: Digest
    tasks: Annotated[dict[Digest, ReviewTask], Field(min_length=1, max_length=10_000)]
    candidates: Annotated[dict[Digest, ReviewCandidate], Field(min_length=1, max_length=10_000)]

    @model_validator(mode="after")
    def match_task_references(self) -> ReviewPacket:
        if {candidate.task for candidate in self.candidates.values()} != self.tasks.keys():
            raise ValueError("packet task references differ from its task inventory")
        return self


def write_review_page(packet_path: Path, destination: Path) -> None:
    if destination.suffix.lower() != ".html":
        raise ValueError("review page destination must end in .html")
    raw = read_json(packet_path, MAX_REVIEW_PAGE_PACKET_BYTES)
    packet = ReviewPacket.model_validate(raw)
    payload = {key: value for key, value in raw.items() if key != "packet_sha256"}
    if digest(payload) != packet.packet_sha256:
        raise ValueError("review packet digest mismatch")

    template = Path(__file__).with_name("review_page.html").read_text(encoding="utf-8")
    # A literal '<' inside the JSON could close the script data element.
    data = canonical(raw).decode("utf-8").replace("<", r"\u003c")
    page = template.replace("@@PACKET@@", data, 1).encode("utf-8")
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(page)
    except OSError:
        destination.unlink(missing_ok=True)
        raise
