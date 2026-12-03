"""Regrade one frozen blinded panel across two oracle configurations."""

from collections import Counter
from email.parser import BytesHeaderParser
from hashlib import file_digest, sha256
from pathlib import Path
from typing import Annotated, Literal
from zipfile import BadZipFile, ZipFile

from pydantic import Field, TypeAdapter

from . import __version__
from .blind_review import (
    BlindAdjudication,
    BlindReviewLabels,
    BlindReviewPlan,
    audit_blind_panel,
    make_review_packet,
)
from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import Attempt, BenchmarkCase, Contract, Digest, digest, identity_key
from .evaluator import judge

Bundle = tuple[PublicBundle, PrivateBundle]
Count = Annotated[int, Field(ge=0, le=10_000)]


class OracleComparisonCriteria(Contract):
    minimum_valid_pairs: Annotated[int, Field(ge=1, le=10_000)] = 1
    minimum_invalid_pairs: Annotated[int, Field(ge=1, le=10_000)] = 1
    minimum_fixed: Count = 1
    maximum_regressions: Count = 0
    maximum_false_accepts: Count = 0
    maximum_false_rejects: Count = 0


class _RegistrationFields(Contract):
    package_version: str
    baseline_sha256: Digest
    challenger_sha256: Digest
    packet_sha256: Digest
    criteria: OracleComparisonCriteria


class OracleComparisonRegistration(_RegistrationFields):
    """Historical version-only registration."""

    schema_version: Literal["oracle-comparison-registration/v1"]


class OracleComparisonRegistrationV2(_RegistrationFields):
    schema_version: Literal["oracle-comparison-registration/v2"]
    evaluator_code_sha256: Digest


Registration = Annotated[
    OracleComparisonRegistration | OracleComparisonRegistrationV2,
    Field(discriminator="schema_version"),
]
REGISTRATION_ADAPTER = TypeAdapter(Registration)
MAX_WHEEL_METADATA_BYTES = 1_000_000
MAX_WHEEL_CODE_BYTES = 16_000_000
WHEEL_PACKAGE = "benchmark_anything/"


def _evaluator_code_sha256() -> str:
    root = Path(__file__).resolve().parent
    files = {
        file.relative_to(root).as_posix(): sha256(file.read_bytes()).hexdigest()
        for file in root.rglob("*")
        if file.suffix in {".py", ".html"} and file.is_file()
    }
    return digest(files)


def _verify_frozen_registration(registration: Registration, frozen_sha256: str) -> Registration:
    validated = REGISTRATION_ADAPTER.validate_python(registration.model_dump(mode="python"))
    if digest(validated) != frozen_sha256:
        raise ValueError("registration digest differs from the frozen value")
    return validated


def verify_registered_wheel(
    registration: Registration,
    registration_sha256: str,
    wheel: Path,
    wheel_sha256: str,
) -> dict:
    """Check a pinned wheel without installing it or accessing protected study data."""
    registration = _verify_frozen_registration(registration, registration_sha256)
    code_sha256 = None
    with wheel.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != wheel_sha256:
            raise ValueError("wheel digest differs from the frozen value")
        stream.seek(0)
        try:
            with ZipFile(stream) as archive:
                entries = archive.infolist()
                if len({item.filename for item in entries}) != len(entries):
                    raise ValueError("wheel contains duplicate archive entries")
                metadata = [
                    item
                    for item in entries
                    if item.filename.count("/") == 1
                    and item.filename.endswith(".dist-info/METADATA")
                ]
                if len(metadata) != 1 or metadata[0].file_size > MAX_WHEEL_METADATA_BYTES:
                    raise ValueError("wheel must contain one bounded distribution metadata file")
                headers = BytesHeaderParser().parsebytes(archive.read(metadata[0]))
                if headers.get_all("Name") != ["benchmark-anything"]:
                    raise ValueError("wheel distribution is not benchmark-anything")
                if headers.get_all("Version") != [registration.package_version]:
                    raise ValueError("wheel package version differs from the frozen registration")
                if isinstance(registration, OracleComparisonRegistrationV2):
                    code = [
                        item
                        for item in entries
                        if item.filename.startswith(WHEEL_PACKAGE)
                        and item.filename.endswith((".py", ".html"))
                    ]
                    if not code or sum(item.file_size for item in code) > MAX_WHEEL_CODE_BYTES:
                        raise ValueError("wheel must contain a bounded evaluator code inventory")
                    code_sha256 = digest(
                        {
                            item.filename.removeprefix(WHEEL_PACKAGE): sha256(
                                archive.read(item)
                            ).hexdigest()
                            for item in code
                        }
                    )
                    if code_sha256 != registration.evaluator_code_sha256:
                        raise ValueError(
                            "wheel evaluator code differs from the frozen registration"
                        )
        except (BadZipFile, NotImplementedError, RuntimeError) as error:
            raise ValueError("wheel archive could not be read") from error
    return {
        "schema_version": "oracle-wheel-verification/v1",
        "registration_schema_version": registration.schema_version,
        "registration_sha256": registration_sha256,
        "wheel_sha256": wheel_sha256,
        "package_version": registration.package_version,
        "evaluator_code_sha256": code_sha256,
    }


def _match_tasks(
    baseline: Bundle, challenger: Bundle, plan: BlindReviewPlan
) -> dict[str, BenchmarkCase]:
    baseline_cases = {case.task.id: case for case in matching_cases(*baseline)}
    challenger_cases = {case.task.id: case for case in matching_cases(*challenger)}
    task_ids = {proposal.task_id for proposal in plan.proposals}
    committed_fields = {"oracle_ref", "witness_ref"}
    for task_id in sorted(task_ids):
        original = baseline_cases.get(task_id)
        revised = challenger_cases.get(task_id)
        if original is None or revised is None:
            raise ValueError(f"{task_id}: comparison requires the task in both workspaces")
        if original.task.model_dump(exclude=committed_fields) != revised.task.model_dump(
            exclude=committed_fields
        ):
            raise ValueError(f"{task_id}: public task changed between oracle configurations")
    return {task_id: challenger_cases[task_id] for task_id in sorted(task_ids)}


def _registration_fields(
    baseline: Bundle,
    challenger: Bundle,
    plan: BlindReviewPlan,
    criteria: OracleComparisonCriteria,
) -> dict:
    return {
        "package_version": __version__,
        "baseline_sha256": digest(baseline[0]),
        "challenger_sha256": digest(challenger[0]),
        "packet_sha256": make_review_packet(*baseline, plan)["packet_sha256"],
        "criteria": criteria,
    }


def register_oracle_comparison(
    baseline: Bundle,
    challenger: Bundle,
    plan: BlindReviewPlan,
    criteria: OracleComparisonCriteria,
) -> OracleComparisonRegistrationV2:
    """Freeze the exact comparison inputs and limits without reading labels or grading."""
    _match_tasks(baseline, challenger, plan)
    return OracleComparisonRegistrationV2(
        schema_version="oracle-comparison-registration/v2",
        evaluator_code_sha256=_evaluator_code_sha256(),
        **_registration_fields(baseline, challenger, plan, criteria),
    )


def _gate(report: dict, registration: Registration) -> dict:
    criteria = registration.criteria
    challenger = report["challenger"]
    transitions = report["transitions"]
    critical = sum(
        row["critical"] and row["challenger"]["comparison"] == "false_accept"
        for row in report["outcomes"]
    )

    def maximum(observed: int, limit: int) -> dict:
        return {
            "observed": observed,
            "maximum": limit,
            "status": "REJECT" if observed > limit else "ACCEPT",
        }

    coverage = [
        challenger["true_accept"] + challenger["false_reject"],
        challenger["true_reject"] + challenger["false_accept"],
    ]
    pending = transitions["abstain"]
    insufficient = (
        coverage[0] < criteria.minimum_valid_pairs or coverage[1] < criteria.minimum_invalid_pairs
    )
    checks = {
        "minimum_valid_pairs": {
            "observed": coverage[0],
            "minimum": criteria.minimum_valid_pairs,
            "status": "ACCEPT" if coverage[0] >= criteria.minimum_valid_pairs else "INCONCLUSIVE",
        },
        "minimum_invalid_pairs": {
            "observed": coverage[1],
            "minimum": criteria.minimum_invalid_pairs,
            "status": "ACCEPT" if coverage[1] >= criteria.minimum_invalid_pairs else "INCONCLUSIVE",
        },
        "resolved_labels": {"observed": pending, "status": "INCONCLUSIVE" if pending else "ACCEPT"},
        "minimum_fixed": {
            "observed": transitions["fixed"],
            "minimum": criteria.minimum_fixed,
            "status": (
                "ACCEPT"
                if transitions["fixed"] >= criteria.minimum_fixed
                else "INCONCLUSIVE"
                if pending or insufficient
                else "REJECT"
            ),
        },
        "maximum_regressions": maximum(transitions["regression"], criteria.maximum_regressions),
        "maximum_false_accepts": maximum(
            challenger["false_accept"], criteria.maximum_false_accepts
        ),
        "maximum_false_rejects": maximum(
            challenger["false_reject"], criteria.maximum_false_rejects
        ),
        "critical_false_accepts": maximum(critical, 0),
    }
    statuses = {check["status"] for check in checks.values()}
    decision = next(status for status in ("REJECT", "INCONCLUSIVE", "ACCEPT") if status in statuses)
    return {
        "registration_sha256": digest(registration),
        "registration_schema_version": registration.schema_version,
        "evaluator_code_sha256": (
            registration.evaluator_code_sha256
            if isinstance(registration, OracleComparisonRegistrationV2)
            else None
        ),
        "decision": decision,
        "checks": checks,
        "scope": "Fixed reviewed panel. The digest establishes identity, and the operator records timing.",
    }


def paired_transition(baseline: str, challenger: str) -> str:
    """Classify a paired change between graders against the same conclusive label."""
    if challenger == baseline:
        return "same_error" if challenger.startswith("false_") else "both_correct"
    return "regression" if challenger.startswith("false_") else "fixed"


def compare_oracles(
    baseline: tuple[PublicBundle, PrivateBundle],
    challenger: tuple[PublicBundle, PrivateBundle],
    plan: BlindReviewPlan,
    first: BlindReviewLabels,
    second: BlindReviewLabels,
    adjudication: BlindAdjudication | None = None,
    *,
    registration: Registration | None = None,
    registration_sha256: str | None = None,
) -> dict:
    """Keep the public task and submitted changes fixed while changing the oracle."""
    challenger_cases = _match_tasks(baseline, challenger, plan)
    if (registration is None) != (registration_sha256 is None):
        raise ValueError("registered comparisons require both a registration and its frozen digest")
    if registration is not None:
        registration = _verify_frozen_registration(registration, registration_sha256)
        expected = _registration_fields(baseline, challenger, plan, registration.criteria)
        if registration.model_dump(
            mode="json", exclude={"schema_version", "evaluator_code_sha256"}
        ) != _RegistrationFields(**expected).model_dump(mode="json"):
            raise ValueError("registration differs from this suite pair, packet or package version")
        if (
            isinstance(registration, OracleComparisonRegistrationV2)
            and registration.evaluator_code_sha256 != _evaluator_code_sha256()
        ):
            raise ValueError("evaluator code differs from the frozen registration")
    participants = {identity_key(first.reviewer), identity_key(second.reviewer)}
    if adjudication is not None:
        participants.add(identity_key(adjudication.adjudicator))
    for task_id, case in challenger_cases.items():
        if participants & {
            identity_key(case.private.oracle.author),
            identity_key(case.private.witness.author),
        }:
            raise ValueError(f"{task_id}: reviewer or adjudicator authored the challenger case")

    reference = audit_blind_panel(*baseline, plan, first, second, adjudication)
    proposals = {proposal.id: proposal for proposal in plan.proposals}
    outcomes = []
    baseline_counts: Counter[str] = Counter()
    challenger_counts: Counter[str] = Counter()
    transitions: Counter[str] = Counter()
    for row in reference["outcomes"]:
        proposal = proposals[row["id"]]
        case = challenger_cases[proposal.task_id]
        status = None
        original_comparison = row["comparison"]
        label = row["label"]
        if label == "abstain":
            comparison = transition = "abstain"
        else:
            attempt = Attempt(status="submitted", changes=proposal.changes)
            status, _ = judge(case.task, case.private.oracle, attempt)
            accepted = status == "pass"
            if label == "valid":
                comparison = "true_accept" if accepted else "false_reject"
            else:
                comparison = "false_accept" if accepted else "true_reject"
            transition = paired_transition(original_comparison, comparison)
        baseline_counts[original_comparison] += 1
        challenger_counts[comparison] += 1
        transitions[transition] += 1
        outcomes.append(
            {
                "id": row["id"],
                "task_id": row["task_id"],
                "kind": row["kind"],
                "label": label,
                "critical": row["critical"],
                "baseline": {"status": row["oracle_status"], "comparison": original_comparison},
                "challenger": {"status": status, "comparison": comparison},
                "transition": transition,
            }
        )

    cells = ("true_accept", "true_reject", "false_accept", "false_reject", "abstain")
    panel = reference["blinded_panel"]
    report = {
        "schema_version": "oracle-comparison/v1",
        "package_version": __version__,
        "suite_sha256": {"baseline": digest(baseline[0]), "challenger": digest(challenger[0])},
        "packet_sha256": panel["packet_sha256"],
        "ballot_sha256": panel["ballot_sha256"],
        "adjudication_sha256": panel["adjudication_sha256"],
        "matched_tasks": len(challenger_cases),
        "sampling_diagnostics": reference["sampling_diagnostics"],
        "scored_pairs": len(outcomes) - transitions["abstain"],
        "control_label_conflicts": panel["control_label_conflicts"],
        "baseline": {name: baseline_counts[name] for name in cells},
        "challenger": {name: challenger_counts[name] for name in cells},
        "transitions": {
            name: transitions[name]
            for name in ("both_correct", "same_error", "fixed", "regression", "abstain")
        },
        "critical_regressions": [
            row["id"] for row in outcomes if row["critical"] and row["transition"] == "regression"
        ],
        "outcomes": outcomes,
        "limitations": [
            "Descriptive paired counts for this fixed panel. No population inference.",
            "The report includes task IDs and grading outcomes. Keep protected results private.",
        ],
    }
    if registration is not None:
        report["gate"] = _gate(report, registration)
    return report
