"""Render a standalone browser ballot from a blinded review packet."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .blind_review import ReviewLabel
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


class AdjudicationCandidate(ReviewCandidate):
    original_labels: Annotated[list[ReviewLabel], Field(min_length=2, max_length=2)]

    @model_validator(mode="after")
    def unresolved(self) -> AdjudicationCandidate:
        left, right = self.original_labels
        if left.label == right.label and left.label != "abstain":
            raise ValueError("adjudication candidates must be unresolved")
        return self


class AdjudicationPacket(Contract):
    schema_version: Literal["blind-adjudication-packet/v1"]
    packet_sha256: Digest
    projection_sha256: Digest
    ballot_sha256: Annotated[list[Digest], Field(min_length=2, max_length=2)]
    tasks: Annotated[dict[Digest, ReviewTask], Field(max_length=10_000)]
    candidates: Annotated[dict[Digest, AdjudicationCandidate], Field(max_length=10_000)]


def write_review_page(packet_path: Path, destination: Path) -> None:
    if destination.suffix.lower() != ".html":
        raise ValueError("review page destination must end in .html")
    raw = read_json(packet_path, MAX_REVIEW_PAGE_PACKET_BYTES)
    if not isinstance(raw, dict):
        raise TypeError("review packet must be an object")
    packet: ReviewPacket | AdjudicationPacket
    if raw.get("schema_version") == "blind-adjudication-packet/v1":
        packet = AdjudicationPacket.model_validate(raw)
        checksum_field = "projection_sha256"
        if len(set(packet.ballot_sha256)) != 2:
            raise ValueError("adjudication requires two distinct ballot digests")
        if not packet.candidates:
            raise ValueError("there are no candidates to adjudicate")
    else:
        packet = ReviewPacket.model_validate(raw)
        checksum_field = "packet_sha256"
    if {candidate.task for candidate in packet.candidates.values()} != packet.tasks.keys():
        raise ValueError("packet task references differ from its task inventory")
    payload = {key: value for key, value in raw.items() if key != checksum_field}
    if digest(payload) != raw[checksum_field]:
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
