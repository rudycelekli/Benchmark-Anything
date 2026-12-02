"""Render blinded review packets and check returned ballots offline."""

from __future__ import annotations

import os
from difflib import unified_diff
from io import StringIO
from itertools import islice
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .blind_review import BlindAdjudication, BlindReviewLabels, ReviewLabel
from .bundles import read_json
from .contracts import Contract, Digest, Limits, Text, canonical, digest

MAX_REVIEW_PAGE_PACKET_BYTES = 16_000_000
MAX_DIFF_FILE_CHARS = 64_000
MAX_DIFF_LINES = 180
MAX_DIFF_COMPARISONS = 8_000_000
MAX_DIFF_TOTAL_CHARS = 256_000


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


def _review_diffs(packet: ReviewPacket | AdjudicationPacket) -> dict:
    """Return bounded, display-only diffs. Original text remains in the packet."""
    previews: dict[str, dict] = {}
    remaining_comparisons = MAX_DIFF_COMPARISONS
    remaining_chars = MAX_DIFF_TOTAL_CHARS
    for candidate_id, candidate in sorted(packet.candidates.items()):
        inputs = packet.tasks[candidate.task].inputs
        for path, after in sorted(candidate.changes.items()):
            before = inputs.get(path)
            if before is None or after is None or before == after:
                continue
            if max(len(before), len(after)) > MAX_DIFF_FILE_CHARS:
                continue
            scanned = len(before) + len(after)
            if scanned > remaining_comparisons or remaining_chars <= 0:
                continue
            remaining_comparisons -= scanned
            work = (before.count("\n") + 1) * (after.count("\n") + 1)
            if work > remaining_comparisons or remaining_chars <= 0:
                continue
            remaining_comparisons -= work
            lines = list(
                islice(
                    unified_diff(StringIO(before).readlines(), StringIO(after).readlines()),
                    MAX_DIFF_LINES + 3,
                )
            )
            body = [
                line.removesuffix("\n").replace("\r", r"\r")
                if line.endswith("\n")
                else line + "\n\\ No newline at end of file"
                for line in lines[2 : MAX_DIFF_LINES + 2]
            ]
            preview = "\n".join(body)
            if len(preview) <= remaining_chars:
                remaining_chars -= len(preview)
                previews.setdefault(candidate_id, {})[path] = {
                    "text": preview,
                    "truncated": len(lines) > MAX_DIFF_LINES + 2,
                }
    return previews


def _load_review_packet(packet_path: Path) -> tuple[ReviewPacket | AdjudicationPacket, dict]:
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
    return packet, raw


def validate_ballot(packet_path: Path, ballot_path: Path) -> dict:
    """Check a completed record against its blinded packet without running the grader."""
    packet, _ = _load_review_packet(packet_path)
    raw = read_json(ballot_path)
    record: BlindAdjudication | BlindReviewLabels
    if isinstance(packet, AdjudicationPacket):
        record = BlindAdjudication.model_validate(raw)
        if sorted(record.ballot_sha256) != sorted(packet.ballot_sha256):
            raise ValueError("adjudication belongs to different original ballots")
    else:
        record = BlindReviewLabels.model_validate(raw)
    if record.packet_sha256 != packet.packet_sha256:
        raise ValueError("record belongs to a different review packet")
    if record.labels.keys() != packet.candidates.keys():
        raise ValueError("record must cover every packet candidate exactly once")
    return {
        "schema_version": "blind-ballot-intake/v1",
        "record_type": record.schema_version,
        "record_sha256": digest(record),
        "packet_sha256": packet.packet_sha256,
        "candidate_count": len(record.labels),
    }


def write_review_page(packet_path: Path, destination: Path) -> None:
    if destination.suffix.lower() != ".html":
        raise ValueError("review page destination must end in .html")
    packet, raw = _load_review_packet(packet_path)
    template = Path(__file__).with_name("review_page.html").read_text(encoding="utf-8")
    # A literal '<' inside the JSON could close the script data element.
    data = canonical(raw).decode("utf-8").replace("<", r"\u003c")
    previews = canonical(_review_diffs(packet)).decode("utf-8").replace("<", r"\u003c")
    page = template.replace("@@DIFFS@@", previews, 1).replace("@@PACKET@@", data, 1).encode("utf-8")
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(page)
    except OSError:
        destination.unlink(missing_ok=True)
        raise
