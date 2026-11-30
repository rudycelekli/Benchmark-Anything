"""Operator-side inventory and duplicate screening for a frozen suite."""

from __future__ import annotations

import heapq
import re
import unicodedata
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Iterator
from itertools import groupby, islice, pairwise
from pathlib import PurePosixPath

from .bundles import PrivateBundle, PublicBundle, matching_cases
from .contracts import BenchmarkCase, PublicTask, digest, strict_json

_SPLITS = ("development", "regression", "protected")
_SPLIT_TARGETS = dict(zip(_SPLITS, (0.5, 0.2, 0.3), strict=True))
_DOMAINS = ("repository", "structured-data", "file-workflow")
_GROUPS = ("source_group", "template_group", "rule_group")
_WORDS = re.compile(r"[^\W_]+")
_DIGITS = re.compile(r"\d+")
_PROMPT_TOKEN_LIMIT = 512
_TOKEN_LENGTH_LIMIT = 128
_FILE_LIMIT = 64
_JSON_NODE_LIMIT = 128
_JSON_NODE_BUDGET = 256
_JSON_DEPTH_LIMIT = 8
_PAIR_LIMIT = 500_000


def _normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def _features(task: PublicTask) -> tuple[frozenset[str], frozenset[str], bool]:
    """Extract bounded lexical and structural features from public material."""
    prompt = _normalized(task.prompt)
    tokens = [
        _DIGITS.sub("#", match.group())
        for match in islice(_WORDS.finditer(prompt), _PROMPT_TOKEN_LIMIT + 1)
    ]
    truncated = (
        len(tokens) > _PROMPT_TOKEN_LIMIT
        or any(len(token) > _TOKEN_LENGTH_LIMIT for token in tokens)
        or len(task.inputs) > _FILE_LIMIT
    )
    words = [token[:_TOKEN_LENGTH_LIMIT] for token in tokens[:_PROMPT_TOKEN_LIMIT]]
    prompt_features = {f"word:{word}" for word in words}
    prompt_features.update(f"bigram:{left} {right}" for left, right in pairwise(words))
    if not prompt_features:
        prompt_features.add(f"literal:{digest(prompt.strip())}")

    input_features = {f"files:{min(len(task.inputs), _FILE_LIMIT)}"}
    nodes_remaining = _JSON_NODE_BUDGET
    for path in sorted(task.inputs)[:_FILE_LIMIT]:
        file_path = PurePosixPath(path)
        normalized_path = _DIGITS.sub("#", _normalized(path))
        suffix = file_path.suffix.casefold()
        input_features.update(
            (f"path:{normalized_path}", f"extension:{suffix}", f"depth:{len(file_path.parts)}")
        )
        if suffix != ".json":
            continue
        if not nodes_remaining:
            truncated = True
            continue
        try:
            node = strict_json(task.inputs[path])
        except (ValueError, RecursionError):
            input_features.add(f"invalid-json:{normalized_path}")
            continue
        shapes, visited, truncated_json = _json_shapes(node, min(nodes_remaining, _JSON_NODE_LIMIT))
        nodes_remaining -= visited
        input_features.update(f"json:{normalized_path}:{shape}" for shape in shapes)
        truncated |= truncated_json
    return frozenset(prompt_features), frozenset(input_features), truncated


def _json_shapes(value: object, max_nodes: int) -> tuple[set[str], int, bool]:
    """Use object keys and value types while excluding scalar values."""
    nodes = deque([((), value)])
    features: set[str] = set()
    visited = 0
    truncated = False
    while nodes:
        path, node = nodes.popleft()
        visited += 1
        features.add(repr((path, type(node).__name__)))
        if not isinstance(node, (dict, list)):
            continue
        if len(path) >= _JSON_DEPTH_LIMIT:
            truncated |= bool(node)
            continue

        available = max_nodes - len(nodes) - visited
        truncated |= len(node) > available
        if isinstance(node, dict):
            for key in heapq.nsmallest(available, node):
                truncated |= len(key) > _TOKEN_LENGTH_LIMIT
                part = _DIGITS.sub("#", _normalized(key[:_TOKEN_LENGTH_LIMIT]))
                nodes.append(((*path, part), node[key]))
        else:
            nodes.extend(((*path, "[]"), item) for item in islice(node, available))
    return features, visited, truncated


def _similarity(left: frozenset[str], right: frozenset[str]) -> float:
    shared = len(left.intersection(right))
    return shared / (len(left) + len(right) - shared)


def _pair_count(size: int) -> int:
    return size * (size - 1) // 2


def _sample_ranks(total: int, budget: int) -> Iterator[int]:
    """Choose the midpoint of each equal-width rank interval."""
    return ((2 * index + 1) * total // (2 * budget) for index in range(budget))


def _scan_pairs(
    left: list[str], right: list[str] | None, ranks: Iterable[int]
) -> Iterator[tuple[str, str]]:
    if right is not None:
        for rank in ranks:
            first, second = divmod(rank, len(right))
            yield left[first], right[second]
        return
    first_ranks = [_pair_count(len(left)) - _pair_count(len(left) - i) for i in range(len(left))]
    for rank in ranks:
        first = bisect_right(first_ranks, rank) - 1
        second = first + 1 + rank - first_ranks[first]
        yield left[first], left[second]


def _split_pairs(
    by_split: dict[str, list[str]], *, cross_split: bool, budget: int
) -> Iterator[tuple[str, str]]:
    blocks = []
    boundaries = [0]
    for index, split in enumerate(_SPLITS):
        left = by_split[split]
        if cross_split:
            destination = [
                (by_split[other], len(left) * len(by_split[other]))
                for other in _SPLITS[index + 1 :]
            ]
        else:
            destination = [(None, _pair_count(len(left)))]
        for right, block_size in destination:
            if block_size:
                blocks.append((left, right))
                boundaries.append(boundaries[-1] + block_size)

    ranks = _sample_ranks(boundaries[-1], budget)
    for block, block_ranks in groupby(ranks, key=lambda rank: bisect_right(boundaries, rank) - 1):
        yield from _scan_pairs(*blocks[block], (rank - boundaries[block] for rank in block_ranks))


def _cross_group_input_reuse(cases: list[BenchmarkCase], max_findings: int) -> dict:
    by_hash = defaultdict(list)
    for case in cases:
        if case.task.inputs:
            by_hash[digest(case.task.inputs)].append(case)
    count = 0
    cross_split_count = 0
    findings = []
    for members in by_hash.values():
        varying = [
            field
            for field in _GROUPS
            if len({getattr(case.private, field) for case in members}) > 1
        ]
        if not varying:
            continue
        count += 1
        splits = sorted({case.task.split for case in members})
        cross_split_count += len(splits) > 1
        findings.append(
            {
                "task_ids": sorted(case.task.id for case in members),
                "splits": splits,
                "varying_group_fields": varying,
            }
        )
    findings.sort(
        key=lambda group: (-len(group["splits"]), -len(group["task_ids"]), group["task_ids"])
    )
    return {
        "group_count": count,
        "cross_split_group_count": cross_split_count,
        "reported_groups": findings[:max_findings],
        "groups_omitted": max(0, count - max_findings),
    }


def _scan(
    by_split: dict[str, list[str]],
    features: dict[str, tuple[frozenset[str], frozenset[str], bool]],
    *,
    cross_split: bool,
    budget: int,
    eligible: int,
    threshold: float,
    max_findings: int,
) -> dict:
    candidates = []
    count = 0
    for rank, (left, right) in enumerate(
        _split_pairs(by_split, cross_split=cross_split, budget=budget)
    ):
        left_prompt, left_input, _ = features[left]
        right_prompt, right_input, _ = features[right]
        prompt = _similarity(left_prompt, right_prompt)
        structure = _similarity(left_input, right_input)
        score = (3 * prompt + structure) / 4
        if score >= threshold:
            count += 1
            entry = (score, -rank, left, right, prompt, structure)
            if len(candidates) < max_findings:
                heapq.heappush(candidates, entry)
            elif entry > candidates[0]:
                heapq.heapreplace(candidates, entry)
    return {
        "eligible_pairs": eligible,
        "compared_pairs": budget,
        "uncompared_pairs": eligible - budget,
        "coverage_fraction": budget / eligible if eligible else None,
        "candidate_pairs": count,
        "reported_candidates": [
            {
                "task_ids": sorted((left, right)),
                "similarity": score,
                "prompt_similarity": prompt,
                "input_structure_similarity": structure,
            }
            for score, _, left, right, prompt, structure in sorted(candidates, reverse=True)
        ],
        "candidates_omitted": max(0, count - max_findings),
    }


def audit_diversity(
    public: PublicBundle,
    private: PrivateBundle,
    *,
    threshold: float = 0.8,
    max_pairs: int = 20_000,
    max_findings: int = 200,
) -> dict:
    """Screen lexical and structural neighbors without inferring a duplicate rate.

    The report is evaluator-only. It includes protected task IDs when present.
    """
    if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be a finite number between 0 and 1")
    if type(max_pairs) is not int or not 1 <= max_pairs <= _PAIR_LIMIT:
        raise ValueError(f"max_pairs must be an integer between 1 and {_PAIR_LIMIT}")
    if type(max_findings) is not int or not 1 <= max_findings <= 1_000:
        raise ValueError("max_findings must be an integer between 1 and 1000")

    cases = matching_cases(public, private)
    size = len(cases)
    by_split = {split: [] for split in _SPLITS}
    families = defaultdict(Counter)
    domains = Counter()
    features = {}
    synthetic_count = 0
    for case in sorted(cases, key=lambda case: case.task.id):
        task = case.task
        by_split[task.split].append(task.id)
        families[task.family][task.split] += 1
        domains[task.domain] += 1
        features[task.id] = _features(task)
        synthetic_count += task.provenance.synthetic

    within_total = sum(_pair_count(len(ids)) for ids in by_split.values())
    cross_total = _pair_count(size) - within_total
    cross_budget = min(cross_total, max_pairs)
    within_budget = min(within_total, max_pairs - cross_budget)
    return {
        "report_version": "1",
        "kind": "suite_diversity_audit",
        "suite_sha256": private.suite_digest,
        "visibility": "evaluator_only",
        "task_count": size,
        "synthetic_task_count": synthetic_count,
        "declared_group_counts": {
            field: len({getattr(case.private, field) for case in cases}) for field in _GROUPS
        },
        "domains": {domain: domains[domain] for domain in _DOMAINS},
        "families": {
            family: {
                "task_count": (count := sum(splits.values())),
                "fraction": count / size,
                "by_split": {split: splits[split] for split in _SPLITS},
            }
            for family, splits in sorted(families.items())
        },
        "allocation": {
            split: {
                "task_count": (count := len(ids)),
                "observed_fraction": count / size,
                "target_fraction": _SPLIT_TARGETS[split],
            }
            for split, ids in by_split.items()
        },
        "input_reuse_across_declared_groups": _cross_group_input_reuse(cases, max_findings),
        "method": {
            "id": "public-lexical-structural-v1",
            "unicode_version": unicodedata.unidata_version,
            "threshold": threshold,
            "max_pairs": max_pairs,
            "max_findings_per_bucket": max_findings,
            "prompt": "Jaccard of NFKC case-folded number-normalized word and adjacent-word sets",
            "input_structure": "Jaccard of path, extension, depth and bounded JSON key/type features",
            "score": "75% prompt similarity and 25% input structure similarity",
            "selection": "Equal-width rank interval midpoints, cross-split pairs first",
            "feature_limits": {
                "prompt_words": _PROMPT_TOKEN_LIMIT,
                "token_character_count": _TOKEN_LENGTH_LIMIT,
                "files_per_task": _FILE_LIMIT,
                "json_nodes_per_file": _JSON_NODE_LIMIT,
                "json_nodes_per_task": _JSON_NODE_BUDGET,
                "json_depth": _JSON_DEPTH_LIMIT,
            },
            "tasks_with_truncated_features": sum(
                truncated for _, _, truncated in features.values()
            ),
        },
        "cross_split": _scan(
            by_split,
            features,
            cross_split=True,
            budget=cross_budget,
            eligible=cross_total,
            threshold=threshold,
            max_findings=max_findings,
        ),
        "within_split": _scan(
            by_split,
            features,
            cross_split=False,
            budget=within_budget,
            eligible=within_total,
            threshold=threshold,
            max_findings=max_findings,
        ),
        "limitations": [
            "Counts describe bundle contents. Independent task acceptance requires review.",
            "Candidates require human adjudication. Lexical and structural matches can miss semantic reuse.",
            "The deterministic comparison budget prioritizes cross-split pairs and supports descriptive counts only.",
            "Identical inputs can support legitimately different tasks.",
            "Unresolved duplicate rates and split custody require separate evidence.",
        ],
    }
