"""Measure grader sensitivity to equivalent JSON representations."""

from __future__ import annotations

import re

from . import __version__
from .contracts import Attempt, BenchmarkCase, canonical, digest, validate_tree
from .evaluator import bind, judge
from .numeric_compare import parse_numeric_json

MAX_PROBE_PATHS = 16
_TOKEN = re.compile(r'"(?:[^"\\]|\\[\s\S])*"|[{}\[\],:]|[^"{}\[\],: \t\r\n]+')


def _reverse_object_members(content: str, tokens: list[re.Match[str]]) -> str:
    """Reorder validated object members while retaining original token text and separators."""

    def render(index: int) -> tuple[int, str]:
        opening = tokens[index]
        if opening[0] not in {"{", "["}:
            return index, opening[0]
        is_object = opening[0] == "{"
        closing = "}" if is_object else "]"
        cursor = index + 1
        if tokens[cursor][0] == closing:
            return cursor, content[opening.start() : tokens[cursor].end()]

        prefix = content[opening.start() : tokens[cursor].start()]
        items: list[str] = []
        gaps: list[str] = []
        while True:
            value = cursor + 2 if is_object else cursor
            end, rendered = render(value)
            items.append(content[tokens[cursor].start() : tokens[value].start()] + rendered)
            separator = tokens[end + 1]
            if separator[0] == closing:
                gaps.append(content[tokens[end].end() : separator.end()])
                break
            cursor = end + 2
            gaps.append(content[tokens[end].end() : tokens[cursor].start()])
        if is_object:
            items.reverse()
        return end + 1, prefix + "".join(item + gap for item, gap in zip(items, gaps, strict=True))

    end, body = render(0)
    return content[: tokens[0].start()] + body + content[tokens[end].end() :]


def json_layout_variants(content: str, *, include_key_order: bool = False) -> dict[str, str]:
    """Reformat bounded JSON without re-encoding strings or decimal tokens."""
    parse_numeric_json(content)
    tokens = _TOKEN.findall(content)
    variants = {
        "compact": "".join(tokens),
        "spaced": " ".join(tokens),
        "multiline-crlf": "\r\n".join(tokens) + "\r\n",
    }
    if include_key_order:
        variants["reverse-object-keys"] = _reverse_object_members(
            content, list(_TOKEN.finditer(content))
        )
    return variants


def probe_json_layout(
    case: BenchmarkCase,
    changes: dict[str, str | None],
    paths: list[str],
    *,
    include_key_order: bool = False,
) -> dict:
    """Score representative layout changes one file at a time, within the task budget."""
    bind(case)
    validate_tree(changes)
    if not 1 <= len(paths) <= MAX_PROBE_PATHS or len(set(paths)) != len(paths):
        raise ValueError(f"select between 1 and {MAX_PROBE_PATHS} distinct JSON paths")
    if len(canonical(changes)) > case.task.limits.max_output_bytes:
        raise ValueError("baseline proposal exceeds the task output budget")

    variants_by_path = {}
    for path in sorted(paths):
        content = changes.get(path)
        if content is None:
            raise ValueError("probe paths must refer to JSON text written by the proposal")
        try:
            variants_by_path[path] = json_layout_variants(
                content, include_key_order=include_key_order
            )
        except ValueError:
            raise ValueError(f"{path}: probe requires valid bounded JSON") from None

    baseline, _ = judge(
        case.task, case.private.oracle, Attempt(status="submitted", changes=changes)
    )
    outcomes = []
    skipped = []
    for path, variants in variants_by_path.items():
        seen = {changes[path]}
        for name, content in variants.items():
            if content in seen:
                continue
            seen.add(content)
            candidate = {**changes, path: content}
            size = len(canonical(candidate))
            if size > case.task.limits.max_output_bytes:
                skipped.append({"path": path, "variant": name, "reason": "output_budget"})
                continue
            status, _ = judge(
                case.task, case.private.oracle, Attempt(status="submitted", changes=candidate)
            )
            outcomes.append(
                {
                    "path": path,
                    "variant": name,
                    "changes_sha256": digest(candidate),
                    "output_bytes": size,
                    "verdict": status,
                    "acceptance_flipped": (baseline == "pass") != (status == "pass"),
                }
            )
    flips = sum(row["acceptance_flipped"] for row in outcomes)
    return {
        "schema_version": "json-layout-probe/v2" if include_key_order else "json-layout-probe/v1",
        "package_version": __version__,
        "task_id": case.task.id,
        "task_sha256": digest(case.task),
        "baseline": {"changes_sha256": digest(changes), "verdict": baseline},
        "paths": sorted(paths),
        "checked": len(outcomes),
        "acceptance_flips": flips,
        "coverage": "partial" if skipped else "complete",
        "outcomes": outcomes,
        "skipped": skipped,
        "interpretation": (
            (
                "Whitespace variants preserve the JSON token sequence. The object-key variant "
                "reverses object members and preserves array order and scalar spelling. "
                if include_key_order
                else "Each variant preserves the JSON token sequence. "
            )
            + "Interpret a flip against the task's "
            "stated formatting requirements."
        ),
    }
