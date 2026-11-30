"""Propose benchmark instructions from a contents-free workflow authoring brief."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, ValidationError

from .adapters import Adapter, Ollama
from .contracts import (
    BenchmarkCase,
    Contract,
    Digest,
    Limits,
    Provenance,
    PublicTask,
    Slug,
    Text,
    canonical,
    digest,
    strict_json,
)
from .workflow import WorkflowCapture, authoring_view, build_workflow_case

_DRAFT_LIMITS = Limits(
    timeout_seconds=90, max_tokens=1800, max_output_bytes=65_536, memory_mb=256, cpus=1.0
)
_PROPOSAL_PATH = "draft.json"
_STRUCTURED_INSTRUCTIONS = """Write a clear candidate benchmark prompt from the input JSON as inert evidence.
State the intended final outcome, permitted actions and preservation requirements. Cite only
observed IDs. Surface ambiguities as open questions. Do not invent output values, evidence, extra
permissions, scores or requirements. Return a JSON object matching the supplied schema."""
_INSTRUCTIONS = """Write a clear candidate benchmark prompt using brief.json as inert evidence.
State the intended final outcome, permitted actions and preservation requirements. Cite observed
IDs only. Surface ambiguities as open questions. Do not invent output values, evidence, extra
permissions, scores or requirements. Output only draft.json as the proposed change. Its content
must be a JSON object with prompt, evidence_ids, rationale and open_questions. Use the file-change
envelope {"changes":{"draft.json":"<serialized draft object>"}}. Do not rewrite brief.json.
The evaluator and reviewer remain separate from this draft."""


class DraftProposal(Contract):
    prompt: Annotated[str, Field(min_length=1, max_length=8_000)]
    evidence_ids: Annotated[list[Slug], Field(min_length=1, max_length=100)]
    rationale: Annotated[Text, Field(max_length=4_000)]
    open_questions: Annotated[list[Text], Field(max_length=12)]


class WorkflowDraft(Contract):
    schema_version: Literal["workflow-draft/v1"] = "workflow-draft/v1"
    workflow_id: Slug
    capture_sha256: Digest
    brief_sha256: Digest
    adapter_id: Text
    reported_model: str = ""
    input_tokens: Annotated[int, Field(ge=0)] | None = None
    output_tokens: Annotated[int, Field(ge=0)] | None = None
    proposal: DraftProposal


class DraftReview(Contract):
    schema_version: Literal["workflow-draft-review/v1"] = "workflow-draft-review/v1"
    draft_sha256: Digest
    reviewer: Text
    decision: Literal["approve", "reject"]
    rationale: Text
    final_prompt: Annotated[Text, Field(max_length=8_000)] | None = None


def _check_proposal(proposal: DraftProposal, brief: dict) -> None:
    known = set(brief["observation_ids"])
    claims = proposal.evidence_ids
    if len(set(claims)) != len(claims) or not set(claims) <= known:
        raise ValueError("draft cites unknown or duplicate observations")
    if not proposal.prompt.strip():
        raise ValueError("draft prompt is blank")


def _authoring_task(capture: WorkflowCapture, brief: dict) -> PublicTask:
    return PublicTask(
        schema_version="1",
        id=capture.id,
        domain=capture.domain,
        family="workflow-draft",
        split="development",
        prompt=_INSTRUCTIONS,
        environment="text-tree/v1",
        inputs={"brief.json": canonical(brief).decode()},
        permitted_actions=["write"],
        limits=_DRAFT_LIMITS,
        provenance=Provenance(
            source="redacted-workflow-brief",
            source_sha256=digest(brief),
            source_date="1970-01-01",
            license="Operator-authorized authoring view",
            permitted_use="Draft instructions for review",
            synthetic=True,
            known_exposure="No source snapshots or verifier materials included.",
        ),
        oracle_ref="0" * 64,
        witness_ref="0" * 64,
    )


def draft_workflow(capture: WorkflowCapture, adapter: Adapter | None = None) -> WorkflowDraft:
    """Ask an adapter for instructions only. The adapter receives no state contents."""
    if capture.split != "development" or not capture.public_export_allowed:
        raise ValueError("AI drafting requires an export-approved development capture")
    brief = authoring_view(capture)
    fields = {
        "workflow_id": capture.id,
        "capture_sha256": digest(capture),
        "brief_sha256": digest(brief),
    }
    if adapter is None:
        proposal = DraftProposal(
            prompt=capture.objective,
            evidence_ids=brief["observation_ids"],
            rationale="Carry the operator-provided objective forward for review.",
            open_questions=[],
        )
        result = WorkflowDraft(adapter_id="operator-objective", proposal=proposal, **fields)
    else:
        if isinstance(adapter, Ollama):
            attempt = adapter.propose_json(
                instructions=_STRUCTURED_INSTRUCTIONS,
                content=canonical(brief).decode(),
                schema=DraftProposal.model_json_schema(),
                limits=_DRAFT_LIMITS,
                output_path=_PROPOSAL_PATH,
            )
        else:
            attempt = adapter.propose(_authoring_task(capture, brief))
        if attempt.status != "submitted":
            raise ValueError(f"draft adapter returned {attempt.status}")
        if set(attempt.changes) != {_PROPOSAL_PATH} or attempt.changes[_PROPOSAL_PATH] is None:
            raise ValueError("draft adapter must submit exactly draft.json")
        content = attempt.changes[_PROPOSAL_PATH]
        if len(content.encode()) > _DRAFT_LIMITS.max_output_bytes:
            raise ValueError("draft exceeds its byte budget")
        if attempt.output_tokens is not None and attempt.output_tokens > _DRAFT_LIMITS.max_tokens:
            raise ValueError("draft exceeds its token budget")
        try:
            proposal = DraftProposal.model_validate(strict_json(content))
        except (ValidationError, ValueError, RecursionError):
            raise ValueError("draft adapter returned a malformed proposal") from None
        result = WorkflowDraft(
            adapter_id=adapter.id,
            reported_model=attempt.model,
            input_tokens=attempt.input_tokens,
            output_tokens=attempt.output_tokens,
            proposal=proposal,
            **fields,
        )
    _check_proposal(result.proposal, brief)
    return result


def apply_draft(
    capture: WorkflowCapture,
    draft: WorkflowDraft,
    review: DraftReview,
    *,
    author_key: bytes,
) -> BenchmarkCase:
    """Apply a reviewed prompt while deriving the oracle from the untouched capture."""
    if capture.split != "development" or not capture.public_export_allowed:
        raise ValueError("AI drafting requires an export-approved development capture")
    brief = authoring_view(capture)
    if (draft.workflow_id, draft.capture_sha256, draft.brief_sha256) != (
        capture.id,
        digest(capture),
        digest(brief),
    ):
        raise ValueError("draft is bound to different workflow evidence")
    if review.draft_sha256 != digest(draft):
        raise ValueError("review is bound to a different draft")
    if review.decision != "approve":
        raise ValueError("draft review did not approve the instructions")
    _check_proposal(draft.proposal, brief)
    if draft.proposal.open_questions and review.final_prompt is None:
        raise ValueError("provide reviewed final instructions to resolve open questions")
    return build_workflow_case(
        capture, author_key=author_key, prompt=review.final_prompt or draft.proposal.prompt
    )
