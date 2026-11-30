"""Compute release decisions from the rubric and independently supplied evidence."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .contracts import Contract, Digest, Text, identity_key

Decision = Literal["ACCEPT", "REJECT", "INCONCLUSIVE"]
CriterionID = Annotated[str, Field(pattern=r"^B-(0[1-9]|1[0-9]|2[0-4])$")]


class CriterionEvidence(Contract):
    id: CriterionID
    threshold: Text
    measured_value: float | str | None = None
    denominator: Annotated[int, Field(ge=0)] | None = None
    confidence_interval: Annotated[list[float], Field(min_length=2, max_length=2)] | None = None
    evidence_sha256: Digest | None = None
    evidence_uri: Text | None = None
    owner: Text
    reviewer: Text | None = None
    status: Decision
    remediation: Text | None = None

    @model_validator(mode="after")
    def verify_evidence(self):
        if self.confidence_interval and self.confidence_interval[0] > self.confidence_interval[1]:
            raise ValueError("confidence interval bounds are reversed")
        if self.status != "INCONCLUSIVE" and (
            self.measured_value is None
            or not self.evidence_sha256
            or not self.evidence_uri
            or not self.reviewer
            or identity_key(self.reviewer) == identity_key(self.owner)
        ):
            raise ValueError(
                "a conclusive record requires a measurement, evidence and independent reviewer"
            )
        return self


class ReleaseEvidence(Contract):
    schema_version: Literal["1"] = "1"
    suite_sha256: Digest
    mandatory_criteria: Annotated[list[CriterionID], Field(min_length=1)]
    records: list[CriterionEvidence]

    @model_validator(mode="after")
    def unique_ids(self):
        if len(self.mandatory_criteria) != len(set(self.mandatory_criteria)):
            raise ValueError("mandatory criterion IDs must be unique")
        if len(self.records) != len({record.id for record in self.records}):
            raise ValueError("evidence must contain at most one record per criterion")
        return self

    def decision(self) -> dict:
        """Apply the preregistered mandatory list to reviewer decisions."""
        by_id = {record.id: record.status for record in self.records}
        outcomes = {
            criterion: by_id.get(criterion, "INCONCLUSIVE") for criterion in self.mandatory_criteria
        }
        if "REJECT" in outcomes.values() or "REJECT" in by_id.values():
            decision = "REJECT"
        elif all(status == "ACCEPT" for status in outcomes.values()):
            decision = "ACCEPT"
        else:
            decision = "INCONCLUSIVE"
        return {
            "suite_sha256": self.suite_sha256,
            "decision": decision,
            "mandatory_criteria": outcomes,
        }
