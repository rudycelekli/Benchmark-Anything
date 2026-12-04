"""CLI for authoring, auditing, running and exporting benchmark suites."""

from __future__ import annotations

import argparse
import hashlib
import os
import secrets
import subprocess
import sys
from datetime import date
from pathlib import Path

from filelock import Timeout
from pydantic import TypeAdapter, ValidationError

from . import __version__
from .adapters import Anthropic, DockerAgent, NoOp, Ollama, OpenAI
from .artifact_rubrics import (
    Rubric,
    RubricPanel,
    RubricReport,
    aggregate_rubric,
    panel_review_digest,
)
from .artifact_workflow import (
    MAX_SCENARIO_BYTES as MAX_ARTIFACT_SCENARIO_BYTES,
)
from .artifact_workflow import (
    ArtifactScenario,
    build_artifact_case,
)
from .authoring import generate, git_snapshots, make_case, suite_for
from .baseline import run_baseline
from .bundles import atomic_json, export, export_public, load_workspace, matching_cases, read_json
from .composition import append_reviews, compose
from .contracts import (
    Attempt,
    BenchmarkCase,
    Provenance,
    PublicTask,
    Review,
    Run,
    Split,
    Suite,
    canonical,
    digest,
    identity_key,
    proposal_transport_limit,
)
from .datasets import DatasetConfig, DatasetRow, import_dataset
from .demo import run_demo
from .diversity import audit_diversity
from .evaluator import audit, judge
from .governance import ReleaseEvidence
from .ledger import replay
from .locking import exclusive_sidecar
from .repeated import pass_at_k
from .reporting import compare, markdown, summarize
from .runner import run
from .state_machine import ActionSequence, StateSpec
from .state_workflow import MAX_SCENARIO_BYTES, StateScenario, build_state_case, trace_stateflow
from .workflow import MAX_CAPTURE_BYTES, WorkflowCapture, build_workflow_case
from .workflow_author import DraftReview, WorkflowDraft, apply_draft, draft_workflow


def _emit(data: object) -> None:
    print(canonical(data).decode())


def _author(args: argparse.Namespace) -> None:
    if args.fixture:
        record = read_json(args.fixture, 2_000_000)
        if not isinstance(record, dict):
            raise ValueError("fixture must be a JSON object")
        fields = {
            "task_id",
            "domain",
            "family",
            "prompt",
            "before",
            "after",
            "source",
            "license",
            "source_date",
            "permitted_use",
            "synthetic",
            "known_exposure",
            "source_group",
            "template_group",
            "rule_group",
            "json_paths",
        }
        if record.keys() != fields:
            raise ValueError("fixture fields differ from the author fixture contract")
    else:
        before, after, revisions = git_snapshots(
            args.repository, args.before, args.after, args.path
        )
        record = {
            "task_id": args.id,
            "domain": "repository",
            "family": args.family,
            "prompt": args.prompt,
            "before": before,
            "after": after,
            "source": f"{args.source}@{revisions[0]}..{revisions[1]}",
            "source_group": args.source_group or f"repo-{digest(identity_key(args.source))}",
            "template_group": args.template_group or args.family,
            "rule_group": args.rule_group or args.family,
            "source_date": date.today().isoformat(),
            "license": args.license,
            "permitted_use": args.permitted_use,
            "synthetic": False,
            "known_exposure": args.known_exposure,
            "json_paths": args.json_path,
        }
    provenance = Provenance(
        source=record.pop("source"),
        source_sha256=digest([record["before"], record["after"]]),
        license=record.pop("license"),
        source_date=record.pop("source_date"),
        permitted_use=record.pop("permitted_use"),
        synthetic=record.pop("synthetic"),
        known_exposure=record.pop("known_exposure"),
    )
    case = make_case(**record, provenance=provenance, author_key=secrets.token_bytes(32))
    suite = suite_for([case], seed=0, suite_id=case.task.id)
    export(args.out, suite, [case])
    _emit({"out": str(args.out), "generated": 1, "split": "development"})


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="benchmark-anything", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    demo = commands.add_parser("demo", help="try an offline benchmark bundled in the wheel")
    demo.add_argument("--out", type=Path, help="optionally export a demo workspace")
    demo.add_argument("--format", choices=["text", "json"], default="text")

    ci_demo = commands.add_parser("ci-demo", help="try offline evaluator regression from the wheel")
    ci_demo.add_argument("--out", type=Path, help="retain the example in a new directory")

    baseline = commands.add_parser("baseline", help="run and replay the offline synthetic pilot")
    baseline.add_argument("--out", type=Path, help="save evidence in a new directory")

    from .starter import CATALOG

    starter = commands.add_parser("starter", help="list or create editable benchmark starters")
    starter.add_argument("kind", nargs="?", choices=CATALOG)
    starter.add_argument("--out", type=Path)

    generation = commands.add_parser("generate", help="generate synthetic development fixtures")
    generation.add_argument("--out", type=Path, required=True)
    generation.add_argument("--seed", type=int, default=0)
    generation.add_argument("--per-family", type=int, default=1)

    author = commands.add_parser("author", help="build a development case from authorized inputs")
    source = author.add_mutually_exclusive_group(required=True)
    source.add_argument("--fixture", type=Path)
    source.add_argument("--repository", type=Path)
    for option in (
        "before",
        "after",
        "id",
        "family",
        "prompt",
        "source",
        "license",
        "permitted-use",
        "known-exposure",
    ):
        author.add_argument(f"--{option}")
    author.add_argument("--source-group", help="canonical repository group, for known aliases")
    author.add_argument("--template-group", help="canonical template group")
    author.add_argument("--rule-group", help="canonical underlying rule group")
    author.add_argument("--path", action="append", default=[])
    author.add_argument("--json-path", action="append", default=[])
    author.add_argument("--out", type=Path, required=True)

    capture = commands.add_parser("capture-files", help="record selected before and after files")
    capture.add_argument("--before", type=Path, required=True)
    capture.add_argument("--after", type=Path, required=True)
    capture.add_argument("--config", type=Path, required=True)
    capture.add_argument("--out", type=Path, required=True)

    workflow = commands.add_parser("workflow", help="compile an authorized recorded file workflow")
    workflow.add_argument("capture", type=Path)
    workflow.add_argument("--out", type=Path, required=True)

    state = commands.add_parser(
        "state-workflow", help="compile an authorized simulated tool workflow"
    )
    state.add_argument("scenario", type=Path)
    state.add_argument("--out", type=Path, required=True)

    artifact = commands.add_parser(
        "artifact-workflow", help="compile a text and JSON deliverable with acceptance rules"
    )
    artifact.add_argument("scenario", type=Path)
    artifact.add_argument("--out", type=Path, required=True)

    rubric = commands.add_parser(
        "grade-rubric", help="aggregate independent artifact review evidence"
    )
    rubric.add_argument("--rubric", type=Path, required=True)
    rubric.add_argument("--panel", type=Path, required=True)
    rubric.add_argument("--artifact", type=Path, required=True)
    panel_digest = commands.add_parser(
        "rubric-panel-digest", help="bind adjudication to original reviews"
    )
    panel_digest.add_argument("panel", type=Path)

    draft = commands.add_parser("draft-workflow", help="propose instructions for operator review")
    draft.add_argument("capture", type=Path)
    draft.add_argument("--out", type=Path, required=True)
    _adapter_flags(
        draft,
        ["operator", "ollama", "docker", "openai", "anthropic"],
        "operator",
        "authorize sending the redacted authoring brief to the provider",
    )

    review_draft = commands.add_parser("review-draft", help="compile an explicitly approved draft")
    review_draft.add_argument("capture", type=Path)
    review_draft.add_argument("--draft", type=Path, required=True)
    review_draft.add_argument("--review", type=Path, required=True)
    review_draft.add_argument("--out", type=Path, required=True)

    dataset = commands.add_parser("import-dataset", help="import authorized answer-labeled JSONL")
    dataset.add_argument("rows", type=Path)
    dataset.add_argument("--config", type=Path, required=True)
    dataset.add_argument("--out", type=Path, required=True)

    for name in ("validate", "audit", "run", "export"):
        command = commands.add_parser(name)
        command.add_argument("workspace", type=Path)
    verifier = commands.add_parser("verify", help="judge an external proposal as the evaluator")
    verifier.add_argument("workspace", type=Path)
    verifier.add_argument("--task", required=True)
    verifier.add_argument("--proposal", required=True, type=Path)
    probe = commands.add_parser(
        "probe-json-layout", help="detect evaluator sensitivity to JSON whitespace and key order"
    )
    probe.add_argument("workspace", type=Path)
    probe.add_argument("--task", required=True)
    probe.add_argument("--proposal", required=True, type=Path)
    probe.add_argument("--json-path", dest="json_paths", action="append", required=True)
    probe.add_argument("--include-key-order", action="store_true")
    probe.add_argument("--fail-on-flip", action="store_true")
    trace = commands.add_parser(
        "trace-state", help="inspect a stateflow verdict and simulated events"
    )
    trace.add_argument("workspace", type=Path)
    trace.add_argument("--task", required=True)
    trace.add_argument("--proposal", required=True, type=Path)
    composer = commands.add_parser("compose", help="freeze cases from existing workspaces")
    composer.add_argument("--workspace", type=Path, action="append", required=True)
    composer.add_argument("--suite", type=Path, required=True, help="suite contract JSON")
    composer.add_argument("--assignments", type=Path, help="complete task ID to split mapping")
    composer.add_argument("--out", type=Path, required=True)

    reviewer = commands.add_parser(
        "attach-reviews", help="append reviews in a new evaluator workspace"
    )
    reviewer.add_argument("workspace", type=Path)
    reviewer.add_argument("--reviews", type=Path, required=True)
    reviewer.add_argument("--out", type=Path, required=True)

    diversity = commands.add_parser(
        "audit-diversity", help="screen task overlap and split allocation"
    )
    diversity.add_argument("workspace", type=Path)
    diversity.add_argument("--threshold", type=float, default=0.8)
    diversity.add_argument("--max-pairs", type=int, default=20_000)
    diversity.add_argument("--max-findings", type=int, default=200)

    oracle = commands.add_parser("audit-oracle", help="audit a reviewer-labeled candidate panel")
    oracle.add_argument("workspace", type=Path)
    oracle.add_argument("--panel", type=Path, required=True)

    packet = commands.add_parser(
        "oracle-review-packet", help="project a private oracle review plan into a blinded packet"
    )
    packet.add_argument("workspace", type=Path)
    packet.add_argument("--plan", type=Path, required=True)

    sampling = commands.add_parser(
        "oracle-sampling-preflight", help="check group overlap before an oracle study is scored"
    )
    sampling.add_argument("workspace", type=Path)
    sampling.add_argument("--plan", type=Path, required=True)

    review_page = commands.add_parser(
        "oracle-review-page", help="render a blinded review or adjudication packet for offline use"
    )
    review_page.add_argument("packet", type=Path)
    review_page.add_argument("--out", type=Path, required=True)

    ballot = commands.add_parser(
        "oracle-validate-ballot", help="check a completed ballot against its blinded packet"
    )
    ballot.add_argument("packet", type=Path)
    ballot.add_argument("--ballot", type=Path, required=True)

    blinded = commands.add_parser("audit-blind-review", help="audit packet-bound reviewer labels")
    blinded.add_argument("workspace", type=Path)
    blinded.add_argument("--plan", type=Path, required=True)
    blinded.add_argument("--labels", type=Path, required=True)

    adjudication_packet = commands.add_parser(
        "oracle-adjudication-packet", help="project unresolved reviews without running the grader"
    )
    adjudication_packet.add_argument("workspace", type=Path)
    adjudication_packet.add_argument("--plan", type=Path, required=True)
    adjudication_packet.add_argument("--labels", type=Path, nargs=2, required=True)

    panel = commands.add_parser("audit-blind-panel", help="audit two blinded reviewer ballots")
    panel.add_argument("workspace", type=Path)
    panel.add_argument("--plan", type=Path, required=True)
    panel.add_argument("--labels", type=Path, nargs=2, required=True)
    panel.add_argument("--adjudication", type=Path)

    comparison = commands.add_parser(
        "compare-oracles",
        help="compare two grading configurations on the same reviewed submissions",
    )
    comparison.add_argument("workspace", type=Path, help="baseline workspace that owns the panel")
    comparison.add_argument("challenger", type=Path)
    comparison.add_argument("--plan", type=Path, required=True)
    comparison.add_argument("--labels", type=Path, nargs=2, required=True)
    comparison.add_argument("--adjudication", type=Path)
    comparison.add_argument("--registration", type=Path)
    comparison.add_argument("--registration-sha256")

    registration = commands.add_parser(
        "register-oracle-comparison", help="freeze a matched evaluator comparison and its criteria"
    )
    registration.add_argument("workspace", type=Path, help="baseline workspace that owns the panel")
    registration.add_argument("challenger", type=Path)
    registration.add_argument("--plan", type=Path, required=True)
    registration.add_argument("--criteria", type=Path, required=True)

    verify_wheel = commands.add_parser(
        "oracle-verify-wheel", help="verify a registered evaluator wheel before installing it"
    )
    verify_wheel.add_argument("wheel", type=Path)
    verify_wheel.add_argument("--wheel-sha256", required=True)
    verify_wheel.add_argument("--registration", type=Path, required=True)
    verify_wheel.add_argument("--registration-sha256", required=True)

    external = commands.add_parser(
        "compare-external-oracle", help="pair native and imported grader verdicts"
    )
    external.add_argument("workspace", type=Path)
    external.add_argument("--plan", type=Path, required=True)
    external.add_argument("--labels", type=Path, nargs=2, required=True)
    external.add_argument("--adjudication", type=Path)
    external.add_argument("--verdicts", type=Path, required=True)

    freeze = commands.add_parser(
        "freeze-regression", help="validate expected verdicts and write a frozen manifest"
    )
    freeze.add_argument("workspace", type=Path)
    freeze.add_argument("--plan", type=Path, required=True)
    freeze.add_argument("--out", type=Path, required=True)

    regression = commands.add_parser(
        "check-regression", help="check fixed evaluator verdicts for CI"
    )
    regression.add_argument("workspace", type=Path)
    regression.add_argument("--manifest", type=Path, required=True)

    compare_regression = commands.add_parser(
        "compare-regression-reports", help="verify verdict parity across two frozen CI reports"
    )
    compare_regression.add_argument("baseline", type=Path)
    compare_regression.add_argument("reproduction", type=Path)
    compare_regression.add_argument(
        "--manifest", type=Path, help="verify both reports against this frozen manifest"
    )

    manifest_diff = commands.add_parser(
        "compare-regression-manifests", help="review changes to frozen evaluator checks"
    )
    manifest_diff.add_argument("baseline", type=Path)
    manifest_diff.add_argument("candidate", type=Path)
    manifest_diff.add_argument("--fail-on-change", action="store_true")

    reproducibility = commands.add_parser("replay", help="regrade private recorded attempts")
    reproducibility.add_argument("workspace", type=Path)
    reproducibility.add_argument("--run", type=Path, required=True)
    reproducibility.add_argument("--evidence", type=Path, required=True)

    exporter = commands.choices["export"]
    exporter.add_argument("--out", type=Path, required=True)

    runner = commands.choices["run"]
    runner.add_argument(
        "--split", choices=["development", "regression", "protected"], default="development"
    )
    _adapter_flags(
        runner,
        ["noop", "ollama", "docker", "openai", "anthropic"],
        "noop",
        "authorize sending this split's task inputs to the provider",
    )
    runner.add_argument("--out", type=Path, required=True)
    runner.add_argument("--evidence", type=Path, help="private SQLite proposal ledger")
    runner.add_argument("--replicate", default="primary", help="replicate identifier")

    reporter = commands.add_parser("report")
    reporter.add_argument("run", type=Path)
    reporter.add_argument("--format", choices=["json", "markdown"], default="markdown")

    comparison = commands.add_parser("compare")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("candidate", type=Path)
    comparison.add_argument("--resamples", type=int, default=2000)
    comparison.add_argument("--seed", type=int, default=0)

    repetition = commands.add_parser("pass-at-k", help="estimate pass@k from replicate runs")
    repetition.add_argument("runs", type=Path, nargs="+")
    repetition.add_argument("-k", type=int, required=True)

    decision = commands.add_parser("decision", help="aggregate independent criterion evidence")
    decision.add_argument("evidence", type=Path)

    schema = commands.add_parser("schema")
    schema.add_argument(
        "object",
        choices=[
            "suite",
            "task",
            "case",
            "run",
            "review",
            "release-evidence",
            "evaluator-regression",
            "evaluator-regression-plan",
            "evaluator-regression-report",
            "candidate-panel",
            "blind-review-plan",
            "oracle-comparison-criteria",
            "oracle-comparison-registration",
            "external-oracle-verdicts",
            "blind-review-labels",
            "blind-review-adjudication",
            "workflow-capture",
            "file-capture-config",
            "workflow-draft",
            "workflow-review",
            "dataset-config",
            "dataset-row",
            "state-scenario",
            "artifact-scenario",
            "state-spec",
            "state-actions",
            "artifact-rubric",
            "rubric-panel",
            "rubric-report",
        ],
    )
    return parser


def _adapter_flags(parser, choices, default, disclosure):
    parser.add_argument("--adapter", choices=choices, default=default)
    parser.add_argument("--image")
    parser.add_argument("--agent-arg", action="append", default=[])
    parser.add_argument("--model")
    parser.add_argument("--authorize-provider", action="store_true", help=disclosure)


def _adapter(args: argparse.Namespace, parser: argparse.ArgumentParser):
    if args.adapter == "noop":
        return NoOp()
    if args.adapter == "ollama":
        if not args.model:
            parser.error("--model is required for Ollama")
        return Ollama.from_installed(args.model)
    if args.adapter == "docker":
        if not args.image:
            parser.error("--image is required for Docker")
        return DockerAgent(args.image, tuple(args.agent_arg))
    if not args.model or not args.authorize_provider:
        parser.error("--model and --authorize-provider are required for remote adapters")
    key_name = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}[args.adapter]
    if not os.environ.get(key_name):
        parser.error(f"{key_name} is required for this adapter")
    return {"openai": OpenAI, "anthropic": Anthropic}[args.adapter](args.model)


def _workflow_command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    capture = WorkflowCapture.model_validate(read_json(args.capture, MAX_CAPTURE_BYTES))
    if args.command == "draft-workflow":
        args.out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with exclusive_sidecar(Path(str(args.out) + ".lock")):
            if args.out.exists() or args.out.is_symlink():
                raise FileExistsError(f"draft destination exists: {args.out}")
            adapter = None if args.adapter == "operator" else _adapter(args, parser)
            draft = draft_workflow(capture, adapter)
            atomic_json(args.out, draft)
        _emit(
            {
                "out": str(args.out),
                "draft_sha256": digest(draft),
                "adapter": draft.adapter_id,
                "status": "awaiting-review",
            }
        )
        return
    author_key = secrets.token_bytes(32)
    evidence = {}
    if args.command == "review-draft":
        draft = WorkflowDraft.model_validate(read_json(args.draft, 200_000))
        review = DraftReview.model_validate(read_json(args.review, 100_000))
        case = apply_draft(capture, draft, review, author_key=author_key)
        evidence = {"draft_sha256": digest(draft), "review_sha256": digest(review)}
    else:
        case = build_workflow_case(capture, author_key=author_key)
    suite = suite_for([case], seed=0, suite_id=case.task.id)
    bundle, _ = export(args.out, suite, [case])
    _emit(
        {"out": str(args.out), "suite_sha256": digest(bundle), "split": case.task.split, **evidence}
    )


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            report = run_demo(args.out)
            if args.format == "json":
                _emit(report)
            else:
                print("BenchmarkAnything offline demo")
                for name, outcome in report["results"].items():
                    print(
                        f"{name.replace('_', ' ')}  {outcome['status'].upper()}  {outcome['detail']}"
                    )
                print(
                    "Same final state for all three attempts"
                    if report["same_terminal_state"]
                    else "Terminal states differed"
                )
                if args.out:
                    print(f"Workspace saved to {args.out}")
            return 0 if report["verified"] else 1
        elif args.command == "ci-demo":
            from .ci_demo import run_ci_demo

            report = run_ci_demo(args.out)
            _emit(report)
            return 0 if report["passed"] else 1
        elif args.command == "baseline":
            report = run_baseline(args.out)
            _emit(report)
            return 0 if report["verified"] else 1
        elif args.command == "starter":
            from .starter import CATALOG, write_starter

            if args.kind is None and args.out is None:
                _emit({"schema_version": "benchmark-starter-catalog/v1", "starters": CATALOG})
            elif args.kind is None or args.out is None:
                raise ValueError("starter generation requires a kind and --out")
            else:
                _emit(write_starter(args.kind, args.out))
        elif args.command == "generate":
            suite, cases = generate(seed=args.seed, per_family=args.per_family)
            export(args.out, suite, cases)
            _emit({"out": str(args.out), "generated": len(cases), "split": "development"})
        elif args.command == "author":
            required = (
                "before",
                "after",
                "id",
                "family",
                "prompt",
                "source",
                "license",
                "permitted_use",
                "known_exposure",
                "path",
            )
            if args.repository and not all(getattr(args, key) for key in required):
                parser.error(
                    "repository authoring requires revisions, selected paths, prompt and provenance"
                )
            _author(args)
        elif args.command == "capture-files":
            from .file_capture import FileCaptureConfig, capture_files

            config = FileCaptureConfig.model_validate(read_json(args.config, 250_000))
            capture = capture_files(args.before, args.after, config)
            args.out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with exclusive_sidecar(Path(str(args.out) + ".lock")):
                if args.out.exists() or args.out.is_symlink():
                    raise FileExistsError(f"capture destination exists: {args.out}")
                atomic_json(args.out, capture, limit=MAX_CAPTURE_BYTES)
            _emit({"out": str(args.out), "capture_sha256": digest(capture)})
        elif args.command in {"workflow", "draft-workflow", "review-draft"}:
            _workflow_command(args, parser)
        elif args.command == "import-dataset":
            config = DatasetConfig.model_validate(read_json(args.config, 65_536))
            suite, cases = import_dataset(args.rows, config, author_key=secrets.token_bytes(32))
            bundle, _ = export(args.out, suite, cases)
            _emit({"out": str(args.out), "imported": len(cases), "suite_sha256": digest(bundle)})
        elif args.command in {"state-workflow", "artifact-workflow"}:
            author_key = secrets.token_bytes(32)
            if args.command == "state-workflow":
                state = StateScenario.model_validate(read_json(args.scenario, MAX_SCENARIO_BYTES))
                case = build_state_case(state, author_key=author_key)
            else:
                artifact = ArtifactScenario.model_validate(
                    read_json(args.scenario, MAX_ARTIFACT_SCENARIO_BYTES)
                )
                case = build_artifact_case(artifact, author_key=author_key)
            suite = suite_for([case], seed=0, suite_id=case.task.id)
            bundle, _ = export(args.out, suite, [case])
            _emit({"out": str(args.out), "suite_sha256": digest(bundle), "split": case.task.split})
        elif args.command == "grade-rubric":
            rubric = Rubric.model_validate(read_json(args.rubric, 2_000_000))
            panel = RubricPanel.model_validate(read_json(args.panel, 8_000_000))
            if not args.artifact.is_file():
                raise ValueError("rubric artifact must be a local regular file")
            with args.artifact.open("rb") as stream:
                artifact_hash = hashlib.file_digest(stream, "sha256").hexdigest()
            _emit(aggregate_rubric(rubric, panel, artifact_sha256=artifact_hash))
        elif args.command == "rubric-panel-digest":
            panel = RubricPanel.model_validate(read_json(args.panel, 8_000_000))
            _emit({"review_sha256": panel_review_digest(panel)})
        elif args.command in {"verify", "trace-state", "probe-json-layout"}:
            public, private = load_workspace(args.workspace)
            case = next(
                (case for case in matching_cases(public, private) if case.task.id == args.task),
                None,
            )
            if case is None:
                raise ValueError("unknown task")
            # The task cap applies to canonical changes. Bound the transport envelope
            # separately to admit the enclosing object and ordinary presentation whitespace.
            proposal = read_json(
                args.proposal, proposal_transport_limit(case.task.limits.max_output_bytes)
            )
            if not isinstance(proposal, dict) or set(proposal) != {"changes"}:
                raise ValueError("proposal must contain only changes")
            attempt = Attempt(status="submitted", changes=proposal["changes"])
            if args.command == "probe-json-layout":
                from .oracle_probe import probe_json_layout

                report = probe_json_layout(
                    case, attempt.changes, args.json_paths, include_key_order=args.include_key_order
                )
                _emit(report)
                return int(args.fail_on_flip and report["acceptance_flips"] > 0)
            status, detail = judge(case.task, case.private.oracle, attempt)
            report = {
                "task_id": case.task.id,
                "status": status,
                "detail": detail,
                "evidence_sha256": digest([digest(case.task), digest(attempt), status]),
            }
            if args.command == "trace-state":
                if case.task.environment != "stateflow/v1":
                    raise ValueError("task does not use the stateflow runtime")
                if status in {"pass", "fail"} and attempt.changes:
                    report["trace"] = trace_stateflow(case.task, attempt.changes).model_dump(
                        mode="json"
                    )
            _emit(report)
        elif args.command == "compose":
            suite = Suite.model_validate(read_json(args.suite))
            assignments = None
            if args.assignments:
                assignments = TypeAdapter(dict[str, Split]).validate_python(
                    read_json(args.assignments), strict=True
                )
            _emit({"suite_sha256": compose(args.workspace, args.out, suite, assignments)})
        elif args.command == "attach-reviews":
            reviews = TypeAdapter(list[Review]).validate_python(read_json(args.reviews))
            _emit(
                {
                    "suite_sha256": append_reviews(args.workspace, args.out, reviews),
                    "reviews_appended": len(reviews),
                }
            )
        elif args.command == "audit-diversity":
            public, private = load_workspace(args.workspace)
            _emit(
                audit_diversity(
                    public,
                    private,
                    threshold=args.threshold,
                    max_pairs=args.max_pairs,
                    max_findings=args.max_findings,
                )
            )
        elif args.command == "audit-oracle":
            from .oracle_study import CandidatePanel, audit_study

            public, private = load_workspace(args.workspace)
            panel = CandidatePanel.model_validate(read_json(args.panel))
            _emit(audit_study(public, private, panel))
        elif args.command == "oracle-review-page":
            from .review_page import write_review_page

            write_review_page(args.packet, args.out)
        elif args.command == "oracle-validate-ballot":
            from .review_page import validate_ballot

            _emit(validate_ballot(args.packet, args.ballot))
        elif args.command == "oracle-verify-wheel":
            from .oracle_comparison import REGISTRATION_ADAPTER, verify_registered_wheel

            _emit(
                verify_registered_wheel(
                    REGISTRATION_ADAPTER.validate_python(read_json(args.registration)),
                    args.registration_sha256,
                    args.wheel,
                    args.wheel_sha256,
                )
            )
        elif args.command in {
            "oracle-review-packet",
            "oracle-sampling-preflight",
            "oracle-adjudication-packet",
            "audit-blind-review",
            "audit-blind-panel",
            "compare-oracles",
            "register-oracle-comparison",
            "compare-external-oracle",
        }:
            from .blind_review import (
                BlindAdjudication,
                BlindReviewLabels,
                BlindReviewPlan,
                audit_blind_panel,
                audit_blind_review,
                check_blind_sampling,
                make_adjudication_packet,
                make_review_packet,
            )

            public, private = load_workspace(args.workspace)
            plan = BlindReviewPlan.model_validate(read_json(args.plan))
            if args.command == "oracle-review-packet":
                _emit(make_review_packet(public, private, plan))
            elif args.command == "oracle-sampling-preflight":
                preflight = check_blind_sampling(public, private, plan)
                _emit(preflight)
                if (
                    preflight["declared_sampling"] == "independent-candidates"
                    and not preflight["group_screen_passed"]
                ):
                    return 1
            elif args.command == "register-oracle-comparison":
                from .oracle_comparison import OracleComparisonCriteria, register_oracle_comparison

                registration = register_oracle_comparison(
                    (public, private),
                    load_workspace(args.challenger),
                    plan,
                    OracleComparisonCriteria.model_validate(read_json(args.criteria)),
                )
                _emit(registration)
                print(f"Registration SHA-256 {digest(registration)}", file=sys.stderr)
            elif args.command == "audit-blind-review":
                labels = BlindReviewLabels.model_validate(read_json(args.labels))
                _emit(audit_blind_review(public, private, plan, labels))
            else:
                first, second = (
                    BlindReviewLabels.model_validate(read_json(path)) for path in args.labels
                )
                if args.command == "oracle-adjudication-packet":
                    _emit(make_adjudication_packet(public, private, plan, first, second))
                else:
                    adjudication = (
                        BlindAdjudication.model_validate(read_json(args.adjudication))
                        if args.adjudication
                        else None
                    )
                    if args.command == "compare-oracles":
                        from .oracle_comparison import REGISTRATION_ADAPTER, compare_oracles

                        registration = (
                            REGISTRATION_ADAPTER.validate_python(read_json(args.registration))
                            if args.registration
                            else None
                        )
                        report = compare_oracles(
                            (public, private),
                            load_workspace(args.challenger),
                            plan,
                            first,
                            second,
                            adjudication,
                            registration=registration,
                            registration_sha256=args.registration_sha256,
                        )
                        _emit(report)
                        if registration is not None and report["gate"]["decision"] != "ACCEPT":
                            return 1
                    elif args.command == "compare-external-oracle":
                        from .external_oracle import ExternalOracleVerdicts, compare_external_oracle

                        verdicts = ExternalOracleVerdicts.model_validate(read_json(args.verdicts))
                        _emit(
                            compare_external_oracle(
                                public, private, plan, first, second, verdicts, adjudication
                            )
                        )
                    else:
                        _emit(audit_blind_panel(public, private, plan, first, second, adjudication))
        elif args.command == "freeze-regression":
            from .regression import RegressionPlan, freeze_regression

            public, private = load_workspace(args.workspace)
            plan = RegressionPlan.model_validate(read_json(args.plan))
            manifest, report = freeze_regression(public, private, plan)
            if manifest is None:
                _emit({**report, "manifest_written": False})
                return 1
            args.out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with exclusive_sidecar(Path(str(args.out) + ".lock")):
                if args.out.exists() or args.out.is_symlink():
                    raise FileExistsError(f"regression manifest destination exists: {args.out}")
                atomic_json(args.out, manifest)
            _emit({**report, "manifest_written": True, "out": str(args.out)})
        elif args.command == "check-regression":
            from .regression import RegressionManifest, check_regressions

            public, private = load_workspace(args.workspace)
            report = check_regressions(
                public, private, RegressionManifest.model_validate(read_json(args.manifest))
            )
            _emit(report)
            return 0 if report["passed"] else 1
        elif args.command == "compare-regression-reports":
            from .regression import RegressionManifest, RegressionReport, compare_regression_reports

            baseline = RegressionReport.model_validate(read_json(args.baseline, 8_000_000))
            reproduction = RegressionReport.model_validate(read_json(args.reproduction, 8_000_000))
            manifest = (
                RegressionManifest.model_validate(read_json(args.manifest))
                if args.manifest
                else None
            )
            comparison = compare_regression_reports(baseline, reproduction, manifest=manifest)
            _emit(comparison)
            return 0 if comparison["reproduced"] else 1
        elif args.command == "compare-regression-manifests":
            from .regression import RegressionManifest, compare_regression_manifests

            comparison = compare_regression_manifests(
                RegressionManifest.model_validate(read_json(args.baseline)),
                RegressionManifest.model_validate(read_json(args.candidate)),
            )
            _emit(comparison)
            return int(args.fail_on_change and not comparison["unchanged"])
        elif args.command == "replay":
            public, private = load_workspace(args.workspace)
            run_record = Run.model_validate(read_json(args.run))
            result = replay(public, private, run_record, args.evidence)
            _emit(result)
            return 1 if result["mismatches"] else 0
        elif args.command == "export":
            bundle = export_public(args.workspace, args.out)
            _emit({"out": str(args.out), "exported": len(bundle.tasks), "sha256": digest(bundle)})
        elif args.command in {"validate", "audit", "run"}:
            public, private = load_workspace(args.workspace)
            if args.command == "run":
                completed = run(
                    public,
                    private,
                    _adapter(args, parser),
                    split=args.split,
                    checkpoint=args.out,
                    evidence=args.evidence,
                    replicate=args.replicate,
                )
                _emit(summarize(completed))
            else:
                controls = [audit(case) for case in matching_cases(public, private)]
                success = all(report["passed"] for report in controls)
                result = {
                    "tasks": len(controls),
                    "checks_passed": success,
                    "review_records": len(private.reviews),
                    "suite_sha256": digest(public),
                }
                if args.command == "audit":
                    result["controls"] = controls
                _emit(result)
                return 0 if success else 1
        elif args.command == "report":
            summary = summarize(Run.model_validate(read_json(args.run)))
            if args.format == "json":
                _emit(summary)
            else:
                print(markdown(summary))
        elif args.command == "compare":
            baseline = Run.model_validate(read_json(args.baseline))
            candidate = Run.model_validate(read_json(args.candidate))
            _emit(compare(baseline, candidate, resamples=args.resamples, seed=args.seed))
        elif args.command == "pass-at-k":
            runs = [Run.model_validate(read_json(path)) for path in args.runs]
            _emit(pass_at_k(runs, k=args.k))
        elif args.command == "decision":
            _emit(ReleaseEvidence.model_validate(read_json(args.evidence)).decision())
        elif args.command == "schema":
            models = {
                "suite": Suite,
                "task": PublicTask,
                "case": BenchmarkCase,
                "run": Run,
                "review": Review,
                "release-evidence": ReleaseEvidence,
                "workflow-capture": WorkflowCapture,
                "workflow-draft": WorkflowDraft,
                "workflow-review": DraftReview,
                "dataset-config": DatasetConfig,
                "state-scenario": StateScenario,
                "artifact-scenario": ArtifactScenario,
                "state-spec": StateSpec,
                "state-actions": ActionSequence,
                "artifact-rubric": Rubric,
                "rubric-panel": RubricPanel,
                "rubric-report": RubricReport,
            }
            if args.object in {
                "blind-review-plan",
                "blind-review-labels",
                "blind-review-adjudication",
            }:
                from .blind_review import BlindAdjudication, BlindReviewLabels, BlindReviewPlan

                models.update(
                    {
                        "blind-review-plan": BlindReviewPlan,
                        "blind-review-labels": BlindReviewLabels,
                        "blind-review-adjudication": BlindAdjudication,
                    }
                )
            if args.object == "oracle-comparison-criteria":
                from .oracle_comparison import OracleComparisonCriteria

                models["oracle-comparison-criteria"] = OracleComparisonCriteria
            if args.object == "external-oracle-verdicts":
                from .external_oracle import ExternalOracleVerdicts

                models["external-oracle-verdicts"] = ExternalOracleVerdicts
            if args.object in {
                "evaluator-regression",
                "evaluator-regression-plan",
                "evaluator-regression-report",
            }:
                from .regression import RegressionManifest, RegressionPlan, RegressionReport

                models.update(
                    {
                        "evaluator-regression": RegressionManifest,
                        "evaluator-regression-plan": RegressionPlan,
                        "evaluator-regression-report": RegressionReport,
                    }
                )
            if args.object == "file-capture-config":
                from .file_capture import FileCaptureConfig

                models["file-capture-config"] = FileCaptureConfig
            if args.object == "candidate-panel":
                from .oracle_study import CandidatePanel

                models["candidate-panel"] = CandidatePanel
            if args.object == "dataset-row":
                _emit(TypeAdapter(DatasetRow).json_schema())
            elif args.object == "oracle-comparison-registration":
                from .oracle_comparison import REGISTRATION_ADAPTER

                _emit(REGISTRATION_ADAPTER.json_schema())
            else:
                _emit(models[args.object].model_json_schema())
        return 0
    except ValidationError as error:
        details = error.errors(include_input=False, include_context=False, include_url=False)
        fields = ", ".join(".".join(map(str, item["loc"])) for item in details[:5])
        print(f"benchmark-anything: contract validation failed ({fields})", file=sys.stderr)
    except subprocess.SubprocessError:
        print("benchmark-anything: repository snapshot command failed", file=sys.stderr)
    except (OSError, ValueError, TypeError, RecursionError, Timeout) as error:
        print(f"benchmark-anything: {error}", file=sys.stderr)
    return 2
