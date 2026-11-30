"""CLI for authoring, auditing, running and exporting benchmark suites."""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
from datetime import date
from pathlib import Path

from filelock import Timeout
from pydantic import ValidationError

from . import __version__
from .adapters import Anthropic, DockerAgent, NoOp, OpenAI
from .authoring import generate, git_snapshots, make_case, suite_for
from .bundles import export, export_public, load_workspace, matching_cases, read_json
from .contracts import (
    Attempt,
    BenchmarkCase,
    Provenance,
    PublicTask,
    Review,
    Run,
    Suite,
    canonical,
    digest,
)
from .evaluator import audit, judge
from .governance import ReleaseEvidence
from .reporting import compare, markdown, summarize
from .runner import run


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
            "source_group": args.id,
            "template_group": args.family,
            "rule_group": args.family,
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
    author.add_argument("--path", action="append", default=[])
    author.add_argument("--json-path", action="append", default=[])
    author.add_argument("--out", type=Path, required=True)

    for name in ("validate", "audit", "run", "export"):
        command = commands.add_parser(name)
        command.add_argument("workspace", type=Path)
    verifier = commands.add_parser("verify", help="judge an external proposal as the evaluator")
    verifier.add_argument("workspace", type=Path)
    verifier.add_argument("--task", required=True)
    verifier.add_argument("--proposal", required=True, type=Path)
    exporter = commands.choices["export"]
    exporter.add_argument("--out", type=Path, required=True)

    runner = commands.choices["run"]
    runner.add_argument(
        "--split", choices=["development", "regression", "protected"], default="development"
    )
    runner.add_argument(
        "--adapter", choices=["noop", "docker", "openai", "anthropic"], default="noop"
    )
    runner.add_argument("--image")
    runner.add_argument("--agent-arg", action="append", default=[])
    runner.add_argument("--model")
    runner.add_argument(
        "--authorize-provider",
        action="store_true",
        help="authorize sending this split's task inputs to the provider",
    )
    runner.add_argument("--out", type=Path, required=True)

    reporter = commands.add_parser("report")
    reporter.add_argument("run", type=Path)
    reporter.add_argument("--format", choices=["json", "markdown"], default="markdown")

    comparison = commands.add_parser("compare")
    comparison.add_argument("baseline", type=Path)
    comparison.add_argument("candidate", type=Path)
    comparison.add_argument("--resamples", type=int, default=2000)
    comparison.add_argument("--seed", type=int, default=0)

    decision = commands.add_parser("decision", help="aggregate independent criterion evidence")
    decision.add_argument("evidence", type=Path)

    schema = commands.add_parser("schema")
    schema.add_argument(
        "object", choices=["suite", "task", "case", "run", "review", "release-evidence"]
    )
    return parser


def _adapter(args: argparse.Namespace, parser: argparse.ArgumentParser):
    if args.adapter == "noop":
        return NoOp()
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


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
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
        elif args.command == "verify":
            public, private = load_workspace(args.workspace)
            case = next(
                (case for case in matching_cases(public, private) if case.task.id == args.task),
                None,
            )
            if case is None:
                raise ValueError("unknown task")
            proposal = read_json(args.proposal, case.task.limits.max_output_bytes)
            if not isinstance(proposal, dict) or set(proposal) != {"changes"}:
                raise ValueError("proposal must contain only changes")
            attempt = Attempt(status="submitted", changes=proposal["changes"])
            status, detail = judge(case.task, case.private.oracle, attempt)
            _emit(
                {
                    "task_id": case.task.id,
                    "status": status,
                    "detail": detail,
                    "evidence_sha256": digest([digest(case.task), digest(attempt), status]),
                }
            )
        elif args.command == "export":
            bundle = export_public(args.workspace, args.out)
            _emit({"out": str(args.out), "exported": len(bundle.tasks), "sha256": digest(bundle)})
        elif args.command in {"validate", "audit", "run"}:
            public, private = load_workspace(args.workspace)
            if args.command == "run":
                completed = run(
                    public, private, _adapter(args, parser), split=args.split, checkpoint=args.out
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
            }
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
